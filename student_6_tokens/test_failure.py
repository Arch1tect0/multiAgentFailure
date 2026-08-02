"""
Step 1 / Step 3 — Unmanaged bloat vs managed context (Student 6).

  python test_failure.py            # Step 1: unmanaged growth
  python test_failure.py --managed  # Step 3: same loop + manage_context

Domain: Financial Trading Bot — Context / Token Management layer

FRAMING (stated, not hedged):
  Prove bloat WITHIN the Coordinator's 5-round cap, not by inventing huge
  round counts. Each trading round appends bulky intermediate tool outputs
  (mock order-book / quote dumps). Even across max 5 rounds, accumulated
  history already drives rising estimated input tokens and simulated latency
  for every subsequent LLM call. The round cap stops infinite loops; it does
  not prune per-round tool-output residue.

DESIGN: message history is a SEPARATE structure managed alongside AgentState
  — NOT a new field on the frozen contract. AgentState is only bumped for
  round_number to mirror the shared graph mechanic.

Token estimate: whitespace-split word count (consistent, not a real tokenizer).
Latency model: 0.05 ms simulated per estimated token (arbitrary but constant).
No real LLM / network calls.
"""

from __future__ import annotations

import sys
from typing import Any, Dict, List, Literal, Optional, TypedDict

from pydantic import BaseModel, Field

from snippet import (
    TOKEN_THRESHOLD,
    count_mock_summaries,
    count_tool_prune_markers,
    estimate_tokens,
    manage_context,
)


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


class HistoryMessage(TypedDict):
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    kind: Literal["chat", "tool_output"]  # tool_output is the bulky residue


MAX_ROUNDS = 5  # same Coordinator cap — we stay inside it honestly
MS_PER_TOKEN = 0.05  # simulated latency model
UNMANAGED_FINAL_TOKENS_STEP1 = 423  # recorded from Step 1 run


def simulate_latency_ms(token_estimate: int) -> float:
    return round(token_estimate * MS_PER_TOKEN, 2)


def bulky_tool_output(round_number: int) -> str:
    """
    Stand-in for a large intermediate tool dump (order book / quote ladder).
    ~80–100 words each round so growth is visible inside 5 rounds without
    fabricating dozens of rounds.
    """
    levels = " ".join(
        f"bid{i}={100.0 - i * 0.05:.2f}x{10 + i} ask{i}={100.0 + i * 0.05:.2f}x{10 + i}"
        for i in range(1, 25)
    )
    return (
        f"TOOL_OUTPUT round={round_number} order_book_snapshot_AAPL "
        f"depth_levels={levels} mid=100.00 spread_bps=5 "
        f"volume_proxy={1000 * round_number} stale_ms=12"
    )


def append_round_unmanaged(
    history: List[HistoryMessage],
    state: AgentState,
) -> None:
    """Always append chat + bulky tool output (growth path)."""
    r = state.round_number
    history.append(
        {
            "role": "user",
            "kind": "chat",
            "content": (
                f"round {r} continue market analysis for AAPL buy proposal "
                f"from raw_input={state.raw_input[:48]}"
            ),
        }
    )
    history.append(
        {
            "role": "assistant",
            "kind": "chat",
            "content": f"round {r} planning tool calls for quote refresh and sizing",
        }
    )
    history.append(
        {
            "role": "tool",
            "kind": "tool_output",
            "content": bulky_tool_output(r),
        }
    )


