"""Score invoice extraction + SKU matching against the labelled dataset.

    retail-ops-eval                      # run the model on all 50 invoices, write a report
    retail-ops-eval --limit 5            # quick check
    retail-ops-eval --reuse <run.json>   # re-score saved extractions (no API calls), e.g. after
                                         # changing the matcher

Reports go to evals/results/: a JSON file with every extraction and score, and a Markdown summary.
"""

import argparse
import asyncio
import json
import mimetypes
import statistics
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from retail_ops_agent.config import PROJECT_ROOT, get_settings
from retail_ops_agent.db.models import Base, Product
from retail_ops_agent.db.seed import seed
from retail_ops_agent.db.session import make_engine
from retail_ops_agent.invoices.extract import ExtractionResult, OpenAIInvoiceExtractor
from retail_ops_agent.invoices.matching import name_similarity
from retail_ops_agent.invoices.schema import ExtractedInvoice
from retail_ops_agent.invoices.service import save_extraction

from .invoice_dataset import DEFAULT_OUT, TruthInvoice, load_manifest

RESULTS_DIR = PROJECT_ROOT / "evals" / "results"


@dataclass
class LineScore:
    truth_description: str
    expected_sku: str | None
    extracted: dict[str, Any] | None
    predicted_sku: str | None
    match_status: str | None
    read_ok: bool
    match_ok: bool


@dataclass
class InvoiceScore:
    id: str
    kind: str
    layout: str
    supplier_ok: bool
    number_ok: bool
    date_ok: bool
    total_ok: bool
    lines: list[LineScore] = field(default_factory=list)
    extra_lines: int = 0
    ready: bool = False
    issues: list[str] = field(default_factory=list)
    fully_correct: bool = False
    duration_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None


def _norm(s: str | None) -> str:
    return "".join((s or "").split()).upper()


def _line_score(truth_line, ext: dict[str, Any] | None) -> tuple[bool]:
    if ext is None:
        return (False,)
    return (
        ext["quantity"] == truth_line.quantity
        and abs(ext["unit_price"] - truth_line.unit_price) < 0.005
        and abs(ext["line_total"] - truth_line.line_total) < 0.011,
    )


def align(truth_lines, extracted_lines) -> tuple[list[int | None], int]:
    """Pair each truth line with an extracted line (greedy on amounts and name); count leftovers."""
    used: set[int] = set()
    pairs: list[int | None] = []
    for t in truth_lines:
        best, best_score = None, 0.0
        for j, e in enumerate(extracted_lines):
            if j in used:
                continue
            score = (
                (1.0 if abs(e["line_total"] - t.line_total) < 0.011 else 0.0)
                + (0.5 if e["quantity"] == t.quantity else 0.0)
                + name_similarity(e["description"], t.description)
            )
            if score > best_score:
                best, best_score = j, score
        if best is not None and best_score >= 0.5:
            used.add(best)
        else:
            best = None
        pairs.append(best)
    return pairs, len(extracted_lines) - len(used)


def score_invoice(session: Session, truth: TruthInvoice, result: ExtractionResult) -> InvoiceScore:
    invoice = save_extraction(session, result, truth.file, truth.file, "eval")
    ext = result.invoice
    extracted_lines = [line.model_dump() for line in ext.lines]
    by_id = {p.id: p for p in session.query(Product)}
    pairs, extra = align(truth.lines, extracted_lines)

    lines = []
    for t, j in zip(truth.lines, pairs, strict=True):
        db_line = invoice.lines[j] if j is not None else None
        predicted = by_id[db_line.product_id].sku if db_line and db_line.product_id else None
        (read_ok,) = _line_score(t, extracted_lines[j] if j is not None else None)
        lines.append(
            LineScore(
                truth_description=t.description,
                expected_sku=t.expected_sku,
                extracted=extracted_lines[j] if j is not None else None,
                predicted_sku=predicted,
                match_status=db_line.match_status if db_line else None,
                read_ok=read_ok,
                match_ok=j is not None and predicted == t.expected_sku,
            )
        )

    s = InvoiceScore(
        id=truth.id,
        kind=truth.kind,
        layout=truth.layout,
        supplier_ok=invoice.supplier is not None and invoice.supplier.name == truth.supplier,
        number_ok=_norm(ext.invoice_number) == _norm(truth.invoice_number),
        date_ok=ext.invoice_date == truth.invoice_date,
        total_ok=abs(ext.total - truth.total) < 0.011,
        lines=lines,
        extra_lines=extra,
        ready=not invoice.issues,
        issues=[i["code"] for i in invoice.issues],
        duration_ms=result.duration_ms,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )
    s.fully_correct = (
        s.supplier_ok
        and s.number_ok
        and s.date_ok
        and s.total_ok
        and extra == 0
        and all(ln.read_ok and ln.match_ok for ln in lines)
    )
    return s


