"""Minimal LangGraph-compatible state graph runtime (fully local).

The runtime mirrors the parts of LangGraph this project needs without the
dependency: named nodes, plain and conditional edges, per-field reducers,
a recursion limit, and optional in-memory checkpoints per ``thread_id``.
Graphs are compiled once and reused; state is a plain ``dict`` that each
node updates with a partial dict (LangGraph semantics).

It is intentionally small: agents here are deterministic planners, not
free-form LLM loops, so every step is reproducible and testable offline.
"""

from __future__ import annotations

import copy
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

END = "__end__"
START = "__start__"

NodeFn = Callable[[dict[str, Any]], Awaitable[dict[str, Any] | None]]
RouterFn = Callable[[dict[str, Any]], str]
Reducer = Callable[[Any, Any], Any]


class GraphRecursionError(RuntimeError):
    """Raised when a graph exceeds its step budget (loop guard)."""


@dataclass(frozen=True)
class StepEvent:
    """One executed node, handed to the run tracer."""

    thread_id: str
    index: int
    node: str
    started_at: float
    finished_at: float
    updates: dict[str, Any] = field(default_factory=dict)

    @property
    def latency_ms(self) -> float:
        return round((self.finished_at - self.started_at) * 1000, 2)


class StateGraph:
    """Declarative graph definition (nodes, edges, reducers)."""

    def __init__(self, name: str = "graph") -> None:
        self.name = name
        self.nodes: dict[str, NodeFn] = {}
        self.edges: dict[str, str] = {}
        self.conditional_edges: dict[str, tuple[RouterFn, dict[str, str] | None]] = {}
        self.reducers: dict[str, Reducer] = {}
        self.entry_point: str | None = None

    def add_node(self, name: str, fn: NodeFn) -> StateGraph:
        if name in {START, END}:
            raise ValueError(f"reserved node name: {name}")
        if name in self.nodes:
            raise ValueError(f"duplicate node: {name}")
        self.nodes[name] = fn
        return self

    def add_edge(self, source: str, target: str) -> StateGraph:
        if source == END:
            raise ValueError("END has no outgoing edges")
        if target == START:
            raise ValueError("START cannot be a target")
        self.edges[source] = target
        return self

    def add_conditional_edges(
        self,
        source: str,
        router: RouterFn,
        path_map: dict[str, str] | None = None,
    ) -> StateGraph:
        self.conditional_edges[source] = (router, path_map)
        return self

    def set_entry_point(self, name: str) -> StateGraph:
        if name not in self.nodes:
            raise ValueError(f"unknown entry point: {name}")
        self.entry_point = name
        return self

    def add_reducer(self, field_name: str, reducer: Reducer) -> StateGraph:
        self.reducers[field_name] = reducer
        return self

    def compile(self, *, max_steps: int = 25) -> CompiledStateGraph:
        if self.entry_point is None:
            raise ValueError("graph has no entry point")
        for source in set(self.edges) - {END}:
            if source not in self.nodes and source != START:
                raise ValueError(f"edge from unknown node: {source}")
        for source, target in self.edges.items():
            if source != START and source not in self.nodes:
                raise ValueError(f"edge from unknown node: {source}")
            if target != END and target not in self.nodes:
                raise ValueError(f"edge to unknown node: {target}")
        for source in self.conditional_edges:
            if source not in self.nodes:
                raise ValueError(f"conditional edge from unknown node: {source}")
        return CompiledStateGraph(self, max_steps=max_steps)


def _append(previous: Any, new: Any) -> list[Any]:
    items = list(previous or [])
    if isinstance(new, list):
        items.extend(new)
    else:
        items.append(new)
    return items


@dataclass
class _Checkpoint:
    step: int
    node: str
    state: dict[str, Any]
    created_at: float


class CompiledStateGraph:
    """Executable graph; ``ainvoke`` runs it and reports every step."""

    def __init__(self, graph: StateGraph, *, max_steps: int = 25) -> None:
        self.graph = graph
        self.name = graph.name
        self.max_steps = max_steps
        self.reducers: dict[str, Reducer] = dict(graph.reducers)
        self._checkpoints: dict[str, list[_Checkpoint]] = {}

    # -- state helpers ---------------------------------------------------
    def _merge(self, state: dict[str, Any], updates: dict[str, Any] | None) -> dict[str, Any]:
        if not updates:
            return state
        merged = dict(state)
        for key, value in updates.items():
            reducer = self.reducers.get(key)
            if reducer is not None:
                merged[key] = reducer(state.get(key), value)
            else:
                merged[key] = value
        return merged

    def _next_node(self, current: str, state: dict[str, Any]) -> str:
        conditional = self.graph.conditional_edges.get(current)
        if conditional is not None:
            router, path_map = conditional
            target = router(state)
            if path_map is not None:
                if target not in path_map:
                    raise ValueError(f"router returned unknown branch: {target}")
                target = path_map[target]
            return target
        return self.graph.edges.get(current, END)

    # -- execution -------------------------------------------------------
    async def ainvoke(
        self,
        input_state: dict[str, Any],
        *,
        config: dict[str, Any] | None = None,
        on_step: Callable[[StepEvent], Awaitable[None] | None] | None = None,
    ) -> dict[str, Any]:
        config = config or {}
        recursion_limit = int(config.get("recursion_limit", self.max_steps))
        thread_id = str(config.get("thread_id") or uuid.uuid4())
        checkpointing = bool(config.get("checkpoint", False))

        state = dict(input_state)
        state.setdefault("trace_nodes", [])
        current = self.graph.entry_point
        assert current is not None
        steps = 0
        while current != END:
            if current not in self.graph.nodes:
                raise ValueError(f"unknown node at runtime: {current}")
            steps += 1
            if steps > recursion_limit:
                raise GraphRecursionError(f"graph {self.name!r} exceeded recursion limit {recursion_limit}")
            node = self.graph.nodes[current]
            started = time.perf_counter()
            update = await node(state)
            finished = time.perf_counter()
            state = self._merge(state, update)
            if isinstance(state.get("trace_nodes"), list):
                state["trace_nodes"] = [*state["trace_nodes"], current]
            event = StepEvent(
                thread_id=thread_id,
                index=steps,
                node=current,
                started_at=started,
                finished_at=finished,
                updates=dict(update or {}),
            )
            if on_step is not None:
                result = on_step(event)
                if result is not None:
                    await result
            if checkpointing:
                self._checkpoints.setdefault(thread_id, []).append(
                    _Checkpoint(step=steps, node=current, state=copy.deepcopy(state), created_at=finished)
                )
            current = self._next_node(current, state)
        if checkpointing:
            self._checkpoints.setdefault(thread_id, []).append(
                _Checkpoint(step=steps, node=END, state=copy.deepcopy(state), created_at=time.time())
            )
        return state

    # -- checkpoint inspection (tests / debugging) ------------------------
    def checkpoints(self, thread_id: str) -> list[dict[str, Any]]:
        return [
            {"step": item.step, "node": item.node, "state": item.state} for item in self._checkpoints.get(thread_id, [])
        ]

    def clear_checkpoints(self, thread_id: str) -> None:
        self._checkpoints.pop(thread_id, None)
