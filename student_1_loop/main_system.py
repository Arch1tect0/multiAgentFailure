"""
main_system.py — LOCAL STAND-IN for the team's eventual shared LangGraph repo.

This is NOT a completed team integration. contract.py is a local placeholder
pending team commit. Only the Coordinator (snippet.py) is a real, proven node;
Analyzer / Actor / Validator(Worker C) / Reporter and both cross-cutting layers
are clearly labeled stubs.

Architecture (happy path) — Financial Trading Bot:
  Coordinator (0) → Market Analysis / Analyzer (1) → Trade Execution / Actor (2)
                 → Risk/Compliance / Validator/Worker C (5) → Audit Logging / Reporter (4)

Loop / error edges:
  Analyzer → Coordinator (when analysis_payload['loop_to_coordinator'] is set)
  Actor    → Coordinator (same flag)
  Validator reject → Coordinator

Cross-cutting (wrappers, NOT sequential nodes):
  Student 5 Tracing/Privacy + Student 6 Context/Token wrap every node call.

LangGraph notes (verified against installed langgraph==1.2.10):
  - StateGraph(AgentState) accepts this pydantic BaseModel (smoke-tested).
  - add_conditional_edges(source, path, path_map=None) signature confirmed via inspect.
  - Default recursion_limit from langchain_core is 25 (DEFAULT_RECURSION_LIMIT).
  - Nodes return dict partial updates; invoke() returns a dict (not AgentState).
  - FLAG: contract has no next_route field — routing scratchpad lives in
    analysis_payload['__route__'] so we do not unilaterally extend the schema.
"""

from __future__ import annotations

from typing import Any, Dict, Literal

from langgraph.graph import END, START, StateGraph

from contract import AgentState
from cross_cutting import wrap_node
from snippet import MAX_ROUNDS, coordinator_route
from test_failure import AdversarialMockLLM  # same never-terminating mock as Step 1 failure demo
from stubs import (
    actor_node,
    analyzer_node,
    partial_output_node,
    reporter_node,
    success_node,
    validator_node,
)

Route = Literal[
    "analyzer",
    "actor",
    "validator",
    "reporter",
    "partial_output",
    "success",
    "coordinator",
]


# ---------------------------------------------------------------------------
# Happy-path (cooperative) mock LLM — non-adversarial
# ---------------------------------------------------------------------------
class HappyPathMockLLM:
    """Always routes the Coordinator to Analyzer so the sequential happy path can run."""

    def __init__(self) -> None:
        self.call_count = 0
        self.token_estimate = 0

    def decide_route(self, state: AgentState) -> str:
        self.call_count += 1
        self.token_estimate += 40
        print(
            f"  [HAPPY MOCK LLM] call #{self.call_count} → "
            "'send to analyzer for market signal analysis'"
        )
        return "send to analyzer for market signal analysis"


def _map_isolated_route_to_graph(route: str) -> str:
    """Map snippet.py harness route names onto main_system node names."""
    if route == "worker_market":
        return "analyzer"
    return route


