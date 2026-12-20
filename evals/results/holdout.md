# Invoice extraction eval: gpt-5.4-nano-2026-03-17

Run 2026-12-20 14:13. 50 invoices (0 failed to extract), 225 lines.

## Documents

| Metric | Result |
|---|---:|
| Fully correct (every field and line right) | 100.0% |
| Supplier identified | 100.0% |
| Invoice number | 100.0% |
| Invoice date | 100.0% |
| Total | 100.0% |
| Marked ready (no issues to review) | 100.0% |
| Correct when marked ready | 100.0% |

## Lines

| Metric | Result |
|---|---:|
| Quantity, price and total read correctly | 100.0% |
| Matched to the right SKU (or left unmatched for charges) | 100.0% |
| Product lines auto-matched with confidence | 100.0% |
| Correct when auto-matched | 100.0% |
| Non-product charges correctly left unmatched | 100.0% |
| Extra (hallucinated) lines | 0 |

## By document type

| Group | Invoices | Fully correct | Lines read | Lines matched |
|---|---:|---:|---:|---:|
| image | 20 | 100.0% | 100.0% | 100.0% |
| pdf | 30 | 100.0% | 100.0% | 100.0% |
| classic | 10 | 100.0% | 100.0% | 100.0% |
| compact | 10 | 100.0% | 100.0% | 100.0% |
| modern | 10 | 100.0% | 100.0% | 100.0% |
| photo | 20 | 100.0% | 100.0% | 100.0% |

## Speed and cost

- Latency: p50 4150 ms, p95 5716 ms
- Tokens per invoice: 1826 in, 293 out
- Cost: not configured (set OPENAI_*_USD_PER_MTOK)

## What went wrong

Nothing: every invoice was fully correct.
