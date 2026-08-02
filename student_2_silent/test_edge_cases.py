"""
Step 4 — Edge cases for Analyzer content-validation guardrail.

1) First attempt already correct → no wasted retry
2) Near-miss: correct ticker+action, wrong quantity → caught; retry recovers
3) Both attempts wrong → reject on 2nd failure, no 3rd attempt, no hang
4) round_number untouched across all of the above
"""

from __future__ import annotations

from typing import Any, Dict, List

from snippet import (
    AgentState,
    TradeSignal,
    analyzer_node,
    validate_signal_content,
)


RAW = "SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid"
START_ROUND = 3  # non-zero so we can prove Analyzer never mutates it


def _fresh(round_number: int = START_ROUND) -> AgentState:
    return AgentState(
        task_domain="financial_trading_bot",
        raw_input=RAW,
        round_number=round_number,
        analysis_payload={},
    )


class ScriptedLLM:
    """Returns a fixed list of structured payloads by attempt index (1-based)."""

    def __init__(self, payloads: List[Dict[str, Any]]) -> None:
        self.payloads = payloads
        self.call_count = 0
        self.attempts_seen: List[int] = []

    def invoke_structured(self, raw_input: str, *, attempt: int) -> Dict[str, Any]:
        self.call_count += 1
        self.attempts_seen.append(attempt)
        idx = attempt - 1
        if idx >= len(self.payloads):
            raise RuntimeError(
                f"LLM called attempt={attempt} but only {len(self.payloads)} "
                "payloads scripted — would be an illegal 3rd+ attempt"
            )
        return self.payloads[idx]


CORRECT = {
    "ticker": "AAPL",
    "action": "buy",
    "quantity": 100,
    "confidence": 0.9,
    "rationale": "Matches source signal.",
}
NEAR_MISS_QTY = {
    "ticker": "AAPL",
    "action": "buy",
    "quantity": 1000,  # appears as substring of nothing in RAW; RAW has 100 only
    "confidence": 0.9,
    "rationale": "Near-miss: right name/side, wrong size.",
}
WRONG = {
    "ticker": "TSLA",
    "action": "sell",
    "quantity": 5000,
    "confidence": 0.94,
    "rationale": "Full hallucination.",
}


def test_quantity_whole_token_not_substring() -> None:
    print("\n" + "#" * 72)
    print("# PRECHECK — quantity whole-token (100 must not match inside 1000/10000)")
    print("#" * 72)

    # Signal claims qty=100; raw only contains 1000 / 10000 → must FAIL
    sig_100 = TradeSignal(
        ticker="AAPL", action="buy", quantity=100, confidence=0.9
    )
    errs_1000 = validate_signal_content(sig_100, "buy AAPL 1000 shares")
    errs_10000 = validate_signal_content(sig_100, "buy AAPL 10000 shares")
    errs_exact = validate_signal_content(sig_100, "buy AAPL 100 shares")

    print(f"  qty=100 vs raw '...1000...':  errors={errs_1000}")
    print(f"  qty=100 vs raw '...10000...': errors={errs_10000}")
    print(f"  qty=100 vs raw '...100...':   errors={errs_exact}")

    assert any("quantity 100" in e for e in errs_1000), "100 must NOT match inside 1000"
    assert any("quantity 100" in e for e in errs_10000), "100 must NOT match inside 10000"
    assert not any("quantity 100" in e for e in errs_exact), "100 must match standalone 100"
    print("PRECHECK PASS: digit-boundary whole-token quantity matching confirmed.")