def catalog_session() -> sessionmaker[Session]:
    """A throwaway database with the demo catalog: matching needs products and suppliers only."""
    tmp = Path(tempfile.mkdtemp()) / "eval.db"
    engine = make_engine(f"sqlite:///{tmp.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as s:
        seed(s, days=1)
    return factory


# ---------- Running ----------


async def extract_all(truths: list[TruthInvoice], dataset_dir: Path, concurrency: int) -> dict[str, Any]:
    extractor = OpenAIInvoiceExtractor(get_settings())
    sem = asyncio.Semaphore(concurrency)
    out: dict[str, Any] = {}

    async def one(t: TruthInvoice) -> None:
        path = dataset_dir / t.file
        media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        async with sem:
            for attempt in range(3):
                try:
                    r = await extractor.extract(path.read_bytes(), media, path.name)
                    out[t.id] = {**asdict(r), "invoice": r.invoice.model_dump()}
                    print(f"  {t.id} {t.kind:5} {r.duration_ms:>6} ms")
                    return
                except Exception as exc:  # retry transient API errors, then record the failure
                    if attempt == 2:
                        out[t.id] = {"error": f"{type(exc).__name__}: {exc}"}
                        print(f"  {t.id} FAILED: {exc}")
                    else:
                        await asyncio.sleep(2 * (attempt + 1))

    await asyncio.gather(*(one(t) for t in truths))
    return out


def score_all(truths: list[TruthInvoice], extractions: dict[str, Any]) -> list[InvoiceScore]:
    factory = catalog_session()
    scores = []
    for t in truths:
        raw = extractions.get(t.id)
        if raw is None or "error" in raw:
            scores.append(
                InvoiceScore(
                    t.id,
                    t.kind,
                    t.layout,
                    False,
                    False,
                    False,
                    False,
                    error=(raw or {}).get("error", "missing"),
                )
            )
            continue
        result = ExtractionResult(
            invoice=ExtractedInvoice.model_validate(raw["invoice"]),
            model=raw["model"],
            input_tokens=raw["input_tokens"],
            output_tokens=raw["output_tokens"],
            duration_ms=raw["duration_ms"],
        )
        with factory() as session:
            scores.append(score_invoice(session, t, result))
    return scores


# ---------- Reporting ----------


def pct(n: int, d: int) -> float:
    return round(100 * n / d, 1) if d else 0.0


def summarize(scores: list[InvoiceScore], model: str) -> dict[str, Any]:
    ok = [s for s in scores if s.error is None]
    lines = [ln for s in ok for ln in s.lines]
    product_lines = [ln for ln in lines if ln.expected_sku is not None]
    auto = [ln for ln in product_lines if ln.match_status == "matched"]
    ready = [s for s in ok if s.ready]
    durations = sorted(s.duration_ms for s in ok)
    settings = get_settings()

    def group(key: str) -> dict[str, Any]:
        out = {}
        for value in sorted({getattr(s, key) for s in scores}):
            subset = [s for s in ok if getattr(s, key) == value]
            sub_lines = [ln for s in subset for ln in s.lines]
            out[value] = {
                "invoices": len(subset),
                "fully_correct_pct": pct(sum(s.fully_correct for s in subset), len(subset)),
                "line_read_pct": pct(sum(ln.read_ok for ln in sub_lines), len(sub_lines)),
                "line_match_pct": pct(sum(ln.match_ok for ln in sub_lines), len(sub_lines)),
            }
        return out

    in_tok = sum(s.input_tokens for s in ok)
    out_tok = sum(s.output_tokens for s in ok)
    cost = settings.estimate_cost_usd(in_tok, out_tok)
    return {
        "model": model,
        "invoices": len(scores),
        "failed": len(scores) - len(ok),
        "documents": {
            "fully_correct_pct": pct(sum(s.fully_correct for s in ok), len(scores)),
            "supplier_pct": pct(sum(s.supplier_ok for s in ok), len(scores)),
            "invoice_number_pct": pct(sum(s.number_ok for s in ok), len(scores)),
            "date_pct": pct(sum(s.date_ok for s in ok), len(scores)),
            "total_pct": pct(sum(s.total_ok for s in ok), len(scores)),
            "ready_pct": pct(len(ready), len(scores)),
            "ready_precision_pct": pct(sum(s.fully_correct for s in ready), len(ready)),
        },
        "lines": {
            "total": len(lines),
            "read_pct": pct(sum(ln.read_ok for ln in lines), len(lines)),
            "match_pct": pct(sum(ln.match_ok for ln in lines), len(lines)),
            "auto_match_pct": pct(len(auto), len(product_lines)),
            "auto_match_precision_pct": pct(sum(ln.match_ok for ln in auto), len(auto)),
            "non_product_correctly_unmatched_pct": pct(
                sum(ln.match_ok for ln in lines if ln.expected_sku is None),
                sum(ln.expected_sku is None for ln in lines),
            ),
            "extra_lines": sum(s.extra_lines for s in ok),
        },
        "by_kind": group("kind"),
        "by_layout": group("layout"),
        "performance": {
            "latency_p50_ms": int(statistics.median(durations)) if durations else 0,
            "latency_p95_ms": durations[min(len(durations) - 1, int(len(durations) * 0.95))]
            if durations
            else 0,
            "avg_input_tokens": round(in_tok / len(ok)) if ok else 0,
            "avg_output_tokens": round(out_tok / len(ok)) if ok else 0,
            "total_cost_usd": cost,
            "cost_per_invoice_usd": round(cost / len(ok), 6) if cost is not None and ok else None,
        },
    }


def failures(scores: list[InvoiceScore]) -> list[str]:
    rows = []
    for s in scores:
        if s.error:
            rows.append(f"- **{s.id}**: extraction failed ({s.error})")
            continue
        problems = [
            name
            for name, ok in [
                ("supplier", s.supplier_ok),
                ("number", s.number_ok),
                ("date", s.date_ok),
                ("total", s.total_ok),
            ]
            if not ok
        ]
        for ln in s.lines:
            if not ln.read_ok:
                problems.append(f"misread “{ln.truth_description}”")
            if not ln.match_ok:
                problems.append(
                    f"“{ln.truth_description}” → {ln.predicted_sku or 'no match'} "
                    f"(want {ln.expected_sku or 'no match'})"
                )
        if s.extra_lines:
            problems.append(f"{s.extra_lines} extra line(s)")
        if problems:
            rows.append(f"- **{s.id}** ({s.kind}/{s.layout}): " + "; ".join(problems))
    return rows


def markdown(summary: dict[str, Any], scores: list[InvoiceScore], started: str) -> str:
    d, ln, p = summary["documents"], summary["lines"], summary["performance"]
    cost = (
        f"${p['total_cost_usd']:.4f} total, ${p['cost_per_invoice_usd']:.5f} per invoice"
        if p["total_cost_usd"] is not None
        else "not configured (set OPENAI_*_USD_PER_MTOK)"
    )
    out = [
        f"# Invoice extraction eval: {summary['model']}",
        "",
        f"Run {started}. {summary['invoices']} invoices ({summary['failed']} failed to extract), "
        f"{ln['total']} lines.",
        "",
        "## Documents",
        "",
        "| Metric | Result |",
        "|---|---:|",
        f"| Fully correct (every field and line right) | {d['fully_correct_pct']}% |",
        f"| Supplier identified | {d['supplier_pct']}% |",
        f"| Invoice number | {d['invoice_number_pct']}% |",
        f"| Invoice date | {d['date_pct']}% |",
        f"| Total | {d['total_pct']}% |",
        f"| Marked ready (no issues to review) | {d['ready_pct']}% |",
        f"| Correct when marked ready | {d['ready_precision_pct']}% |",
        "",
        "## Lines",
        "",
        "| Metric | Result |",
        "|---|---:|",
        f"| Quantity, price and total read correctly | {ln['read_pct']}% |",
        f"| Matched to the right SKU (or left unmatched for charges) | {ln['match_pct']}% |",
        f"| Product lines auto-matched with confidence | {ln['auto_match_pct']}% |",
        f"| Correct when auto-matched | {ln['auto_match_precision_pct']}% |",
        f"| Non-product charges correctly left unmatched | {ln['non_product_correctly_unmatched_pct']}% |",
        f"| Extra (hallucinated) lines | {ln['extra_lines']} |",
        "",
        "## By document type",
        "",
        "| Group | Invoices | Fully correct | Lines read | Lines matched |",
        "|---|---:|---:|---:|---:|",
    ]
    for name, g in {**summary["by_kind"], **summary["by_layout"]}.items():
        out.append(
            f"| {name} | {g['invoices']} | {g['fully_correct_pct']}% | "
            f"{g['line_read_pct']}% | {g['line_match_pct']}% |"
        )
    out += [
        "",
        "## Speed and cost",
        "",
        f"- Latency: p50 {p['latency_p50_ms']} ms, p95 {p['latency_p95_ms']} ms",
        f"- Tokens per invoice: {p['avg_input_tokens']} in, {p['avg_output_tokens']} out",
        f"- Cost: {cost}",
        "",
        "## What went wrong",
        "",
        *(failures(scores) or ["Nothing: every invoice was fully correct."]),
        "",
    ]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate invoice extraction and SKU matching.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--limit", type=int, help="only the first N invoices")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--reuse", type=Path, help="re-score extractions from a previous run's JSON")
    args = parser.parse_args()

    truths = load_manifest(args.dataset)[: args.limit]
    started = datetime.now().strftime("%Y-%m-%d %H:%M")
    if args.reuse:
        extractions = json.loads(args.reuse.read_text(encoding="utf-8"))["extractions"]
        print(f"Re-scoring {len(truths)} saved extractions from {args.reuse.name}")
    else:
        settings = get_settings()
        if not settings.openai_api_key:
            raise SystemExit("OPENAI_API_KEY is not set.")
        print(f"Extracting {len(truths)} invoices with {settings.invoice_model or settings.openai_model}…")
        t0 = time.perf_counter()
        extractions = asyncio.run(extract_all(truths, args.dataset, args.concurrency))
        print(f"Done in {time.perf_counter() - t0:.0f} s")

    scores = score_all(truths, extractions)
    model = next((e["model"] for e in extractions.values() if "model" in e), "unknown")
    summary = summarize(scores, model)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = RESULTS_DIR / f"invoice-eval-{stamp}.json"
    md_path = RESULTS_DIR / f"invoice-eval-{stamp}.md"
    json_path.write_text(
        json.dumps(
            {"summary": summary, "scores": [asdict(s) for s in scores], "extractions": extractions},
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    md_path.write_text(markdown(summary, scores, started), encoding="utf-8")

    d, ln = summary["documents"], summary["lines"]
    print(
        f"\nFully correct invoices: {d['fully_correct_pct']}%  |  lines read: {ln['read_pct']}%  |  "
        f"SKU match: {ln['match_pct']}%  |  ready precision: {d['ready_precision_pct']}%"
    )
    print(f"Report: {md_path}")


if __name__ == "__main__":
    main()
