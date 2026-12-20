"""Generate a labelled set of supplier invoices (PDFs and photo-like images) with ground truth.

Each supplier writes product names its own way and uses its own number and date formats, so the set
tests both reading (extraction) and SKU matching. Generation is deterministic: the same seed produces
the same files. Requires the dev dependencies reportlab and pillow.

    python -m retail_ops_agent.evals.invoice_dataset            # writes evals/invoices/
"""

import argparse
import hashlib
import io
import json
import random
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path

from retail_ops_agent.config import PROJECT_ROOT
from retail_ops_agent.db.seed import PRODUCTS, SUPPLIERS

DEFAULT_OUT = PROJECT_ROOT / "evals" / "invoices"
BUYER = ["Retail Ops Hardware Store", "12 Market Street", "Springfield"]


# ---------- How each supplier writes its invoices ----------


@dataclass(frozen=True)
class SupplierStyle:
    legal_name: str
    address: str
    code_column: str  # "sku" (prints our SKU), "own" (its own codes), "none"
    naming: str  # how product names are written
    number_format: str
    date_format: str


STYLES: dict[str, SupplierStyle] = {
    "BuildRight Distributors": SupplierStyle(
        "BuildRight Distributors Ltd",
        "48 Quarry Road, Millbrook",
        "sku",
        "exact",
        "INV-{year}-{n:05d}",
        "iso",
    ),
    "ToolMaster Wholesale": SupplierStyle(
        "TOOLMASTER WHOLESALE INC.", "Unit 7, Forge Park, Eastvale", "own", "upper", "TM-{n:05d}", "dmy_text"
    ),
    "ColorCoat Paints": SupplierStyle(
        "ColorCoat Paints & Coatings", "2 Pigment Lane, Westford", "none", "verbose", "CC {n}", "mdy_text"
    ),
    "FlowLine Plumbing Supply": SupplierStyle(
        "FlowLine Plumbing Supply Co.",
        "300 Valve Street, Northport",
        "sku",
        "abbrev",
        "FL/{year}/{n}",
        "dmy_short",
    ),
    "Volt Electrical Co.": SupplierStyle(
        "Volt Electrical Company", "19 Circuit Avenue, Southgate", "own", "synonyms", "V{n:06d}", "iso"
    ),
}

ABBREVIATIONS = {
    "Pipe": "Pp",
    "Elbow": "Elb",
    "Brass": "Brs",
    "Thread": "Thrd",
    "Seal": "Sl",
    "Tape": "Tp",
    "Solvent": "Solv",
    "Cement": "Cmt",
    "Bib": "Bib",
    "PTFE": "PTFE",
}
SYNONYMS = {
    "LED Bulb": "LED Lamp",
    "Electrical Cable": "Elec. Wire",
    "Power Socket": "Wall Outlet",
    "Light Switch": "Switch Plate",
    "Circuit Breaker": "MCB",
    "Insulation Tape": "PVC Insulating Tape",
}
VERBOSE_SUFFIXES = [" - each", " (trade)", ", standard grade", " — retail pack"]

NON_PRODUCT_LINES = [("Delivery charge", 12.50), ("Fuel surcharge", 4.75), ("Pallet deposit", 15.00)]


def supplier_name_for(product_name: str, naming: str, rng: random.Random) -> str:
    """How a supplier would write one of our product names."""
    if naming == "exact":
        return product_name
    if naming == "upper":
        words = product_name.split()
        if len(words) >= 2:
            words[0], words[1] = words[1], words[0]
        return " ".join(words).upper()
    if naming == "verbose":
        return product_name + rng.choice(VERBOSE_SUFFIXES)
    if naming == "abbrev":
        return " ".join(ABBREVIATIONS.get(w, w) for w in product_name.split())
    if naming == "synonyms":
        for ours, theirs in SYNONYMS.items():
            if product_name.startswith(ours):
                return theirs + product_name[len(ours) :]
        return product_name
    raise ValueError(naming)


def own_code(sku: str, supplier: str) -> str:
    digest = int(hashlib.sha1(f"{supplier}:{sku}".encode()).hexdigest(), 16)
    prefix = "TM" if supplier.startswith("Tool") else "VE"
    return f"{prefix}-{digest % 90000 + 10000}"


def format_date(d: date, fmt: str) -> str:
    return {
        "iso": d.isoformat(),
        "dmy_text": f"{d.day} {d:%B %Y}",
        "mdy_text": f"{d:%b} {d.day}, {d.year}",
        "dmy_short": f"{d:%d-%b-%Y}",
    }[fmt]


def money(v: float) -> str:
    return f"{v:,.2f}"


# ---------- Ground truth ----------