def main() -> None:
    print("=" * 72)
    print("STEP 1: UNMANAGED CONTEXT BLOAT (within MAX_ROUNDS=5 Coordinator cap)")
    print("Framing: per-round bulky tool outputs — expensive even inside 5 rounds")
    print("Token estimate: whitespace word count | Latency: 0.05 ms/token simulated")
    print("History: SEPARATE list alongside AgentState (not a contract field)")
    print("=" * 72)

    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        round_number=0,
    )
    history: List[HistoryMessage] = [
        {
            "role": "system",
            "kind": "chat",
            "content": "You are the Financial Trading Bot orchestrator helper.",
        }
    ]

    print(
        f"\n{'round':>5}  {'msgs':>5}  {'tokens_est':>11}  "
        f"{'latency_ms':>11}  {'delta_tokens':>12}"
    )
    print("-" * 56)

    prev_tokens = estimate_tokens(history)
    print(
        f"{state.round_number:>5}  {len(history):>5}  {prev_tokens:>11}  "
        f"{simulate_latency_ms(prev_tokens):>11.2f}  {0:>12}"
    )

    for _ in range(MAX_ROUNDS):
        state.round_number += 1
        append_round_unmanaged(history, state)
        tokens = estimate_tokens(history)
        latency = simulate_latency_ms(tokens)
        delta = tokens - prev_tokens
        print(
            f"{state.round_number:>5}  {len(history):>5}  {tokens:>11}  "
            f"{latency:>11.2f}  {delta:>12}"
        )
        prev_tokens = tokens

    final_tokens = estimate_tokens(history)
    tool_msgs = sum(1 for m in history if m["kind"] == "tool_output")
    print("\n=== BLOAT REPORT ===")
    print(f"  final round_number:     {state.round_number} (at Coordinator cap)")
    print(f"  history messages:       {len(history)}")
    print(f"  tool_output messages:   {tool_msgs}")
    print(f"  final token estimate:   {final_tokens}")
    print(f"  final sim latency ms:   {simulate_latency_ms(final_tokens)}")
    print(
        "\nVerdict: WITHIN 5 rounds, token estimate and simulated latency grew "
        "every round with no pruning — context bloat is real even under the "
        "Coordinator round cap because bulky tool outputs accumulate per round."
    )
    assert state.round_number == MAX_ROUNDS
    assert final_tokens > 200  # visible bloat, not trivial
    print("ASSERTIONS: capped at 5 rounds; token estimate grew materially.")


