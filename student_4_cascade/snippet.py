"""
Validator (Worker C) — Risk/Compliance + structural cascade guardrail.

Domain: Financial Trading Bot

Guardrail (derived from Step 1 crashes):
  1. KEY PRESENCE — keys downstream reads must exist before any access:
       analysis_payload['trade_signal'], analysis_payload['executed_fill'],
       and required sub-keys (ticker, quantity, side on fill; ticker, quantity
       on signal).
  2. NUMERIC TYPE — fields used in arithmetic (fill quantity, signal quantity)
     must be int (not merely present). A string "100" fails this check even
     though the key exists — Step 1's TypeError case.

If ANY invariant fails:
  - do NOT run downstream compliance math
  - is_validated = False
  - error_log lists each violated invariant (collect-all, not fail-fast-only)
  - route to terminal rejection: analysis_payload['validator_status']='rejected'
    Justification: cascading bad Actor output is a data-integrity failure, not a
    soft redo. Routing back to Actor without a corrected fill would loop on the
    same malformed state. Terminal rejection (Reporter/audit can still log the
    error_log) is safer than Actor redo. Does NOT increment round_number —
    same policy as Analyzer/Actor internal failures (Validator rejection does
    not spend Coordinator round-cap budget).

If all invariants pass:
  - is_validated = True
  - run downstream compliance computation
  - validator_status = 'accepted'

NOTE: No real audit-log writes — MOCK EXECUTION BLOCKED.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, ValidationError


# ---------------------------------------------------------------------------
# Frozen team contract (mirrored — do not modify shared contract.py)
# ---------------------------------------------------------------------------
class AgentState(BaseModel):
    task_domain: str
    raw_input: str
    round_number: int = 0
    is_validated: bool = False
    error_log: Optional[str] = None
    analysis_payload: Dict[str, Any] = Field(default_factory=dict)
    sanitized_tool_calls: List[str] = Field(default_factory=list)


REF_PRICE = 190.0


# ---------------------------------------------------------------------------
# Structural models — presence + types (independently enforceable)
# ---------------------------------------------------------------------------
class TradeSignalView(BaseModel):
    ticker: str
    action: str
    quantity: int  # type-enforced: str/None fail here


class ExecutedFillView(BaseModel):
    ticker: str
    side: str
    quantity: int  # type-enforced: str/None fail here


def check_key_presence(payload: Dict[str, Any]) -> List[str]:
    """
    Invariant family A — keys must exist before downstream reads them.
    Does NOT check types; a present-but-wrong-type field still passes here.
    """
    errors: List[str] = []
    if not isinstance(payload, dict):
        return ["key_presence: analysis_payload is not a dict"]

    if "trade_signal" not in payload:
        errors.append("key_presence: missing analysis_payload['trade_signal']")
    if "executed_fill" not in payload:
        errors.append("key_presence: missing analysis_payload['executed_fill']")

    signal = payload.get("trade_signal")
    if isinstance(signal, dict):
        for k in ("ticker", "quantity", "action"):
            if k not in signal:
                errors.append(f"key_presence: missing trade_signal['{k}']")
    elif "trade_signal" in payload:
        errors.append("key_presence: trade_signal is not a dict")

    fill = payload.get("executed_fill")
    if isinstance(fill, dict):
        for k in ("ticker", "quantity", "side"):
            if k not in fill:
                errors.append(f"key_presence: missing executed_fill['{k}']")
    elif "executed_fill" in payload:
        errors.append("key_presence: executed_fill is not a dict")

    return errors


def check_numeric_types(payload: Dict[str, Any]) -> List[str]:
    """
    Invariant family B — arithmetic fields must be int.
    Independently testable: key can be present and still fail here (e.g. "100").
    """
    errors: List[str] = []
    signal = payload.get("trade_signal")
    fill = payload.get("executed_fill")

    if isinstance(signal, dict) and "quantity" in signal:
        q = signal["quantity"]
        if type(q) is not int:  # bool is subclass of int — reject bools too via `is not int`... actually bool IS int in Python. Use isinstance excluding bool:
            if isinstance(q, bool) or not isinstance(q, int):
                errors.append(
                    f"numeric_type: trade_signal['quantity'] must be int, "
                    f"got {type(q).__name__}"
                )

    if isinstance(fill, dict) and "quantity" in fill:
        q = fill["quantity"]
        if isinstance(q, bool) or not isinstance(q, int):
            errors.append(
                f"numeric_type: executed_fill['quantity'] must be int, "
                f"got {type(q).__name__}"
            )

    return errors


def collect_structural_violations(payload: Dict[str, Any]) -> List[str]:
    """Run both families; return ALL violations (not just the first)."""
    return check_key_presence(payload) + check_numeric_types(payload)


def downstream_compliance_check(state: AgentState) -> Dict[str, Any]:
    """Only call AFTER structural invariants passed."""
    signal = TradeSignalView.model_validate(state.analysis_payload["trade_signal"])
    fill = ExecutedFillView.model_validate(state.analysis_payload["executed_fill"])
    exposure = fill.quantity * REF_PRICE
    audit_line = (
        f"COMPLIANCE_OK ticker={signal.ticker} qty={fill.quantity} "
        f"exposure_usd={exposure:.2f}"
    )
    print(f"  [DOWNSTREAM] computed exposure={exposure!r}")
    print(f"  [DOWNSTREAM] MOCK EXECUTION BLOCKED — would write audit: {audit_line}")
    return {
        "exposure_usd": exposure,
        "audit_line": audit_line,
        "ref_price": REF_PRICE,
    }


def validator_node(state: AgentState) -> AgentState:
    """
    Guarded Validator: structural checks first; downstream only on pass.
    Does not modify round_number.
    """
    print("\n=== VALIDATOR (GUARDED — key presence + numeric type invariants) ===")
    print(f"  round_number (unchanged by Validator): {state.round_number}")
    print(f"  analysis_payload keys: {list((state.analysis_payload or {}).keys())}")

    payload = dict(state.analysis_payload or {})
    violations = collect_structural_violations(payload)

    if violations:
        state.is_validated = False
        state.error_log = "validator_rejected: " + " | ".join(violations)
        payload["validator_status"] = "rejected"
        payload["validator_abort_path"] = "terminal_rejection"
        payload["validator_violations"] = violations
        # Ensure downstream never ran
        payload.pop("compliance", None)
        state.analysis_payload = payload
        print("  [GUARDRAIL] STRUCTURAL FAIL — downstream SKIPPED")
        for v in violations:
            print(f"    - {v}")
        print(f"  [GUARDRAIL] is_validated={state.is_validated} "
              f"abort_path=terminal_rejection")
        print(f"  [GUARDRAIL] error_log={state.error_log!r}")
        return state

    # Optional pydantic re-bind (extra safety after explicit checks)
    try:
        TradeSignalView.model_validate(payload["trade_signal"])
        ExecutedFillView.model_validate(payload["executed_fill"])
    except ValidationError as exc:
        state.is_validated = False
        state.error_log = f"validator_rejected: pydantic: {exc.error_count()} error(s)"
        payload["validator_status"] = "rejected"
        payload["validator_abort_path"] = "terminal_rejection"
        state.analysis_payload = payload
        print(f"  [GUARDRAIL] PYDANTIC FAIL — {state.error_log}")
        return state

    print("  [GUARDRAIL] STRUCTURAL PASS — running downstream compliance")
    compliance = downstream_compliance_check(state)
    payload["compliance"] = compliance
    payload["validator_status"] = "accepted"
    payload["validator_abort_path"] = None
    state.analysis_payload = payload
    state.is_validated = True
    if state.error_log and str(state.error_log).startswith("validator_"):
        state.error_log = None
    print(f"  [GUARDRAIL] is_validated={state.is_validated}")
    return state


def _base_signal() -> Dict[str, Any]:
    return {"ticker": "AAPL", "action": "buy", "quantity": 100}


def main() -> None:
    """Step 2 smoke: both Step 1 malformations caught independently."""
    print("=" * 72)
    print("STEP 2 SMOKE: guarded Validator — catch missing key AND wrong type")
    print("=" * 72)

    # A) missing executed_fill → key_presence only
    state_a = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: buy 100 AAPL",
        round_number=2,
        analysis_payload={"trade_signal": _base_signal(), "actor_status": "accepted"},
        sanitized_tool_calls=["place_market_order:{...}"],
    )
    print("\n--- Scenario A: missing executed_fill ---")
    out_a = validator_node(state_a)
    assert out_a.is_validated is False
    assert "key_presence: missing analysis_payload['executed_fill']" in (out_a.error_log or "")
    assert "compliance" not in (out_a.analysis_payload or {})
    assert out_a.round_number == 2
    # Independently: numeric_type check alone would be empty if we only had keys missing
    assert any(v.startswith("key_presence:") for v in out_a.analysis_payload["validator_violations"])

    # B) wrong type — key present, quantity str → numeric_type
    state_b = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: buy 100 AAPL",
        round_number=2,
        analysis_payload={
            "trade_signal": _base_signal(),
            "executed_fill": {"ticker": "AAPL", "side": "buy", "quantity": "100"},
            "actor_status": "accepted",
        },
        sanitized_tool_calls=["place_market_order:{...}"],
    )
    print("\n--- Scenario B: quantity is str ---")
    out_b = validator_node(state_b)
    assert out_b.is_validated is False
    assert "numeric_type: executed_fill['quantity'] must be int" in (out_b.error_log or "")
    assert "compliance" not in (out_b.analysis_payload or {})
    # Key presence alone would NOT have caught this:
    presence_only = check_key_presence(state_b.analysis_payload)
    assert presence_only == [], f"presence-only would miss type bug: {presence_only}"
    type_only = check_numeric_types(state_b.analysis_payload)
    assert type_only, "numeric_type check must catch string quantity"
    assert out_b.round_number == 2

    print("\nSTEP 2 ASSERTIONS PASSED "
          "(key_presence catches A; numeric_type catches B; presence-only insufficient for B).")


if __name__ == "__main__":
    main()