@dataclass
class TruthLine:
    description: str
    supplier_code: str | None
    quantity: int
    unit_price: float
    line_total: float
    expected_sku: str | None  # None for charges that are not products (delivery etc.)


@dataclass
class TruthInvoice:
    id: str
    file: str
    kind: str  # "pdf" or "image"
    layout: str
    supplier: str  # our supplier name (catalog), the expected match
    printed_supplier: str
    invoice_number: str
    invoice_date: str  # ISO
    printed_date: str
    currency: str
    lines: list[TruthLine] = field(default_factory=list)
    subtotal: float = 0.0
    tax_rate: float = 0.0
    tax: float = 0.0
    total: float = 0.0


def make_truth(index: int, rng: random.Random, kind: str, layout: str, today: date) -> TruthInvoice:
    supplier_idx = rng.randrange(len(SUPPLIERS))
    supplier = SUPPLIERS[supplier_idx][0]
    style = STYLES[supplier]
    catalog = [p for p in PRODUCTS if p[6] == supplier_idx]
    picked = rng.sample(catalog, k=min(len(catalog), rng.randint(2, 7)))

    lines = []
    for sku, name, _cat, unit, cost, _price, _s, _pop in picked:
        qty = (
            rng.choice([5, 10, 12, 20, 24, 25, 30, 40, 50, 100])
            if unit in {"pcs", "bag", "roll"}
            else rng.randint(2, 12)
        )
        unit_price = round(cost * rng.uniform(0.97, 1.03), 2)
        code = (
            sku
            if style.code_column == "sku"
            else own_code(sku, supplier)
            if style.code_column == "own"
            else None
        )
        lines.append(
            TruthLine(
                description=supplier_name_for(name, style.naming, rng),
                supplier_code=code,
                quantity=qty,
                unit_price=unit_price,
                line_total=round(qty * unit_price, 2),
                expected_sku=sku,
            )
        )
    if rng.random() < 0.25:
        label, amount = rng.choice(NON_PRODUCT_LINES)
        lines.append(TruthLine(label, None, 1, amount, amount, None))

    subtotal = round(sum(line.line_total for line in lines), 2)
    tax_rate = rng.choice([0.0, 0.05, 0.08, 0.10, 0.15])
    tax = round(subtotal * tax_rate, 2)
    invoice_date = today - timedelta(days=rng.randint(1, 40))
    n = rng.randint(100, 99999)
    number = style.number_format.format(year=invoice_date.year, n=n)
    return TruthInvoice(
        id=f"inv-{index:03d}",
        file="",
        kind=kind,
        layout=layout,
        supplier=supplier,
        printed_supplier=style.legal_name,
        invoice_number=number,
        invoice_date=invoice_date.isoformat(),
        printed_date=format_date(invoice_date, style.date_format),
        currency="USD",
        lines=lines,
        subtotal=subtotal,
        tax_rate=tax_rate,
        tax=tax,
        total=round(subtotal + tax, 2),
    )


# ---------- PDF rendering (reportlab) ----------


def render_pdf(inv: TruthInvoice) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Invoice {inv.invoice_number}")
    w, h = A4
    style = STYLES[inv.supplier]
    {"classic": _pdf_classic, "modern": _pdf_modern, "compact": _pdf_compact}[inv.layout](c, inv, style, w, h)
    c.showPage()
    c.save()
    return buf.getvalue()


def _pdf_classic(c, inv: TruthInvoice, style: SupplierStyle, w: float, h: float) -> None:
    x0, y = 50, h - 60
    c.setFont("Helvetica-Bold", 18)
    c.drawString(x0, y, inv.printed_supplier)
    c.setFont("Helvetica", 9)
    c.drawString(x0, y - 16, style.address)
    c.setFont("Helvetica-Bold", 22)
    c.drawRightString(w - 50, y, "INVOICE")
    c.setFont("Helvetica", 10)
    c.drawRightString(w - 50, y - 20, f"Invoice No: {inv.invoice_number}")
    c.drawRightString(w - 50, y - 34, f"Date: {inv.printed_date}")
    y -= 80
    c.setFont("Helvetica-Bold", 10)
    c.drawString(x0, y, "Bill to")
    c.setFont("Helvetica", 10)
    for i, line in enumerate(BUYER):
        c.drawString(x0, y - 14 * (i + 1), line)
    y -= 80

    has_code = style.code_column != "none"
    cols = ([("Code", x0)] if has_code else []) + [
        ("Description", x0 + (80 if has_code else 0)),
        ("Qty", w - 230),
        ("Unit price", w - 170),
        ("Amount", w - 50),
    ]
    c.setFillGray(0.9)
    c.rect(x0 - 4, y - 6, w - 92, 20, stroke=0, fill=1)
    c.setFillGray(0)
    c.setFont("Helvetica-Bold", 9)
    for label, x in cols:
        if label in {"Qty", "Unit price", "Amount"}:
            c.drawRightString(x, y, label)
        else:
            c.drawString(x, y, label)
    c.setFont("Helvetica", 9)
    for line in inv.lines:
        y -= 20
        if has_code:
            c.drawString(x0, y, line.supplier_code or "")
        c.drawString(x0 + (80 if has_code else 0), y, line.description)
        c.drawRightString(w - 230, y, str(line.quantity))
        c.drawRightString(w - 170, y, money(line.unit_price))
        c.drawRightString(w - 50, y, money(line.line_total))
        c.setStrokeGray(0.8)
        c.line(x0 - 4, y - 6, w - 46, y - 6)
    y -= 36
    _pdf_totals(c, inv, w - 50, y, prefix="$")