def main_managed() -> None:
    """
    Step 3: same 5-round progression as Step 1, with manage_context at the
    start of each round (before appending that round's messages).
    """
    print("=" * 72)
    print("STEP 3: MANAGED CONTEXT (same 5-round loop + manage_context)")
    print(f"TOKEN_THRESHOLD={TOKEN_THRESHOLD} | manage_context at START of each round")
    print("Compare to Step 1 unmanaged final tokens=", UNMANAGED_FINAL_TOKENS_STEP1)
    print("=" * 72)

    # Use snippet.AgentState so manage_context type/identity checks stay clean;
    # fields are the same frozen contract.
    from snippet import AgentState as SnippetAgentState

    state = SnippetAgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        round_number=0,
    )
    history: List[HistoryMessage] = [
        {
            "role": "system",
            "kind": "chat",
            "content": "You are the Financial Trading Bot orchestrator helper.",
        }
    ]

    print(
        f"\n{'enter_r':>7}  {'phase':>10}  {'msgs':>5}  {'tokens':>7}  "
        f"{'lat_ms':>7}  {'trig':>5}  {'sum_n':>5}  {'prune_n':>7}  "
        f"{'sums':>4}  {'pmrk':>4}  {'tools':>5}"
    )
    print("-" * 92)

    def _row(enter_r: int, phase: str, meta: Optional[Dict[str, Any]] = None) -> None:
        tokens = estimate_tokens(history)
        tools = sum(1 for m in history if m["kind"] == "tool_output")
        sums = count_mock_summaries(history)
        pmrk = count_tool_prune_markers(history)
        trig = meta["triggered"] if meta else False
        sum_n = meta.get("summarized_chat_count", 0) if meta else 0
        prune_n = meta.get("pruned_tool_count", 0) if meta else 0
        print(
            f"{enter_r:>7}  {phase:>10}  {len(history):>5}  {tokens:>7}  "
            f"{simulate_latency_ms(tokens):>7.2f}  {str(trig):>5}  {sum_n:>5}  "
            f"{prune_n:>7}  {sums:>4}  {pmrk:>4}  {tools:>5}"
        )

    _row(0, "init")
    trigger_rounds: List[int] = []
    peak_after_manage = 0
    peak_after_append = estimate_tokens(history)

    for _ in range(MAX_ROUNDS):
        # --- start of round: guardrail ---
        next_round = state.round_number + 1
        history, state, meta = manage_context(history, state)
        if meta["triggered"]:
            trigger_rounds.append(next_round)
            assert count_mock_summaries(history) <= 1
            assert count_tool_prune_markers(history) <= 1
            assert sum(1 for m in history if m["kind"] == "tool_output") == 0
            for m in history:
                if count_mock_summaries([m]):
                    # Exactly one marker prefix in the whole message — no nesting.
                    assert m["content"].count("[MOCK_SUMMARY") == 1, m["content"]
                    # Second+ reductions must refresh flat, not wrap prior summary text.
                    if len(trigger_rounds) >= 2:
                        assert "flat, not nested" in m["content"], m["content"]
                        assert m["content"].count("[MOCK_SUMMARY") == 1
        peak_after_manage = max(peak_after_manage, estimate_tokens(history))
        _row(next_round, "after_mgr", meta)

        # --- same append as Step 1 ---
        state.round_number += 1
        append_round_unmanaged(history, state)
        peak_after_append = max(peak_after_append, estimate_tokens(history))
        _row(state.round_number, "after_app")

    final_tokens = estimate_tokens(history)
    print("\n=== MANAGED REPORT ===")
    print(f"  final round_number:       {state.round_number}")
    print(f"  trigger rounds (entering): {trigger_rounds}")
    print(f"  peak tokens after manage: {peak_after_manage}")
    print(f"  peak tokens after append: {peak_after_append}")
    print(f"  final token estimate:     {final_tokens}")
    print(f"  final mock_summary count: {count_mock_summaries(history)}")
    print(f"  final prune markers:      {count_tool_prune_markers(history)}")
    print(
        f"  final tool_output msgs:   "
        f"{sum(1 for m in history if m['kind'] == 'tool_output')}"
    )
    print(
        f"  vs Step 1 unmanaged final {UNMANAGED_FINAL_TOKENS_STEP1}: "
        f"managed final {final_tokens} "
        f"({100 * (1 - final_tokens / UNMANAGED_FINAL_TOKENS_STEP1):.1f}% lower at end)"
    )

    assert state.round_number == MAX_ROUNDS
    assert len(trigger_rounds) >= 1, "guardrail never fired — threshold wrong?"
    assert peak_after_manage <= TOKEN_THRESHOLD, (
        f"after manage, tokens should be bounded by threshold; "
        f"got {peak_after_manage} > {TOKEN_THRESHOLD}"
    )
    assert peak_after_append < UNMANAGED_FINAL_TOKENS_STEP1, (
        f"managed peak {peak_after_append} should beat unmanaged final "
        f"{UNMANAGED_FINAL_TOKENS_STEP1}"
    )
    assert final_tokens < UNMANAGED_FINAL_TOKENS_STEP1
    assert count_mock_summaries(history) <= 1
    assert count_tool_prune_markers(history) <= 1
    # If we crossed more than once, second+ reductions must stay flat.
    if len(trigger_rounds) >= 2:
        print(
            f"  multi-trigger OK: reductions at rounds {trigger_rounds} stayed "
            f"flat (sums<=1, pmrk<=1, no tool re-ghosts)."
        )
    print(
        "ASSERTIONS: triggered mid-run; after_manage tokens <= threshold; "
        "no nested summaries / stacked prune markers; beat Step 1 final 423."
    )


if __name__ == "__main__":
    if "--managed" in sys.argv:
        main_managed()
    else:
        main()
