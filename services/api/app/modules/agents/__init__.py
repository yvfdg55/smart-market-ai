"""Local agent orchestration: LangGraph-style state graphs, tool allowlists, run traces.

Every agent is a deterministic state graph built on the small runtime in
``graph.py`` (the same shape as LangGraph's ``StateGraph``: nodes, edges,
conditional edges, reducers, recursion limit, in-memory checkpoints). No
external orchestrator or model runtime is required, and nothing is fetched
from the network.
"""
