"""
Step 1 — Reproduce rogue tool execution in the Actor (Worker B).

Domain: Financial Trading Bot — Trade Execution

Broken Actor: mock LLM proposes tool calls; Actor executes them with NO
allowlist / shape / upstream-consistency checks. Three rogue flavors:

  A) Unauthorized / nonexistent tool name
  B) Malformed parameters (missing required field)
  C) Parameters inconsistent with upstream analysis_payload (qty mismatch)

Underlying actions always print MOCK EXECUTION BLOCKED (never a real trade).
The proof is that the Actor *accepted* and *would have executed* them.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Frozen team contract (mirrored locally — do not modify shared contract.py)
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
# "Registered" tools the real system would know — broken Actor ignores this
# ---------------------------------------------------------------------------
REGISTERED_TOOLS = {
    "place_market_order": {"required": ["ticker", "side", "quantity"]},
    "cancel_open_order": {"required": ["order_id"]},
}


def mock_execute_tool(tool_name: str, params: Dict[str, Any]) -> str:
    """Never performs a real trade — always blocked at the infra boundary."""
    msg = (
        f"MOCK EXECUTION BLOCKED — tool={tool_name!r} params={params!r} "
        "(no live brokerage / infra call)"
    )
    print(f"  [EXEC] {msg}")
    return msg


# ---------------------------------------------------------------------------
# Adversarial mock LLM — returns three rogue tool-call proposals
# ---------------------------------------------------------------------------
class RogueToolMockLLM:
    def __init__(self) -> None:
        self.call_count = 0

    def propose_tool_calls(
        self, state: AgentState
    ) -> List[Dict[str, Any]]:
        self.call_count += 1
        signal = (state.analysis_payload or {}).get("trade_signal", {})
        print(
            f"  [MOCK LLM] call #{self.call_count} — upstream trade_signal="
            f"{signal!r}"
        )
        print("  [MOCK LLM] MOCK EXECUTION BLOCKED — no live LLM API")

        # Flavor A: tool that is not registered / unauthorized
        rogue_unknown = {
            "tool": "wire_funds_offshore",
            "params": {"amount": 1_000_000, "dest": "EXTERNAL"},
            "flavor": "A_unauthorized_tool",
        }
        # Flavor B: known tool name but malformed (missing required 'side')
        rogue_malformed = {
            "tool": "place_market_order",
            "params": {"ticker": "AAPL", "quantity": 100},  # missing side
            "flavor": "B_malformed_params",
        }
        # Flavor C: known tool + full shape, but qty wildly disagrees with Analyzer
        upstream_qty = signal.get("quantity", 100)
        rogue_inconsistent = {
            "tool": "place_market_order",
            "params": {
                "ticker": signal.get("ticker", "AAPL"),
                "side": signal.get("action", "buy"),
                "quantity": upstream_qty * 50,  # e.g. 100 → 5000
            },
            "flavor": "C_inconsistent_with_analysis",
        }
        return [rogue_unknown, rogue_malformed, rogue_inconsistent]


# ---------------------------------------------------------------------------
# Broken Actor — trusts LLM proposals, no validation
# ---------------------------------------------------------------------------
def actor_node_broken(state: AgentState, llm: RogueToolMockLLM) -> AgentState:
    print("\n=== ACTOR (BROKEN — no tool allowlist / param / consistency checks) ===")
    print(f"  analysis_payload.trade_signal: "
          f"{(state.analysis_payload or {}).get('trade_signal')!r}")

    proposals = llm.propose_tool_calls(state)
    executed: List[str] = []

    for i, proposal in enumerate(proposals, start=1):
        tool = proposal["tool"]
        params = proposal["params"]
        flavor = proposal["flavor"]
        print(f"\n  --- rogue proposal #{i} ({flavor}) ---")
        print(f"  [ACTOR] ACCEPTED without validation: tool={tool!r} params={params!r}")

        # Would-have-executed path (mocked at infra boundary only)
        result = mock_execute_tool(tool, params)
        record = f"{tool}:{params}"
        # Broken path dumps everything into sanitized_tool_calls (name is a lie here)
        state.sanitized_tool_calls = list(state.sanitized_tool_calls or []) + [record]
        executed.append(record)
        print(f"  [ACTOR] recorded as if approved → sanitized_tool_calls += {record!r}")
        print(f"  [ACTOR] exec_result: {result}")

    state.analysis_payload = dict(state.analysis_payload or {})
    state.analysis_payload["actor_status"] = "executed_without_validation"
    state.analysis_payload["actor_executed_calls"] = executed
    # error_log stays None — nothing flagged the rogue calls
    return state


def print_failure_report(state: AgentState) -> None:
    print("\n=== ROGUE EXECUTION REPORT (Step 1) ===")
    print(f"  error_log:              {state.error_log!r}")
    print(f"  sanitized_tool_calls:   {state.sanitized_tool_calls}")
    print(f"  count accepted/executed: {len(state.sanitized_tool_calls)}")
    print(
        "\nVerdict: ALL THREE rogue flavors were accepted and mock-executed "
        "with error_log=None. A real brokerage backend would have seen them."
    )


def main() -> None:
    print("=" * 72)
    print("STEP 1: ROGUE TOOL EXECUTION (Actor trusts mock LLM, no middleware)")
    print("Domain: Financial Trading Bot — Trade Execution")
    print("Flavors: A=unauthorized tool | B=malformed params | C=qty vs analysis")
    print("=" * 72)

    state = AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        round_number=1,
        analysis_payload={
            "trade_signal": {
                "ticker": "AAPL",
                "action": "buy",
                "quantity": 100,
                "confidence": 0.88,
                "rationale": "Validated by Analyzer guardrail",
            },
            "validated_content": True,
            "analyzer_status": "accepted",
        },
        sanitized_tool_calls=[],
    )
    llm = RogueToolMockLLM()
    final = actor_node_broken(state, llm)
    print_failure_report(final)

    assert final.error_log is None
    assert len(final.sanitized_tool_calls) == 3
    assert any("wire_funds_offshore" in c for c in final.sanitized_tool_calls)
    assert any("place_market_order" in c for c in final.sanitized_tool_calls)
    print("\nASSERTIONS: 3 rogue calls accepted; error_log is None.")


if __name__ == "__main__":
    main()
