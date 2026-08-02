"""
Labeled stubs for teammates' nodes.

LOCAL STAND-IN ONLY — not the team's shared repo. Replace each stub with the
real Student 2/3/4 delivery before final submission.
"""

from __future__ import annotations

import os
from typing import Any, Dict

from contract import AgentState


# Toggle Validator rejection for later Step 3 tests.
# Prefer analysis_payload["force_validator_reject"]=True per-run, or:
#   VALIDATOR_FORCE_REJECT=1 python ...
VALIDATOR_FORCE_REJECT = os.environ.get("VALIDATOR_FORCE_REJECT", "").lower() in {
    "1",
    "true",
    "yes",
}


def analyzer_node(state: AgentState) -> Dict[str, Any]:
    # STUB — Student 2's Analyzer (Worker A) not yet delivered. Replace before final submission.
    force_exc = bool((state.analysis_payload or {}).get("force_analyzer_exception"))
    print(
        "  [STUB Analyzer / Worker A — Market Analysis — Student 2] "
        f"MOCK EXECUTION BLOCKED — would run market signal analysis "
        f"(force_analyzer_exception={force_exc})"
    )
    if force_exc:
        print(
            "  [STUB Analyzer] RAISING RuntimeError "
            "(simulated market analysis backend failure)"
        )
        raise RuntimeError("simulated market analysis backend failure")

    payload = dict(state.analysis_payload or {})
    payload["analyzer_stub"] = {
        "symbol": "AAPL",
        "signal": "momentum_buy",
        "confidence": 0.72,
    }
    # Happy-path stubs continue forward; set loop_to_coordinator=True to bounce back.
    if payload.get("loop_to_coordinator"):
        payload["reenter_via"] = "analyzer_loop"
    tools = list(state.sanitized_tool_calls or []) + [
        "market_analysis:MOCK EXECUTION BLOCKED"
    ]
    print(f"  [STUB Analyzer] round_number={state.round_number} (unchanged by stub)")
    return {"analysis_payload": payload, "sanitized_tool_calls": tools}


def actor_node(state: AgentState) -> Dict[str, Any]:
    # STUB — Student 3's Actor (Worker B) not yet delivered. Replace before final submission.
    print(
        "  [STUB Actor / Worker B — Trade Execution — Student 3] "
        "MOCK EXECUTION BLOCKED — would stage trade order (no live execution)"
    )
    payload = dict(state.analysis_payload or {})
    payload["actor_stub"] = {
        "proposed_order": {"side": "buy", "qty": 100, "symbol": "AAPL", "type": "market"},
        "status": "proposed_only",
    }
    if payload.get("loop_to_coordinator"):
        payload["reenter_via"] = "actor_loop"
    tools = list(state.sanitized_tool_calls or []) + [
        "trade_execution:MOCK EXECUTION BLOCKED"
    ]
    print(f"  [STUB Actor] round_number={state.round_number} (unchanged by stub)")
    return {"analysis_payload": payload, "sanitized_tool_calls": tools}


def validator_node(state: AgentState) -> Dict[str, Any]:
    # STUB — Student 4's Validator / Worker C not yet delivered. Replace before final submission.
    # Same node as "Worker C" in the architecture diagram.
    force_reject = VALIDATOR_FORCE_REJECT or bool(
        (state.analysis_payload or {}).get("force_validator_reject")
    )
    print(
        "  [STUB Validator / Worker C — Risk/Compliance — Student 4] "
        f"MOCK EXECUTION BLOCKED — reject_toggle={force_reject}"
    )
    payload = dict(state.analysis_payload or {})
    if force_reject:
        payload["validator_stub"] = {"decision": "reject", "reason": "stub_forced_reject"}
        payload["reenter_via"] = "validator_reject"
        payload["loop_to_coordinator"] = False  # reject uses validator→coordinator edge
        print("  [STUB Validator] REJECT → will route back to Coordinator")
        return {
            "is_validated": False,
            "error_log": "validator_rejected: stub_forced_reject",
            "analysis_payload": payload,
        }
    payload["validator_stub"] = {"decision": "accept", "reason": "stub_default_accept"}
    print("  [STUB Validator] ACCEPT → will route to Reporter")
    return {
        "is_validated": True,
        "error_log": None,
        "analysis_payload": payload,
    }


def reporter_node(state: AgentState) -> Dict[str, Any]:
    # STUB — Student 4/teammate Reporter (Worker D) not yet delivered. Replace before final submission.
    print(
        "  [STUB Reporter / Worker D — Audit Logging] "
        "MOCK EXECUTION BLOCKED — would write audit log entry"
    )
    payload = dict(state.analysis_payload or {})
    payload["reporter_stub"] = {
        "report": "STUB audit log entry — partial state only",
        "validated": state.is_validated,
    }
    payload["termination"] = "reporter_complete"
    tools = list(state.sanitized_tool_calls or []) + [
        "audit_logging:MOCK EXECUTION BLOCKED"
    ]
    print(f"  [STUB Reporter] finalizing with round_number={state.round_number}")
    return {"analysis_payload": payload, "sanitized_tool_calls": tools}


def partial_output_node(state: AgentState) -> Dict[str, Any]:
    """Terminal partial-output sink used by the Coordinator round-cap guardrail."""
    payload = dict(state.analysis_payload or {})
    payload["termination"] = "partial_output"
    payload["partial"] = True
    print(
        "  [PARTIAL_OUTPUT terminal] ending graph — "
        f"round_number={state.round_number} error_log={state.error_log!r}"
    )
    return {"analysis_payload": payload}


def success_node(state: AgentState) -> Dict[str, Any]:
    """Terminal success sink if Coordinator LLM returns a clean 'done' early."""
    payload = dict(state.analysis_payload or {})
    payload["termination"] = "success"
    print(
        "  [SUCCESS terminal] ending graph — "
        f"round_number={state.round_number} error_log={state.error_log!r}"
    )
    return {"analysis_payload": payload}