def _pdf_modern(c, inv: TruthInvoice, style: SupplierStyle, w: float, h: float) -> None:
    x0, y = 60, h - 70
    c.setFont("Helvetica", 9)
    c.drawString(x0, y + 20, "TAX INVOICE")
    c.setFont("Helvetica-Bold", 16)
    c.drawString(x0, y, inv.printed_supplier)
    c.setFont("Helvetica", 9)
    c.drawString(x0, y - 14, style.address)
    c.drawString(w - 200, y, "Invoice #")
    c.drawString(w - 200, y - 14, "Issued")
    c.setFont("Helvetica-Bold", 9)
    c.drawRightString(w - 60, y, inv.invoice_number)
    c.drawRightString(w - 60, y - 14, inv.printed_date)
    y -= 60
    c.setFont("Helvetica", 9)
    c.drawString(x0, y, "Customer: " + ", ".join(BUYER))
    y -= 40
    c.setFont("Helvetica-Bold", 9)
    c.drawString(x0, y, "Item")
    c.drawRightString(w - 220, y, "Quantity")
    c.drawRightString(w - 140, y, "Price")
    c.drawRightString(w - 60, y, "Total")
    c.setFont("Helvetica", 9)
    for line in inv.lines:
        y -= 24
        label = line.description if not line.supplier_code else f"{line.description}  [{line.supplier_code}]"
        c.drawString(x0, y, label)
        c.drawRightString(w - 220, y, str(line.quantity))
        c.drawRightString(w - 140, y, money(line.unit_price))
        c.drawRightString(w - 60, y, money(line.line_total))
    y -= 40
    _pdf_totals(c, inv, w - 60, y, prefix="USD ")


def _pdf_compact(c, inv: TruthInvoice, style: SupplierStyle, w: float, h: float) -> None:
    cx, y = w / 2, h - 60
    c.setFont("Courier-Bold", 13)
    c.drawCentredString(cx, y, inv.printed_supplier)
    c.setFont("Courier", 9)
    c.drawCentredString(cx, y - 14, style.address)
    c.drawCentredString(cx, y - 34, f"INVOICE {inv.invoice_number}   {inv.printed_date}")
    y -= 60
    left, right = cx - 170, cx + 170
    c.setFont("Courier", 9)
    for line in inv.lines:
        code = f"{line.supplier_code} " if line.supplier_code else ""
        c.drawString(left, y, f"{code}{line.description}")
        y -= 12
        c.drawString(left + 12, y, f"{line.quantity} x {money(line.unit_price)}")
        c.drawRightString(right, y, money(line.line_total))
        y -= 16
    c.line(left, y + 6, right, y + 6)
    y -= 10
    _pdf_totals(c, inv, right, y, prefix="", font="Courier")


def _pdf_totals(c, inv: TruthInvoice, right: float, y: float, prefix: str, font: str = "Helvetica") -> None:
    rows = [("Subtotal", inv.subtotal), (f"Tax ({inv.tax_rate:.0%})", inv.tax), ("TOTAL DUE", inv.total)]
    for label, value in rows:
        c.setFont(f"{font}-Bold" if label == "TOTAL DUE" else font, 10)
        c.drawRightString(right - 100, y, label)
        c.drawRightString(right, y, f"{prefix}{money(value)}")
        y -= 16


# ---------- Image rendering (pillow): looks like a phone photo of a printout ----------


