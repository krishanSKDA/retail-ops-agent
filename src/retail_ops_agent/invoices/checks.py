"""Review checks for an invoice. Recomputed whenever a person edits a line.

Blocking issues must be fixed before approval; warnings are shown but don't stop it. An invoice with
no issues at all is "ready": the reviewer only needs to confirm.
"""

import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from retail_ops_agent.db.models import Invoice

BLOCKING = "blocking"
WARNING = "warning"

MONEY_TOLERANCE_CENTS = 2
PRICE_CHANGE_THRESHOLD = 0.15
# O, I or l directly before or after a digit: the classic misreads of 0 and 1.
CONFUSABLE = re.compile(r"(?<=\d)[OIl]|[OIl](?=\d)")


def _issue(code: str, severity: str, message: str, line: int | None = None) -> dict[str, Any]:
    return {"code": code, "severity": severity, "message": message, "line": line}


def compute_issues(session: Session, invoice: Invoice, today: date | None = None) -> list[dict[str, Any]]:
    today = today or date.today()
    issues: list[dict[str, Any]] = []

    if invoice.supplier_id is None:
        issues.append(
            _issue(
                "supplier_unknown", WARNING, f"“{invoice.printed_supplier}” doesn't match a known supplier."
            )
        )

    duplicate = session.scalar(
        select(Invoice.id).where(
            Invoice.id != invoice.id,
            Invoice.invoice_number == invoice.invoice_number,
            Invoice.status != "rejected",
            (Invoice.supplier_id == invoice.supplier_id)
            if invoice.supplier_id is not None
            else (Invoice.printed_supplier == invoice.printed_supplier),
        )
    )
    if duplicate is not None:
        issues.append(
            _issue(
                "duplicate",
                BLOCKING,
                f"Invoice {invoice.invoice_number} from this supplier was already uploaded "
                f"(invoice #{duplicate}).",
            )
        )

    if CONFUSABLE.search(invoice.invoice_number):
        issues.append(
            _issue(
                "number_check",
                WARNING,
                f"Check the invoice number “{invoice.invoice_number}”: "
                "it has a letter O or I next to digits, which is easily confused with 0 or 1.",
            )
        )

    if invoice.invoice_date is None:
        issues.append(_issue("date_missing", WARNING, "No invoice date was found."))
    elif invoice.invoice_date > today + timedelta(days=1):
        issues.append(
            _issue("date_future", WARNING, f"The invoice date {invoice.invoice_date} is in the future.")
        )
    elif invoice.invoice_date < today - timedelta(days=180):
        issues.append(
            _issue("date_old", WARNING, f"The invoice date {invoice.invoice_date} is over 6 months ago.")
        )

    lines_total = 0
    for line in invoice.lines:
        n = line.position + 1
        lines_total += line.line_total_cents
        if abs(round(line.quantity * line.unit_price_cents) - line.line_total_cents) > MONEY_TOLERANCE_CENTS:
            issues.append(
                _issue(
                    "line_math",
                    WARNING,
                    f"Line {n}: quantity × unit price doesn't equal the line total.",
                    line.position,
                )
            )
        if line.ignored:
            continue
        if line.product_id is None:
            issues.append(
                _issue(
                    "line_unmatched",
                    BLOCKING,
                    f"Line {n} (“{line.description}”) isn't matched to a product. "
                    "Choose one or mark it as not stock.",
                    line.position,
                )
            )
            continue
        if line.match_status == "suggested":
            issues.append(
                _issue(
                    "line_unconfirmed",
                    WARNING,
                    f"Line {n}: the product match is a best guess. Confirm it.",
                    line.position,
                )
            )
        if line.quantity != int(line.quantity):
            issues.append(
                _issue(
                    "fractional_qty",
                    WARNING,
                    f"Line {n}: quantity {line.quantity} isn't whole.",
                    line.position,
                )
            )
        if line.product is not None and line.product.cost_cents:
            change = (line.unit_price_cents - line.product.cost_cents) / line.product.cost_cents
            if abs(change) > PRICE_CHANGE_THRESHOLD:
                issues.append(
                    _issue(
                        "price_change",
                        WARNING,
                        f"Line {n}: unit price {line.unit_price_cents / 100:.2f} is {change:+.0%} "
                        f"vs the catalog cost {line.product.cost_cents / 100:.2f}.",
                        line.position,
                    )
                )

    if (
        invoice.subtotal_cents is not None
        and abs(lines_total - invoice.subtotal_cents) > MONEY_TOLERANCE_CENTS
    ):
        issues.append(_issue("subtotal_mismatch", WARNING, "The lines don't add up to the subtotal."))
    base = invoice.subtotal_cents if invoice.subtotal_cents is not None else lines_total
    if abs(base + (invoice.tax_cents or 0) - invoice.total_cents) > MONEY_TOLERANCE_CENTS:
        issues.append(_issue("total_mismatch", WARNING, "Subtotal plus tax doesn't equal the total."))

    return issues


def has_blocking(issues: list[dict[str, Any]]) -> bool:
    return any(i["severity"] == BLOCKING for i in issues)
