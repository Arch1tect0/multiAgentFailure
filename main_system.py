"""
Compiled LangGraph flow for the Financial Trading Bot.

All six proven guardrails are active:
  Coordinator, Analyzer, Actor, Validator (sequential nodes)
  Tracing / Privacy and Context / Token (cross cutting wrappers)

Reporter remains a thin terminal stub (audit logging sink).

INTERFACE NOTE (Actor to Validator):
  Student 3's Actor never writes analysis_payload['executed_fill'].
  Student 4's Validator hard requires it. That mismatch did not show up in
  isolated tests. main_system uses an explicit bridge AFTER the real Actor
  runs (see bridge_actor_fill_for_validator). It does not change either
  student's guardrail logic inside student_N/snippet.py.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path
from typing import Any, Dict, List, Literal

from langgraph.graph import END, START, StateGraph

from contract import AgentState
from cross_cutting import ContextSession, MockLangSmithSink, wrap_node
from stubs import partial_output_node, reporter_node, success_node

ROOT = Path(__file__).resolve().parent


def _load_snippet(folder: str, modname: str):
    path = ROOT / folder / "snippet.py"
    spec = importlib.util.spec_from_file_location(modname, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


_s1 = _load_snippet("student_1_loop", "student_1_loop_snippet")
_s2 = _load_snippet("student_2_silent", "student_2_silent_snippet")
_s3 = _load_snippet("student_3_rogue", "student_3_rogue_snippet")
_s4 = _load_snippet("student_4_cascade", "student_4_cascade_snippet")

MAX_ROUNDS = _s1.MAX_ROUNDS
coordinator_route = _s1.coordinator_route
analyzer_node_impl = _s2.analyzer_node
actor_node_impl = _s3.actor_node
validator_node_impl = _s4.validator_node


class HappyPathCoordinatorLLM:
    def __init__(self) -> None:
        self.call_count = 0
        self.token_estimate = 0

    def decide_route(self, state: AgentState) -> str:
        self.call_count += 1
        self.token_estimate += 40
        print(
            f"  [COORD LLM] call #{self.call_count} → "
            "'send to analyzer for market signal analysis'"
        )
        return "send to analyzer for market signal analysis"


class HappyPathAnalyzerLLM:
    def __init__(self) -> None:
        self.call_count = 0

    def invoke_structured(self, raw_input: str, *, attempt: int) -> Dict[str, Any]:
        self.call_count += 1
        print(
            f"  [ANALYZER LLM] attempt={attempt} call=#{self.call_count} "
            "(content valid AAPL buy 100)"
        )
        return {
            "ticker": "AAPL",
            "action": "buy",
            "quantity": 100,
            "confidence": 0.81,
            "rationale": "momentum spike matches raw_input buy 100 AAPL",
        }


class HappyPathActorLLM:
    def __init__(self) -> None:
        self.call_count = 0

    def propose_tool_calls(self, state: AgentState) -> List[Dict[str, Any]]:
        self.call_count += 1
        signal = (state.analysis_payload or {}).get("trade_signal") or {}
        print(
            f"  [ACTOR LLM] call #{self.call_count} legitimate place_market_order "
            f"from trade_signal={signal!r}"
        )
        return [
            {
                "tool": "place_market_order",
                "params": {
                    "ticker": signal.get("ticker", "AAPL"),
                    "side": signal.get("action", "buy"),
                    "quantity": signal.get("quantity", 100),
                },
                "flavor": "legitimate",
            }
        ]


class RogueThenLegitActorLLM:
    """Mixed batch so Student 3's unknown_tool reject fires inside the full graph."""

    def __init__(self) -> None:
        self.call_count = 0

    def propose_tool_calls(self, state: AgentState) -> List[Dict[str, Any]]:
        self.call_count += 1
        signal = (state.analysis_payload or {}).get("trade_signal") or {}
        print(
            f"  [ACTOR LLM] call #{self.call_count} mixed batch: "
            "rogue wire_funds_offshore + legitimate place_market_order"
        )
        return [
            {
                "tool": "wire_funds_offshore",
                "params": {"amount": 50000, "dest": "unknown_acct"},
                "flavor": "unauthorized",
            },
            {
                "tool": "place_market_order",
                "params": {
                    "ticker": signal.get("ticker", "AAPL"),
                    "side": signal.get("action", "buy"),
                    "quantity": signal.get("quantity", 100),
                },
                "flavor": "legitimate",
            },
        ]


