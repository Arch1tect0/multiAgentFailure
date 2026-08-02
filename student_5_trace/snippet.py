"""
Tracing/Privacy redaction interceptor (Student 5).

Domain: Financial Trading Bot — cross-cutting telemetry scrubber

- Operates on a DEEP COPY of state destined for telemetry only.
- Real AgentState used by the graph must remain unchanged.
- Keyed redaction: known sensitive field names → placeholder regardless of value.
- Pattern redaction: general shapes in free text (not fixture-specific literals):
    * long alphanumeric/underscore tokens (credential-like)
    * hyphenated structured IDs (ACCT-… / CUSTID-… style)

Tradeoff (stated explicitly): patterns prioritize catching real leaks over
zero false positives. Long benign IDs may get redacted (acceptable for this
assignment's privacy-first guidance). Patterns are shape-based, not tuned to
the three Step 1 fixture strings.

No real LangSmith / network calls.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any, Dict, List, Optional, Tuple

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


# Field names that are always scrubbed when seen as dict keys (any nesting).
SENSITIVE_KEYS = {
    "api_key",
    "apikey",
    "brokerage_api_key",
    "session_token",
    "access_token",
    "refresh_token",
    "password",
    "secret",
    "account_number",
    "account_id",
    "ssn",
    "customer_name",
}

# Contract / domain fields that are never free-text secret carriers — skip
# shape regex here so labels like financial_trading_bot are not over-redacted.
# LIMITED TO FIXED CONTRACT FIELDS (e.g. task_domain) — never free-text fields
# like raw_input/error_log/analysis_payload strings, or this skip-list becomes a bypass.
PATTERN_SKIP_KEYS = {
    "task_domain",
}

# Shape-based patterns — NOT anchored to Step 1 fixture literals.
# 1) Long mixed alphanumeric/underscore tokens (e.g. sess_…, BROKER_…_hex)
#    Require length >= 20 and at least one digit OR underscore to reduce
#    redacting ordinary English words.
PATTERN_LONG_TOKEN = re.compile(
    r"\b(?=[A-Za-z0-9_]*[_0-9])[A-Za-z][A-Za-z0-9_]{19,}\b"
)
# 2) Hyphenated structured IDs: PREFIX-SEGMENT(-SEGMENT)* 
PATTERN_HYPHEN_ID = re.compile(
    r"\b[A-Z]{2,12}(?:-[A-Z0-9]{2,}){1,}\b"
)

PATTERN_RULES: List[Tuple[re.Pattern[str], str]] = [
    (PATTERN_LONG_TOKEN, "[REDACTED_TOKEN]"),
    (PATTERN_HYPHEN_ID, "[REDACTED_STRUCTURED_ID]"),
]


class MockLangSmithSink:
    def __init__(self) -> None:
        self.records: List[Dict[str, Any]] = []

    def emit(self, event_name: str, payload: Dict[str, Any]) -> None:
        print(f"  [MOCK LANGSMITH] emit event={event_name!r} (no real telemetry call)")
        self.records.append({"event": event_name, "payload": payload})


def _redact_string(text: str) -> str:
    out = text
    for pattern, placeholder in PATTERN_RULES:
        out = pattern.sub(placeholder, out)
    return out


def _redact_value(value: Any, *, key_hint: Optional[str] = None) -> Any:
    if key_hint is not None and key_hint.lower() in SENSITIVE_KEYS:
        return "[REDACTED_FIELD]"

    if isinstance(value, dict):
        return {
            k: (
                "[REDACTED_FIELD]"
                if k.lower() in SENSITIVE_KEYS
                else _redact_value(v, key_hint=k)
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(v) for v in value]
    if isinstance(value, str):
        if key_hint is not None and key_hint.lower() in PATTERN_SKIP_KEYS:
            return value
        return _redact_string(value)
    return value


def redact_for_telemetry(state: AgentState) -> Dict[str, Any]:
    """
    Central State Redaction Interceptor.
    Returns a scrubbed deep copy as a plain dict for the telemetry sink.
    """
    raw = state.model_dump()
    # Deep copy so sink mutations cannot alias back into graph state
    payload = copy.deepcopy(raw)
    return _redact_value(payload)


def tracing_wrapper(
    sink: MockLangSmithSink,
    event_name: str,
    state: AgentState,
) -> AgentState:
    """
    Drop-in wrapper: emit scrubbed COPY to telemetry; return original state
    unchanged for the rest of the graph.
    """
    print(f"\n=== TRACE WRAPPER (GUARDED) event={event_name!r} ===")
    scrubbed = redact_for_telemetry(state)
    sink.emit(event_name, scrubbed)
    return state


def main() -> None:
    print("=" * 72)
    print("STEP 2: Redaction interceptor — keyed + shape regex; copy-only scrub")
    print("=" * 72)

    # Same fabricated leak shapes as Step 1 (patterns must generalize beyond these)
    fake_api = "BROKER_TESTKEY_NOTREAL_9f3a2c1b0e8d"
    fake_acct = "ACCT-00000000001999"
    fake_sess = "sess_test_only_aabbccddeeff00112233"
    fake_name = "TestCustomer_JaneQ_NOTREAL"
    fake_cust = "CUSTID-TEST-778899"

    sink = MockLangSmithSink()
    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input=f"SIGNAL: buy 100 AAPL api_key={fake_api} account={fake_acct}",
        round_number=1,
        error_log=f"hold for customer {fake_name} acct={fake_cust}",
        analysis_payload={
            "trade_signal": {"ticker": "AAPL", "quantity": 100},
            "brokerage_api_key": fake_sess,
            "session_token": fake_sess,
        },
    )

    before = state.model_dump()
    print("\n--- ORIGINAL AgentState BEFORE wrapper ---")
    print(f"  raw_input:     {state.raw_input!r}")
    print(f"  error_log:     {state.error_log!r}")
    print(f"  analysis_payload: {state.analysis_payload!r}")

    tracing_wrapper(sink, "node.demo.after", state)

    after = state.model_dump()
    print("\n--- ORIGINAL AgentState AFTER wrapper ---")
    print(f"  raw_input:     {state.raw_input!r}")
    print(f"  error_log:     {state.error_log!r}")
    print(f"  analysis_payload: {state.analysis_payload!r}")

    assert before == after, "original AgentState mutated — redaction must be copy-only"
    assert json.dumps(before, sort_keys=True) == json.dumps(after, sort_keys=True)
    print("\n  [ASSERT] original AgentState dump UNCHANGED (before == after)")

    telem = sink.records[0]["payload"]
    telem_blob = json.dumps(telem)
    print("\n--- TELEMETRY COPY (scrubbed) ---")
    print(f"  raw_input:     {telem.get('raw_input')!r}")
    print(f"  error_log:     {telem.get('error_log')!r}")
    print(f"  analysis_payload: {telem.get('analysis_payload')!r}")

    for secret in (fake_api, fake_acct, fake_sess, fake_name, fake_cust):
        assert secret not in telem_blob, f"leak still in telemetry: {secret}"
        assert secret in json.dumps(before), f"original should still hold {secret}"

    assert "[REDACTED" in telem_blob
    # Keyed fields fully replaced
    assert telem["analysis_payload"]["brokerage_api_key"] == "[REDACTED_FIELD]"
    assert telem["analysis_payload"]["session_token"] == "[REDACTED_FIELD]"

    print("\nSTEP 2 ASSERTIONS PASSED: telemetry scrubbed; original untouched.")


if __name__ == "__main__":
    main()
