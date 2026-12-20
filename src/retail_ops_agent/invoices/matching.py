"""Match an extracted invoice to our supplier and each line to one of our products.

Order of evidence for a line, strongest first:
1. learned alias: a person previously confirmed this supplier's code or description means product X
2. SKU: the printed code is one of our SKUs
3. name similarity: token overlap plus character similarity, favouring the supplier's own products
Lines that match nothing but read like a charge (delivery, surcharge, deposit) are set aside as
charges: shown on the invoice, never added to stock.

Each match carries a confidence and the method that produced it, so the review screen can show why.
"""

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from retail_ops_agent.db.models import Product, ProductAlias, Supplier

from .schema import ExtractedInvoice, ExtractedLine

AUTO_MATCH = 0.78  # at or above: matched with confidence
SUGGEST = 0.5  # between SUGGEST and AUTO_MATCH: shown as a suggestion to confirm
DISTINCT_MIN = 0.6  # a score this high that beats the runner-up by DISTINCT_MARGIN is also confident
DISTINCT_MARGIN = 0.2

# Common trade abbreviations and synonyms, expanded before comparing names.
EXPANSIONS = {
    "pp": "pipe",
    "elb": "elbow",
    "brs": "brass",
    "thrd": "thread",
    "sl": "seal",
    "tp": "tape",
    "solv": "solvent",
    "cmt": "cement",
    "lamp": "bulb",
    "wire": "cable",
    "elec": "electrical",
    "outlet": "socket",
    "mcb": "circuit breaker",
    "insulating": "insulation",
    "plate": "",
    "pcs": "",
    "pc": "",
    "each": "",
    "trade": "",
    "retail": "",
    "pack": "",
    "standard": "",
    "grade": "",
}
COMPANY_WORDS = {"ltd", "limited", "inc", "co", "company", "corp", "llc", "plc", "and", "the", "&"}


def normalize_tokens(text: str) -> list[str]:
    text = text.lower()
    text = re.sub(r"(\d)([a-z])", r"\1 \2", text)  # 50kg -> 50 kg
    text = re.sub(r"[^a-z0-9/.]+", " ", text)
    tokens = []
    for raw in text.split():
        raw = raw.strip(".")
        if not raw:
            continue
        expanded = EXPANSIONS.get(raw, raw)
        tokens.extend(expanded.split())
    return tokens


def name_similarity(a: str, b: str) -> float:
    ta, tb = normalize_tokens(a), normalize_tokens(b)
    if not ta or not tb:
        return 0.0
    sa, sb = set(ta), set(tb)
    overlap = len(sa & sb) / len(sa | sb)
    chars = SequenceMatcher(None, " ".join(sorted(ta)), " ".join(sorted(tb))).ratio()
    return round(0.6 * overlap + 0.4 * chars, 3)


def normalize_company(name: str) -> str:
    words = re.sub(r"[^a-z0-9& ]+", " ", name.lower()).split()
    return " ".join(w for w in words if w not in COMPANY_WORDS)


def alias_key(text: str) -> str:
    return " ".join(normalize_tokens(text))


LEADING_CODE = re.compile(r"^\s*([A-Z]{1,5}[-/]?\d{2,}[A-Z0-9]*)\s+(.+)$")
CHARGE_WORDS = re.compile(
    r"\b(delivery|freight|shipping|carriage|postage|surcharge|deposit|handling|fee|charge|levy)\b", re.I
)


def split_code(line: ExtractedLine) -> tuple[str | None, str]:
    """The line's code and clean description. A code printed in front of the name (e.g. on receipt
    layouts) is split off, even when the model left it inside the description."""
    desc = line.description.strip()
    code = line.supplier_code.strip() if line.supplier_code else None
    if code and desc.upper().startswith(code.upper()):
        return code, desc[len(code) :].strip(" -:")
    m = LEADING_CODE.match(desc)
    if m and (code is None or m.group(1).upper() == code.upper()):
        return m.group(1), m.group(2).strip()
    return code, desc


def clean_description(line: ExtractedLine) -> str:
    return split_code(line)[1]


def looks_like_charge(description: str) -> bool:
    return bool(CHARGE_WORDS.search(description))


@dataclass
class Candidate:
    product_id: int
    sku: str
    name: str
    score: float


@dataclass
class LineMatch:
    product_id: int | None
    confidence: float
    method: str  # "alias", "sku", "name", "charge", "none"
    status: str  # "matched", "suggested", "unmatched", "charge"
    alternatives: list[Candidate] = field(default_factory=list)


@dataclass
class InvoiceMatch:
    supplier_id: int | None
    supplier_confidence: float
    lines: list[LineMatch]


def match_supplier(session: Session, printed_name: str) -> tuple[int | None, float]:
    target = normalize_company(printed_name)
    best: tuple[int | None, float] = (None, 0.0)
    for s in session.scalars(select(Supplier)):
        score = SequenceMatcher(None, target, normalize_company(s.name)).ratio()
        if score > best[1]:
            best = (s.id, round(score, 3))
    return best if best[1] >= 0.6 else (None, best[1])


def _status(confidence: float) -> str:
    return "matched" if confidence >= AUTO_MATCH else "suggested" if confidence >= SUGGEST else "unmatched"


def match_line(
    line: ExtractedLine,
    products: list[Product],
    supplier_id: int | None,
    aliases: dict[tuple[int | None, str], int],
) -> LineMatch:
    by_sku = {p.sku.upper(): p for p in products}
    code, desc = split_code(line)

    for key in filter(None, [code, desc]):
        product_id = aliases.get((supplier_id, alias_key(key)))
        if product_id is not None:
            return LineMatch(product_id, 1.0, "alias", "matched")

    if code and code.upper() in by_sku:
        p = by_sku[code.upper()]
        return LineMatch(p.id, 1.0, "sku", "matched")

    scored = []
    for p in products:
        score = name_similarity(desc, p.name)
        if supplier_id is not None and p.supplier_id == supplier_id:
            score = min(1.0, score + 0.08)  # a supplier usually invoices its own products
        scored.append(Candidate(p.id, p.sku, p.name, round(score, 3)))
    scored.sort(key=lambda c: c.score, reverse=True)
    top = scored[:3]
    if not top or top[0].score < SUGGEST:
        if looks_like_charge(desc):
            # Delivery, surcharges, deposits: real money on the invoice, but not stock.
            return LineMatch(None, 1.0, "charge", "charge", top)
        return LineMatch(None, top[0].score if top else 0.0, "none", "unmatched", top)
    confidence = top[0].score
    margin = top[0].score - top[1].score if len(top) > 1 else 1.0
    if margin < 0.04:
        # Two near-identical candidates are ambiguous: ask a person rather than guess.
        confidence = min(confidence, AUTO_MATCH - 0.01)
    elif confidence >= DISTINCT_MIN and margin >= DISTINCT_MARGIN:
        # A moderate score that no other product comes close to is still a confident match.
        confidence = max(confidence, AUTO_MATCH)
    return LineMatch(top[0].product_id, confidence, "name", _status(confidence), top)


def match_invoice(session: Session, invoice: ExtractedInvoice) -> InvoiceMatch:
    supplier_id, supplier_conf = match_supplier(session, invoice.supplier_name)
    products = list(session.scalars(select(Product).options(joinedload(Product.supplier))))
    aliases = {(a.supplier_id, a.key): a.product_id for a in session.scalars(select(ProductAlias))}
    return InvoiceMatch(
        supplier_id=supplier_id,
        supplier_confidence=supplier_conf,
        lines=[match_line(line, products, supplier_id, aliases) for line in invoice.lines],
    )
