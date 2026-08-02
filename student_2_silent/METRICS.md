# Analyzer content validation (Student 2)

I built Worker A, the Analyzer / Market Analysis node. It turns an unstructured market signal into a `TradeSignal` for Trade Execution. The failure mode is silent hallucination: a payload can be perfectly typed and still invent ticker, action, or quantity that never appeared in `raw_input`, then hand that bad signal downstream with `error_log=None`.

The guardrail forces a schema bound parse through `TradeSignal.model_validate`, then applies content rules. Ticker, action, and exact quantity must appear in `raw_input`. Quantity uses digit boundary matching so `100` does not match inside `1000` (`(?<!\d){qty}(?!\d)`), plus confidence and quantity bounds. Failures log to `error_log` and allow exactly one self retry. A second failure goes to `rejected_after_retry`. Analyzer self retries do not increment `round_number` and do not spend Coordinator round cap budget.

## Before / after numbers

| Metric | Before (no guardrail) | After (guardrail) |
|--------|----------------------|-------------------|
| Silent accept of typed but wrong signal | **Yes**: `sell 5000 TSLA` accepted; `error_log=None` | **No**: attempt 1 CONTENT FAIL logged to `error_log` |
| Hallucinated fields in demo | **3/3** (`ticker`, `action`, `quantity`) silently accepted | Same first payload **caught** (3 content errors printed) |
| LLM calls on hallucination demo | **1** (trust and done) | **2** (fail + one self correcting retry, then PASS) |
| Final `analysis_payload` after guardrail | Would hand Actor `sell 5000 TSLA` | `buy 100 AAPL`, `validated_content=True`, `analyzer_attempts=2` |
| Wasted retry when first attempt correct | n/a | **0**: exactly **1** LLM call, `attempts=1` |
| Near miss catch (AAPL buy, qty **1000**) | Would silently accept | Caught (`quantity 1000 does not appear in raw_input`); retry recovered to qty **100** |
| Double fail path | n/a | Exactly **2** calls; `rejected_after_retry`; **no** 3rd attempt |
| Retry outcomes measured | n/a | Recovered on retry: **2** runs; clean reject after 2 fails: **1** run |

Across the Analyzer edge cases, runs started with `round_number=3` and finished with `round_number=3` on purpose, so they read as a continuation of prior Coordinator state rather than fresh resets.

## Interview story

Worker A turns an unstructured market signal into a `TradeSignal` for Trade Execution. Without a guardrail, a well typed mock hallucination was silently accepted: source text said buy 100 AAPL, but the Analyzer wrote sell 5000 TSLA into `analysis_payload` with `error_log=None`. Three fields wrong, zero alarms.

The fix forces schema bound structured parse via `TradeSignal.model_validate`, then general content rules for ticker, action, and exact quantity in `raw_input`, with digit boundary matching so 100 does not match inside 1000, plus confidence and quantity bounds. Failures log to `error_log` and allow exactly one self retry; a second failure goes to `rejected_after_retry`. Re running the hallucination, attempt 1 was caught and attempt 2 recovered to buy 100 AAPL in two LLM calls. A clean first pass used one call. AAPL buy with qty 1000 was caught then recovered. Both attempts wrong rejected after two calls with no third. Across those cases `round_number` stayed at 3, so Analyzer retries stay inside the node and do not spend Coordinator round cap budget.
