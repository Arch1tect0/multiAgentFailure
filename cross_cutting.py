"""
Cross cutting layers as wrappers around node calls, not sequential graph nodes.

Student 5 (Tracing / Privacy) and Student 6 (Context / Token) wrap every node.
History for Student 6 lives in a per invoke session object, not on AgentState.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

from contract import AgentState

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


_s5 = _load_snippet("student_5_trace", "student_5_trace_snippet")
_s6 = _load_snippet("student_6_tokens", "student_6_tokens_snippet")

MockLangSmithSink = _s5.MockLangSmithSink
tracing_wrapper = _s5.tracing_wrapper
manage_context = _s6.manage_context

NodeFn = Callable[[Any], Any]


class ContextSession:
    """Per invoke message history holder (separate from frozen AgentState)."""

    def __init__(self) -> None:
        self.history: List[Dict[str, str]] = [
            {
                "role": "system",
                "kind": "chat",
                "content": "You are the Financial Trading Bot orchestrator helper.",
            }
        ]


def tracing_privacy_layer(
    node_name: str,
    node_fn: NodeFn,
    sink: MockLangSmithSink,
) -> NodeFn:
    """Real Student 5 wrapper: scrubbed copy to mock sink; live state unchanged."""

    def wrapped(state: AgentState) -> Any:
        tracing_wrapper(sink, f"node.{node_name}.before", state)
        result = node_fn(state)
        if isinstance(result, dict):
            after = state.model_copy(update=result)
        else:
            after = result
        tracing_wrapper(sink, f"node.{node_name}.after", after)
        return result

    wrapped.__name__ = f"traced_{node_name}"
    return wrapped


def context_token_layer(
    node_name: str,
    node_fn: NodeFn,
    session: ContextSession,
) -> NodeFn:
    """Real Student 6 wrapper: manage_context on session history, then run node."""

    def wrapped(state: AgentState) -> Any:
        session.history, state, meta = manage_context(session.history, state)
        print(
            f"  [S6 Context/Token] {node_name}: "
            f"tokens={meta['tokens_after']} triggered={meta['triggered']}"
        )
        result = node_fn(state)

        payload = (
            result.get("analysis_payload")
            if isinstance(result, dict)
            else getattr(result, "analysis_payload", {})
        ) or {}
        tools = (
            result.get("sanitized_tool_calls")
            if isinstance(result, dict)
            else getattr(result, "sanitized_tool_calls", [])
        ) or []
        session.history.append(
            {
                "role": "assistant",
                "kind": "chat",
                "content": (
                    f"node={node_name} round={state.round_number} "
                    f"payload_keys={list(payload.keys())}"
                ),
            }
        )
        for t in list(tools)[-2:]:
            session.history.append(
                {
                    "role": "tool",
                    "kind": "tool_output",
                    "content": f"TOOL_OUTPUT node={node_name} {t}",
                }
            )
        return result

    wrapped.__name__ = f"context_{node_name}"
    return wrapped


def wrap_node(
    node_name: str,
    node_fn: NodeFn,
    *,
    sink: MockLangSmithSink,
    session: ContextSession,
) -> NodeFn:
    """Enter order is Context, then Tracing, then the node, then Tracing, then Context."""
    return context_token_layer(
        node_name,
        tracing_privacy_layer(node_name, node_fn, sink),
        session,
    )
