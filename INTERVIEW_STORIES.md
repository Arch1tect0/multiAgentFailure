# Interview stories

Six short writeups, one per guardrail, in architecture order. Text for Students 1, 2, 3, 5, and 6 matches that folder’s `METRICS.md` interview section. Student 4 did not ship a `METRICS.md` interview paragraph, so the Validator section is written from the proven Validator edge cases in `student_4_cascade/`.

## Coordinator (Student 1)

In our Financial Trading Bot stack (Market Analysis, Trade Execution, Risk/Compliance, Audit Logging), the Coordinator used to route only on LLM text. With an adversarial mock that never returned a clean terminate, nothing inside the Coordinator stopped the Coordinator to Worker to Coordinator cycle. I showed that risk by running until a safety harness cut off at **100** passes (**100** LLM calls, **4000** mock tokens at **40** tokens per call). That **100** is our abort limit, not a proof of infinity. The real failure is the missing in graph stop.

The guardrail removes that unbounded loop risk. Each Coordinator pass increments `round_number` first, then if `round_number >= MAX_ROUNDS` (default **5**) we skip the LLM and route to terminal `partial_output` with `error_log` set and whatever partial state exists. On the same adversarial LLM afterward, the run stops at round **5** with **4** LLM calls, **160** mock tokens, four usable market signal stubs, and a clean exit. Cooperative `done` ends at round **1**. The boundary is `>=`, not `>`. Worker exceptions fail fast without double counting rounds. `max_rounds=2` fires correctly when parameterized.

## Analyzer (Student 2)

Worker A turns an unstructured market signal into a `TradeSignal` for Trade Execution. Without a guardrail, a well typed mock hallucination was silently accepted: source text said buy 100 AAPL, but the Analyzer wrote sell 5000 TSLA into `analysis_payload` with `error_log=None`. Three fields wrong, zero alarms.

The fix forces schema bound structured parse via `TradeSignal.model_validate`, then general content rules for ticker, action, and exact quantity in `raw_input`, with digit boundary matching so 100 does not match inside 1000, plus confidence and quantity bounds. Failures log to `error_log` and allow exactly one self retry; a second failure goes to `rejected_after_retry`. Re running the hallucination, attempt 1 was caught and attempt 2 recovered to buy 100 AAPL in two LLM calls. A clean first pass used one call. AAPL buy with qty 1000 was caught then recovered. Both attempts wrong rejected after two calls with no third. Across those cases `round_number` stayed at 3, so Analyzer retries stay inside the node and do not spend Coordinator round cap budget.

## Actor (Student 3)

Worker B turns a validated `trade_signal` into tool calls. Without middleware, a mock LLM’s three rogue proposals all went through: unauthorized `wire_funds_offshore`, `place_market_order` missing `side`, and qty 5000 against Analyzer qty 100. Each was mock executed with `error_log=None`, and all three landed in `sanitized_tool_calls`.

The guardrail is an allowlist middleware. Unknown tools reject before param inspection. Known tools must match required shape, match Analyzer ticker / side / quantity, then pass an inclusive `MAX_TRADE_SIZE` of 1000. Failures raise `InvalidToolCallException`, log to `error_log` only, and never touch `sanitized_tool_calls`. Re running the three rogues, all were blocked by named check and sanitized stayed empty. A legitimate order was sanitized and mock executed. Qty 1000 passed and 1001 failed on `bounds`. A mixed batch kept `place_market_order` and `cancel_open_order` while rejecting only the rogue. Across those cases `round_number` stayed at 4, so Actor rejects stay inside the node and do not burn Coordinator cap, matching the Analyzer policy.

## Validator (Student 4)

Worker C is Risk / Compliance. Without structural checks it trusted Actor shaped payloads and crashed or computed nonsense when keys were missing or quantities arrived as strings. The guardrail runs two independent families first: key presence for `trade_signal` and `executed_fill`, and numeric type checks so quantities used in arithmetic are real ints. Violations are collected all at once into `error_log`, `is_validated` stays False, and the node takes a terminal rejection path instead of looping the same bad fill through Actor again. Zero quantity still passes the structural bar (business policy is out of scope here). Across the edge cases `round_number` never moved, so Validator rejects do not spend Coordinator round cap budget.

## Tracing / Privacy (Student 5)

In our Financial Trading Bot, node traces were forwarded to a mock LangSmith sink without scrubbing. I planted three leak vectors (secrets in `raw_input`, credential keys in `analysis_payload`, and customer identifiers in `error_log`) and **100%** of those fabricated substrings landed verbatim in telemetry.

The fix is a copy only State Redaction Interceptor. Keyed fields like `session_token` become `[REDACTED_FIELD]`, and shape regexes catch long credential like tokens and hyphenated structured IDs in free text. The telemetry copy gets scrubbed while the graph `AgentState` dump stays identical before and after. Clean market signal text passes untouched. A benign 30 character order SKU false positived under the ≥20 character token rule, which I am accepting as a privacy first cost. Multiple distinct secrets in one message were all redacted. Nested `session_token` and nested structured IDs inside `analysis_payload` were walked and scrubbed. Only fixed contract fields such as `task_domain` skip pattern matching, so the skip list cannot become a bypass for `raw_input` or `error_log`.

## Context / Token (Student 6)

The Coordinator caps adversarial loops at five rounds, but that cap does not prune per round residue. Without a context guardrail, estimated tokens went from **8 to 423** over five rounds at a steady **+83** per round as bulky mock order book dumps piled up, and simulated latency went from **0.40 to 21.15 ms**. I keep conversation history in a separate list because the frozen contract has no `messages` field. `manage_context` runs at the start of each round. If the whitespace word estimate exceeds **`TOKEN_THRESHOLD=160`**, older chat is mock summarized and intermediate tool outputs are pruned. The summarizer is an explicit stand in, not a live model call.

With that wired in, the same five round loop finished at **164** tokens instead of **423**, a **61.2%** reduction, and the guardrail fired when entering rounds **3** and **5**. On a quiet run the peak stayed at **98** with no reductions at all. Round **4** staying quiet at **155≤160** is what you want from a real per round check: it is not a latch that keeps pruning forever after the first hit. Across the full managed run, `AgentState` dumps stayed equal on every `manage_context` call, including `error_log`, `analysis_payload`, and `sanitized_tool_calls`.
