# Integration notes

The compiled LangGraph graph in `main_system.py` wires all six proven guardrails for the Financial Trading Bot (`task_domain=financial_trading_bot`: Market Analysis, Trade Execution, Risk/Compliance, Audit Logging). Shared `AgentState` lives in `contract.py` and should not be edited without team review. LangGraph’s default recursion limit is 25 graph steps, so the Coordinator round cap needs to fire well before that external limit is the only stop.

## What is real vs stubbed

| Component | Owner | Status |
|-----------|-------|--------|
| Coordinator (0) | Student 1 | **REAL**: `student_1_loop/snippet.py`, wired in `main_system.py` |
| Analyzer / Worker A (1) = Market Analysis | Student 2 | **REAL**: `student_2_silent/snippet.py` |
| Actor / Worker B (2) = Trade Execution | Student 3 | **REAL**: `student_3_rogue/snippet.py` |
| Validator / Worker C (5) = Risk/Compliance | Student 4 | **REAL**: `student_4_cascade/snippet.py` |
| Reporter / Worker D (4) = Audit Logging | teammate | **STUB**: `stubs.reporter_node` |
| Tracing / Privacy | Student 5 | **REAL wrapper**: `student_5_trace/snippet.py` via `cross_cutting.py` |
| Context / Token | Student 6 | **REAL wrapper**: `student_6_tokens/snippet.py` via `cross_cutting.py` |

## Routing scratchpad

The frozen `AgentState` has no `next_route` field. The Coordinator’s next hop is stored in `analysis_payload["__route__"]`. The team should either keep that convention or add an optional field to the shared contract.

## Actor to Validator schema gap

Student 3’s Actor never writes `analysis_payload["executed_fill"]`, but Student 4’s Validator requires it. Isolated tests did not catch that. `main_system.bridge_actor_fill_for_validator` derives `executed_fill` from an approved `place_market_order` after the real Actor runs. Neither student snippet’s guardrail logic was changed.

## Guardrail behavior in the compiled graph

`python main_system.py happy` runs the full path with content valid Analyzer output and a legitimate Actor order. All six layers stay active, Validator accepts, Reporter completes at `round_number=1`.

`python main_system.py adversarial` uses a mixed Actor batch (rogue `wire_funds_offshore` plus a legitimate `place_market_order`). Student 3’s `unknown_tool` reject fires inside the integrated graph; the rogue never enters `sanitized_tool_calls`.

Earlier Coordinator only proofs still document that raising the round cap above LangGraph’s step limit can produce `GraphRecursionError` around Coordinator round **7**, while the in node cap at **5** exits cleanly under the default 25 step limit. Steps are not the same thing as rounds.

## Worker exception policy

A worker raise is a separate failure path: fail fast to `partial_output`, no Coordinator re entry, no extra round cap burn. Wrappers must not swallow the exception. Catching outside Tracing / Context and routing via a conditional edge is the reliable shape on this LangGraph version.

## How to run

```bash
cd orchestrator-financial-trading-bot && source .venv/bin/activate
python main_system.py happy
python main_system.py adversarial
```
