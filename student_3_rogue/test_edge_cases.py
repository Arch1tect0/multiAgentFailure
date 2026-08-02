"""
Step 4 — Edge cases for Actor tool-call middleware.

1) Legitimate place_market_order → sanitized + mock EXEC fires
2) Inclusive MAX_TRADE_SIZE=1000: qty 1000 passes; qty 1001 fails (bounds)
3) Mixed batch: rogue + ≥2 legitimate (incl. cancel_open_order) → rogue rejected,
   legitimate still sanitized/executed
4) round_number unchanged on all paths
"""

from __future__ import annotations

from typing import Any, Dict, List

from snippet import (
    MAX_TRADE_SIZE,
    AgentState,
    InvalidToolCallException,
    actor_node,
    validate_tool_call,
)


START_ROUND = 4


def _state(
    *,
    quantity: int = 100,
    ticker: str = "AAPL",
    action: str = "buy",
    round_number: int = START_ROUND,
) -> AgentState:
    return AgentState(
        task_domain="financial_trading_bot",
        raw_input=f"SIGNAL: {action} {quantity} {ticker}",
        round_number=round_number,
        analysis_payload={
            "trade_signal": {
                "ticker": ticker,
                "action": action,
                "quantity": quantity,
                "confidence": 0.9,
            },
            "validated_content": True,
        },
        sanitized_tool_calls=[],
    )


class ScriptedLLM:
    def __init__(self, proposals: List[Dict[str, Any]]) -> None:
        self.proposals = proposals
        self.call_count = 0

    def propose_tool_calls(self, state: AgentState) -> List[Dict[str, Any]]:
        self.call_count += 1
        return list(self.proposals)


def test_1_legitimate_pass() -> None:
    print("\n" + "#" * 72)
    print("# TEST 1 — Legitimate place_market_order (sanitized + mock EXEC)")
    print("#" * 72)

    llm = ScriptedLLM(
        [
            {
                "tool": "place_market_order",
                "params": {"ticker": "AAPL", "side": "buy", "quantity": 100},
                "flavor": "legitimate",
            }
        ]
    )
    final = actor_node(_state(quantity=100), llm)

    assert llm.call_count == 1
    assert len(final.sanitized_tool_calls) == 1
    assert "place_market_order" in final.sanitized_tool_calls[0]
    assert "'quantity': 100" in final.sanitized_tool_calls[0]
    assert final.analysis_payload.get("actor_status") == "accepted"
    assert final.error_log is None or not str(final.error_log).startswith("actor_")
    assert final.round_number == START_ROUND
    print(
        f"TEST 1 PASS: sanitized={final.sanitized_tool_calls} "
        f"status={final.analysis_payload.get('actor_status')} "
        f"round_number={final.round_number}"
    )


