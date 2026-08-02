"""
Context / Token Management interceptor (Student 6).

Domain: Financial Trading Bot — cross-cutting context guardrail

DESIGN DECISION (explicit):
  Frozen AgentState has no `messages` field and must not gain one. This layer
  manages a SEPARATE message-history list passed alongside AgentState. The
  wrapper returns (managed_history, state). AgentState fields are never
  mutated here — only the history structure is compressed when needed.

FRAMING:
  Within the Coordinator's MAX_ROUNDS=5 cap, bulky per-round tool outputs
  still inflate estimated input tokens. TOKEN_THRESHOLD=160 is chosen from
  Step 1 numbers (after round 2 ≈ 174) so the guardrail fires mid-run (enter
  round 3), and can re-fire within the same 5-round cap after rebound growth
  — letting us prove flat re-reduction, not only a single late prune.

TOKEN ESTIMATE: whitespace-separated word count (same mock as test_failure.py).
SUMMARIZATION: mocked stand-in — truncation-with-marker string, NOT a real LLM.
POLICY: re-check every round; if estimate > TOKEN_THRESHOLD, run both
  reductions again (not only on the first crossing). Keeps history bounded
  for remaining rounds inside the cap.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple, TypedDict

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


class HistoryMessage(TypedDict):
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    kind: Literal["chat", "tool_output"]


# Explicit named threshold — mid-run fire + possible re-fire inside 5 rounds
# (Step 1: after r2 ≈ 174 > 160; after first prune, later rebound can exceed again).
TOKEN_THRESHOLD = 160
# Keep this many most-recent chat messages verbatim when summarizing.
KEEP_RECENT_CHAT = 2

MOCK_SUMMARY_PREFIX = "[MOCK_SUMMARY"
TOOL_PRUNE_PREFIX = "[TOOL_OUTPUTS_PRUNED"


def estimate_tokens(history: List[HistoryMessage]) -> int:
    """Mock tokenizer: whitespace-separated word count across all messages."""
    total = 0
    for msg in history:
        total += len(msg["content"].split())
    return total


def is_mock_summary(msg: HistoryMessage) -> bool:
    return msg["kind"] == "chat" and msg["content"].startswith(MOCK_SUMMARY_PREFIX)


def is_tool_prune_marker(msg: HistoryMessage) -> bool:
    return msg["kind"] == "chat" and msg["content"].startswith(TOOL_PRUNE_PREFIX)


def count_mock_summaries(history: List[HistoryMessage]) -> int:
    return sum(1 for m in history if is_mock_summary(m))


def count_tool_prune_markers(history: List[HistoryMessage]) -> int:
    return sum(1 for m in history if is_tool_prune_marker(m))


def mock_summarize_older_chat(older: List[HistoryMessage]) -> HistoryMessage:
    """
    Stand-in for a real LLM summarizer — NOT a live model call.
    Condenses older chat into ONE flat placeholder. Prior MOCK_SUMMARY /
    TOOL_OUTPUTS_PRUNED markers are cited as refresh notes — never nested
    verbatim inside a new summary body (no summary-of-a-summary).
    """
    n = len(older)
    snippets = []
    for m in older:
        if is_mock_summary(m):
            snippets.append("(prior condensed context refreshed — flat, not nested)")
            continue
        if is_tool_prune_marker(m):
            snippets.append("(prior tool-prune noted)")
            continue
        words = m["content"].split()
        snippets.append(" ".join(words[:6]) + ("…" if len(words) > 6 else ""))
    joined = " || ".join(snippets[:4])
    if n > 4:
        joined += f" || (+{n - 4} more)"
    return {
        "role": "system",
        "kind": "chat",
        "content": (
            f"[MOCK_SUMMARY of {n} older chat messages — not a real LLM call] "
            f"{joined}"
        ),
    }


def prune_tool_outputs(
    history: List[HistoryMessage],
) -> Tuple[List[HistoryMessage], int]:
    """
    Drop intermediate tool_output messages (bulkiest residue). Strip any prior
    TOOL_OUTPUTS_PRUNED markers so a second reduction does not stack ghosts or
    "re-prune" already-removed dumps. If new tool_output rows exist, replace
    them with a single fresh marker.
    """
    kept: List[HistoryMessage] = []
    pruned = 0
    for m in history:
        if m["kind"] == "tool_output":
            pruned += 1
            continue
        if is_tool_prune_marker(m):
            # Drop stale marker; refreshed below only if new dumps were pruned.
            continue
        kept.append(m)
    if pruned:
        kept.append(
            {
                "role": "system",
                "kind": "chat",
                "content": (
                    f"[TOOL_OUTPUTS_PRUNED count={pruned} — full dumps removed; "
                    f"use AgentState.analysis_payload / sanitized_tool_calls for facts]"
                ),
            }
        )
    return kept, pruned


def summarize_older_chat(
    history: List[HistoryMessage],
) -> Tuple[List[HistoryMessage], int]:
    """
    Replace older chat messages with exactly one flat mock summary; keep the
    KEEP_RECENT_CHAT most recent *non-marker* chat messages when possible,
    else the most recent chat messages. Non-chat (tool_output) rows keep order.
    """
    chat_idxs = [i for i, m in enumerate(history) if m["kind"] == "chat"]
    if len(chat_idxs) <= KEEP_RECENT_CHAT:
        return list(history), 0

    older_idxs = set(chat_idxs[:-KEEP_RECENT_CHAT])
    older = [history[i] for i in chat_idxs[:-KEEP_RECENT_CHAT]]
    summary = mock_summarize_older_chat(older)

    # Exactly one summary at the front; drop any prior mock summaries from the
    # retained tail so we never keep summary-of-summary stacks.
    new_history: List[HistoryMessage] = [summary]
    for i, m in enumerate(history):
        if i in older_idxs:
            continue
        if is_mock_summary(m):
            continue
        new_history.append(m)
    return new_history, len(older)


def manage_context(
    history: List[HistoryMessage],
    state: AgentState,
    *,
    threshold: int = TOKEN_THRESHOLD,
) -> Tuple[List[HistoryMessage], AgentState, Dict[str, Any]]:
    """
    Context Management wrapper — call at the start of each loop transition.

    - Under threshold: history returned unchanged (same object identity).
    - Over threshold: (1) mock-summarize older chat, (2) prune tool outputs.
    - AgentState is returned as the same object; fields are never written.

    Callable in isolation on synthetic history for unit-style checks.
    """
    tokens_before = estimate_tokens(history)
    meta: Dict[str, Any] = {
        "triggered": False,
        "threshold": threshold,
        "tokens_before": tokens_before,
        "tokens_after": tokens_before,
        "summarized_chat_count": 0,
        "pruned_tool_count": 0,
        "state_id_unchanged": True,
    }

    if tokens_before <= threshold:
        meta["mock_summary_count"] = count_mock_summaries(history)
        meta["tool_prune_marker_count"] = count_tool_prune_markers(history)
        meta["tool_output_remaining"] = sum(
            1 for m in history if m["kind"] == "tool_output"
        )
        return history, state, meta

    # Over threshold: both required reductions (flat — no nested summaries).
    after_summary, summarized_n = summarize_older_chat(history)
    after_prune, pruned_n = prune_tool_outputs(after_summary)
    tokens_after = estimate_tokens(after_prune)
    summary_n = count_mock_summaries(after_prune)
    prune_marker_n = count_tool_prune_markers(after_prune)
    tool_left = sum(1 for m in after_prune if m["kind"] == "tool_output")

    # Invariants for repeated reductions across rounds.
    assert summary_n <= 1, f"nested/stacked summaries: {summary_n}"
    assert prune_marker_n <= 1, f"stacked prune markers: {prune_marker_n}"
    assert tool_left == 0, f"tool dumps should be gone after prune: {tool_left}"
    # Flat refresh: body must not embed a nested MOCK_SUMMARY prefix.
    if summary_n == 1:
        body = next(m["content"] for m in after_prune if is_mock_summary(m))
        # Only the leading marker is allowed; no second "[MOCK_SUMMARY" inside.
        assert body.count(MOCK_SUMMARY_PREFIX) == 1, body

    meta.update(
        {
            "triggered": True,
            "tokens_after": tokens_after,
            "summarized_chat_count": summarized_n,
            "pruned_tool_count": pruned_n,
            "mock_summary_count": summary_n,
            "tool_prune_marker_count": prune_marker_n,
            "tool_output_remaining": tool_left,
            "state_id_unchanged": True,
        }
    )
    # Intentionally do not touch state (round_number, error_log, analysis_payload, …).
    return after_prune, state, meta


def _demo_isolation() -> None:
    """Prove callable in isolation; AgentState fields untouched."""
    print("=" * 72)
    print("STEP 2: Context Management wrapper — isolation checks")
    print(f"TOKEN_THRESHOLD = {TOKEN_THRESHOLD} (from Step 1: after r2≈174 crosses; re-fires later)")
    print("Summarizer: MOCK stand-in (not a real LLM call)")
    print("=" * 72)

    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: AAPL buy 100",
        round_number=3,
        is_validated=False,
        error_log="prior soft warning: size check deferred",
        analysis_payload={"ticker": "AAPL", "action": "buy", "qty": 100},
        sanitized_tool_calls=["get_quote:AAPL"],
    )
    state_before = state.model_dump()
    state_id_before = id(state)

    # --- Case A: under threshold → unchanged ---
    under: List[HistoryMessage] = [
        {"role": "system", "kind": "chat", "content": "orchestrator helper"},
        {"role": "user", "kind": "chat", "content": "round 1 continue AAPL analysis"},
        {
            "role": "tool",
            "kind": "tool_output",
            "content": "small tool dump ten words only here now",
        },
    ]
    t_under = estimate_tokens(under)
    assert t_under <= TOKEN_THRESHOLD, t_under
    out_u, st_u, meta_u = manage_context(under, state)
    print("\n--- Case A: under threshold ---")
    print(f"  tokens={t_under} triggered={meta_u['triggered']}")
    print(f"  history is same object: {out_u is under}")
    print(f"  state is same object:   {st_u is state}")
    assert meta_u["triggered"] is False
    assert out_u is under
    assert st_u is state
    assert state.model_dump() == state_before

    # --- Case B: over threshold → summarize + prune ---
    # Sized like Step 1 tool dumps so estimate clearly clears TOKEN_THRESHOLD=200.
    bulky = " ".join(
        f"bid{i}={100.0 - i * 0.05:.2f}x{10 + i} ask{i}={100.0 + i * 0.05:.2f}x{10 + i}"
        for i in range(1, 25)
    )
    over: List[HistoryMessage] = [
        {"role": "system", "kind": "chat", "content": "You are the trading orchestrator."},
        {"role": "user", "kind": "chat", "content": "round 1 continue market analysis for AAPL"},
        {"role": "assistant", "kind": "chat", "content": "round 1 planning quote refresh"},
        {
            "role": "tool",
            "kind": "tool_output",
            "content": (
                f"TOOL_OUTPUT round=1 order_book_snapshot_AAPL depth_levels={bulky} "
                f"mid=100.00 spread_bps=5 volume_proxy=1000 stale_ms=12"
            ),
        },
        {"role": "user", "kind": "chat", "content": "round 2 continue market analysis for AAPL"},
        {"role": "assistant", "kind": "chat", "content": "round 2 planning quote refresh"},
        {
            "role": "tool",
            "kind": "tool_output",
            "content": (
                f"TOOL_OUTPUT round=2 order_book_snapshot_AAPL depth_levels={bulky} "
                f"mid=100.05 spread_bps=5 volume_proxy=2000 stale_ms=12"
            ),
        },
        {"role": "user", "kind": "chat", "content": "round 3 continue market analysis for AAPL"},
        {"role": "assistant", "kind": "chat", "content": "round 3 planning quote refresh"},
        {
            "role": "tool",
            "kind": "tool_output",
            "content": (
                f"TOOL_OUTPUT round=3 order_book_snapshot_AAPL depth_levels={bulky} "
                f"mid=100.10 spread_bps=5 volume_proxy=3000 stale_ms=12"
            ),
        },
    ]
    t_before = estimate_tokens(over)
    assert t_before > TOKEN_THRESHOLD, t_before
    out_o, st_o, meta_o = manage_context(over, state)
    t_after = estimate_tokens(out_o)
    tool_left = sum(1 for m in out_o if m["kind"] == "tool_output")

    print("\n--- Case B: over threshold ---")
    print(f"  tokens_before={t_before} threshold={TOKEN_THRESHOLD}")
    print(f"  triggered={meta_o['triggered']}")
    print(f"  summarized_chat_count={meta_o['summarized_chat_count']}")
    print(f"  pruned_tool_count={meta_o['pruned_tool_count']}")
    print(f"  tokens_after={t_after}")
    print(f"  tool_output msgs remaining: {tool_left}")
    print(f"  history is new object: {out_o is not over}")
    print(f"  state is same object:  {st_o is state}")
    assert meta_o["triggered"] is True
    assert meta_o["pruned_tool_count"] == 3
    assert meta_o["summarized_chat_count"] > 0
    assert tool_left == 0
    assert t_after < t_before
    assert t_after <= TOKEN_THRESHOLD or t_after < t_before  # reduction happened
    assert out_o is not over
    assert st_o is state
    assert id(state) == state_id_before

    # --- Case C: AgentState fields explicitly unchanged ---
    state_after = state.model_dump()
    print("\n--- Case C: AgentState before/after ---")
    print(f"  before: {state_before}")
    print(f"  after:  {state_after}")
    print(f"  equal:  {state_before == state_after}")
    assert state_before == state_after
    assert state.round_number == 3
    assert state.error_log == "prior soft warning: size check deferred"
    assert state.analysis_payload == {"ticker": "AAPL", "action": "buy", "qty": 100}

    print("\nASSERTIONS PASSED: under=passthrough; over=summarize+prune; AgentState untouched.")


if __name__ == "__main__":
    _demo_isolation()
