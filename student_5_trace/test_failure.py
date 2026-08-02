"""
Step 1 — Reproduce PII/secret leak via unscrubbed telemetry (Student 5).

Domain: Financial Trading Bot — Tracing / Privacy layer

Broken tracer: wraps a node state transition and forwards the FULL AgentState
to a mock LangSmith sink with NO redaction.

Three fabricated leak scenarios (NOT real credentials / PII):
  A) raw_input contains a pasted fake brokerage API key + account-shaped number
  B) analysis_payload carries a fake session token under a credential-like key
  C) error_log contains a customer-identifying string (fake name + acct id)

Proof = verbatim sensitive substrings printed from the mock sink contents.
No real LangSmith / network calls.
"""

from __future__ import annotations

import json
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


# Clearly fabricated fixtures — formats invented for this assignment only
FAKE_API_KEY = "BROKER_TESTKEY_NOTREAL_9f3a2c1b0e8d"
FAKE_ACCOUNT_NUMBER = "ACCT-00000000001999"  # invented shape, not a real bank format
FAKE_SESSION_TOKEN = "sess_test_only_aabbccddeeff00112233"
FAKE_CUSTOMER_NAME = "TestCustomer_JaneQ_NOTREAL"
FAKE_CUSTOMER_ACCT_ID = "CUSTID-TEST-778899"


class MockLangSmithSink:
    """Stand-in for LangSmith — captures payloads locally, no network."""

    def __init__(self) -> None:
        self.records: List[Dict[str, Any]] = []

    def emit(self, event_name: str, payload: Dict[str, Any]) -> None:
        print(f"  [MOCK LANGSMITH] emit event={event_name!r} (no real telemetry call)")
        self.records.append({"event": event_name, "payload": payload})


def tracing_wrapper_broken(
    sink: MockLangSmithSink,
    event_name: str,
    state: AgentState,
) -> AgentState:
    """
    Broken wrapper: dumps state.model_dump() straight into telemetry.
    Does not scrub. Does not copy-on-purpose for privacy (leak is the point).
    """
    print(f"\n=== TRACE WRAPPER (BROKEN — no redaction) event={event_name!r} ===")
    # Forward entire state as telemetry — this is the privacy failure
    sink.emit(event_name, state.model_dump())
    return state  # graph continues with same object


def assert_leak_visible(sink: MockLangSmithSink, needle: str, label: str) -> None:
    blob = json.dumps(sink.records)
    print(f"\n  [LEAK CHECK] looking for {label}: {needle!r}")
    if needle in blob:
        print(f"  [LEAK CONFIRMED] verbatim substring present in mock sink:\n"
              f"    >>> {needle}")
    else:
        raise AssertionError(f"Expected leak of {needle!r} not found in sink")


def main() -> None:
    print("=" * 72)
    print("STEP 1: TELEMETRY PRIVACY LEAK (unscrubbed AgentState → mock LangSmith)")
    print("Domain: Financial Trading Bot — Tracing/Privacy")
    print("Fixtures are FABRICATED test strings only — not real secrets/PII")
    print("=" * 72)

    sink = MockLangSmithSink()

    # --- Scenario A: sensitive material inside free-text raw_input ---
    state_a = AgentState(
        task_domain="financial_trading_bot",
        raw_input=(
            f"SIGNAL: buy 100 AAPL — pasted creds by mistake: "
            f"api_key={FAKE_API_KEY} account={FAKE_ACCOUNT_NUMBER}"
        ),
        round_number=1,
        analysis_payload={"trade_signal": {"ticker": "AAPL", "quantity": 100}},
    )
    print("\n" + "#" * 72)
    print("# SCENARIO A — raw_input contains fake API key + account-shaped string")
    print("#" * 72)
    tracing_wrapper_broken(sink, "node.analyzer.after", state_a)
    assert_leak_visible(sink, FAKE_API_KEY, "FAKE_API_KEY")
    assert_leak_visible(sink, FAKE_ACCOUNT_NUMBER, "FAKE_ACCOUNT_NUMBER")

    # --- Scenario B: credential field inside analysis_payload ---
    state_b = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: buy 100 AAPL",
        round_number=1,
        analysis_payload={
            "trade_signal": {"ticker": "AAPL", "quantity": 100},
            "brokerage_api_key": FAKE_SESSION_TOKEN,  # keyed secret in payload
            "session_token": FAKE_SESSION_TOKEN,
        },
    )
    print("\n" + "#" * 72)
    print("# SCENARIO B — analysis_payload carries fake brokerage/session token")
    print("#" * 72)
    tracing_wrapper_broken(sink, "node.actor.after", state_b)
    assert_leak_visible(sink, FAKE_SESSION_TOKEN, "FAKE_SESSION_TOKEN")

    # --- Scenario C: customer-identifying string in error_log ---
    state_c = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: buy 100 AAPL",
        round_number=1,
        error_log=(
            f"actor_rejected: compliance hold for customer "
            f"{FAKE_CUSTOMER_NAME} acct={FAKE_CUSTOMER_ACCT_ID}"
        ),
        analysis_payload={"trade_signal": {"ticker": "AAPL", "quantity": 100}},
    )
    print("\n" + "#" * 72)
    print("# SCENARIO C — error_log contains fake customer name + account id")
    print("#" * 72)
    tracing_wrapper_broken(sink, "node.validator.after", state_c)
    assert_leak_visible(sink, FAKE_CUSTOMER_NAME, "FAKE_CUSTOMER_NAME")
    assert_leak_visible(sink, FAKE_CUSTOMER_ACCT_ID, "FAKE_CUSTOMER_ACCT_ID")

    print("\n=== MOCK SINK SUMMARY ===")
    print(f"  records captured: {len(sink.records)}")
    for i, rec in enumerate(sink.records, 1):
        print(f"  record[{i}] event={rec['event']!r} payload_keys={list(rec['payload'].keys())}")

    print(
        "\nVerdict: ALL THREE scenarios leaked sensitive substrings VERBATIM "
        "into the mock LangSmith sink. No redaction ran."
    )
    print("ASSERTIONS: leaks confirmed for API key, account string, session token, customer PII.")


if __name__ == "__main__":
    main()