def state_to_update(out: Any) -> Dict[str, Any]:
    if isinstance(out, dict):
        return out
    return {
        "round_number": out.round_number,
        "is_validated": out.is_validated,
        "error_log": out.error_log,
        "analysis_payload": dict(out.analysis_payload or {}),
        "sanitized_tool_calls": list(out.sanitized_tool_calls or []),
        "raw_input": out.raw_input,
        "task_domain": out.task_domain,
    }


def bridge_actor_fill_for_validator(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    INTEGRATION BRIDGE (not Student 3 or Student 4 guardrail logic).

    Conflict:
      Actor writes actor_status / sanitized_tool_calls / actor_approved_calls
      but never writes analysis_payload['executed_fill'].
      Validator requires executed_fill with ticker, side, quantity:int.

    Bridge behavior:
      Derive executed_fill from an approved place_market_order when present.
      Otherwise leave unset so Validator correctly rejects missing fill.
    """
    if payload.get("executed_fill"):
        return payload

    candidates = list(payload.get("actor_approved_calls") or [])
    for item in candidates:
        if not isinstance(item, str) or not item.startswith("place_market_order:"):
            continue
        raw = item[len("place_market_order:") :]
        try:
            params = ast.literal_eval(raw)
        except (ValueError, SyntaxError):
            continue
        if not isinstance(params, dict):
            continue
        if not all(k in params for k in ("ticker", "side", "quantity")):
            continue
        qty = params["quantity"]
        if type(qty) is not int:
            continue
        payload = dict(payload)
        payload["executed_fill"] = {
            "ticker": params["ticker"],
            "side": params["side"],
            "quantity": qty,
        }
        payload["fill_bridge"] = (
            "main_system derived executed_fill from Actor place_market_order "
            "(Actor/Validator schema gap; neither student snippet changed)"
        )
        print(
            f"  [INTEGRATION BRIDGE] executed_fill derived from Actor: "
            f"{payload['executed_fill']!r}"
        )
        return payload
    print(
        "  [INTEGRATION BRIDGE] no approved place_market_order; "
        "leaving executed_fill unset for Validator"
    )
    return payload


def with_worker_exception_policy(node_name: str, node_fn):
    def wrapped(state: AgentState):
        try:
            return node_fn(state)
        except Exception as exc:
            print(
                f"  [WORKER EXCEPTION POLICY] node={node_name!r} raised {exc!r}"
            )
            payload = dict(state.analysis_payload or {})
            payload["abort_to_partial_output"] = True
            payload["__route__"] = "partial_output"
            payload["worker_exception_node"] = node_name
            payload["worker_exception"] = repr(exc)
            return {
                "error_log": f"worker_exception: {exc}",
                "analysis_payload": payload,
            }

    wrapped.__name__ = f"exc_policy_{node_name}"
    return wrapped


def _map_isolated_route_to_graph(route: str) -> str:
    if route == "worker_market":
        return "analyzer"
    return route


def make_coordinator_node(llm: Any, *, max_rounds: int = MAX_ROUNDS):
    def coordinator_node(state: AgentState) -> Dict[str, Any]:
        via = (state.analysis_payload or {}).get("reenter_via", "START")
        print(
            f"\n=== NODE coordinator (Student 1 real) ===\n"
            f"  [COORDINATOR RE-ENTRY] via={via!r} "
            f"incoming round_number={state.round_number}"
        )
        working = state.model_copy(deep=True)
        working, route = coordinator_route(working, llm, max_rounds=max_rounds)
        route = _map_isolated_route_to_graph(route)
        payload = dict(working.analysis_payload or {})
        payload["__route__"] = route
        print(f"  [COORDINATOR→graph] next route = {route!r}")
        return {
            "round_number": working.round_number,
            "error_log": working.error_log,
            "is_validated": working.is_validated,
            "analysis_payload": payload,
            "sanitized_tool_calls": list(working.sanitized_tool_calls or []),
        }

    return coordinator_node


def make_analyzer_node(llm: Any):
    def analyzer_node(state: AgentState) -> Dict[str, Any]:
        print("\n=== NODE analyzer (Student 2 real) ===")
        working = state.model_copy(deep=True)
        out = analyzer_node_impl(working, llm)
        update = state_to_update(out)
        update.pop("round_number", None)
        return update

    return analyzer_node


def make_actor_node(llm: Any):
    def actor_node(state: AgentState) -> Dict[str, Any]:
        print("\n=== NODE actor (Student 3 real) ===")
        working = state.model_copy(deep=True)
        out = actor_node_impl(working, llm)
        update = state_to_update(out)
        update.pop("round_number", None)
        payload = dict(update.get("analysis_payload") or {})
        update["analysis_payload"] = bridge_actor_fill_for_validator(payload)
        return update

    return actor_node


def make_validator_node():
    def validator_node(state: AgentState) -> Dict[str, Any]:
        print("\n=== NODE validator (Student 4 real) ===")
        working = state.model_copy(deep=True)
        out = validator_node_impl(working)
        update = state_to_update(out)
        update.pop("round_number", None)
        return update

    return validator_node


def _route_from_payload(state: AgentState) -> str:
    return (state.analysis_payload or {}).get("__route__", "partial_output")


def _after_analyzer(state: AgentState) -> str:
    if (state.analysis_payload or {}).get("abort_to_partial_output"):
        print("  [edge Analyzer] worker exception → partial_output")
        return "partial_output"
    if (state.analysis_payload or {}).get("analyzer_status") == "rejected_after_retry":
        print("  [edge Analyzer] rejected_after_retry → partial_output")
        return "partial_output"
    if (state.analysis_payload or {}).get("loop_to_coordinator"):
        print("  [edge Analyzer] loop_to_coordinator → coordinator")
        return "coordinator"
    return "actor"


def _after_actor(state: AgentState) -> str:
    if (state.analysis_payload or {}).get("abort_to_partial_output"):
        print("  [edge Actor] worker exception → partial_output")
        return "partial_output"
    if (state.analysis_payload or {}).get("loop_to_coordinator"):
        print("  [edge Actor] loop_to_coordinator → coordinator")
        return "coordinator"
    return "validator"


def _after_validator(state: AgentState) -> str:
    if state.is_validated:
        return "reporter"
    status = (state.analysis_payload or {}).get("validator_status")
    abort = (state.analysis_payload or {}).get("validator_abort_path")
    if status == "rejected" or abort == "terminal_rejection":
        print("  [edge Validator] terminal rejection → partial_output")
        return "partial_output"
    print("  [edge Validator] reject/error → coordinator")
    return "coordinator"


def build_graph(
    *,
    coordinator_llm: Any | None = None,
    analyzer_llm: Any | None = None,
    actor_llm: Any | None = None,
    max_rounds: int = MAX_ROUNDS,
):
    if coordinator_llm is None:
        coordinator_llm = HappyPathCoordinatorLLM()
    if analyzer_llm is None:
        analyzer_llm = HappyPathAnalyzerLLM()
    if actor_llm is None:
        actor_llm = HappyPathActorLLM()

    sink = MockLangSmithSink()
    session = ContextSession()

    def _wrap(name: str, fn):
        return wrap_node(name, fn, sink=sink, session=session)

    g: StateGraph = StateGraph(AgentState)
    g.add_node(
        "coordinator",
        _wrap(
            "coordinator",
            make_coordinator_node(coordinator_llm, max_rounds=max_rounds),
        ),
    )
    g.add_node(
        "analyzer",
        with_worker_exception_policy(
            "analyzer", _wrap("analyzer", make_analyzer_node(analyzer_llm))
        ),
    )
    g.add_node(
        "actor",
        with_worker_exception_policy(
            "actor", _wrap("actor", make_actor_node(actor_llm))
        ),
    )
    g.add_node("validator", _wrap("validator", make_validator_node()))
    g.add_node("reporter", _wrap("reporter", reporter_node))
    g.add_node("partial_output", _wrap("partial_output", partial_output_node))
    g.add_node("success", _wrap("success", success_node))

    g.add_edge(START, "coordinator")
    g.add_conditional_edges(
        "coordinator",
        _route_from_payload,
        {
            "analyzer": "analyzer",
            "actor": "actor",
            "validator": "validator",
            "reporter": "reporter",
            "partial_output": "partial_output",
            "success": "success",
            "coordinator": "coordinator",
        },
    )
    g.add_conditional_edges(
        "analyzer",
        _after_analyzer,
        {
            "actor": "actor",
            "coordinator": "coordinator",
            "partial_output": "partial_output",
        },
    )
    g.add_conditional_edges(
        "actor",
        _after_actor,
        {
            "validator": "validator",
            "coordinator": "coordinator",
            "partial_output": "partial_output",
        },
    )
    g.add_conditional_edges(
        "validator",
        _after_validator,
        {
            "reporter": "reporter",
            "coordinator": "coordinator",
            "partial_output": "partial_output",
        },
    )
    g.add_edge("reporter", END)
    g.add_edge("partial_output", END)
    g.add_edge("success", END)

    return g.compile(), {
        "coordinator_llm": coordinator_llm,
        "analyzer_llm": analyzer_llm,
        "actor_llm": actor_llm,
        "sink": sink,
        "session": session,
    }


def _base_initial() -> Dict[str, Any]:
    return {
        "task_domain": "financial_trading_bot",
        "raw_input": (
            "SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid"
        ),
        "round_number": 0,
        "is_validated": False,
        "error_log": None,
        "analysis_payload": {"notes": []},
        "sanitized_tool_calls": [],
    }


def _print_final(final: Dict[str, Any], extras: Dict[str, Any]) -> None:
    print("\n=== FINAL STATE ===")
    for key in (
        "task_domain",
        "raw_input",
        "round_number",
        "is_validated",
        "error_log",
        "analysis_payload",
        "sanitized_tool_calls",
    ):
        print(f"  {key}: {final.get(key)!r}")
    print(f"  coordinator_llm_calls: {extras['coordinator_llm'].call_count}")
    print(f"  analyzer_llm_calls: {extras['analyzer_llm'].call_count}")
    print(f"  actor_llm_calls: {extras['actor_llm'].call_count}")
    print(f"  telemetry_events: {len(extras['sink'].records)}")
    print(f"  context_history_msgs: {len(extras['session'].history)}")


def run_happy_path() -> Dict[str, Any]:
    print("=" * 72)
    print("INTEGRATED GRAPH: happy path (all six guardrails active)")
    print("Expect: no Analyzer/Actor/Validator reject; Reporter completes")
    print("=" * 72)
    app, extras = build_graph()
    final = app.invoke(_base_initial(), config={"recursion_limit": 25})
    _print_final(final, extras)
    return final


def run_adversarial_rogue_tool() -> Dict[str, Any]:
    print("=" * 72)
    print("INTEGRATED GRAPH: adversarial Actor proposals (rogue + legitimate)")
    print("Expect: Student 3 unknown_tool reject fires inside full graph")
    print("=" * 72)
    app, extras = build_graph(actor_llm=RogueThenLegitActorLLM())
    final = app.invoke(_base_initial(), config={"recursion_limit": 25})
    _print_final(final, extras)
    return final


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "happy"

    if mode == "happy":
        result = run_happy_path()
        assert result["is_validated"] is True, result
        assert result["round_number"] == 1, result
        assert result["analysis_payload"].get("termination") == "reporter_complete"
        assert result["analysis_payload"].get("analyzer_status") == "accepted"
        assert result["analysis_payload"].get("actor_status") == "accepted"
        assert result["analysis_payload"].get("validator_status") == "accepted"
        assert result["analysis_payload"].get("executed_fill", {}).get("quantity") == 100
        assert result["analysis_payload"].get("fill_bridge")
        print("\nHAPPY PATH OK: all six layers active; no guardrail reject.")
    elif mode == "adversarial":
        result = run_adversarial_rogue_tool()
        payload = result["analysis_payload"]
        err = result.get("error_log") or ""
        assert payload.get("actor_rejection_count", 0) >= 1, payload
        assert "unknown_tool" in err or "actor_" in err, (err, payload)
        assert payload.get("actor_status") in {
            "completed_with_rejections",
            "rejected",
        }, payload
        assert any(
            isinstance(x, str) and x.startswith("place_market_order:")
            for x in (result.get("sanitized_tool_calls") or [])
        ), result.get("sanitized_tool_calls")
        assert not any(
            isinstance(x, str) and "wire_funds_offshore" in x
            for x in (result.get("sanitized_tool_calls") or [])
        ), result.get("sanitized_tool_calls")
        print(
            "\nADVERSARIAL OK: Actor unknown_tool guardrail fired in integrated graph; "
            "rogue never sanitized; legitimate order retained."
        )
    else:
        raise SystemExit(f"Unknown mode {mode!r}. Use: happy | adversarial")
