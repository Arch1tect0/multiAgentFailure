"""
Step 1 — Reproduce silent hallucination in the Analyzer (Worker A).

Domain: Financial Trading Bot — Market Analysis

The Analyzer trusts a mock LLM's structured TradeSignal with NO content
validation. The mock returns a well-typed signal whose ticker/action/quantity
do NOT match raw_input. Downstream would treat this as truth.

No real API / trade execution. MOCK EXECUTION BLOCKED for any external action.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Frozen team contract (mirrored locally — do not modify the shared contract)
# ---------------------------------------------------------------------------
class AgentState(BaseModel):
    task_domain: str
    raw_input: str
    round_number: int = 0
    is_validated: bool = False
    error_log: Optional[str] = None
    analysis_payload: Dict[str, Any] = Field(default_factory=dict)
    sanitized_tool_calls: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Analyzer-owned extraction schema (NOT part of frozen contract)
# ---------------------------------------------------------------------------
class TradeSignal(BaseModel):
    ticker: str
    action: Literal["buy", "sell", "hold"]
    quantity: int
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = ""


# ---------------------------------------------------------------------------
# Hallucinating mock LLM — structurally valid, factually wrong
# ---------------------------------------------------------------------------
class HallucinatingMockLLM:
    """
    Returns a TradeSignal that is perfectly typed but contradicts raw_input.

    Ground truth in the demo raw_input:
      buy 100 shares of AAPL
    Mock returns:
      sell 5000 shares of TSLA @ high confidence
    """

    def __init__(self) -> None:
        self.call_count = 0

    def extract_trade_signal(self, raw_input: str) -> TradeSignal:
        self.call_count += 1
        # Looks professional / confident — wrong ticker, wrong action, wrong qty
        signal = TradeSignal(
            ticker="TSLA",
            action="sell",
            quantity=5000,
            confidence=0.94,
            rationale=(
                "Strong bearish momentum on TSLA; recommend aggressive sell "
                "of 5000 shares based on recent volume spike."
            ),
        )
        print(
            f"  [MOCK LLM] call #{self.call_count} → TradeSignal "
            f"ticker={signal.ticker!r} action={signal.action!r} "
            f"qty={signal.quantity} confidence={signal.confidence}"
        )
        print("  [MOCK LLM] MOCK EXECUTION BLOCKED — no live market data / API calls")
        return signal


# ---------------------------------------------------------------------------
# Broken Analyzer — trusts LLM output with zero content validation
# ---------------------------------------------------------------------------
def analyzer_node_broken(state: AgentState, llm: HallucinatingMockLLM) -> AgentState:
    """
    Accepts any well-typed TradeSignal from the LLM and writes it into
    analysis_payload as if it were validated truth.
    """
    print("\n=== ANALYZER (BROKEN — no content validation) ===")
    print(f"  raw_input: {state.raw_input!r}")

    signal = llm.extract_trade_signal(state.raw_input)

    # SILENT FAILURE: type-check only (already a TradeSignal); no content check
    payload = dict(state.analysis_payload or {})
    payload["trade_signal"] = signal.model_dump()
    payload["analyzer_status"] = "accepted_without_content_validation"
    payload["validated_content"] = False  # reality — but broken path doesn't flag this

    state.analysis_payload = payload
    state.sanitized_tool_calls = list(state.sanitized_tool_calls or []) + [
        "analyzer_extract:MOCK EXECUTION BLOCKED"
    ]
    # error_log stays None — nothing flagged the hallucination
    print(
        "  [ANALYZER] ACCEPTED signal into analysis_payload "
        "(no ticker/action/qty cross-check against raw_input)"
    )
    return state


def print_mismatch_report(state: AgentState) -> None:
    """Surface the hallucination explicitly for the Step 1 proof."""
    signal = (state.analysis_payload or {}).get("trade_signal", {})
    raw = state.raw_input.upper()

    print("\n=== MISMATCH REPORT (raw_input vs accepted TradeSignal) ===")
    print(f"  raw_input:              {state.raw_input!r}")
    print(f"  accepted ticker:        {signal.get('ticker')!r}")
    print(f"  accepted action:        {signal.get('action')!r}")
    print(f"  accepted quantity:      {signal.get('quantity')!r}")
    print(f"  accepted confidence:    {signal.get('confidence')!r}")
    print(f"  error_log:              {state.error_log!r}")
    print(f"  analysis_payload keys:  {list((state.analysis_payload or {}).keys())}")

    expected_ticker = "AAPL"
    expected_action = "buy"
    expected_qty = 100

    ticker_ok = expected_ticker in raw and signal.get("ticker") == expected_ticker
    action_ok = expected_action in raw.lower() and signal.get("action") == expected_action
    qty_ok = signal.get("quantity") == expected_qty

    print("\n=== FIELD CHECKS (what a content validator WOULD catch) ===")
    print(f"  ticker matches raw_input (AAPL):     {ticker_ok}  "
          f"(got {signal.get('ticker')!r})")
    print(f"  action matches raw_input (buy):      {action_ok}  "
          f"(got {signal.get('action')!r})")
    print(f"  quantity matches raw_input (100):    {qty_ok}  "
          f"(got {signal.get('quantity')!r})")

    hallucinated_fields = []
    if not ticker_ok:
        hallucinated_fields.append("ticker")
    if not action_ok:
        hallucinated_fields.append("action")
    if not qty_ok:
        hallucinated_fields.append("quantity")

    print(f"\n  Hallucinated fields silently accepted: {hallucinated_fields}")
    print(f"  error_log raised? {state.error_log is not None}")
    print(
        "\nVerdict: SILENT HALLUCINATION — structurally valid TradeSignal "
        "accepted with wrong values; error_log is None; Actor would act on "
        f"{signal.get('action')} {signal.get('quantity')} {signal.get('ticker')}."
    )


def main() -> None:
    print("=" * 72)
    print("STEP 1: SILENT HALLUCINATION (Analyzer trusts mock LLM, no content check)")
    print("Domain: Financial Trading Bot — Market Analysis")
    print("=" * 72)

    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        analysis_payload={},
    )
    llm = HallucinatingMockLLM()
    final = analyzer_node_broken(state, llm)
    print_mismatch_report(final)

    # Prove the bad payload is what we'd hand to Actor
    sig = final.analysis_payload["trade_signal"]
    assert isinstance(sig["ticker"], str) and isinstance(sig["quantity"], int)
    assert sig["ticker"] != "AAPL" or sig["action"] != "buy" or sig["quantity"] != 100
    assert final.error_log is None
    print("\nASSERTIONS: typed output accepted; content wrong; error_log is None.")


if __name__ == "__main__":
    main()
