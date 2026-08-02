# Context and token management (Student 6)

I built the cross cutting context layer for the Financial Trading Bot. The Coordinator already stops the graph at five rounds, but that stop does not clear the message history that accumulates inside those rounds. Each round still appends bulky mock order book tool dumps, so estimated input tokens and simulated latency keep climbing even when the run is capped.

Frozen `AgentState` has no `messages` field, so history lives in a separate list managed next to state. At the start of each round, `manage_context` estimates tokens with a simple whitespace word count, compares that estimate to `TOKEN_THRESHOLD=160`, and only then decides whether to compress. Simulated latency is modeled as `0.05 ms × tokens`. When the estimate is over the threshold, older chat is folded into a mocked `[MOCK_SUMMARY …]` string (not a real LLM call) and intermediate tool outputs are pruned.

## Before / after numbers

| Metric | Before (unmanaged) | After (managed) |
|--------|--------------------|-----------------|
| Rounds (Coordinator cap) | **5** | **5** (same progression) |
| Token estimate trajectory | **8 to 423** (+**83**/round steady) | Bounded: after manage peak **155**; after append peak **238**; final **164** |
| Simulated latency | **0.40 to 21.15 ms** | Final **8.20 ms** (164 × 0.05) |
| Final token estimate | **423** | **164** (**61.2%** lower vs unmanaged final) |
| Guardrail triggers | none | Enter rounds **3** and **5** (`174 to 72`, `238 to 81`) |
| Nested summary / stacked prune markers | n/a | **sums≤1**, **pmrk≤1**; second fire stays flat (not nested); prune only **new** tool dumps |
| History vs `AgentState` | History separate (no `messages` on contract) | Same; only history compressed; contract fields untouched |

After round 2 the estimate was about **174**, so entering round 3 crossed **160**. After a prune, later rounds can climb back over the line, which is how entering round 5 fired a second time inside the same five round cap.

## Edge cases

| Test | Result |
|------|--------|
| Low traffic 5 round run (never crosses 160) | Peak **98**; **0** triggers; **0** summaries; **0** prune markers; all **5** tool dumps kept |
| Policy (r3 / r4 / r5) | Per round comparison: reduce only if estimate `> 160`. Entering round 4 at **155≤160** is a correct no op (not a sticky latch). Entering round 5 re fires at **238** |
| Full run `AgentState` equality | Every `manage_context` call: before == after `model_dump()`; `error_log` / `analysis_payload` / `sanitized_tool_calls` identical across the full run (same idea as Student 5 keeping live state untouched) |

## Interview story

The Coordinator caps adversarial loops at five rounds, but that cap does not prune per round residue. Without a context guardrail, estimated tokens went from **8 to 423** over five rounds at a steady **+83** per round as bulky mock order book dumps piled up, and simulated latency went from **0.40 to 21.15 ms**. I keep conversation history in a separate list because the frozen contract has no `messages` field. `manage_context` runs at the start of each round. If the whitespace word estimate exceeds **`TOKEN_THRESHOLD=160`**, older chat is mock summarized and intermediate tool outputs are pruned. The summarizer is an explicit stand in, not a live model call.

With that wired in, the same five round loop finished at **164** tokens instead of **423**, a **61.2%** reduction, and the guardrail fired when entering rounds **3** and **5**. On a quiet run the peak stayed at **98** with no reductions at all. Round **4** staying quiet at **155≤160** is what you want from a real per round check: it is not a latch that keeps pruning forever after the first hit. Across the full managed run, `AgentState` dumps stayed equal on every `manage_context` call, including `error_log`, `analysis_payload`, and `sanitized_tool_calls`.
