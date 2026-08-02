"""
Step 4 — Edge cases for Context / Token Management (Student 6).

  python test_edge_cases.py

(1) Never crosses TOKEN_THRESHOLD across 5 rounds → no summarize/prune.
(2) Policy evidence from Step 3-style over-threshold run (r3 fire, r4 skip, r5 fire).
(3) AgentState before/after: manage_context never mutates contract fields;
    full-run preserved-field dump + per-call Case-C equality.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from snippet import (
    TOKEN_THRESHOLD,
    AgentState,
    HistoryMessage,
    count_mock_summaries,
    count_tool_prune_markers,
    estimate_tokens,
    manage_context,
)

MAX_ROUNDS = 5


def _small_tool_output(round_number: int) -> str:
    """Tiny residue — keeps a full 5-round run under TOKEN_THRESHOLD=160."""
    return f"TOOL_OUTPUT round={round_number} quote=AAPL mid=100.00 ok"


def _append_small(history: List[HistoryMessage], round_number: int, raw_input: str) -> None:
    history.append(
        {
            "role": "user",
            "kind": "chat",
            "content": f"round {round_number} continue AAPL {raw_input[:20]}",
        }
    )
    history.append(
        {
            "role": "assistant",
            "kind": "chat",
            "content": f"round {round_number} planning light quote check",
        }
    )
    history.append(
        {
            "role": "tool",
            "kind": "tool_output",
            "content": _small_tool_output(round_number),
        }
    )


def _bulky_tool_output(round_number: int) -> str:
    levels = " ".join(
        f"bid{i}={100.0 - i * 0.05:.2f}x{10 + i} ask{i}={100.0 + i * 0.05:.2f}x{10 + i}"
        for i in range(1, 25)
    )
    return (
        f"TOOL_OUTPUT round={round_number} order_book_snapshot_AAPL "
        f"depth_levels={levels} mid=100.00 spread_bps=5 "
        f"volume_proxy={1000 * round_number} stale_ms=12"
    )


def _append_bulky(history: List[HistoryMessage], round_number: int, raw_input: str) -> None:
    history.append(
        {
            "role": "user",
            "kind": "chat",
            "content": (
                f"round {round_number} continue market analysis for AAPL buy proposal "
                f"from raw_input={raw_input[:48]}"
            ),
        }
    )
    history.append(
        {
            "role": "assistant",
            "kind": "chat",
            "content": f"round {round_number} planning tool calls for quote refresh and sizing",
        }
    )
    history.append(
        {
            "role": "tool",
            "kind": "tool_output",
            "content": _bulky_tool_output(round_number),
        }
    )


def _seed_state(**overrides: Any) -> AgentState:
    base = dict(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        round_number=0,
        is_validated=False,
        error_log="prior soft warning: size check deferred",
        analysis_payload={"ticker": "AAPL", "action": "buy", "qty": 100, "conf": 0.81},
        sanitized_tool_calls=["get_quote:AAPL", "check_size:100"],
    )
    base.update(overrides)
    return AgentState(**base)


def edge_never_crosses() -> None:
    print("=" * 72)
    print("EDGE (1): never crosses TOKEN_THRESHOLD — no unnecessary reduction")
    print(f"TOKEN_THRESHOLD={TOKEN_THRESHOLD} | small per-round messages")
    print("=" * 72)

    state = _seed_state()
    history: List[HistoryMessage] = [
        {
            "role": "system",
            "kind": "chat",
            "content": "You are the Financial Trading Bot orchestrator helper.",
        }
    ]
    history_start = copy.deepcopy(history)

    print(
        f"\n{'enter_r':>7}  {'phase':>10}  {'tokens':>7}  {'trig':>5}  "
        f"{'sums':>4}  {'pmrk':>4}  {'tools':>5}"
    )
    print("-" * 56)

    any_trigger = False
    peak = estimate_tokens(history)
    print(
        f"{0:>7}  {'init':>10}  {peak:>7}  {'False':>5}  "
        f"{0:>4}  {0:>4}  {0:>5}"
    )

    for _ in range(MAX_ROUNDS):
        enter_r = state.round_number + 1
        before_hist_id = id(history)
        history, state, meta = manage_context(history, state)
        tokens = estimate_tokens(history)
        peak = max(peak, tokens)
        if meta["triggered"]:
            any_trigger = True
        # Under threshold → same history object, no markers introduced.
        assert meta["triggered"] is False
        assert history is not None and id(history) == before_hist_id
        assert count_mock_summaries(history) == 0
        assert count_tool_prune_markers(history) == 0
        print(
            f"{enter_r:>7}  {'after_mgr':>10}  {tokens:>7}  {str(meta['triggered']):>5}  "
            f"{count_mock_summaries(history):>4}  {count_tool_prune_markers(history):>4}  "
            f"{sum(1 for m in history if m['kind'] == 'tool_output'):>5}"
        )

        state.round_number += 1
        _append_small(history, state.round_number, state.raw_input)
        tokens = estimate_tokens(history)
        peak = max(peak, tokens)
        print(
            f"{enter_r:>7}  {'after_app':>10}  {tokens:>7}  {'False':>5}  "
            f"{count_mock_summaries(history):>4}  {count_tool_prune_markers(history):>4}  "
            f"{sum(1 for m in history if m['kind'] == 'tool_output'):>5}"
        )

    print("\n=== EDGE (1) REPORT ===")
    print(f"  peak tokens:              {peak}")
    print(f"  final tokens:             {estimate_tokens(history)}")
    print(f"  any trigger:              {any_trigger}")
    print(f"  mock summaries:           {count_mock_summaries(history)}")
    print(f"  prune markers:            {count_tool_prune_markers(history)}")
    print(f"  tool_output msgs kept:    {sum(1 for m in history if m['kind'] == 'tool_output')}")
    assert peak <= TOKEN_THRESHOLD, peak
    assert any_trigger is False
    assert count_mock_summaries(history) == 0
    assert count_tool_prune_markers(history) == 0
    # History grew by appends only — still has original system + 5*3 msgs.
    assert len(history) == len(history_start) + MAX_ROUNDS * 3
    print(
        "ASSERTIONS: stayed <= threshold all 5 rounds; zero summaries/prunes; "
        "no context burned for free."
    )


def edge_policy_evidence() -> None:
    """
    Re-run the bulky Step-3 loop and state the actual policy from numbers + code.

    Implementation (snippet.manage_context): every round, compare current estimate
    to TOKEN_THRESHOLD; reduce iff currently over. No latch that forces prune
    every subsequent round after first trigger. No separate edge-detect flag —
    but because a successful reduce brings tokens back under the line, fires
    look like under→over crossings (r3, r5) while r4 stays quiet at 155<=160.
    """
    print("\n" + "=" * 72)
    print("EDGE (2): policy evidence — re-check every round vs latch / edge-only")
    print(f"TOKEN_THRESHOLD={TOKEN_THRESHOLD} | bulky Step-3-style growth")
    print("=" * 72)

    state = _seed_state()
    history: List[HistoryMessage] = [
        {
            "role": "system",
            "kind": "chat",
            "content": "You are the Financial Trading Bot orchestrator helper.",
        }
    ]

    print(
        f"\n{'enter_r':>7}  {'tokens_before_mgr':>18}  {'trig':>5}  "
        f"{'tokens_after_mgr':>17}  {'vs_threshold':>14}"
    )
    print("-" * 72)

    events: List[Dict[str, Any]] = []
    for _ in range(MAX_ROUNDS):
        enter_r = state.round_number + 1
        before = estimate_tokens(history)
        history, state, meta = manage_context(history, state)
        after = estimate_tokens(history)
        relation = (
            f"{before}>{TOKEN_THRESHOLD}"
            if before > TOKEN_THRESHOLD
            else f"{before}<={TOKEN_THRESHOLD}"
        )
        events.append(
            {
                "enter_r": enter_r,
                "before": before,
                "triggered": meta["triggered"],
                "after": after,
            }
        )
        print(
            f"{enter_r:>7}  {before:>18}  {str(meta['triggered']):>5}  "
            f"{after:>17}  {relation:>14}"
        )
        state.round_number += 1
        _append_bulky(history, state.round_number, state.raw_input)

    # Expected pattern from Step 3: fire at 3 and 5, skip 4.
    by_r = {e["enter_r"]: e for e in events}
    assert by_r[3]["triggered"] is True and by_r[3]["before"] > TOKEN_THRESHOLD
    assert by_r[4]["triggered"] is False and by_r[4]["before"] <= TOKEN_THRESHOLD
    assert by_r[5]["triggered"] is True and by_r[5]["before"] > TOKEN_THRESHOLD

    print("\n=== EDGE (2) POLICY STATEMENT ===")
    print(
        "  What this implementation DOES:\n"
        "    Re-check EVERY round against TOKEN_THRESHOLD; reduce IFF\n"
        f"    current estimate > {TOKEN_THRESHOLD}. No 'once triggered, always\n"
        "    prune thereafter' latch.\n"
        "  Evidence from this run:\n"
        f"    enter_r=3: before={by_r[3]['before']} > {TOKEN_THRESHOLD} → triggered "
        f"(after={by_r[3]['after']})\n"
        f"    enter_r=4: before={by_r[4]['before']} <= {TOKEN_THRESHOLD} → NOT triggered\n"
        "      (tokens were above zero but UNDER the named threshold — correct no-op;\n"
        "       not evidence of a latch, and not a failure to re-check)\n"
        f"    enter_r=5: before={by_r[5]['before']} > {TOKEN_THRESHOLD} → triggered again\n"
        "      (proves we did not permanently disable reduction after r3; we re-check)\n"
        "  Not 'only on newly crossing' as a separate edge detector — the code is a\n"
        "  plain per-round comparison. Behavior matches under→over crossings here\n"
        "  because each reduction brings the estimate back under the line."
    )
    print("ASSERTIONS: r3 fire / r4 skip@under-threshold / r5 re-fire.")


def edge_agentstate_untouched() -> None:
    print("\n" + "=" * 72)
    print("EDGE (3): AgentState fields untouched across full 5-round managed run")
    print("Same before/after dict comparison style as Step 2 Case C")
    print("=" * 72)

    state = _seed_state()
    # Fields manage_context must never write — including round_number at call time.
    preserved_initial = {
        "task_domain": state.task_domain,
        "raw_input": state.raw_input,
        "is_validated": state.is_validated,
        "error_log": state.error_log,
        "analysis_payload": copy.deepcopy(state.analysis_payload),
        "sanitized_tool_calls": list(state.sanitized_tool_calls),
    }

    history: List[HistoryMessage] = [
        {
            "role": "system",
            "kind": "chat",
            "content": "You are the Financial Trading Bot orchestrator helper.",
        }
    ]

    manage_call_dumps: List[Dict[str, Any]] = []

    for _ in range(MAX_ROUNDS):
        before_dump = state.model_dump()
        history, state, meta = manage_context(history, state)
        after_dump = state.model_dump()
        manage_call_dumps.append(
            {
                "triggered": meta["triggered"],
                "before": before_dump,
                "after": after_dump,
                "equal": before_dump == after_dump,
            }
        )
        assert before_dump == after_dump, (before_dump, after_dump)
        assert id(state)  # same object returned; fields unchanged

        # Harness (not manage_context) advances the round counter.
        state.round_number += 1
        _append_bulky(history, state.round_number, state.raw_input)

    # Final manage_context on end state — Case C style explicit print.
    before_final = state.model_dump()
    history, state, meta_final = manage_context(history, state)
    after_final = state.model_dump()

    print("\n--- Per manage_context call: AgentState before == after ---")
    for i, row in enumerate(manage_call_dumps, start=1):
        print(
            f"  call {i}: triggered={row['triggered']}  "
            f"dict_equal={row['equal']}  "
            f"round_number={row['before']['round_number']}"
        )
        assert row["equal"] is True

    print("\n--- Full-run preserved fields (harness may bump round_number only) ---")
    print(f"  initial preserved: {preserved_initial}")
    end_preserved = {
        "task_domain": state.task_domain,
        "raw_input": state.raw_input,
        "is_validated": state.is_validated,
        "error_log": state.error_log,
        "analysis_payload": state.analysis_payload,
        "sanitized_tool_calls": state.sanitized_tool_calls,
    }
    print(f"  end preserved:     {end_preserved}")
    print(f"  preserved equal:   {preserved_initial == end_preserved}")
    print(f"  end round_number:  {state.round_number} (harness incremented 0→5; not by manage_context)")
    assert preserved_initial == end_preserved
    assert state.round_number == MAX_ROUNDS

    print("\n--- Final manage_context Case C dump (includes round_number) ---")
    print(f"  before: {before_final}")
    print(f"  after:  {after_final}")
    print(f"  equal:  {before_final == after_final}")
    print(f"  final call triggered: {meta_final['triggered']}")
    assert before_final == after_final
    assert before_final["round_number"] == after_final["round_number"] == MAX_ROUNDS
    assert before_final["error_log"] == after_final["error_log"] == preserved_initial["error_log"]
    assert (
        before_final["analysis_payload"]
        == after_final["analysis_payload"]
        == preserved_initial["analysis_payload"]
    )
    assert (
        before_final["sanitized_tool_calls"]
        == after_final["sanitized_tool_calls"]
        == preserved_initial["sanitized_tool_calls"]
    )

    print(
        "\nASSERTIONS: every manage_context call left AgentState dict identical; "
        "error_log / analysis_payload / sanitized_tool_calls unchanged across full run; "
        "round_number only moved by harness increments."
    )


def main() -> None:
    edge_never_crosses()
    edge_policy_evidence()
    edge_agentstate_untouched()
    print("\n" + "=" * 72)
    print("STEP 4 COMPLETE — all edge assertions passed")
    print("=" * 72)


if __name__ == "__main__":
    main()