def test_1_first_attempt_correct() -> None:
    print("\n" + "#" * 72)
    print("# TEST 1 — First attempt already correct (no wasted retry)")
    print("#" * 72)

    llm = ScriptedLLM([CORRECT])  # only one payload; 2nd call would explode
    state = _fresh()
    final = analyzer_node(state, llm)

    assert llm.call_count == 1, f"expected 1 call, got {llm.call_count}"
    assert final.analysis_payload.get("analyzer_attempts") == 1
    assert final.analysis_payload.get("validated_content") is True
    assert final.analysis_payload["trade_signal"]["quantity"] == 100
    assert final.error_log is None
    assert final.round_number == START_ROUND
    print(
        f"TEST 1 PASS: calls={llm.call_count} attempts="
        f"{final.analysis_payload.get('analyzer_attempts')} "
        f"round_number={final.round_number} (unchanged from {START_ROUND})"
    )


def test_2_near_miss_qty_then_recover() -> None:
    print("\n" + "#" * 72)
    print("# TEST 2 — Near-miss (AAPL buy, qty 1000) then correct retry")
    print("#" * 72)

    llm = ScriptedLLM([NEAR_MISS_QTY, CORRECT])
    state = _fresh()
    final = analyzer_node(state, llm)

    assert llm.call_count == 2
    assert final.analysis_payload.get("analyzer_attempts") == 2
    assert final.analysis_payload.get("validated_content") is True
    assert final.analysis_payload["trade_signal"]["ticker"] == "AAPL"
    assert final.analysis_payload["trade_signal"]["action"] == "buy"
    assert final.analysis_payload["trade_signal"]["quantity"] == 100
    assert final.error_log is not None and "recovered_on_retry" in final.error_log
    assert final.round_number == START_ROUND
    print(
        f"TEST 2 PASS: near-miss caught; recovered on retry; "
        f"calls={llm.call_count} round_number={final.round_number}"
    )


def test_3_both_wrong_reject_no_third() -> None:
    print("\n" + "#" * 72)
    print("# TEST 3 — Both attempts wrong → reject, no 3rd attempt, no hang")
    print("#" * 72)

    # Second payload is also a near-miss / wrong — still fails content rules
    still_wrong = {
        "ticker": "AAPL",
        "action": "buy",
        "quantity": 9999,  # not in RAW
        "confidence": 0.9,
        "rationale": "Still wrong qty on retry.",
    }
    llm = ScriptedLLM([WRONG, still_wrong])  # only 2; 3rd would raise
    state = _fresh()
    final = analyzer_node(state, llm)

    assert llm.call_count == 2, f"must not call a 3rd time, got {llm.call_count}"
    assert llm.attempts_seen == [1, 2]
    assert final.analysis_payload.get("analyzer_status") == "rejected_after_retry"
    assert final.analysis_payload.get("validated_content") is False
    assert final.analysis_payload.get("analyzer_attempts") == 2
    assert final.error_log is not None and "analyzer_rejected" in final.error_log
    assert final.round_number == START_ROUND
    print(
        f"TEST 3 PASS: rejected after 2 failures; calls={llm.call_count}; "
        f"status={final.analysis_payload.get('analyzer_status')}; "
        f"round_number={final.round_number}"
    )


def test_4_round_number_untouched_summary() -> None:
    print("\n" + "#" * 72)
    print("# TEST 4 — round_number untouched across all edge-case paths")
    print("#" * 72)
    print(
        f"  Confirmed in tests 1–3: START_ROUND={START_ROUND} preserved on "
        "pass-first, near-miss-recover, and double-fail-reject paths."
    )
    print(
        "  Policy: Analyzer self-retries are internal and do NOT count "
        "against the Coordinator round cap."
    )
    print("TEST 4 PASS (cross-cutting assertion held in tests 1–3).")


def main() -> None:
    test_quantity_whole_token_not_substring()
    test_1_first_attempt_correct()
    test_2_near_miss_qty_then_recover()
    test_3_both_wrong_reject_no_third()
    test_4_round_number_untouched_summary()
    print("\n" + "=" * 72)
    print("ALL STEP 4 EDGE-CASE TESTS PASSED")
    print("=" * 72)


if __name__ == "__main__":
    main()
