"""Read an invoice file (PDF or image) with an OpenAI vision model into an ExtractedInvoice."""

import base64
import time
from dataclasses import dataclass
from typing import Any, Protocol

from openai import AsyncOpenAI

from retail_ops_agent.config import Settings

from .schema import ExtractedInvoice

SUPPORTED_TYPES = {
    "application/pdf": "pdf",
    "image/png": "image",
    "image/jpeg": "image",
    "image/webp": "image",
}
MAX_FILE_BYTES = 10 * 1024 * 1024

INSTRUCTIONS = """\
You read supplier invoices for a hardware store and return their contents as structured data.
Rules:
- Copy text exactly as printed: descriptions, codes and the invoice number with its prefix.
- The supplier is the company that issued the invoice, not the customer it is billed to.
- Return one entry per item or charge line, in printed order, including delivery or other charges.
  Never add lines that are not printed, and never return subtotal, tax or total rows as lines.
- supplier_code is the item's code from a code column or printed next to the item; otherwise null.
  Do not repeat the code inside the description.
- Numbers are plain decimals without currency symbols or thousands separators.
- Convert the invoice date to YYYY-MM-DD.
If something is unreadable, give your best reading rather than inventing a value."""


@dataclass
class ExtractionResult:
    invoice: ExtractedInvoice
    model: str
    input_tokens: int
    output_tokens: int
    duration_ms: int


class InvoiceExtractor(Protocol):
    async def extract(self, content: bytes, media_type: str, filename: str) -> ExtractionResult: ...


def build_input(content: bytes, media_type: str, filename: str) -> list[dict[str, Any]]:
    """The Responses API message carrying the document: input_file for PDFs, input_image for photos."""
    if media_type not in SUPPORTED_TYPES:
        raise ValueError(f"Unsupported file type {media_type!r}. Upload a PDF, PNG, JPEG or WebP.")
    data_url = f"data:{media_type};base64,{base64.b64encode(content).decode()}"
    if SUPPORTED_TYPES[media_type] == "pdf":
        document: dict[str, Any] = {"type": "input_file", "filename": filename, "file_data": data_url}
    else:
        document = {"type": "input_image", "image_url": data_url, "detail": "high"}
    return [
        {
            "role": "user",
            "content": [document, {"type": "input_text", "text": "Extract this invoice."}],
        }
    ]


class OpenAIInvoiceExtractor:
    def __init__(self, settings: Settings, client: AsyncOpenAI | None = None):
        self.settings = settings
        self.client = client or AsyncOpenAI(api_key=settings.openai_api_key)

    async def extract(self, content: bytes, media_type: str, filename: str) -> ExtractionResult:
        extra: dict[str, Any] = {}
        if self.settings.openai_reasoning_effort:
            extra["reasoning"] = {"effort": self.settings.openai_reasoning_effort}
        started = time.perf_counter()
        response = await self.client.responses.parse(
            model=self.settings.invoice_model or self.settings.openai_model,
            instructions=INSTRUCTIONS,
            input=build_input(content, media_type, filename),
            text_format=ExtractedInvoice,
            **extra,
        )
        if response.output_parsed is None:
            raise ValueError(
                "The model did not return an invoice. The file may not be an invoice or is unreadable."
            )
        usage = response.usage
        return ExtractionResult(
            invoice=response.output_parsed,
            model=response.model,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
