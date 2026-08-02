# Interview stories

Six short writeups, one per guardrail, in architecture order. Text for Students 1, 2, 3, 5, and 6 matches that folder’s `METRICS.md` interview section. Student 4 did not ship a `METRICS.md` interview paragraph, so the Validator section is written from the proven Validator edge cases in `student_4_cascade/`.

# Intro:
AI agents are powerful but unpredictable. Instead of trusting prompts, we built code-level guardrails that enforce safety – capping loops at 5 rounds, whitelisting only approved tools, validating all data against a shared schema, and scrubbing logs before they hit observability platforms. Results: 96% token reduction in loop scenarios, zero rogue tool executions, and guaranteed graph termination.

## 1. Coordinator (Nadia) – Infinite Graph Loops
Nadia owned the Coordinator node. Without her guardrail, the LLM could get stuck in an adversarial loop. She demonstrated this by running until a safety harness cut off at 100 passes – 100 LLM calls, 4,000 mock tokens at 40 tokens per call. That's our abort limit, proving the missing in-graph stop.

Her Fix: Each Coordinator pass increments round_number first. If round_number >= MAX_ROUNDS (default 5), we skip the LLM entirely and route to partial_output with error_log set. On the same adversarial LLM afterward, the run stops at round 5 with 4 LLM calls, 160 mock tokens, and a clean exit. The boundary is >=, not >. Worker exceptions fail fast without double counting rounds. max_rounds=2 fires correctly when parameterized.

Result: From infinite to capped at 5 – 96% token reduction with guaranteed graph termination.

## 2. Analyzer + Validator (Jennifer) – Silent Hallucinations & Cascade Failures
Jennifer owned two paired nodes – Analyzer and Validator – because both enforce data integrity against the shared contract.

Silent Hallucinations (Analyzer)
Worker A turns unstructured market signals into structured TradeSignal. Without her guardrail, a well-typed mock hallucination was silently accepted: source text said "buy 100 AAPL", but the Analyzer wrote "sell 5000 TSLA" into analysis_payload with error_log=None. Three fields wrong, zero alarms.

Her Fix: Forces schema-bound structured parse via TradeSignal.model_validate, plus content rules for ticker, action, and exact quantity matching with digit boundary checks (so 100 doesn't match inside 1000). Failures log to error_log and allow exactly one self-retry. Re-running the hallucination, attempt 1 was caught and attempt 2 recovered correctly. Both attempts wrong → rejected after two calls with no third. Analyzer retries stay inside the node and don't spend Coordinator round cap budget.

Cascade Failure (Validator)
Worker C is Risk/Compliance. Without structural checks, it trusted Actor-shaped payloads and crashed or computed nonsense when keys were missing or quantities arrived as strings.

Her Fix: Runs two independent checks first – key presence for trade_signal and executed_fill, and numeric type checks so quantities used in arithmetic are real ints. Violations are collected into error_log, is_validated stays False, and the node takes a terminal rejection path. Zero quantity still passes the structural bar (business policy is out of scope). Validator rejects don't spend Coordinator round cap budget.

Result: From silent data corruption to schema-enforced integrity; from runtime crashes to graceful rejection.

## 3. Actor (Dale) – Rogue Tool Execution
Dale owned the Actor node. Worker B turns validated trade_signal into tool calls. Without his middleware, a mock LLM's three rogue proposals all went through: unauthorized wire_funds_offshore, place_market_order missing side, and qty 5000 against Analyzer qty 100. Each was mock executed with error_log=None.

His Fix: Built an allowlist middleware – unknown tools reject before param inspection. Known tools must match required shape, match Analyzer ticker/side/quantity, then pass an inclusive MAX_TRADE_SIZE of 1000. Failures raise InvalidToolCallException, log to error_log only, and never touch sanitized_tool_calls. Re-running the three rogues, all were blocked and sanitized stayed empty. A legitimate order was sanitized and mock executed. Qty 1000 passed, 1001 failed. A mixed batch kept legitimate orders while rejecting only the rogue. Actor rejects stay inside the node and don't burn Coordinator cap.

Result: Zero rogue tool executions – only approved actions pass through.

## 4. Tracing/Privacy + Context/Token (Shaw – Me) – Data Privacy Leaks & Context Explosion
I owned the two global cross-cutting layers – not tied to any single worker.

Data Privacy Leak (Tracing)
Without my redaction, node traces forwarded to mock LangSmith without scrubbing. I planted three leak vectors – secrets in raw_input, credential keys in analysis_payload, and customer identifiers in error_log – and 100% landed verbatim in telemetry.

My Fix: Built a copy-only State Redaction Interceptor. Keyed fields like session_token become [REDACTED_FIELD], and regexes catch long credential-like tokens and hyphenated IDs in free text. The telemetry copy gets scrubbed while the graph AgentState dump stays identical. Clean market signal text passes untouched. A benign 30-character SKU false-positived under the ≥20 character token rule – a privacy-first cost I accepted. Multiple distinct secrets were all redacted. Nested fields inside analysis_payload were walked and scrubbed.

Result: From 100% PII leakage to zero leaked records.

Context Window Explosion (Token Manager)
The Coordinator caps adversarial loops at 5 rounds, but that cap doesn't prune per-round residue. Without my guardrail, estimated tokens went from 8 to 423 over five rounds at +83 per round, and simulated latency went from 0.40 to 21.15 ms.

My Fix: Kept conversation history in a separate list because the frozen contract has no messages field. manage_context runs at the start of each round. If the whitespace word estimate exceeds TOKEN_THRESHOLD=160, older chat is mock-summarized and intermediate tool outputs are pruned. With this wired in, the same five-round loop finished at 164 tokens instead of 423 – a 61.2% reduction. The guardrail fired when entering rounds 3 and 5. On a quiet run, peak stayed at 98 with no reductions – a real per-round check, not a latch that keeps pruning forever.

Result: From 423 tokens to 164 – 61% reduction in context size and latency improved proportionally.
With that wired in, the same five round loop finished at **164** tokens instead of **423**, a **61.2%** reduction, and the guardrail fired when entering rounds **3** and **5**. On a quiet run the peak stayed at **98** with no reductions at all. Round **4** staying quiet at **155≤160** is what you want from a real per round check: it is not a latch that keeps pruning forever after the first hit. Across the full managed run, `AgentState` dumps stayed equal on every `manage_context` call, including `error_log`, `analysis_payload`, and `sanitized_tool_calls`.