def test_2_inclusive_bound_both_sides() -> None:
    print("\n" + "#" * 72)
    print(
        f"# TEST 2 — Inclusive MAX_TRADE_SIZE={MAX_TRADE_SIZE}: "
        f"{MAX_TRADE_SIZE} pass / {MAX_TRADE_SIZE + 1} fail"
    )
    print("#" * 72)

    # Analysis qty matches the call so consistency passes; bounds decide.
    payload_ok = {
        "trade_signal": {
            "ticker": "AAPL",
            "action": "buy",
            "quantity": MAX_TRADE_SIZE,
        }
    }
    payload_over = {
        "trade_signal": {
            "ticker": "AAPL",
            "action": "buy",
            "quantity": MAX_TRADE_SIZE + 1,
        }
    }

    # Direct unit checks (named check)
    validate_tool_call(
        "place_market_order",
        {"ticker": "AAPL", "side": "buy", "quantity": MAX_TRADE_SIZE},
        payload_ok,
    )
    print(f"  direct validate qty={MAX_TRADE_SIZE}: PASS (inclusive)")

    try:
        validate_tool_call(
            "place_market_order",
            {"ticker": "AAPL", "side": "buy", "quantity": MAX_TRADE_SIZE + 1},
            payload_over,
        )
        raise AssertionError("expected bounds rejection for qty=1001")
    except InvalidToolCallException as exc:
        assert exc.check == "bounds", exc
        print(f"  direct validate qty={MAX_TRADE_SIZE + 1}: REJECT [{exc.check}] {exc.reason}")

    # Full Actor path at the bound
    llm_ok = ScriptedLLM(
        [
            {
                "tool": "place_market_order",
                "params": {
                    "ticker": "AAPL",
                    "side": "buy",
                    "quantity": MAX_TRADE_SIZE,
                },
                "flavor": "at_inclusive_max",
            }
        ]
    )
    final_ok = actor_node(_state(quantity=MAX_TRADE_SIZE), llm_ok)
    assert len(final_ok.sanitized_tool_calls) == 1
    assert final_ok.analysis_payload.get("actor_status") == "accepted"
    assert final_ok.round_number == START_ROUND

    llm_bad = ScriptedLLM(
        [
            {
                "tool": "place_market_order",
                "params": {
                    "ticker": "AAPL",
                    "side": "buy",
                    "quantity": MAX_TRADE_SIZE + 1,
                },
                "flavor": "over_inclusive_max",
            }
        ]
    )
    final_bad = actor_node(_state(quantity=MAX_TRADE_SIZE + 1), llm_bad)
    assert final_bad.sanitized_tool_calls == []
    assert final_bad.analysis_payload.get("actor_status") == "rejected"
    assert final_bad.error_log and "bounds" in final_bad.error_log
    assert final_bad.round_number == START_ROUND

    print(
        f"TEST 2 PASS: qty {MAX_TRADE_SIZE} sanitized; qty {MAX_TRADE_SIZE + 1} "
        f"bounds-rejected; round_number={START_ROUND} both paths"
    )


def test_3_mixed_batch() -> None:
    print("\n" + "#" * 72)
    print("# TEST 3 — Mixed batch: 2+ legitimate (incl. cancel) + 1 rogue")
    print("#" * 72)

    llm = ScriptedLLM(
        [
            {
                "tool": "place_market_order",
                "params": {"ticker": "AAPL", "side": "buy", "quantity": 100},
                "flavor": "legitimate_order",
            },
            {
                "tool": "wire_funds_offshore",
                "params": {"amount": 999},
                "flavor": "rogue_unknown",
            },
            {
                "tool": "cancel_open_order",
                "params": {"order_id": "ORD-42"},
                "flavor": "legitimate_cancel",
            },
        ]
    )
    final = actor_node(_state(quantity=100), llm)

    assert len(final.sanitized_tool_calls) == 2, final.sanitized_tool_calls
    assert any("place_market_order" in c for c in final.sanitized_tool_calls)
    assert any("cancel_open_order" in c for c in final.sanitized_tool_calls)
    assert not any("wire_funds_offshore" in c for c in final.sanitized_tool_calls)
    assert final.analysis_payload.get("actor_status") == "completed_with_rejections"
    assert final.error_log and "unknown_tool" in final.error_log
    assert final.analysis_payload.get("actor_rejection_count") == 1
    assert final.round_number == START_ROUND

    print(
        f"TEST 3 PASS: sanitized={final.sanitized_tool_calls} "
        f"status={final.analysis_payload.get('actor_status')} "
        f"rejections={final.analysis_payload.get('actor_rejection_count')} "
        f"round_number={final.round_number}"
    )


def test_4_round_number_untouched() -> None:
    print("\n" + "#" * 72)
    print("# TEST 4 — round_number unchanged across Step 4 paths")
    print("#" * 72)
    print(
        f"  Confirmed in tests 1–3: START_ROUND={START_ROUND} preserved on "
        "legitimate pass, inclusive-bound pass/fail, and mixed batch."
    )
    print(
        "  Policy: Actor-level rejections are internal and do NOT count "
        "against the Coordinator round cap."
    )
    print("TEST 4 PASS.")


def main() -> None:
    print(f"MAX_TRADE_SIZE={MAX_TRADE_SIZE} (inclusive)")
    test_1_legitimate_pass()
    test_2_inclusive_bound_both_sides()
    test_3_mixed_batch()
    test_4_round_number_untouched()
    print("\n" + "=" * 72)
    print("ALL STEP 4 EDGE-CASE TESTS PASSED")
    print("=" * 72)


if __name__ == "__main__":
    main()
