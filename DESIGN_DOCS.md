# Design docs: alternative failure risks

This note lists 19 failure risks considered for the Financial Trading Bot multi agent stack beyond the six guardrails that were built (Coordinator round cap, Analyzer content validation, Actor tool allowlist, Validator structural cascade checks, Tracing / Privacy redaction, Context / Token pruning). Each line is a design level acknowledgment, not a full implementation.

1. **Stale market data** Quote or book snapshots age inside a round; decisions can price on outdated mids. Mitigate with freshness timestamps and a max age check before Actor execution.
2. **Clock skew across services** Broker, market data, and orchestrator clocks disagree; time based risk windows mis fire. Mitigate with NTP and storing event time in UTC with explicit skew budgets.
3. **Race conditions on concurrent trades** Two graph runs for the same account place overlapping orders. Mitigate with per account locks or idempotency keys at the brokerage boundary.
4. **Double submit / retry storms** Network blips cause the same `place_market_order` to be sent twice. Mitigate with client order ids and broker side dedupe.
5. **Partial fill ambiguity** Actor assumes full fill quantity; Validator exposure math overstates or understates risk. Mitigate with explicit fill state machines (new, partial, filled, canceled).
6. **Model drift in the Analyzer** Signal extraction quality degrades as ticker formats or jargon change. Mitigate with offline eval sets and canary traffic against labeled fixtures.
7. **Prompt injection via `raw_input`** Hostile signal text steers the Coordinator or Analyzer into unsafe routes. Mitigate with input allowlists, length caps, and refusing instruction like payloads.
8. **Tool result injection** Malicious or malformed tool JSON influences later nodes as if it were trusted state. Mitigate by schema validating every tool result before it enters `analysis_payload`.
9. **Privilege escalation via tool chaining** A benign allowlisted tool is composed into an unintended transfer path. Mitigate with capability scopes per tool and denying cross domain side effects.
10. **Secrets in logs outside Tracing** Operator print statements or crash dumps leak session tokens before redaction runs. Mitigate with structured logging that always passes the redaction interceptor.
11. **Over redaction hiding debug signal** Aggressive patterns scrub benign order ids needed for incident response. Mitigate with role based unmasking and a documented false positive budget (already noted in Student 5).
12. **Context prune deleting the active order** Token management summarizes away the only copy of the live order id. Mitigate by pinning critical keys in `analysis_payload` and never treating history as source of truth for fills.
13. **Threshold tuning failure (token budget)** A too high `TOKEN_THRESHOLD` never fires; a too low one over compresses every round. Mitigate with metrics on trigger rate and human review of mock summary quality.
14. **Coordinator / recursion limit confusion** Teams equate `MAX_ROUNDS` with LangGraph’s step limit and leave an unbounded path. Mitigate by documenting steps vs rounds and keeping the in node cap strictly tighter.
15. **Silent schema evolution** A teammate changes `sanitized_tool_calls` from strings to dicts and breaks pydantic merge. Mitigate with a versioned contract test in CI against `contract.py`.
16. **Validator soft loop on business rejects** Risk policy rejects forever without a terminal path and burns rounds. Mitigate by separating structural rejects (terminal) from policy rejects (bounded redo).
17. **Replay attacks on signed intents** Captured trade intents are replayed later at a worse price. Mitigate with short lived intent nonces and expiry on Analyzer payloads.
18. **Dependency / supply chain compromise** A poisoned wheel alters mock or real execution helpers. Mitigate with pinned hashes, lockfiles, and minimal runtime dependencies.
19. **Human override without audit** An operator force accepts a rejected trade and leaves no trail. Mitigate by requiring signed override events written through the Reporter path only.
