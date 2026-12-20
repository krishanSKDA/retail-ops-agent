"""The dataset generator and the scorer: a perfect extraction scores 100%, a wrong one doesn't."""

import random
from datetime import date

from retail_ops_agent.evals.invoice_dataset import PLAN, make_truth, render_image, render_pdf
from retail_ops_agent.evals.invoice_eval import catalog_session, score_invoice, summarize
from retail_ops_agent.invoices.extract import ExtractionResult
from retail_ops_agent.invoices.schema import ExtractedInvoice, ExtractedLine


def truths(n=12, seed=1):
    rng = random.Random(seed)
    return [make_truth(i, rng, *PLAN[i % len(PLAN)], today=date(2026, 12, 20)) for i in range(n)]


def as_extraction(t, **overrides) -> ExtractionResult:
    lines = [
        ExtractedLine(
            description=ln.description,
            supplier_code=ln.supplier_code,
            quantity=ln.quantity,
            unit_price=ln.unit_price,
            line_total=ln.line_total,
        )
        for ln in t.lines
    ]
    inv = ExtractedInvoice(
        supplier_name=t.printed_supplier,
        invoice_number=t.invoice_number,
        invoice_date=t.invoice_date,
        currency="USD",
        lines=lines,
        subtotal=t.subtotal,
        tax=t.tax,
        total=t.total,
    ).model_copy(update=overrides)
    return ExtractionResult(invoice=inv, model="fake", input_tokens=1000, output_tokens=200, duration_ms=100)


def test_generated_invoices_add_up():
    for t in truths(30):
        assert abs(sum(ln.line_total for ln in t.lines) - t.subtotal) < 0.005
        assert abs(t.subtotal + t.tax - t.total) < 0.005
        assert all(abs(ln.quantity * ln.unit_price - ln.line_total) < 0.005 for ln in t.lines)


def test_generation_is_deterministic():
    a, b = truths(5, seed=9), truths(5, seed=9)
    assert [x.invoice_number for x in a] == [x.invoice_number for x in b]


def test_renderers_produce_files():
    t = truths(1)[0]
    t.layout = "classic"
    assert render_pdf(t).startswith(b"%PDF")
    assert render_image(t, random.Random(0))[:2] == b"\xff\xd8"  # JPEG


def test_perfect_extraction_scores_fully_correct():
    factory = catalog_session()
    scores = []
    for t in truths():
        with factory() as s:
            scores.append(score_invoice(s, t, as_extraction(t)))
    assert all(sc.fully_correct for sc in scores), [sc.id for sc in scores if not sc.fully_correct]
    summary = summarize(scores, "fake")
    assert summary["documents"]["fully_correct_pct"] == 100.0
    assert summary["lines"]["match_pct"] == 100.0


def test_wrong_fields_are_caught():
    factory = catalog_session()
    t = truths(1)[0]
    with factory() as s:
        bad = score_invoice(s, t, as_extraction(t, invoice_number="WRONG", total=t.total + 5))
    assert not bad.number_ok and not bad.total_ok and not bad.fully_correct
