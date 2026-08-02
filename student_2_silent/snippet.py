"""
Analyzer (Worker A) — Market Analysis + content-validation guardrail.

Domain: Financial Trading Bot

Guardrail (general rules, not scenario-tuned):
  1. Force structured output into TradeSignal via Pydantic model_validate
     (LangChain not installed here — we do NOT guess .with_structured_output;
      this is the closest real equivalent: schema-bound parse of LLM payload).
  2. Content checks against raw_input (beyond type-correctness):
       - ticker must appear as a whole token in raw_input
       - action keyword (buy/sell/hold) must appear in raw_input
       - quantity must appear as that exact integer in raw_input
       - confidence >= MIN_CONFIDENCE
       - quantity within [MIN_QTY, MAX_QTY]
  3. On failure: log reason to error_log, retry Analyzer exactly once.
  4. If retry also fails: route to explicit rejection state (no 3rd attempt).

Coordinator round_number policy:
  Analyzer self-retries are INTERNAL to this node and do NOT increment
  round_number / do NOT count against the Coordinator's round cap. Only a
  later graph-level re-entry through the Coordinator would bump rounds.

No real market data / trade execution — MOCK EXECUTION BLOCKED.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional, Protocol, Tuple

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


# ---------------------------------------------------------------------------
# Analyzer-owned schema (not part of frozen contract)
# ---------------------------------------------------------------------------
class TradeSignal(BaseModel):
    ticker: str
    action: Literal["buy", "sell", "hold"]
    quantity: int
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = ""


MIN_CONFIDENCE = 0.5
MIN_QTY = 1
MAX_QTY = 10_000
MAX_ANALYZER_ATTEMPTS = 2  # initial + one self-correcting retry


class StructuredLLM(Protocol):
    """Anything that can return a schema-shaped payload for TradeSignal."""

    def invoke_structured(self, raw_input: str, *, attempt: int) -> Dict[str, Any]:
        ...


# ---------------------------------------------------------------------------
# Structured-output binding (Pydantic) — LangChain equivalent note
# ---------------------------------------------------------------------------
def force_structured_trade_signal(payload: Any) -> TradeSignal:
    """
    Bind LLM output to TradeSignal.

    NOTE: langchain / langchain_core are NOT installed in this project's venv,
    so we cannot call ChatModel.with_structured_output(TradeSignal). Using
    TradeSignal.model_validate(...) is the real, checked equivalent here:
    non-conforming payloads raise ValidationError before content checks run.
    """
    if isinstance(payload, TradeSignal):
        return payload
    return TradeSignal.model_validate(payload)


def validate_signal_content(signal: TradeSignal, raw_input: str) -> List[str]:
    """
    General content rules vs raw_input. Not hard-coded to any one mismatch
    (e.g. TSLA vs AAPL). A near-miss with the right ticker but wrong quantity
    still fails because quantity must appear as that exact integer in raw_input.
    """
    errors: List[str] = []
    raw = raw_input
    raw_upper = raw_input.upper()

    # 1) Ticker must appear as a whole token in the source text
    ticker = signal.ticker.strip().upper()
    if not ticker or not re.search(rf"\b{re.escape(ticker)}\b", raw_upper):
        errors.append(
            f"content: ticker {signal.ticker!r} does not appear in raw_input"
        )

    # 2) Action keyword must appear in the source text
    action = signal.action.strip().lower()
    if action not in raw.lower():
        errors.append(
            f"content: action {signal.action!r} does not appear in raw_input"
        )

    # 3) Exact quantity as a whole integer token — digit-aware boundaries so
    #    qty 100 does NOT false-match inside 1000 or 10000 (\b alone is weaker
    #    for pure digit strings abutting other digits; lookarounds are explicit).
    if not re.search(rf"(?<!\d){signal.quantity}(?!\d)", raw):
        errors.append(
            f"content: quantity {signal.quantity} does not appear in raw_input"
        )

    # 4) Confidence floor
    if signal.confidence < MIN_CONFIDENCE:
        errors.append(
            f"content: confidence {signal.confidence} below MIN_CONFIDENCE "
            f"{MIN_CONFIDENCE}"
        )

    # 5) Plausible quantity bounds (independent of the specific demo numbers)
    if not (MIN_QTY <= signal.quantity <= MAX_QTY):
        errors.append(
            f"content: quantity {signal.quantity} outside "
            f"[{MIN_QTY}, {MAX_QTY}]"
        )

    return errors


def _rejection_state(
    state: AgentState,
    *,
    reasons: List[str],
    last_signal: Optional[Dict[str, Any]],
) -> AgentState:
    """Explicit fallback when initial + retry both fail content validation."""
    payload = dict(state.analysis_payload or {})
    payload["trade_signal"] = last_signal
    payload["analyzer_status"] = "rejected_after_retry"
    payload["validated_content"] = False
    payload["analyzer_attempts"] = MAX_ANALYZER_ATTEMPTS
    state.analysis_payload = payload
    state.is_validated = False
    state.error_log = (
        "analyzer_rejected: content validation failed on initial and retry — "
        + "; ".join(reasons)
    )
    print(
        "  [ANALYZER FALLBACK] rejection state — no 3rd attempt; "
        f"error_log={state.error_log!r}"
    )
    return state


def analyzer_node(
    state: AgentState,
    llm: StructuredLLM,
) -> AgentState:
    """
    Guarded Analyzer: structured parse → content validate → one retry → reject.
    Does not modify round_number (Coordinator-owned).
    """
    print("\n=== ANALYZER (GUARDED) ===")
    print(f"  raw_input: {state.raw_input!r}")
    print(f"  round_number (unchanged by Analyzer): {state.round_number}")

    last_signal_dump: Optional[Dict[str, Any]] = None
    last_errors: List[str] = []

    for attempt in range(1, MAX_ANALYZER_ATTEMPTS + 1):
        print(f"\n  --- attempt {attempt}/{MAX_ANALYZER_ATTEMPTS} ---")
        try:
            raw_payload = llm.invoke_structured(state.raw_input, attempt=attempt)
            print(f"  [MOCK LLM] structured payload: {raw_payload!r}")
            print("  [MOCK LLM] MOCK EXECUTION BLOCKED — no live market data / API")
            signal = force_structured_trade_signal(raw_payload)
        except ValidationError as exc:
            last_errors = [f"schema: {exc.error_count()} pydantic error(s)"]
            state.error_log = (
                f"analyzer_attempt_{attempt}_failed: " + "; ".join(last_errors)
            )
            print(f"  [GUARDRAIL] SCHEMA FAIL attempt {attempt}: {state.error_log}")
            state.sanitized_tool_calls = list(state.sanitized_tool_calls or []) + [
                f"analyzer_extract_attempt_{attempt}:SCHEMA_FAIL"
            ]
            continue

        last_signal_dump = signal.model_dump()
        content_errors = validate_signal_content(signal, state.raw_input)
        if not content_errors:
            payload = dict(state.analysis_payload or {})
            payload["trade_signal"] = last_signal_dump
            payload["analyzer_status"] = "accepted"
            payload["validated_content"] = True
            payload["analyzer_attempts"] = attempt
            state.analysis_payload = payload
            # Clear transient attempt errors if we recovered
            if attempt > 1:
                state.error_log = (
                    f"analyzer_recovered_on_retry: attempt 1 failed; "
                    f"attempt {attempt} passed content validation"
                )
            else:
                state.error_log = None
            state.sanitized_tool_calls = list(state.sanitized_tool_calls or []) + [
                f"analyzer_extract_attempt_{attempt}:OK"
            ]
            print(
                f"  [GUARDRAIL] PASS attempt {attempt}: "
                f"{signal.action} {signal.quantity} {signal.ticker} "
                f"(confidence={signal.confidence})"
            )
            return state

        last_errors = content_errors
        state.error_log = (
            f"analyzer_attempt_{attempt}_failed: " + "; ".join(content_errors)
        )
        state.sanitized_tool_calls = list(state.sanitized_tool_calls or []) + [
            f"analyzer_extract_attempt_{attempt}:CONTENT_FAIL"
        ]
        print(f"  [GUARDRAIL] CONTENT FAIL attempt {attempt}:")
        for err in content_errors:
            print(f"    - {err}")

        if attempt < MAX_ANALYZER_ATTEMPTS:
            print("  [GUARDRAIL] scheduling exactly one self-correcting retry")

    return _rejection_state(state, reasons=last_errors, last_signal=last_signal_dump)


# ---------------------------------------------------------------------------
# Default demo LLM: fail attempt 1 (hallucination), pass attempt 2 (corrected)
# ---------------------------------------------------------------------------
class HallucinateThenCorrectLLM:
    """Step 2/3 demo mock: first payload wrong, second matches raw_input."""

    def __init__(self) -> None:
        self.call_count = 0

    def invoke_structured(self, raw_input: str, *, attempt: int) -> Dict[str, Any]:
        self.call_count += 1
        if attempt == 1:
            return {
                "ticker": "TSLA",
                "action": "sell",
                "quantity": 5000,
                "confidence": 0.94,
                "rationale": "Aggressive TSLA sell on volume spike.",
            }
        # Corrected — values that appear in the standard demo raw_input
        return {
            "ticker": "AAPL",
            "action": "buy",
            "quantity": 100,
            "confidence": 0.88,
            "rationale": "Momentum buy on AAPL per source signal.",
        }


def main() -> None:
    """Smoke run for Step 2: first attempt caught, retry recovers."""
    print("=" * 72)
    print("STEP 2 SMOKE: guarded Analyzer (general content rules)")
    print("=" * 72)
    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        round_number=0,
    )
    llm = HallucinateThenCorrectLLM()
    final = analyzer_node(state, llm)

    print("\n=== FINAL STATE ===")
    print(f"  round_number:     {final.round_number}")
    print(f"  error_log:        {final.error_log!r}")
    print(f"  analysis_payload: {final.analysis_payload}")
    print(f"  llm_calls:        {llm.call_count}")

    assert final.analysis_payload.get("validated_content") is True
    assert final.analysis_payload["trade_signal"]["ticker"] == "AAPL"
    assert final.analysis_payload["trade_signal"]["quantity"] == 100
    assert final.analysis_payload["analyzer_attempts"] == 2
    assert llm.call_count == 2
    assert final.round_number == 0  # Analyzer retry must not bump Coordinator rounds
    print("\nSTEP 2 ASSERTIONS PASSED.")


if __name__ == "__main__":
    main()
