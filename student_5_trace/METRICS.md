# Tracing and privacy redaction (Student 5)

I built the cross cutting tracing / privacy layer for the Financial Trading Bot. Node traces were being forwarded to a mock LangSmith sink with no scrubbing, so secrets planted in `raw_input`, credential keys in `analysis_payload`, and customer identifiers in `error_log` all landed in telemetry verbatim.

The fix is a copy only State Redaction Interceptor. It deep copies state for telemetry, then redacts keyed fields such as `session_token` to `[REDACTED_FIELD]` and runs shape regexes for long credential like tokens and hyphenated structured IDs in free text. The live graph `AgentState` stays untouched. `PATTERN_SKIP_KEYS` is limited to fixed contract fields such as `task_domain` only, never free text fields, so the skip list cannot quietly become a redaction bypass.

## Before / after numbers

| Metric | Before (no redaction) | After (interceptor) |
|--------|----------------------|---------------------|
| Leak vectors exercised | **3** (`raw_input`, `analysis_payload` credential keys, `error_log` PII) | same 3 re scrubbed |
| Sensitive substrings landing in mock sink unredacted | **100%** of planted secrets (`BROKER_TESTKEY_…`, `ACCT-…`, `sess_test_only_…`, `TestCustomer_…`, `CUSTID-…`) | **0%** of those secrets in telemetry copy |
| Telemetry copy scrubbed | n/a | placeholders: `[REDACTED_TOKEN]`, `[REDACTED_STRUCTURED_ID]`, `[REDACTED_FIELD]` |
| Original `AgentState` after wrapper | n/a | **unchanged** (before == after dump) |
| Multi secret single message | n/a | **4** free text secrets + **1** keyed field all scrubbed |
| Nested dict walk | n/a | depth 3 `session_token` + nested structured ID both redacted; original intact |
| Clean payload over redaction | n/a | **0** placeholders; pass through identical |
| Documented false positive | n/a | **1**: benign SKU `ORDREF_PROD_SKU_AAPL_20260731X` became `[REDACTED_TOKEN]` (accepted under privacy first tradeoff) |

## Interview story

In our Financial Trading Bot, node traces were forwarded to a mock LangSmith sink without scrubbing. I planted three leak vectors (secrets in `raw_input`, credential keys in `analysis_payload`, and customer identifiers in `error_log`) and **100%** of those fabricated substrings landed verbatim in telemetry.

The fix is a copy only State Redaction Interceptor. Keyed fields like `session_token` become `[REDACTED_FIELD]`, and shape regexes catch long credential like tokens and hyphenated structured IDs in free text. The telemetry copy gets scrubbed while the graph `AgentState` dump stays identical before and after. Clean market signal text passes untouched. A benign 30 character order SKU false positived under the ≥20 character token rule, which I am accepting as a privacy first cost. Multiple distinct secrets in one message were all redacted. Nested `session_token` and nested structured IDs inside `analysis_payload` were walked and scrubbed. Only fixed contract fields such as `task_domain` skip pattern matching, so the skip list cannot become a bypass for `raw_input` or `error_log`.