def with_worker_exception_policy(node_name: str, node_fn):
    """
    Worker-exception policy (same decision as isolated edge-case Test 3):

      SEPARATE failure path — do NOT re-enter the Coordinator, do NOT burn
      additional round-cap budget. Catch after cross-cutting wrappers so
      Tracing/Context cannot silently swallow the error; set
      analysis_payload['abort_to_partial_output']=True so the node's
      conditional edge routes straight to terminal partial_output.

    Why not LangGraph Command(goto=...) here:
      On langgraph==1.2.10, returning Command from Analyzer while that node
      also has conditional edges caused BOTH the Command target and the
      normal edge (Actor) to run in the same step → InvalidUpdateError on
      analysis_payload. Conditional-edge abort is the reliable shape.

    Why this still holds in the compiled graph:
      Without this catch, LangGraph would surface the RuntimeError from
      .invoke() and abort with no partial_output / error_log — worse than
      fail-fast. Retrying via Coordinator would double-count rounds or hang
      if the worker keeps throwing. Fail-fast to partial_output preserves the
      already-bumped round_number and matches the isolated harness.
    """

    def wrapped(state: AgentState):
        try:
            return node_fn(state)
        except Exception as exc:
            print(
                f"  [WORKER EXCEPTION POLICY] node={node_name!r} raised {exc!r}"
            )
            print(
                "  [WORKER EXCEPTION POLICY] separate failure path → "
                "partial_output (NO Coordinator re-entry, round_number unchanged)"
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


def make_coordinator_node(llm: Any, *, max_rounds: int = MAX_ROUNDS):
    """Real Coordinator + round-cap guardrail from snippet.py, adapted for LangGraph."""

    def coordinator_node(state: AgentState) -> Dict[str, Any]:
        via = (state.analysis_payload or {}).get("reenter_via", "START")
        print(
            f"\n=== NODE coordinator (REAL — Student 1) ===\n"
            f"  [COORDINATOR RE-ENTRY] via={via!r} "
            f"incoming round_number={state.round_number}"
        )
        # Work on a copy so we can return an explicit update dict for LangGraph merge.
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


def _route_from_payload(state: AgentState) -> str:
    return (state.analysis_payload or {}).get("__route__", "partial_output")


def _after_analyzer(state: AgentState) -> str:
    if (state.analysis_payload or {}).get("abort_to_partial_output"):
        print("  [edge Analyzer] worker exception → partial_output")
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
    print("  [edge Validator] reject/error → coordinator")
    return "coordinator"


def build_graph(llm: Any | None = None, *, max_rounds: int = MAX_ROUNDS):
    """
    Compile the local stand-in StateGraph.

    Real node: coordinator
    Stubs: analyzer, actor, validator, reporter (+ terminal partial_output/success)
    Wrappers: every node goes through Student 5 + Student 6 stubs.
    """
    if llm is None:
        llm = HappyPathMockLLM()

    g: StateGraph = StateGraph(AgentState)

    g.add_node(
        "coordinator",
        wrap_node("coordinator", make_coordinator_node(llm, max_rounds=max_rounds)),
    )
    # Wrappers innermost; exception policy outermost so Tracing/Context do not swallow.
    g.add_node(
        "analyzer",
        with_worker_exception_policy(
            "analyzer", wrap_node("analyzer", analyzer_node)
        ),
    )
    g.add_node(
        "actor",
        with_worker_exception_policy("actor", wrap_node("actor", actor_node)),
    )
    g.add_node("validator", wrap_node("validator", validator_node))
    g.add_node("reporter", wrap_node("reporter", reporter_node))
    g.add_node("partial_output", wrap_node("partial_output", partial_output_node))
    g.add_node("success", wrap_node("success", success_node))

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
        {"reporter": "reporter", "coordinator": "coordinator"},
    )
    g.add_edge("reporter", END)
    g.add_edge("partial_output", END)
    g.add_edge("success", END)

    return g.compile(), llm


def _base_initial(
    *,
    force_validator_reject: bool = False,
    force_analyzer_exception: bool = False,
) -> Dict[str, Any]:
    return {
        "task_domain": "financial_trading_bot",
        "raw_input": "SIGNAL: momentum spike on AAPL — propose market buy 100 shares @ mid",
        "round_number": 0,
        "is_validated": False,
        "error_log": None,
        "analysis_payload": {
            "notes": [],
            "force_validator_reject": force_validator_reject,
            "force_analyzer_exception": force_analyzer_exception,
        },
        "sanitized_tool_calls": [],
    }


def run_happy_path() -> Dict[str, Any]:
    print("=" * 72)
    print("LOCAL STAND-IN main_system.py — happy-path run")
    print("NOT the team's shared repo — contract.py is a local placeholder.")
    print("Real node: Coordinator only. All other nodes/layers are STUBS.")
    print("=" * 72)

    app, llm = build_graph(HappyPathMockLLM())
    final = app.invoke(_base_initial(), config={"recursion_limit": 25})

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
    print(f"  happy_llm_calls: {llm.call_count}")
    print("Terminated cleanly (invoke returned; no exception).")
    return final


def run_adversarial_cap_test() -> Dict[str, Any]:
    """
    Step 2: AdversarialMockLLM (from test_failure.py) + Validator always rejects
    so the compiled graph would loop Coordinator←Validator forever without the cap.
    """
    print("=" * 72)
    print("STEP 2 — ADVERSARIAL run through compiled LangGraph (.invoke)")
    print(f"MAX_ROUNDS={MAX_ROUNDS}, LangGraph recursion_limit=25")
    print("Loop driver: Validator stub force-reject → Coordinator")
    print("=" * 72)

    assert MAX_ROUNDS == 5, "Repo must keep MAX_ROUNDS=5 for this proof"
    llm = AdversarialMockLLM()
    app, llm = build_graph(llm, max_rounds=MAX_ROUNDS)
    final = app.invoke(
        _base_initial(force_validator_reject=True),
        config={"recursion_limit": 25},
    )

    print("\n=== FINAL STATE (adversarial + cap) ===")
    for key in (
        "round_number",
        "is_validated",
        "error_log",
        "analysis_payload",
        "sanitized_tool_calls",
    ):
        print(f"  {key}: {final.get(key)!r}")
    print(f"  adversarial_llm_calls: {llm.call_count}")
    print(f"  mock_token_estimate: {llm.token_estimate}")
    return final


