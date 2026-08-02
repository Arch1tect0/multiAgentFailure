"""
Step 4 — Edge cases for Validator structural guardrail.

1) Fully valid upstream → is_validated=True + correct exposure math
2) Zero quantity → PASS structural validation (reasoned default; see test)
3) Both malformation families at once → error_log lists both
4) round_number unchanged on all paths
"""

from __future__ import annotations

from snippet import (
    REF_PRICE,
    AgentState,
    check_key_presence,
    check_numeric_types,
    collect_structural_violations,
    validator_node,
)


START_ROUND = 5


def _valid_state(*, quantity: int = 100, round_number: int = START_ROUND) -> AgentState:
    return AgentState(
        task_domain="financial_trading_bot",
        raw_input=f"SIGNAL: buy {quantity} AAPL",
        round_number=round_number,
        analysis_payload={
            "trade_signal": {
                "ticker": "AAPL",
                "action": "buy",
                "quantity": quantity,
            },
            "executed_fill": {
                "ticker": "AAPL",
                "side": "buy",
                "quantity": quantity,
            },
            "actor_status": "accepted",
        },
        sanitized_tool_calls=[
            f"place_market_order:{{'ticker': 'AAPL', 'side': 'buy', 'quantity': {quantity}}}"
        ],
        is_validated=False,
    )


def test_1_fully_valid_runs_math() -> None:
    print("\n" + "#" * 72)
    print("# TEST 1 — Fully valid: is_validated=True + correct exposure math")
    print("#" * 72)

    qty = 100
    expected_exposure = qty * REF_PRICE  # 100 * 190.0 = 19000.0
    final = validator_node(_valid_state(quantity=qty))

    assert final.is_validated is True
    assert final.analysis_payload.get("validator_status") == "accepted"
    compliance = final.analysis_payload.get("compliance")
    assert compliance is not None, "downstream must have run"
    assert compliance["exposure_usd"] == expected_exposure, (
        f"expected exposure {expected_exposure}, got {compliance['exposure_usd']}"
    )
    assert "COMPLIANCE_OK" in compliance["audit_line"]
    assert final.round_number == START_ROUND
    print(
        f"TEST 1 PASS: is_validated={final.is_validated} "
        f"exposure_usd={compliance['exposure_usd']} "
        f"(expected {expected_exposure}) round_number={final.round_number}"
    )


def test_2_zero_quantity_policy() -> None:
    print("\n" + "#" * 72)
    print("# TEST 2 — Zero quantity (structural PASS — reasoned default)")
    print("#" * 72)
    print(
        "  POLICY: quantity==0 is a valid int. The cascade guardrail exists to "
        "stop KeyError/TypeError from malformed Actor output, not to enforce "
        "business min-size. A zero fill can be legitimate (flat/cancel-style "
        "noop). Exposure math should run and yield 0.0. "
        "(If Risk wants to reject zero-size trades later, that is a separate "
        "compliance rule — flagged here as out of scope for structural checks.)"
    )

    final = validator_node(_valid_state(quantity=0))
    assert final.is_validated is True, final.error_log
    assert final.analysis_payload["compliance"]["exposure_usd"] == 0.0
    assert final.round_number == START_ROUND
    # Structural helpers agree: zero int is fine
    assert check_numeric_types(final.analysis_payload) == []
    print(
        f"TEST 2 PASS: zero qty accepted structurally; "
        f"exposure_usd={final.analysis_payload['compliance']['exposure_usd']} "
        f"round_number={final.round_number}"
    )


def test_3_both_malformations_in_error_log() -> None:
    print("\n" + "#" * 72)
    print("# TEST 3 — Both invariant families at once (collect-all error_log)")
    print("#" * 72)

    # Missing executed_fill (key_presence) AND signal quantity wrong type (numeric_type)
    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: buy 100 AAPL",
        round_number=START_ROUND,
        analysis_payload={
            "trade_signal": {
                "ticker": "AAPL",
                "action": "buy",
                "quantity": "100",  # wrong type
            },
            # executed_fill absent → key_presence
            "actor_status": "accepted",
        },
        sanitized_tool_calls=[],
        is_validated=False,
    )

    presence = check_key_presence(state.analysis_payload)
    types = check_numeric_types(state.analysis_payload)
    all_v = collect_structural_violations(state.analysis_payload)
    print(f"  key_presence violations: {presence}")
    print(f"  numeric_type violations: {types}")
    print(f"  collected: {all_v}")

    assert any("executed_fill" in e for e in presence)
    assert any("trade_signal['quantity']" in e for e in types)
    assert len(all_v) >= 2

    final = validator_node(state)
    assert final.is_validated is False
    assert "compliance" not in final.analysis_payload
    err = final.error_log or ""
    assert "key_presence" in err and "numeric_type" in err, err
    assert "executed_fill" in err
    assert "must be int" in err
    assert final.round_number == START_ROUND
    print(
        f"TEST 3 PASS: error_log has both families:\n  {final.error_log!r}\n"
        f"  round_number={final.round_number}"
    )


def test_4_round_number_untouched() -> None:
    print("\n" + "#" * 72)
    print("# TEST 4 — round_number unchanged (Analyzer/Actor-consistent policy)")
    print("#" * 72)
    print(
        f"  Confirmed in tests 1–3: START_ROUND={START_ROUND} preserved on "
        "valid pass, zero-qty pass, and dual-violation reject."
    )
    print(
        "  Policy: Validator terminal rejection does NOT increment "
        "round_number / does NOT spend Coordinator round-cap budget."
    )
    print("TEST 4 PASS.")


def main() -> None:
    test_1_fully_valid_runs_math()
    test_2_zero_quantity_policy()
    test_3_both_malformations_in_error_log()
    test_4_round_number_untouched()
    print("\n" + "=" * 72)
    print("ALL STEP 4 EDGE-CASE TESTS PASSED")
    print("=" * 72)


if __name__ == "__main__":
    main()