def render_image(inv: TruthInvoice, rng: random.Random) -> bytes:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    W, H = 1240, 1754  # A4 at 150 dpi
    img = Image.new("RGB", (W, H), (252, 251, 247))
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=24)
    bold = ImageFont.load_default(size=40)
    small = ImageFont.load_default(size=20)
    style = STYLES[inv.supplier]

    x0, y = 90, 100
    d.text((x0, y), inv.printed_supplier, fill=(20, 20, 20), font=bold)
    d.text((x0, y + 55), style.address, fill=(60, 60, 60), font=small)
    d.text((W - 90, y), "INVOICE", fill=(20, 20, 20), font=bold, anchor="ra")
    d.text((W - 90, y + 60), f"No. {inv.invoice_number}", fill=(20, 20, 20), font=font, anchor="ra")
    d.text((W - 90, y + 92), f"Date {inv.printed_date}", fill=(20, 20, 20), font=font, anchor="ra")
    y += 190
    d.text((x0, y), "Bill to: " + ", ".join(BUYER), fill=(40, 40, 40), font=small)
    y += 70

    has_code = style.code_column != "none"
    desc_x = x0 + (170 if has_code else 0)
    headers = ([("Code", x0, "la")] if has_code else []) + [
        ("Description", desc_x, "la"),
        ("Qty", W - 430, "ra"),
        ("Price", W - 260, "ra"),
        ("Amount", W - 90, "ra"),
    ]
    d.rectangle([x0 - 10, y - 8, W - 80, y + 34], fill=(225, 225, 225))
    for label, x, anchor in headers:
        d.text((x, y), label, fill=(0, 0, 0), font=font, anchor=anchor)
    for line in inv.lines:
        y += 52
        if has_code:
            d.text((x0, y), line.supplier_code or "", fill=(20, 20, 20), font=font)
        d.text((desc_x, y), line.description, fill=(20, 20, 20), font=font)
        d.text((W - 430, y), str(line.quantity), fill=(20, 20, 20), font=font, anchor="ra")
        d.text((W - 260, y), money(line.unit_price), fill=(20, 20, 20), font=font, anchor="ra")
        d.text((W - 90, y), money(line.line_total), fill=(20, 20, 20), font=font, anchor="ra")
        d.line([x0 - 10, y + 40, W - 80, y + 40], fill=(200, 200, 200), width=1)
    y += 90
    for label, value in [
        ("Subtotal", inv.subtotal),
        (f"Tax {inv.tax_rate:.0%}", inv.tax),
        ("Total due", inv.total),
    ]:
        d.text((W - 300, y), label, fill=(20, 20, 20), font=font, anchor="ra")
        d.text((W - 90, y), f"${money(value)}", fill=(20, 20, 20), font=font, anchor="ra")
        y += 40

    # Phone-photo realism: slight rotation, uneven light, blur, JPEG compression.
    img = img.rotate(
        rng.uniform(-2.0, 2.0), resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(90, 90, 95)
    )
    shade = Image.linear_gradient("L").resize(img.size).point(lambda v: 225 + v * 30 // 255)
    img = Image.composite(img, Image.new("RGB", img.size, (0, 0, 0)), shade)
    img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.4, 1.0)))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=rng.randint(55, 80))
    return out.getvalue()


# ---------- Build the dataset ----------

PLAN = (
    [("pdf", "classic")] * 10
    + [("pdf", "modern")] * 10
    + [("pdf", "compact")] * 10
    + [("image", "photo")] * 20
)


def build(
    out_dir: Path = DEFAULT_OUT, seed: int = 2026, today: date = date(2026, 12, 20)
) -> list[TruthInvoice]:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    invoices = []
    for i, (kind, layout) in enumerate(PLAN, start=1):
        inv = make_truth(i, rng, kind, layout, today)
        if kind == "pdf":
            inv.file = f"{inv.id}.pdf"
            (out_dir / inv.file).write_bytes(render_pdf(inv))
        else:
            inv.file = f"{inv.id}.jpg"
            (out_dir / inv.file).write_bytes(render_image(inv, rng))
        invoices.append(inv)
    manifest = {"seed": seed, "generated_for": today.isoformat(), "invoices": [asdict(i) for i in invoices]}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return invoices


def load_manifest(dataset_dir: Path = DEFAULT_OUT) -> list[TruthInvoice]:
    data = json.loads((dataset_dir / "manifest.json").read_text(encoding="utf-8"))
    return [
        TruthInvoice(**{**inv, "lines": [TruthLine(**line) for line in inv["lines"]]})
        for inv in data["invoices"]
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the labelled invoice dataset.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    invoices = build(args.out, args.seed)
    kinds = {k: sum(i.kind == k for i in invoices) for k in ("pdf", "image")}
    lines = sum(len(i.lines) for i in invoices)
    print(
        f"Wrote {len(invoices)} invoices ({kinds['pdf']} PDF, {kinds['image']} image), "
        f"{lines} lines -> {args.out}"
    )


if __name__ == "__main__":
    main()