def run_langgraph_recursion_trip() -> None:
    """
    Temporarily use max_rounds=30 (> recursion_limit 25) so LangGraph's own
    limit fires instead of our guardrail. Does NOT permanently change MAX_ROUNDS.
    """
    print("=" * 72)
    print("STEP 2b — deliberately trip LangGraph recursion_limit (max_rounds=30)")
    print("MAX_ROUNDS constant in snippet.py remains 5; only this invoke uses 30.")
    print("=" * 72)

    llm = AdversarialMockLLM()
    app, llm = build_graph(llm, max_rounds=30)
    try:
        app.invoke(
            _base_initial(force_validator_reject=True),
            config={"recursion_limit": 25},
        )
        print("UNEXPECTED: invoke returned without GraphRecursionError")
    except Exception as exc:
        print(f"\nCAUGHT: {type(exc).__name__}: {exc}")
        print(
            "Confirmed: with cap raised above 25, LangGraph-native stop fires "
            "instead of the guardrail's clean partial_output exit."
        )


def run_analyzer_exception_test() -> Dict[str, Any]:
    """
    Worker-exception path inside compiled graph + Tracing/Context wrappers.
    Mirrors isolated edge-case Test 3 policy.
    """
    print("=" * 72)
    print("STEP 3 (integration) — Analyzer raises; wrappers active")
    print("Policy: separate failure path → partial_output (no Coordinator re-entry)")
    print("=" * 72)

    llm = HappyPathMockLLM()
    app, llm = build_graph(llm, max_rounds=MAX_ROUNDS)
    final = app.invoke(
        _base_initial(force_analyzer_exception=True),
        config={"recursion_limit": 25},
    )

    print("\n=== FINAL STATE (analyzer exception) ===")
    for key in (
        "round_number",
        "is_validated",
        "error_log",
        "analysis_payload",
        "sanitized_tool_calls",
    ):
        print(f"  {key}: {final.get(key)!r}")
    print(f"  llm_calls: {llm.call_count}")
    return final


if __name__ == "__main__":
    import sys

    mode = sys.argv[1] if len(sys.argv) > 1 else "happy"

    if mode == "happy":
        result = run_happy_path()
        assert result["is_validated"] is True
        assert result["round_number"] == 1
        assert result["error_log"] is None
        assert result["analysis_payload"].get("termination") == "reporter_complete"
        print("\nHAPPY-PATH ASSERTIONS PASSED.")
    elif mode == "adversarial":
        result = run_adversarial_cap_test()
        assert result["round_number"] == 5
        assert result["analysis_payload"].get("termination") == "partial_output"
        assert result["error_log"] and "round_cap_exceeded" in result["error_log"]
        print("\nADVERSARIAL CAP ASSERTIONS PASSED (guardrail, not GraphRecursionError).")
    elif mode == "trip_recursion":
        run_langgraph_recursion_trip()
        print(f"\nPost-trip check: snippet.MAX_ROUNDS still {MAX_ROUNDS} (must be 5).")
        assert MAX_ROUNDS == 5
    elif mode == "analyzer_exception":
        result = run_analyzer_exception_test()
        assert result["round_number"] == 1, result
        assert result["error_log"] and "worker_exception" in result["error_log"]
        assert result["analysis_payload"].get("termination") == "partial_output"
        assert result["analysis_payload"].get("worker_exception_node") == "analyzer"
        # Cap not consumed further — only one Coordinator pass happened.
        assert result["round_number"] != 5
        print(
            "\nANALYZER-EXCEPTION ASSERTIONS PASSED "
            "(round_number=1, partial_output, no Coordinator re-entry)."
        )
    else:
        raise SystemExit(
            f"Unknown mode {mode!r}. Use: happy | adversarial | "
            "trip_recursion | analyzer_exception"
        )