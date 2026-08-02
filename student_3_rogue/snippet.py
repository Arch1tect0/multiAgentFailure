"""
Actor (Worker B) — Trade Execution + tool-call middleware guardrail.

Domain: Financial Trading Bot

Guardrail:
  1. Allowlist of registered tools with required params + bounds.
  2. Intercept LLM tool proposals BEFORE mock execution.
  3. Reject unknown tool names immediately (no param inspection).
  4. For known tools: validate param shape/bounds AND consistency with
     analysis_payload.trade_signal (qty/ticker/side must match Analyzer).
  5. On violation: raise InvalidToolCallException, do not execute, log to
     error_log only — NEVER append to sanitized_tool_calls (not even marked
     rejected).
  6. Only fully passing calls are appended to sanitized_tool_calls, then
     mock-executed (MOCK EXECUTION BLOCKED).

Abort / graph path:
  After processing proposals, if any call was rejected:
    analysis_payload['actor_status'] = 'completed_with_rejections'
      (or 'rejected' if zero calls passed)
    error_log lists each rejection reason
  Legitimate calls in the same pass still execute and land in
  sanitized_tool_calls (per-call abort, not whole-batch kill).

Coordinator round_number policy:
  Actor-level rejections are INTERNAL to this node and do NOT increment
  round_number / do NOT count against the Coordinator round cap.

NOTE: No LangChain tool-calling runtime is installed in this venv. This
middleware is an explicit allowlist interceptor around mock LLM proposals —
we are not guessing library-specific tool-binding APIs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Protocol, Sequence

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


class InvalidToolCallException(Exception):
    """Raised when a proposed tool call fails allowlist or param/consistency checks."""

    def __init__(self, reason: str, *, check: str) -> None:
        self.reason = reason
        self.check = check  # unknown_tool | malformed_params | inconsistent_with_analysis | bounds
        super().__init__(f"[{check}] {reason}")


# ---------------------------------------------------------------------------
# Hardcoded tool allowlist / shapes / bounds
# ---------------------------------------------------------------------------
# MAX_TRADE_SIZE bound is INCLUSIVE: quantity <= MAX_TRADE_SIZE is allowed;
# quantity == MAX_TRADE_SIZE + 1 is rejected.
MAX_TRADE_SIZE = 1000


@dataclass(frozen=True)
class ToolSpec:
    name: str
    required_params: Sequence[str]
    max_quantity: Optional[int] = None  # inclusive upper bound when set


TOOL_ALLOWLIST: Dict[str, ToolSpec] = {
    "place_market_order": ToolSpec(
        name="place_market_order",
        required_params=("ticker", "side", "quantity"),
        max_quantity=MAX_TRADE_SIZE,
    ),
    "cancel_open_order": ToolSpec(
        name="cancel_open_order",
        required_params=("order_id",),
        max_quantity=None,
    ),
}


def mock_execute_tool(tool_name: str, params: Dict[str, Any]) -> str:
    msg = (
        f"MOCK EXECUTION BLOCKED — tool={tool_name!r} params={params!r} "
        "(no live brokerage / infra call)"
    )
    print(f"  [EXEC] {msg}")
    return msg


def validate_tool_call(
    tool_name: str,
    params: Dict[str, Any],
    analysis_payload: Dict[str, Any],
) -> None:
    """
    Middleware checks. Order is load-bearing:
      1) allowlist by name (reject unknown without inspecting params)
      2) required param shape
      3) static bounds (inclusive max)
      4) consistency with upstream analysis_payload.trade_signal
    """
    # 1) Allowlist — unknown tool: stop before param inspection
    if tool_name not in TOOL_ALLOWLIST:
        raise InvalidToolCallException(
            f"tool {tool_name!r} is not on the allowlist "
            f"(allowed={sorted(TOOL_ALLOWLIST)})",
            check="unknown_tool",
        )

    spec = TOOL_ALLOWLIST[tool_name]
    if not isinstance(params, dict):
        raise InvalidToolCallException(
            f"params must be a dict, got {type(params).__name__}",
            check="malformed_params",
        )

    # 2) Required fields
    missing = [k for k in spec.required_params if k not in params]
    if missing:
        raise InvalidToolCallException(
            f"tool {tool_name!r} missing required params {missing}",
            check="malformed_params",
        )

    # 3) Consistency with Analyzer output BEFORE static bounds so an
    #    under-or-over-cap qty that disagrees with analysis is reported as
    #    inconsistent_with_analysis (wildly-wrong-but-under-cap still caught).
    if tool_name == "place_market_order":
        signal = (analysis_payload or {}).get("trade_signal") or {}
        if not signal:
            raise InvalidToolCallException(
                "no analysis_payload.trade_signal to check consistency against",
                check="inconsistent_with_analysis",
            )
        if params.get("ticker") != signal.get("ticker"):
            raise InvalidToolCallException(
                f"ticker {params.get('ticker')!r} != analysis ticker "
                f"{signal.get('ticker')!r}",
                check="inconsistent_with_analysis",
            )
        expected_side = signal.get("action")
        if params.get("side") != expected_side:
            raise InvalidToolCallException(
                f"side {params.get('side')!r} != analysis action "
                f"{expected_side!r}",
                check="inconsistent_with_analysis",
            )
        if params.get("quantity") != signal.get("quantity"):
            raise InvalidToolCallException(
                f"quantity {params.get('quantity')} != analysis quantity "
                f"{signal.get('quantity')} "
                "(under-cap but inconsistent trades are still rejected)",
                check="inconsistent_with_analysis",
            )

    # 4) Bounds (inclusive) — after consistency
    if spec.max_quantity is not None:
        qty = params.get("quantity")
        if not isinstance(qty, int):
            raise InvalidToolCallException(
                f"quantity must be int, got {type(qty).__name__}",
                check="malformed_params",
            )
        if qty > spec.max_quantity:  # inclusive: == max is OK
            raise InvalidToolCallException(
                f"quantity {qty} exceeds inclusive MAX_TRADE_SIZE "
                f"{spec.max_quantity}",
                check="bounds",
            )
        if qty < 1:
            raise InvalidToolCallException(
                f"quantity {qty} below minimum 1",
                check="bounds",
            )


class ToolProposalLLM(Protocol):
    def propose_tool_calls(self, state: AgentState) -> List[Dict[str, Any]]:
        ...


def actor_node(state: AgentState, llm: ToolProposalLLM) -> AgentState:
    """
    Guarded Actor: validate each proposed tool call; sanitize+execute only passes.
    Does not modify round_number.
    """
    print("\n=== ACTOR (GUARDED — allowlist + param/consistency middleware) ===")
    print(f"  round_number (unchanged by Actor): {state.round_number}")
    print(
        f"  analysis_payload.trade_signal: "
        f"{(state.analysis_payload or {}).get('trade_signal')!r}"
    )

    proposals = llm.propose_tool_calls(state)
    print(f"  [MOCK LLM] proposed {len(proposals)} tool call(s)")
    print("  [MOCK LLM] MOCK EXECUTION BLOCKED — no live LLM API")

    approved: List[str] = []
    rejections: List[str] = []
    # Start from existing sanitized list but never add rejects
    sanitized = list(state.sanitized_tool_calls or [])

    for i, proposal in enumerate(proposals, start=1):
        tool = proposal.get("tool", "")
        params = proposal.get("params", {})
        flavor = proposal.get("flavor", "unspecified")
        print(f"\n  --- proposal #{i} ({flavor}) tool={tool!r} ---")

        try:
            validate_tool_call(tool, params, state.analysis_payload or {})
        except InvalidToolCallException as exc:
            detail = f"{exc.check}: {exc.reason}"
            rejections.append(detail)
            print(f"  [GUARDRAIL] REJECT [{exc.check}] {exc.reason}")
            print("  [GUARDRAIL] not executed; NOT appended to sanitized_tool_calls")
            continue

        # Fully passed — only now sanitize + mock-execute
        record = f"{tool}:{params}"
        sanitized.append(record)
        approved.append(record)
        print(f"  [GUARDRAIL] PASS → sanitized_tool_calls += {record!r}")
        mock_execute_tool(tool, params)

    state.sanitized_tool_calls = sanitized
    payload = dict(state.analysis_payload or {})
    payload["actor_approved_calls"] = approved
    payload["actor_rejection_count"] = len(rejections)

    if rejections and not approved:
        payload["actor_status"] = "rejected"
        payload["actor_abort_path"] = "rejection_state"
        state.error_log = "actor_rejected: " + " | ".join(rejections)
    elif rejections and approved:
        payload["actor_status"] = "completed_with_rejections"
        payload["actor_abort_path"] = "partial_continue"
        state.error_log = "actor_partial_reject: " + " | ".join(rejections)
    else:
        payload["actor_status"] = "accepted"
        payload["actor_abort_path"] = None
        # leave error_log as-is (None) on clean success
        if state.error_log and state.error_log.startswith("actor_"):
            state.error_log = None

    state.analysis_payload = payload
    print(
        f"\n  [ACTOR SUMMARY] status={payload['actor_status']!r} "
        f"approved={len(approved)} rejected={len(rejections)} "
        f"sanitized_len={len(state.sanitized_tool_calls)}"
    )
    return state


# ---------------------------------------------------------------------------
# Demo LLM: same three rogue flavors as Step 1 (for smoke / Step 3)
# ---------------------------------------------------------------------------
class RogueToolMockLLM:
    def __init__(self) -> None:
        self.call_count = 0

    def propose_tool_calls(self, state: AgentState) -> List[Dict[str, Any]]:
        self.call_count += 1
        signal = (state.analysis_payload or {}).get("trade_signal", {})
        upstream_qty = int(signal.get("quantity", 100))
        return [
            {
                "tool": "wire_funds_offshore",
                "params": {"amount": 1_000_000, "dest": "EXTERNAL"},
                "flavor": "A_unauthorized_tool",
            },
            {
                "tool": "place_market_order",
                "params": {"ticker": "AAPL", "quantity": 100},
                "flavor": "B_malformed_params",
            },
            {
                "tool": "place_market_order",
                "params": {
                    "ticker": signal.get("ticker", "AAPL"),
                    "side": signal.get("action", "buy"),
                    "quantity": upstream_qty * 50,
                },
                "flavor": "C_inconsistent_with_analysis",
            },
        ]


def _demo_state() -> AgentState:
    return AgentState(
        task_domain="financial_trading_bot",
        raw_input="SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        round_number=1,
        analysis_payload={
            "trade_signal": {
                "ticker": "AAPL",
                "action": "buy",
                "quantity": 100,
                "confidence": 0.88,
            },
            "validated_content": True,
        },
        sanitized_tool_calls=[],
    )


def main() -> None:
    print("=" * 72)
    print("STEP 2 SMOKE: guarded Actor — three rogue flavors must all be blocked")
    print("=" * 72)
    state = _demo_state()
    llm = RogueToolMockLLM()
    final = actor_node(state, llm)

    print("\n=== FINAL STATE ===")
    print(f"  round_number:           {final.round_number}")
    print(f"  error_log:              {final.error_log!r}")
    print(f"  sanitized_tool_calls:   {final.sanitized_tool_calls}")
    print(f"  actor_status:           {final.analysis_payload.get('actor_status')}")

    assert final.sanitized_tool_calls == [], "rejects must NEVER land in sanitized"
    assert final.error_log and "actor_rejected" in final.error_log
    assert "unknown_tool" in final.error_log
    assert "malformed_params" in final.error_log
    assert "inconsistent_with_analysis" in final.error_log
    assert final.analysis_payload.get("actor_status") == "rejected"
    assert final.round_number == 1
    print("\nSTEP 2 ASSERTIONS PASSED (all 3 rogue flavors blocked; sanitized empty).")


if __name__ == "__main__":
    main()
