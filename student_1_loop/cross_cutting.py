"""
Cross-cutting layers — WRAPPERS, not sequential graph nodes.

STUB — Student 5 (Tracing/Privacy redaction) and Student 6 (Context/Token
management) have not delivered real logic yet. These no-ops only print intent
so the graph shape matches the architecture for integration testing.
"""

from __future__ import annotations

from typing import Any, Callable


NodeFn = Callable[[Any], Any]


def tracing_privacy_layer(node_name: str, node_fn: NodeFn) -> NodeFn:
    # STUB — Student 5 Tracing/Privacy redaction not yet delivered.
    def wrapped(state: Any) -> Any:
        print(
            f"  [STUB — Student 5 Tracing/Privacy] before '{node_name}': "
            "would redact PII / attach trace spans"
        )
        result = node_fn(state)
        print(
            f"  [STUB — Student 5 Tracing/Privacy] after '{node_name}': "
            "would redact PII from outbound state"
        )
        return result

    wrapped.__name__ = f"traced_{node_name}"
    return wrapped


def context_token_layer(node_name: str, node_fn: NodeFn) -> NodeFn:
    # STUB — Student 6 Context/Token management not yet delivered.
    def wrapped(state: Any) -> Any:
        print(
            f"  [STUB — Student 6 Context/Token] before '{node_name}': "
            "would prune/summarize context"
        )
        result = node_fn(state)
        print(
            f"  [STUB — Student 6 Context/Token] after '{node_name}': "
            "would prune/summarize context"
        )
        return result

    wrapped.__name__ = f"context_{node_name}"
    return wrapped


def wrap_node(node_name: str, node_fn: NodeFn) -> NodeFn:
    """
    Apply both cross-cutting layers around a node.

    Call shape (as required): every node invocation passes through both wrappers.
      context_token_layer(tracing_privacy_layer(node_fn))
    so enter order is: Context → Tracing → node → Tracing → Context.
    """
    return context_token_layer(node_name, tracing_privacy_layer(node_name, node_fn))
