# orchestrator-financial-trading-bot

Multi agent Financial Trading Bot for the Introductory Agentic AI failure modes assignment. The graph runs Market Analysis, Trade Execution, Risk / Compliance, and Audit Logging under a Coordinator, with Tracing / Privacy and Context / Token as cross cutting wrappers.

## Domain and architecture

Happy path:

```text
Coordinator → Analyzer (Market Analysis) → Actor (Trade Execution)
           → Validator (Risk / Compliance) → Reporter (Audit Logging)
```

Cross cutting (wrappers around every node, not sequential hops):

- Tracing / Privacy: redact a telemetry copy before mock LangSmith emit
- Context / Token: manage a separate message history list (not stored on `AgentState`)

Frozen shared state lives in `contract.py` (`AgentState`). Do not edit that schema without team review.

## Stack

- Python 3.11+
- LangGraph for the compiled `StateGraph`
- Pydantic for structured payloads and contract models

All brokerage, market data, LLM, and telemetry calls in this repo are mocked.

## Setup

```bash
cd orchestrator-financial-trading-bot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
# Clean happy path: all six guardrails active, no rejects
python main_system.py happy

# Adversarial Actor batch: rogue tool blocked inside the integrated graph
python main_system.py adversarial
```

Isolated per node proofs remain under each `student_N/` folder (`snippet.py`, `test_failure.py`, `test_edge_cases.py`).

## Six guardrails

| Piece | Role |
|-------|------|
| `student_1_loop/` | Coordinator round cap (`MAX_ROUNDS=5`) |
| `student_2_silent/` | Analyzer structured output + content checks vs `raw_input` |
| `student_3_rogue/` | Actor tool allowlist, shape, consistency, and size bounds |
| `student_4_cascade/` | Validator key presence + numeric type cascade checks |
| `student_5_trace/` | Tracing / Privacy copy only redaction for telemetry |
| `student_6_tokens/` | Context / Token threshold, mock summarize, tool output prune |

## Other docs

- `DESIGN_DOCS.md`: 19 alternative failure risks considered beyond the six built
- `INTERVIEW_STORIES.md`: consolidated interview paragraphs for all six roles
- `INTEGRATION_NOTES.md`: notes from wiring the graph and the Actor to Validator bridge

## Interface note

Student 3’s Actor does not write `analysis_payload["executed_fill"]`, but Student 4’s Validator requires it. `main_system.py` applies an explicit integration bridge after the real Actor runs. Neither student snippet’s guardrail logic was changed to paper over that gap.
