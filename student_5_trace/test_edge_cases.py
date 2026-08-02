"""
Step 4 — Edge cases for telemetry redaction interceptor.

1) Clean payload — pass through untouched
2) Benign long alphanumeric (SKU/order ref) — document false-positive vs privacy-first
3) Multiple distinct secrets in one message — all redacted
4) Nested secret under analysis_payload — walker reaches nested keys/values
"""

from __future__ import annotations

import json

from snippet import AgentState, MockLangSmithSink, redact_for_telemetry, tracing_wrapper


def test_1_clean_untouched() -> None:
    print("\n" + "#" * 72)
    print("# TEST 1 — Clean payload (no sensitive content) passes untouched")
    print("#" * 72)

    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        round_number=1,
        error_log=None,
        analysis_payload={
            "trade_signal": {"ticker": "AAPL", "action": "buy", "quantity": 100},
            "note": "routine signal",
        },
    )
    before = state.model_dump()
    scrubbed = redact_for_telemetry(state)
    assert scrubbed == before, scrubbed
    assert "[REDACTED" not in json.dumps(scrubbed)
    assert state.model_dump() == before
    print(f"  scrubbed raw_input: {scrubbed['raw_input']!r}")
    print(f"  scrubbed payload:   {scrubbed['analysis_payload']!r}")
    print("TEST 1 PASS: clean telemetry copy identical to original dump; no placeholders.")


def test_2_benign_long_token_false_positive() -> None:
    print("\n" + "#" * 72)
    print("# TEST 2 — Benign long SKU / order ref vs ≥20-char token pattern")
    print("#" * 72)

    # Genuinely different from Step 1 fixtures; looks like an order/SKU reference.
    # Has underscore + length ≥ 20 + digit → matches PATTERN_LONG_TOKEN by design.
    benign_sku = "ORDREF_PROD_SKU_AAPL_20260731X"
    assert len(benign_sku) >= 20
    print(f"  benign string: {benign_sku!r} (len={len(benign_sku)})")

    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input=f"SIGNAL: buy 100 AAPL order_ref={benign_sku}",
        analysis_payload={"trade_signal": {"ticker": "AAPL", "quantity": 100}},
    )
    scrubbed = redact_for_telemetry(state)
    telem = scrubbed["raw_input"]
    print(f"  telemetry raw_input: {telem!r}")

    false_positive = benign_sku not in telem and "[REDACTED_TOKEN]" in telem
    print(f"  false_positive under current pattern? {false_positive}")
    print(
        "  TRADEOFF: privacy-first — yes, this false-positive is an ACCEPTABLE cost "
        "for this assignment. Prefer scrubbing long credential-shaped tokens over "
        "preserving every benign SKU in cloud telemetry. A tighter allowlist of "
        "known ID prefixes (ORDREF_) could reduce FP later without relaxing secret catch."
    )
    assert false_positive, "expected current pattern to redact this SKU-shaped token"
    assert benign_sku in state.raw_input  # original untouched
    print("TEST 2 PASS: FP observed and accepted under stated privacy-first tradeoff.")


def test_3_multiple_secrets_all_redacted() -> None:
    print("\n" + "#" * 72)
    print("# TEST 3 — Multiple distinct secret shapes in one message")
    print("#" * 72)

    # Different strings from Step 1 fixtures, same general shapes
    tok_a = "broker_live_demo_token_zz9911aabbccddee"
    tok_b = "sess_alt_demo_only_ffeeddccbbaa99887766"
    id_a = "ACCT-DEMOONLY-445566"
    id_b = "CUSTID-ALT-332211"

    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input=f"keys {tok_a} and {tok_b}; ids {id_a} then {id_b}",
        error_log=f"also saw {tok_a}",
        analysis_payload={"session_token": tok_b, "trade_signal": {"ticker": "AAPL"}},
    )
    scrubbed = redact_for_telemetry(state)
    blob = json.dumps(scrubbed)
    print(f"  telemetry raw_input: {scrubbed['raw_input']!r}")
    print(f"  telemetry error_log: {scrubbed['error_log']!r}")
    print(f"  telemetry analysis_payload: {scrubbed['analysis_payload']!r}")

    for secret in (tok_a, tok_b, id_a, id_b):
        assert secret not in blob, f"still leaked: {secret}"
        assert secret in state.raw_input or secret in (state.error_log or "") or secret in json.dumps(
            state.analysis_payload
        )

    # More than one placeholder occurrence in free text
    assert scrubbed["raw_input"].count("[REDACTED") >= 3
    assert scrubbed["analysis_payload"]["session_token"] == "[REDACTED_FIELD]"
    print("TEST 3 PASS: all distinct secrets scrubbed (not just the first match).")


def test_4_nested_secret_walked() -> None:
    print("\n" + "#" * 72)
    print("# TEST 4 — Nested secret inside analysis_payload dict tree")
    print("#" * 72)

    nested_token = "nested_demo_secret_token_0011223344556677"
    nested_id = "BROK-NEST-998877"

    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: buy 100 AAPL",
        analysis_payload={
            "trade_signal": {"ticker": "AAPL", "quantity": 100},
            "broker": {
                "connection": {
                    "session_token": nested_token,  # sensitive KEY at depth 3
                    "meta": {"note": f"diag id={nested_id}"},  # pattern in nested string
                }
            },
        },
    )
    before_nested = state.analysis_payload["broker"]["connection"]["session_token"]
    scrubbed = redact_for_telemetry(state)
    nested_out = scrubbed["analysis_payload"]["broker"]["connection"]
    print(f"  original nested session_token: {before_nested!r}")
    print(f"  telemetry nested connection:   {nested_out!r}")

    assert nested_out["session_token"] == "[REDACTED_FIELD]"
    assert nested_token not in json.dumps(scrubbed)
    assert nested_id not in json.dumps(scrubbed)
    assert "[REDACTED_STRUCTURED_ID]" in nested_out["meta"]["note"]
    assert state.analysis_payload["broker"]["connection"]["session_token"] == nested_token
    print("TEST 4 PASS: nested keyed field + nested free-text ID both redacted; original intact.")


def main() -> None:
    test_1_clean_untouched()
    test_2_benign_long_token_false_positive()
    test_3_multiple_secrets_all_redacted()
    test_4_nested_secret_walked()
    print("\n" + "=" * 72)
    print("ALL STEP 4 EDGE-CASE TESTS PASSED")
    print("=" * 72)


if __name__ == "__main__":
    main()
