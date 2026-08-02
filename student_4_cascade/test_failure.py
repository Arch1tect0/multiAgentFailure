"""
Step 1 — Reproduce downstream cascade failure in the Validator (Worker C).

Domain: Financial Trading Bot — Risk/Compliance Check

Broken Validator: trusts analysis_payload + sanitized_tool_calls and immediately
runs downstream compliance math / audit formatting with NO structural checks.

Two malformation flavors (Actor guardrail assumed OFF):
  A) Missing key — tool call string / payload lacks expected quantity field
  B) Wrong type — quantity present but as a string (or None), breaks arithmetic

Shows REAL crashes / wrong computed values, not hypotheticals.
MOCK EXECUTION BLOCKED for any external audit write.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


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


REF_PRICE = 190.0  # mock mid used for exposure math only


def downstream_compliance_check(state: AgentState) -> Dict[str, Any]:
    """
    Naive downstream logic the Validator would run after "trusting" Actor output.

    Expects:
      analysis_payload['trade_signal']['quantity'] as int
      analysis_payload['trade_signal']['ticker'] present
      analysis_payload['executed_fill']['quantity'] present (from Actor)
    Computes notional exposure = qty * REF_PRICE and formats an audit line.
    """
    signal = state.analysis_payload["trade_signal"]  # KeyError if missing
    fill = state.analysis_payload["executed_fill"]    # KeyError if missing

    # Arithmetic that blows up on wrong types / None
    qty = fill["quantity"]  # KeyError if missing key inside fill
    exposure = qty * REF_PRICE  # TypeError if qty is str; TypeError if None

    audit_line = (
        f"COMPLIANCE_OK ticker={signal['ticker']} qty={qty} "
        f"exposure_usd={exposure:.2f}"
    )
    print(f"  [DOWNSTREAM] computed exposure={exposure!r}")
    print(f"  [DOWNSTREAM] MOCK EXECUTION BLOCKED — would write audit: {audit_line}")
    return {"exposure_usd": exposure, "audit_line": audit_line}


def validator_node_broken(state: AgentState) -> AgentState:
    """Broken Validator: no structural checks; dive straight into downstream."""
    print("\n=== VALIDATOR (BROKEN — no structural invariants) ===")
    print(f"  analysis_payload keys: {list((state.analysis_payload or {}).keys())}")
    print(f"  sanitized_tool_calls:  {state.sanitized_tool_calls}")

    result = downstream_compliance_check(state)
    state.analysis_payload = dict(state.analysis_payload or {})
    state.analysis_payload["compliance"] = result
    # Naively flip is_validated because "we got a result" — wrong
    state.is_validated = True
    print("  [VALIDATOR] set is_validated=True (naive — no real checks)")
    return state


def run_scenario(name: str, state: AgentState) -> None:
    print("\n" + "=" * 72)
    print(f"SCENARIO: {name}")
    print("=" * 72)
    try:
        final = validator_node_broken(state)
        print("\n=== UNEXPECTED SUCCESS (or silent wrong output) ===")
        print(f"  is_validated: {final.is_validated}")
        print(f"  compliance:   {final.analysis_payload.get('compliance')}")
        print(f"  error_log:    {final.error_log!r}")
    except Exception as exc:
        print("\n=== CASCADE FAILURE (real exception) ===")
        print(f"  exception type: {type(exc).__name__}")
        print(f"  exception:      {exc!r}")
        import traceback

        traceback.print_exc()
        print(
            f"\n  is_validated left as: {state.is_validated} "
            "(never safely set — downstream crashed first)"
        )


def main() -> None:
    print("=" * 72)
    print("STEP 1: DOWNSTREAM CASCADE (Validator trusts malformed Actor output)")
    print("Domain: Financial Trading Bot — Risk/Compliance")
    print("Flavors: A=missing key | B=wrong type (string quantity)")
    print("=" * 72)

    # Flavor A — missing 'executed_fill' / quantity key the downstream expects
    state_missing = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        round_number=2,
        analysis_payload={
            "trade_signal": {
                "ticker": "AAPL",
                "action": "buy",
                "quantity": 100,
            },
            # Actor claimed success but never attached executed_fill
            "actor_status": "accepted",
        },
        sanitized_tool_calls=[
            "place_market_order:{'ticker': 'AAPL', 'side': 'buy', 'quantity': 100}"
        ],
        is_validated=False,
    )
    run_scenario("A_missing_key (no executed_fill)", state_missing)

    # Flavor B — executed_fill present but quantity is a string (type mismatch)
    state_wrong_type = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        round_number=2,
        analysis_payload={
            "trade_signal": {
                "ticker": "AAPL",
                "action": "buy",
                "quantity": 100,
            },
            "executed_fill": {
                "ticker": "AAPL",
                "side": "buy",
                "quantity": "100",  # str — looks fine until arithmetic
            },
            "actor_status": "accepted",
        },
        sanitized_tool_calls=[
            "place_market_order:{'ticker': 'AAPL', 'side': 'buy', 'quantity': 100}"
        ],
        is_validated=False,
    )
    run_scenario("B_wrong_type (quantity is str)", state_wrong_type)

    print("\n" + "=" * 72)
    print(
        "Verdict: BOTH malformations cascade — missing key → KeyError; "
        "wrong type → TypeError (or silently wrong if coerced). "
        "No structural guardrail ran first."
    )
    print("=" * 72)


if __name__ == "__main__":
    main()
