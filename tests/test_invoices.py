"""Invoice matching, checks and the review workflow (no model calls: extractions are constructed)."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from retail_ops_agent.db.models import Product, ProductAlias, StockMovement
from retail_ops_agent.invoices import service
from retail_ops_agent.invoices.extract import ExtractionResult, build_input
from retail_ops_agent.invoices.matching import match_invoice, match_supplier, name_similarity, split_code
from retail_ops_agent.invoices.schema import ExtractedInvoice, ExtractedLine

TODAY = date.today()


def line(desc, qty, price, code=None, total=None) -> ExtractedLine:
    return ExtractedLine(
        description=desc,
        supplier_code=code,
        quantity=qty,
        unit_price=price,
        line_total=round(qty * price, 2) if total is None else total,
    )


def invoice(
    lines,
    supplier="BuildRight Distributors Ltd",
    number="INV-1",
    subtotal=None,
    tax=0.0,
    total=None,
    day=None,
):
    sub = round(sum(ln.line_total for ln in lines), 2) if subtotal is None else subtotal
    return ExtractedInvoice(
        supplier_name=supplier,
        invoice_number=number,
        invoice_date=(day or TODAY - timedelta(days=3)).isoformat(),
        currency="USD",
        lines=lines,
        subtotal=sub,
        tax=tax,
        total=round(sub + tax, 2) if total is None else total,
    )


def result(inv: ExtractedInvoice) -> ExtractionResult:
    return ExtractionResult(invoice=inv, model="fake", input_tokens=100, output_tokens=50, duration_ms=10)


def save(session, inv: ExtractedInvoice):
    return service.save_extraction(session, result(inv), "test.pdf", "test.pdf", "application/pdf")


def codes(inv) -> set[str]:
    return {i["code"] for i in inv.issues}


# ---------- Matching ----------


def test_split_code_handles_codes_inside_descriptions():
    assert split_code(line("CEM-001 Portland Cement 50kg", 1, 1, code="CEM-001")) == (
        "CEM-001",
        "Portland Cement 50kg",
    )
    assert split_code(line("VE-15225 PVC Insulating Tape", 1, 1)) == ("VE-15225", "PVC Insulating Tape")
    assert split_code(line("Claw Hammer 16oz", 1, 1, code="TM-1")) == ("TM-1", "Claw Hammer 16oz")
    assert split_code(line("LED Bulb 9W", 1, 1)) == (None, "LED Bulb 9W")


def test_name_similarity_handles_abbreviations_and_word_order():
    assert name_similarity("PVC Elb 20mm", "PVC Elbow 20mm") > 0.9
    assert name_similarity("HAMMER CLAW 16OZ", "Claw Hammer 16oz") > 0.9
    assert name_similarity("Delivery charge", "Portland Cement 50kg") < 0.3


def test_supplier_matching_ignores_company_suffixes(session):
    supplier_id, confidence = match_supplier(session, "TOOLMASTER WHOLESALE INC.")
    assert supplier_id is not None and confidence > 0.9
    assert match_supplier(session, "Acme Widgets GmbH")[0] is None


def test_lines_match_by_sku_name_and_charge(session):
    m = match_invoice(
        session,
        invoice(
            [
                line("Portland Cement 50kg", 10, 7.2, code="CEM-001"),
                line("River Sand 25 kg bag", 5, 2.1),
                line("Delivery charge", 1, 12.5),
                line("Quantum flux capacitor", 1, 99.0),
            ]
        ),
    )
    sku, name, charge, unknown = m.lines
    assert (sku.method, sku.status) == ("sku", "matched")
    assert (name.method, name.status) == ("name", "matched")
    assert (charge.status, charge.product_id) == ("charge", None)
    assert (unknown.status, unknown.product_id) == ("unmatched", None)


# ---------- Ingest and checks ----------


def test_clean_invoice_is_ready(fresh_factory):
    with fresh_factory() as s:
        inv = save(
            s,
            invoice(
                [line("Portland Cement 50kg", 10, 7.2, code="CEM-001"), line("Delivery charge", 1, 12.5)]
            ),
        )
        assert inv.status == "needs_review"
        assert inv.issues == []
        assert inv.lines[1].ignored  # charge set aside automatically


def test_checks_flag_math_dates_numbers_and_prices(fresh_factory):
    with fresh_factory() as s:
        inv = save(
            s,
            invoice(
                [
                    line("Portland Cement 50kg", 10, 9.9, code="CEM-001", total=95.0)
                ],  # +37% vs cost; 10*9.9 != 95
                number="VO98468",
                subtotal=90.0,
                total=120.0,
                day=TODAY + timedelta(days=10),
            ),
        )
        assert {
            "line_math",
            "price_change",
            "number_check",
            "date_future",
            "subtotal_mismatch",
            "total_mismatch",
        } <= codes(inv)


def test_unmatched_line_blocks_approval_until_fixed(fresh_factory):
    with fresh_factory() as s:
        inv = save(s, invoice([line("Quantum flux capacitor", 2, 5.0)]))
        assert "line_unmatched" in codes(inv)
        with pytest.raises(service.InvoiceConflict):
            service.approve(s, inv.id)

        cement = s.scalar(select(Product).where(Product.sku == "CEM-001"))
        inv = service.update_line(s, inv.id, inv.lines[0].id, product_id=cement.id)
        assert "line_unmatched" not in codes(inv)
        assert inv.lines[0].match_method == "manual"


def test_duplicate_invoice_is_blocking(fresh_factory):
    with fresh_factory() as s:
        save(s, invoice([line("Portland Cement 50kg", 1, 7.2, code="CEM-001")], number="INV-77"))
        second = save(s, invoice([line("Portland Cement 50kg", 1, 7.2, code="CEM-001")], number="INV-77"))
        assert "duplicate" in codes(second)


# ---------- Approval: stock, audit trail, learning ----------


def test_approve_receives_stock_and_records_movements(fresh_factory):
    with fresh_factory() as s:
        cement = s.scalar(select(Product).where(Product.sku == "CEM-001"))
        before = cement.stock_qty
        inv = save(
            s,
            invoice(
                [line("Portland Cement 50kg", 24, 7.2, code="CEM-001"), line("Delivery charge", 1, 10.0)]
            ),
        )
        inv = service.approve(s, inv.id, note="checked")
        s.refresh(cement)
        assert inv.status == "approved" and inv.review_note == "checked"
        assert cement.stock_qty == before + 24
        moves = list(s.scalars(select(StockMovement).where(StockMovement.invoice_id == inv.id)))
        assert [(m.product_id, m.quantity_change) for m in moves] == [(cement.id, 24)]
        with pytest.raises(service.InvoiceConflict):
            service.approve(s, inv.id)


def test_manual_match_is_learned_for_next_invoice(fresh_factory):
    with fresh_factory() as s:
        sand = s.scalar(select(Product).where(Product.sku == "SND-001"))
        first = save(s, invoice([line("Mystery aggregate XL", 5, 2.1, code="BR-9")], number="A1"))
        assert first.lines[0].product_id != sand.id
        service.update_line(s, first.id, first.lines[0].id, product_id=sand.id)
        service.approve(s, first.id)
        assert s.scalar(select(ProductAlias).where(ProductAlias.product_id == sand.id)) is not None

        second = save(s, invoice([line("Mystery aggregate XL", 8, 2.1, code="BR-9")], number="A2"))
        assert (second.lines[0].product_id, second.lines[0].match_method) == (sand.id, "alias")


def test_reject_leaves_stock_untouched(fresh_factory):
    with fresh_factory() as s:
        cement = s.scalar(select(Product).where(Product.sku == "CEM-001"))
        before = cement.stock_qty
        inv = save(s, invoice([line("Portland Cement 50kg", 24, 7.2, code="CEM-001")]))
        inv = service.reject(s, inv.id, note="wrong store")
        s.refresh(cement)
        assert inv.status == "rejected" and cement.stock_qty == before
        with pytest.raises(service.InvoiceConflict):
            service.update_line(s, inv.id, inv.lines[0].id, ignored=True)


# ---------- Uploads ----------


def test_upload_validation():
    with pytest.raises(service.InvoiceError):
        service.validate_upload(b"x", "text/plain")
    with pytest.raises(service.InvoiceError):
        service.validate_upload(b"", "application/pdf")


def test_build_input_uses_file_for_pdf_and_image_for_photos():
    pdf = build_input(b"%PDF", "application/pdf", "a.pdf")[0]["content"][0]
    img = build_input(b"\xff\xd8", "image/jpeg", "a.jpg")[0]["content"][0]
    assert pdf["type"] == "input_file" and pdf["file_data"].startswith("data:application/pdf;base64,")
    assert img["type"] == "input_image" and img["image_url"].startswith("data:image/jpeg;base64,")
