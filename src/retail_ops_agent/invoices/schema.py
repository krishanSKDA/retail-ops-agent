"""The structure the model must return when reading an invoice.

Kept flat and explicit: every field is required (nullable where the invoice may not show it), which is
what OpenAI structured outputs needs, and dates/money are plain values we validate ourselves.
"""

from pydantic import BaseModel, Field


class ExtractedLine(BaseModel):
    description: str = Field(description="Item description exactly as printed on the invoice line")
    supplier_code: str | None = Field(
        description="Product or item code printed on this line, if the invoice has a code column; else null"
    )
    quantity: float = Field(description="Quantity invoiced")
    unit_price: float = Field(description="Price per unit, as a plain number without currency symbols")
    line_total: float = Field(description="Line amount, as a plain number without currency symbols")


class ExtractedInvoice(BaseModel):
    supplier_name: str = Field(description="Name of the company that issued the invoice (the seller)")
    invoice_number: str = Field(description="Invoice number exactly as printed, including prefixes")
    invoice_date: str | None = Field(
        description="Invoice date in ISO format YYYY-MM-DD, or null if not shown"
    )
    currency: str | None = Field(
        description="ISO currency code such as USD if it can be determined, else null"
    )
    lines: list[ExtractedLine] = Field(
        description="Every product or charge line, in order. Do not include subtotal, tax or total rows."
    )
    subtotal: float | None = Field(description="Subtotal before tax, or null if not shown")
    tax: float | None = Field(description="Total tax amount, or null if not shown")
    total: float = Field(description="Amount due / grand total")
