"""Agent orchestration: compiled state graphs, run traces, proposals and decisions.

Every run is recorded as an ``agent_runs`` row with one ``agent_steps`` row
per node/tool call (tool name, effect, status, latency). Agents read through
their allowlisted tools and their only write is an ``agent_proposals`` row
that waits for a human decision; nothing here touches commerce tables.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.core.audit import record_audit
from app.core.errors import ApiError
from app.core.timeutil import ensure_utc, utcnow
from app.modules.agents import guard, policies
from app.modules.agents.graph import END, CompiledStateGraph, StateGraph
from app.modules.agents.models import AgentProposal, AgentRun, AgentStep
from app.modules.agents.tools import ToolContext, ToolDenied, invoke_tool
from app.modules.identity.deps import AuthContext
from app.modules.identity.rbac import MFA_REQUIRED_ROLES, Role, has_capability

MAX_PROPOSALS_PER_RUN = 10


# --- permission helpers ------------------------------------------------------


def _has_agent_access(auth: AuthContext, policy: policies.AgentPolicy) -> bool:
    role = Role(auth.user.role)
    if not has_capability(role, policy.capability):
        return False
    if policy.allowed_roles and role not in policy.allowed_roles:
        return False
    if role in MFA_REQUIRED_ROLES and not auth.user.mfa_enabled:
        return False
    return True


def require_agent_access(auth: AuthContext, policy: policies.AgentPolicy) -> None:
    role = Role(auth.user.role)
    if not has_capability(role, policy.capability):
        raise ApiError(403, "forbidden", "You do not have permission for this action")
    if policy.allowed_roles and role not in policy.allowed_roles:
        raise ApiError(403, "forbidden", "You do not have permission for this action")
    if role in MFA_REQUIRED_ROLES and not auth.user.mfa_enabled:
        raise ApiError(403, "mfa_required", "Enable two-factor authentication to use this capability")


# --- trace helpers -----------------------------------------------------------


def _record(
    state: dict[str, Any],
    *,
    node: str,
    tool: str | None = None,
    effect: str | None = None,
    status: str = "ok",
    latency_ms: float = 0.0,
    details: dict[str, Any] | None = None,
) -> None:
    state.setdefault("steps", []).append(
        {
            "node": node,
            "tool": tool,
            "effect": effect,
            "status": status,
            "latency_ms": round(latency_ms, 2),
            "details": details or {},
        }
    )


async def _call_tool(state: dict[str, Any], name: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    ctx: ToolContext = state["ctx"]
    allowed: frozenset[str] = state["policy"].tools
    try:
        result = await invoke_tool(name, payload, ctx, allowed)
    except ToolDenied as denied:
        _record(
            state,
            node="gather",
            tool=name,
            status="denied",
            details={"code": denied.code, "message": denied.message},
        )
        state["error"] = {"code": denied.code, "message": denied.message}
        state["status"] = "refused"
        return None
    _record(
        state,
        node="gather",
        tool=name,
        effect=result.effect,
        latency_ms=result.latency_ms,
        details={"output_keys": sorted(result.output.keys())[:8]},
    )
    used = state.setdefault("tools_used", [])
    if name not in used:
        used.append(name)
    return result.output


# --- graph nodes -------------------------------------------------------------


async def _node_validate(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    policy: policies.AgentPolicy = state["policy"]
    if policy.requires_store and state["ctx"].store_id is None:
        state["status"] = "refused"
        state["error"] = {"code": "store_required", "message": "Create your store before using this agent"}
    if state.get("task_patterns"):
        state.setdefault("flags", {})["injection_detected"] = True
    _record(state, node="validate", latency_ms=(time.perf_counter() - started) * 1000)
    return {"status": state["status"]}


async def _node_gather(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    behavior = BEHAVIORS[state["agent"]]
    await behavior["gather"](state)
    _record(
        state,
        node="gather",
        status="error" if state["status"] == "refused" else "ok",
        latency_ms=(time.perf_counter() - started) * 1000,
    )
    return {}


async def _node_analyze(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    behavior = BEHAVIORS[state["agent"]]
    updates = await behavior["analyze"](state)
    _record(state, node="analyze", latency_ms=(time.perf_counter() - started) * 1000)
    return updates


async def _node_propose(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    created: list[str] = []
    for proposal in state.get("pending_proposals", [])[:MAX_PROPOSALS_PER_RUN]:
        output = await _call_tool(state, "proposal.create", proposal)
        if output is None:
            break
        created.append(str(output["proposal_id"]))
    if state.get("status") != "refused" and state.get("memory_write"):
        if "memory.remember" in state["policy"].tools:
            await _call_tool(state, "memory.remember", state["memory_write"])
    state["proposal_ids"] = created
    _record(
        state, node="propose", latency_ms=(time.perf_counter() - started) * 1000, details={"proposals": len(created)}
    )
    return {}


async def _node_delegate(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    target = state["result"].get("routed_to")
    sub_run = await run_agent(
        state["ctx"].session,
        auth=state["auth"],
        agent=target,
        task=state["task"],
        params=state.get("params") or {},
        parent_run_id=state["ctx"].run_id,
        request=state.get("request"),
        embedding_guard=False,
    )
    state["result"] = {
        "routed_to": target,
        "authorized": True,
        "sub_run_id": str(sub_run.id),
        "sub_status": sub_run.status,
        "sub_result": sub_run.result,
    }
    _record(
        state,
        node="delegate",
        status="ok" if sub_run.status == "completed" else sub_run.status,
        latency_ms=(time.perf_counter() - started) * 1000,
        details={"delegated_to": target, "sub_run_id": str(sub_run.id)},
    )
    return {}


async def _node_finalize(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    if state["status"] == "running":
        state["status"] = "completed"
    state["provenance"] = {
        "method": "deterministic_planner_v1",
        "graph": state["agent"],
        "tools_used": list(state.get("tools_used", [])),
        "data_sources": sorted(set(state.get("tools_used", []))),
        "steps": len(state.get("steps", [])) + 1,
    }
    _record(state, node="finalize", latency_ms=(time.perf_counter() - started) * 1000)
    return {"status": state["status"]}


# --- per-agent behaviors -----------------------------------------------------


async def _gather_shopping(state: dict[str, Any]) -> None:
    params = state.get("params") or {}
    query = params.get("query") or state["task"] or ""
    result = await _call_tool(
        state,
        "catalog.search",
        {"query": query[:200], "limit": int(params.get("limit", 5)), "mode": params.get("mode", "hybrid")},
    )
    state["found"] = result or {}
    if state["status"] != "refused" and params.get("product_id"):
        product = await _call_tool(state, "catalog.product", {"product_id": params["product_id"]})
        state["product"] = product


async def _analyze_shopping(state: dict[str, Any]) -> dict[str, Any]:
    found = state.get("found") or {}
    items = found.get("items", [])
    result: dict[str, Any] = {"query": found.get("query", ""), "items": items, "compared": state.get("product")}
    proposals: list[dict[str, Any]] = []
    if (state.get("params") or {}).get("propose") and items:
        proposals.append(
            {
                "kind": "cart_draft",
                "title": "Cart draft from shopping search",
                "payload": {"items": [{"product_id": item["id"], "quantity": 1} for item in items[:3]]},
                "reasons": ["top_search_matches", "human_confirmation_required"],
            }
        )
    return {"result": result, "pending_proposals": proposals}


async def _gather_recommendation(state: dict[str, Any]) -> None:
    params = state.get("params") or {}
    result = await _call_tool(
        state,
        "ai.recommendations",
        {"limit": int(params.get("limit", 8)), "strategy": params.get("strategy", "hybrid")},
    )
    state["found"] = result or {}


async def _analyze_recommendation(state: dict[str, Any]) -> dict[str, Any]:
    found = state.get("found") or {}
    return {"result": {"strategy": found.get("strategy"), "items": found.get("items", [])}}


async def _gather_seller_intelligence(state: dict[str, Any]) -> None:
    params = state.get("params") or {}
    forecast = await _call_tool(state, "insights.forecast", {"days": int(params.get("days", 14))})
    if state["status"] == "refused":
        return
    alerts = await _call_tool(state, "insights.inventory_alerts", {})
    if state["status"] == "refused":
        return
    pricing = await _call_tool(state, "insights.pricing_suggestions", {})
    if state["status"] == "refused":
        return
    orders = await _call_tool(state, "orders.store_summary", {})
    recalled = await _call_tool(state, "memory.recall", {"key": "last_run"})
    state["found"] = {
        "forecast": forecast or {},
        "alerts": (alerts or {}).get("alerts", []),
        "pricing": (pricing or {}).get("suggestions", []),
        "orders": orders or {},
        "recalled": recalled or {},
    }


async def _analyze_seller_intelligence(state: dict[str, Any]) -> dict[str, Any]:
    found = state["found"]
    alerts = found["alerts"]
    pricing = found["pricing"]
    actionable = [item for item in pricing if item.get("action") != "keep"]
    forecast_items = found["forecast"].get("items", [])
    risky = [item for item in forecast_items if item.get("stockout_risk") in {"high", "medium"}]
    result = {
        "store_daily_forecast": found["forecast"].get("store_daily_forecast", []),
        "forecast_days": found["forecast"].get("days"),
        "stockout_risk_products": risky[:10],
        "inventory_alerts": alerts[:20],
        "inventory_alert_counts": {
            severity: sum(1 for alert in alerts if alert.get("severity") == severity)
            for severity in ("high", "medium", "low")
        },
        "actionable_pricing": actionable[:10],
        "orders": found["orders"],
        "previous_run": found["recalled"].get("value"),
    }
    proposals: list[dict[str, Any]] = []
    if (state.get("params") or {}).get("propose") and risky:
        proposals.append(
            {
                "kind": "listing_fix_suggestion",
                "title": "Review products with stockout risk",
                "payload": {"product_ids": [str(item["product_id"]) for item in risky[:5]]},
                "reasons": ["stockout_risk_detected"],
            }
        )
    memory_write = {
        "key": "last_run",
        "value": {
            "agent": "seller_intelligence",
            "at": utcnow().isoformat(),
            "alerts": len(alerts),
            "actionable_pricing": len(actionable),
            "risky_products": len(risky),
        },
    }
    return {"result": result, "pending_proposals": proposals, "memory_write": memory_write}


async def _gather_pricing(state: dict[str, Any]) -> None:
    suggestions = await _call_tool(state, "insights.pricing_suggestions", {})
    if state["status"] == "refused":
        return
    recalled = await _call_tool(state, "memory.recall", {"key": "last_run"})
    state["found"] = {"suggestions": (suggestions or {}).get("suggestions", []), "recalled": recalled or {}}


async def _analyze_pricing(state: dict[str, Any]) -> dict[str, Any]:
    suggestions = state["found"]["suggestions"]
    actionable = [item for item in suggestions if item.get("action") != "keep"]
    result = {
        "suggestions_total": len(suggestions),
        "actionable": actionable[:20],
        "kept": sum(1 for item in suggestions if item.get("action") == "keep"),
        "previous_run": state["found"]["recalled"].get("value"),
    }
    proposals: list[dict[str, Any]] = []
    if (state.get("params") or {}).get("propose"):
        for item in actionable[:MAX_PROPOSALS_PER_RUN]:
            proposals.append(
                {
                    "kind": "price_change_suggestion",
                    "title": f"Price suggestion for {item.get('name_en') or item.get('name_ar')}",
                    "payload": {
                        "product_id": str(item["product_id"]),
                        "current_price_cents": item["current_price_cents"],
                        "suggested_price_cents": item["suggested_price_cents"],
                        "reason": item["reason"],
                        "signals": item.get("signals", {}),
                    },
                    "reasons": [str(item.get("reason")), "bounded_change_applies_only_after_human_approval"],
                }
            )
    memory_write = {
        "key": "last_run",
        "value": {
            "agent": "pricing",
            "at": utcnow().isoformat(),
            "actionable": len(actionable),
            "total": len(suggestions),
        },
    }
    return {"result": result, "pending_proposals": proposals, "memory_write": memory_write}


async def _gather_forecasting(state: dict[str, Any]) -> None:
    params = state.get("params") or {}
    forecast = await _call_tool(state, "insights.forecast", {"days": int(params.get("days", 14))})
    if state["status"] == "refused":
        return
    orders = await _call_tool(state, "orders.store_summary", {})
    state["found"] = {"forecast": forecast or {}, "orders": orders or {}}


async def _analyze_forecasting(state: dict[str, Any]) -> dict[str, Any]:
    forecast = state["found"]["forecast"]
    items = forecast.get("items", [])
    result = {
        "method": forecast.get("method"),
        "baseline": forecast.get("baseline"),
        "days": forecast.get("days"),
        "store_daily_forecast": forecast.get("store_daily_forecast", []),
        "items": items[:20],
        "stockout_risk_count": sum(1 for item in items if item.get("stockout_risk") in {"high", "medium"}),
        "orders": state["found"]["orders"],
    }
    return {"result": result}


async def _gather_fraud(state: dict[str, Any]) -> None:
    params = state.get("params") or {}
    signals = await _call_tool(state, "insights.fraud_signals", {"limit": int(params.get("limit", 20))})
    state["found"] = signals or {}


async def _analyze_fraud(state: dict[str, Any]) -> dict[str, Any]:
    found = state["found"]
    flagged = found.get("flagged", [])
    result = {
        "method": found.get("method"),
        "threshold": found.get("threshold"),
        "scanned_orders": found.get("scanned_orders", 0),
        "flagged": flagged[:20],
        "auto_blocked": False,
    }
    proposals: list[dict[str, Any]] = []
    if (state.get("params") or {}).get("propose"):
        for entry in flagged[:5]:
            proposals.append(
                {
                    "kind": "fraud_review",
                    "title": f"Fraud review for order {entry.get('order_id')}",
                    "payload": {
                        "order_id": str(entry.get("order_id")),
                        "customer_id": str(entry.get("customer_id")),
                        "score": entry.get("score"),
                        "reasons": entry.get("reasons", []),
                    },
                    "reasons": [str(reason) for reason in entry.get("reasons", [])],
                }
            )
    return {"result": result, "pending_proposals": proposals}


async def _gather_support(state: dict[str, Any]) -> None:
    entries = await _call_tool(state, "support.kb_search", {"query": (state["task"] or "help")[:300], "limit": 3})
    if state["status"] == "refused":
        return
    order = None
    order_id = (state.get("params") or {}).get("order_id")
    if order_id:
        order = await _call_tool(state, "orders.lookup_for_support", {"order_id": order_id})
    state["found"] = {"entries": (entries or {}).get("entries", []), "order": order}


async def _analyze_support(state: dict[str, Any]) -> dict[str, Any]:
    entries = state["found"]["entries"]
    order = state["found"]["order"]
    lines = [entry["body"] for entry in entries]
    if order:
        lines.append(
            f"Order {order['order_id']} status is {order['status']}; total {order['total_cents']} {order['currency']}."
        )
    draft = " ".join(lines) if lines else "No matching local knowledge entry; escalate to a human agent."
    draft += " This is a draft reply; a human decides and sends it. No refund or cancellation is performed."
    result = {
        "draft_reply": draft,
        "references": [entry["id"] for entry in entries],
        "order": order,
        "performed_refund": False,
        "performed_cancellation": False,
    }
    proposals: list[dict[str, Any]] = []
    if (state.get("params") or {}).get("propose"):
        proposals.append(
            {
                "kind": "support_reply_draft",
                "title": "Support reply draft",
                "payload": {
                    "draft_reply": draft,
                    "references": result["references"],
                    "order_id": (order or {}).get("order_id"),
                },
                "reasons": ["grounded_in_local_kb", "human_sends_reply"],
            }
        )
    return {"result": result, "pending_proposals": proposals}


async def _gather_visual_search(state: dict[str, Any]) -> None:
    params = state.get("params") or {}
    found = await _call_tool(state, "visual.search", {"limit": int(params.get("limit", 8))})
    state["found"] = found or {}


async def _analyze_visual(state: dict[str, Any]) -> dict[str, Any]:
    found = state.get("found") or {}
    return {
        "result": {
            "model": found.get("model"),
            "items": found.get("items", []),
            "stored_upload": False,
        }
    }


async def _gather_inventory(state: dict[str, Any]) -> None:
    alerts = await _call_tool(state, "insights.inventory_alerts", {})
    if state["status"] == "refused":
        return
    forecast = await _call_tool(state, "insights.forecast", {"days": 14})
    if state["status"] == "refused":
        return
    recalled = await _call_tool(state, "memory.recall", {"key": "last_run"})
    state["found"] = {
        "alerts": (alerts or {}).get("alerts", []),
        "forecast": forecast or {},
        "recalled": recalled or {},
    }


async def _analyze_inventory(state: dict[str, Any]) -> dict[str, Any]:
    alerts = state["found"]["alerts"]
    result = {
        "alerts": alerts[:50],
        "counts_by_reason": {
            reason: sum(1 for alert in alerts if alert.get("reason") == reason)
            for reason in sorted({alert.get("reason", "") for alert in alerts})
        },
        "counts_by_severity": {
            severity: sum(1 for alert in alerts if alert.get("severity") == severity)
            for severity in ("high", "medium", "low")
        },
        "previous_run": state["found"]["recalled"].get("value"),
    }
    proposals: list[dict[str, Any]] = []
    if (state.get("params") or {}).get("propose"):
        for alert in alerts:
            if alert.get("suggested_reorder_units", 0) <= 0:
                continue
            proposals.append(
                {
                    "kind": "reorder_suggestion",
                    "title": f"Reorder {alert.get('name_en') or alert.get('name_ar')}",
                    "payload": {
                        "product_id": str(alert["product_id"]),
                        "suggested_reorder_units": alert["suggested_reorder_units"],
                        "reason": alert["reason"],
                        "severity": alert["severity"],
                        "days_of_cover": alert.get("days_of_cover"),
                    },
                    "reasons": [str(alert["reason"]), "quantity_only_after_human_approval"],
                }
            )
            if len(proposals) >= MAX_PROPOSALS_PER_RUN:
                break
    memory_write = {
        "key": "last_run",
        "value": {
            "agent": "inventory_intelligence",
            "at": utcnow().isoformat(),
            "alerts": len(alerts),
            "high": result["counts_by_severity"]["high"],
        },
    }
    return {"result": result, "pending_proposals": proposals, "memory_write": memory_write}


async def _gather_orchestrator(state: dict[str, Any]) -> None:
    routed = await _call_tool(state, "agents.route", {"task": (state["task"] or "")[:500]})
    state["found"] = routed or {}


async def _analyze_orchestrator(state: dict[str, Any]) -> dict[str, Any]:
    target = state["found"].get("agent", "shopping")
    policy = policies.get_policy(target)
    if policy is None or not _has_agent_access(state["auth"], policy):
        state["status"] = "refused"
        state["error"] = {"code": "forbidden_target", "message": "You cannot run the routed agent"}
        return {"result": {"routed_to": target, "authorized": False}}
    return {"result": {"routed_to": target, "authorized": True}, "delegate": target}


BEHAVIORS: dict[str, dict[str, Callable[[dict[str, Any]], Awaitable[Any]]]] = {
    "orchestrator": {"gather": _gather_orchestrator, "analyze": _analyze_orchestrator},
    "shopping": {"gather": _gather_shopping, "analyze": _analyze_shopping},
    "recommendation": {"gather": _gather_recommendation, "analyze": _analyze_recommendation},
    "seller_intelligence": {"gather": _gather_seller_intelligence, "analyze": _analyze_seller_intelligence},
    "pricing": {"gather": _gather_pricing, "analyze": _analyze_pricing},
    "forecasting": {"gather": _gather_forecasting, "analyze": _analyze_forecasting},
    "fraud_detection": {"gather": _gather_fraud, "analyze": _analyze_fraud},
    "customer_support": {"gather": _gather_support, "analyze": _analyze_support},
    "visual_search": {"gather": _gather_visual_search, "analyze": _analyze_visual},
    "inventory_intelligence": {"gather": _gather_inventory, "analyze": _analyze_inventory},
}


# --- graph compilation -------------------------------------------------------


def _after_validate(state: dict[str, Any]) -> str:
    return "gather" if state["status"] == "running" else "finalize"


def _after_gather(state: dict[str, Any]) -> str:
    return "analyze" if state["status"] == "running" else "finalize"


def _after_analyze(state: dict[str, Any]) -> str:
    if state["agent"] == "orchestrator":
        return "delegate" if state.get("delegate") else "finalize"
    if state.get("pending_proposals") or state.get("memory_write"):
        return "propose"
    return "finalize"


def build_graph(agent: str) -> CompiledStateGraph:
    graph = StateGraph(name=f"agent:{agent}")
    graph.add_node("validate", _node_validate)
    graph.add_node("gather", _node_gather)
    graph.add_node("analyze", _node_analyze)
    graph.add_node("propose", _node_propose)
    graph.add_node("delegate", _node_delegate)
    graph.add_node("finalize", _node_finalize)
    graph.set_entry_point("validate")
    graph.add_conditional_edges("validate", _after_validate, {"gather": "gather", "finalize": "finalize"})
    graph.add_conditional_edges("gather", _after_gather, {"analyze": "analyze", "finalize": "finalize"})
    graph.add_conditional_edges(
        "analyze",
        _after_analyze,
        {"propose": "propose", "delegate": "delegate", "finalize": "finalize"},
    )
    graph.add_edge("propose", "finalize")
    graph.add_edge("delegate", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile(max_steps=10)


COMPILED: dict[str, CompiledStateGraph] = {name: build_graph(name) for name in policies.AGENTS}


# --- run orchestration -------------------------------------------------------

_FORBIDDEN_PARAM_KEYS = frozenset({"store_id", "user_id", "requester_id", "role", "agent", "actor_id"})


def _validate_params(params: dict[str, Any] | None) -> dict[str, Any]:
    if params is None:
        return {}
    if not isinstance(params, dict):
        raise ApiError(422, "invalid_params", "params must be an object")
    if len(params) > 12:
        raise ApiError(422, "invalid_params", "Too many parameters")
    for key in params:
        if key in _FORBIDDEN_PARAM_KEYS:
            raise ApiError(422, "invalid_params", f"Parameter {key} cannot be supplied by the client")
    return params


async def run_agent(
    session: AsyncSession,
    *,
    auth: AuthContext,
    agent: str,
    task: str,
    params: dict[str, Any] | None = None,
    parent_run_id: uuid.UUID | None = None,
    image_bytes: bytes | None = None,
    request: Request | None = None,
    embedding_guard: bool = True,
) -> AgentRun:
    policy = policies.get_policy(agent)
    if policy is None:
        raise ApiError(422, "unknown_agent", "Unknown agent")
    require_agent_access(auth, policy)
    clean_params = _validate_params(params)
    sanitized_task, task_patterns = guard.sanitize_task(task)

    run = AgentRun(
        parent_run_id=parent_run_id,
        trace_id=uuid.uuid4().hex,
        agent=agent,
        requester_id=auth.user.id,
        requester_role=auth.user.role,
        store_id=auth.store_id,
        scope=policy.scope,
        task=sanitized_task,
        input={"params": clean_params, **({"image_bytes": len(image_bytes)} if image_bytes else {})},
        status="running",
        flags={"task_patterns": task_patterns},
    )
    session.add(run)
    await session.flush()

    ctx = ToolContext(
        session=session,
        user_id=auth.user.id,
        role=auth.user.role,
        store_id=auth.store_id,
        agent=agent,
        run_id=run.id,
        proposal_kinds=policy.proposal_kinds,
        image_bytes=image_bytes,
    )
    state: dict[str, Any] = {
        "agent": agent,
        "policy": policy,
        "ctx": ctx,
        "auth": auth,
        "request": request,
        "task": sanitized_task,
        "task_patterns": task_patterns,
        "params": clean_params,
        "status": "running",
        "error": None,
        "steps": [],
        "tools_used": [],
        "flags": {"task_patterns": task_patterns, "injection_detected": bool(task_patterns)},
    }
    started = time.perf_counter()
    state = await COMPILED[agent].ainvoke(state, config={"thread_id": run.trace_id, "recursion_limit": 10})
    duration_ms = round((time.perf_counter() - started) * 1000, 2)

    for index, step in enumerate(state.get("steps", []), start=1):
        session.add(
            AgentStep(
                run_id=run.id,
                index=index,
                node=step["node"],
                tool=step.get("tool"),
                effect=step.get("effect"),
                status=step.get("status", "ok"),
                latency_ms=int(round(step.get("latency_ms", 0))),
                details=step.get("details", {}),
            )
        )

    quarantine_hits = [{"source": hit["source"], "patterns": hit["patterns"]} for hit in ctx.quarantine_hits]
    flags = {
        "task_patterns": task_patterns,
        "quarantined_inputs": quarantine_hits,
        "injection_detected": bool(task_patterns or quarantine_hits),
        "human_approval_required": True,
    }
    run.status = state["status"]
    run.result = state.get("result") or {}
    run.provenance = state.get("provenance") or {}
    run.flags = flags
    run.steps_count = len(state.get("steps", []))
    run.duration_ms = int(round(duration_ms))
    if state.get("error"):
        run.result = {**(run.result or {}), "error": state["error"]}
    await session.flush()

    await record_audit(
        session,
        action="agent.run",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="agent_run",
        resource_id=run.id,
        store_id=auth.store_id,
        request=request,
        details={
            "agent": agent,
            "status": run.status,
            "steps": run.steps_count,
            "injection_detected": flags["injection_detected"],
            "parent_run_id": str(parent_run_id) if parent_run_id else None,
        },
    )
    return run


async def list_steps(session: AsyncSession, run_id: uuid.UUID) -> list[AgentStep]:
    return list(
        (await session.execute(select(AgentStep).where(AgentStep.run_id == run_id).order_by(AgentStep.index))).scalars()
    )


async def list_run_proposals(session: AsyncSession, run_id: uuid.UUID) -> list[AgentProposal]:
    return list(
        (
            await session.execute(
                select(AgentProposal)
                .where(AgentProposal.run_id == run_id)
                .order_by(AgentProposal.created_at, AgentProposal.id)
            )
        ).scalars()
    )


def _visible_runs(query: Any, auth: AuthContext) -> Any:
    role = Role(auth.user.role)
    if role in {Role.ADMIN, Role.SUPER_ADMIN}:
        return query
    conditions = [AgentRun.requester_id == auth.user.id]
    if auth.store_id is not None:
        conditions.append(AgentRun.store_id == auth.store_id)
    return query.where(or_(*conditions))


async def get_run(session: AsyncSession, auth: AuthContext, run_id: uuid.UUID) -> AgentRun:
    run = await session.get(AgentRun, run_id)
    if run is None:
        raise ApiError(404, "not_found", "Run not found")
    role = Role(auth.user.role)
    visible = (
        role in {Role.ADMIN, Role.SUPER_ADMIN}
        or run.requester_id == auth.user.id
        or (auth.store_id is not None and run.store_id == auth.store_id)
    )
    if not visible:
        raise ApiError(404, "not_found", "Run not found")
    return run


async def list_runs(session: AsyncSession, auth: AuthContext, *, limit: int = 20) -> list[AgentRun]:
    query = _visible_runs(select(AgentRun), auth).order_by(AgentRun.created_at.desc()).limit(limit)
    return list((await session.execute(query)).scalars())


def _visible_proposals(query: Any, auth: AuthContext) -> Any:
    role = Role(auth.user.role)
    if role in {Role.ADMIN, Role.SUPER_ADMIN}:
        return query
    conditions = [AgentProposal.requester_id == auth.user.id]
    if auth.store_id is not None:
        conditions.append(AgentProposal.store_id == auth.store_id)
    return query.where(or_(*conditions))


async def list_proposals(
    session: AsyncSession, auth: AuthContext, *, status: str | None = None, limit: int = 50
) -> list[AgentProposal]:
    query = _visible_proposals(select(AgentProposal), auth)
    if status:
        query = query.where(AgentProposal.status == status)
    query = query.order_by(AgentProposal.created_at.desc()).limit(limit)
    return list((await session.execute(query)).scalars())


async def decide_proposal(
    session: AsyncSession,
    *,
    auth: AuthContext,
    proposal_id: uuid.UUID,
    decision: str,
    note: str | None = None,
    request: Request | None = None,
) -> AgentProposal:
    if Role(auth.user.role) is Role.AI_AGENT:
        raise ApiError(403, "forbidden", "Agent accounts cannot approve proposals")
    proposal = await session.get(AgentProposal, proposal_id)
    if proposal is None:
        raise ApiError(404, "not_found", "Proposal not found")
    role = Role(auth.user.role)
    visible = (
        role in {Role.ADMIN, Role.SUPER_ADMIN}
        or proposal.requester_id == auth.user.id
        or (auth.store_id is not None and proposal.store_id == auth.store_id)
    )
    if not visible:
        raise ApiError(404, "not_found", "Proposal not found")
    agent_policy = policies.get_policy(proposal.agent)
    if agent_policy is not None:
        require_agent_access(auth, agent_policy)
    if proposal.status != "pending":
        raise ApiError(409, "already_decided", "Proposal was already decided")
    if decision not in {"approve", "reject"}:
        raise ApiError(422, "invalid_decision", "Decision must be approve or reject")

    proposal.status = "approved" if decision == "approve" else "rejected"
    proposal.decided_by = auth.user.id
    proposal.decided_at = utcnow()
    proposal.decision_note = guard.sanitize_text(note, max_len=400) or None
    await session.flush()

    await record_audit(
        session,
        action=f"agent_proposal.{proposal.status}",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="agent_proposal",
        resource_id=proposal.id,
        store_id=proposal.store_id,
        request=request,
        details={
            "agent": proposal.agent,
            "kind": proposal.kind,
            "payload": proposal.payload,
            "decision": proposal.status,
            "commerce_tables_changed": [],
        },
    )
    return proposal


async def record_feedback(
    session: AsyncSession,
    *,
    auth: AuthContext,
    run_id: uuid.UUID,
    rating: int,
    note: str | None,
    request: Request | None,
) -> AgentRun:
    run = await get_run(session, auth, run_id)
    run.flags = {
        **(run.flags or {}),
        "feedback": {"rating": rating, "note": guard.sanitize_text(note, max_len=300)},
    }
    await record_audit(
        session,
        action="agent.feedback",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="agent_run",
        resource_id=run.id,
        store_id=run.store_id,
        request=request,
        details={"rating": rating},
    )
    return run


def serialize_run(run: AgentRun, steps: list[AgentStep], proposals: list[AgentProposal]) -> dict[str, Any]:
    return {
        "id": str(run.id),
        "trace_id": run.trace_id,
        "parent_run_id": str(run.parent_run_id) if run.parent_run_id else None,
        "agent": run.agent,
        "scope": run.scope,
        "status": run.status,
        "task": run.task,
        "result": run.result or {},
        "provenance": run.provenance or {},
        "flags": run.flags or {},
        "duration_ms": run.duration_ms,
        "steps_count": run.steps_count,
        "created_at": ensure_utc(run.created_at).isoformat() if run.created_at else None,
        "steps": [
            {
                "index": step.index,
                "node": step.node,
                "tool": step.tool,
                "effect": step.effect,
                "status": step.status,
                "latency_ms": step.latency_ms,
                "details": step.details,
            }
            for step in steps
        ],
        "proposals": [serialize_proposal(proposal) for proposal in proposals],
    }


def serialize_proposal(proposal: AgentProposal) -> dict[str, Any]:
    return {
        "id": str(proposal.id),
        "run_id": str(proposal.run_id) if proposal.run_id else None,
        "agent": proposal.agent,
        "kind": proposal.kind,
        "title": proposal.title,
        "payload": proposal.payload,
        "reasons": proposal.reasons,
        "status": proposal.status,
        "decided_by": str(proposal.decided_by) if proposal.decided_by else None,
        "decided_at": ensure_utc(proposal.decided_at).isoformat() if proposal.decided_at else None,
        "decision_note": proposal.decision_note,
        "created_at": ensure_utc(proposal.created_at).isoformat() if proposal.created_at else None,
    }
