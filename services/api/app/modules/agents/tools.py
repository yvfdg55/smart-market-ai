"""Allowlisted agent tools: validated input, scoped output, read-only or proposal only.

A tool is callable only when (1) it is not in ``FORBIDDEN_ACTIONS``, (2) it
exists in the registry, (3) the calling agent lists it in its allowlist, and
(4) its input passes the pydantic schema with ``extra="forbid"``. Store-scoped
tools take the store from the session's tenant context, never from input.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ApiError
from app.core.timeutil import ensure_utc, utcnow
from app.modules.agents import guard, kb, memory, policies, vision
from app.modules.agents.models import AgentProposal
from app.modules.ai import service as ai_service
from app.modules.catalog.models import Product
from app.modules.identity.rbac import Role
from app.modules.insights import service as insights_service
from app.modules.orders.models import Order, OrderItem, Suborder


class ToolDenied(Exception):
    """A tool call refused by policy (unknown, not allowlisted, forbidden, scoped out)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ToolContext:
    session: AsyncSession
    user_id: uuid.UUID
    role: str
    store_id: uuid.UUID | None
    agent: str
    run_id: uuid.UUID | None
    proposal_kinds: frozenset[str] = frozenset()
    image_bytes: bytes | None = None
    quarantine_hits: list[dict[str, Any]] = field(default_factory=list)

    def inspect_text(self, text: str | None, *, source: str) -> str:
        """Sanitize untrusted text and record any injection pattern in the trace."""
        hits = guard.detect_injection(text or "")
        if hits:
            self.quarantine_hits.append({"source": source, "patterns": hits})
        return guard.sanitize_text(text)

    @property
    def is_admin(self) -> bool:
        return self.role in {Role.ADMIN.value, Role.SUPER_ADMIN.value}


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SearchIn(_StrictModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=5, ge=1, le=20)
    mode: str = Field(default="hybrid", pattern="^(semantic|keyword|hybrid)$")


class ProductIn(_StrictModel):
    product_id: uuid.UUID


class RecommendationsIn(_StrictModel):
    limit: int = Field(default=8, ge=1, le=20)
    strategy: str = Field(default="hybrid", pattern="^(content|collaborative|hybrid)$")


class ForecastIn(_StrictModel):
    days: int = Field(default=14, ge=1, le=30)


class EmptyIn(_StrictModel):
    pass


class FraudIn(_StrictModel):
    limit: int = Field(default=20, ge=1, le=50)


class SupportLookupIn(_StrictModel):
    order_id: uuid.UUID


class KbSearchIn(_StrictModel):
    query: str = Field(min_length=1, max_length=300)
    limit: int = Field(default=3, ge=1, le=6)


class MemoryRecallIn(_StrictModel):
    key: str = Field(min_length=1, max_length=80)


class MemoryRememberIn(_StrictModel):
    key: str = Field(min_length=1, max_length=80)
    value: dict[str, Any] = Field(default_factory=dict)


class ProposalCreateIn(_StrictModel):
    kind: str = Field(min_length=1, max_length=48)
    title: str = Field(min_length=1, max_length=200)
    payload: dict[str, Any] = Field(default_factory=dict)
    reasons: list[str] = Field(default_factory=list, max_length=10)


class VisualSearchIn(_StrictModel):
    limit: int = Field(default=8, ge=1, le=20)


class RouteIn(_StrictModel):
    task: str = Field(min_length=1, max_length=500)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    effect: str  # read | propose
    input_model: type[BaseModel]
    handler: Callable[[Any, ToolContext], Awaitable[dict[str, Any]]]
    requires_store: bool = False
    admin_only: bool = False


def _product_summary(product: Product, *, score: float | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": str(product.id),
        "slug": product.slug,
        "name_ar": guard.sanitize_text(product.name_ar, max_len=200),
        "name_en": guard.sanitize_text(product.name_en, max_len=200),
        "price_cents": product.price_cents,
        "currency": product.currency,
        "stock_quantity": product.stock_quantity,
        "store_id": str(product.store_id),
    }
    if score is not None:
        item["score"] = round(score, 6)
    return item


async def _catalog_search(payload: SearchIn, ctx: ToolContext) -> dict[str, Any]:
    query = ctx.inspect_text(payload.query, source="tool:catalog.search.query")
    if not query:
        raise ToolDenied("invalid_tool_input", "Search query is empty after sanitization")
    rows = await ai_service.search_products(ctx.session, query, mode=payload.mode, limit=payload.limit)
    items = [_product_summary(product, score=score) for product, score in rows]
    return {"query": query, "mode": payload.mode, "items": items, "untrusted_data": True}


async def _catalog_product(payload: ProductIn, ctx: ToolContext) -> dict[str, Any]:
    product = await ctx.session.get(Product, payload.product_id)
    if product is None:
        raise ToolDenied("not_found", "Product not found")
    visible = (
        product.status == "published" or ctx.is_admin or (ctx.store_id is not None and product.store_id == ctx.store_id)
    )
    if not visible:
        raise ToolDenied("not_found", "Product not found")
    summary = _product_summary(product)
    summary["description_ar"] = guard.wrap_untrusted(product.description_ar, max_len=1200)
    summary["description_en"] = guard.wrap_untrusted(product.description_en, max_len=1200)
    ctx.inspect_text(product.description_ar + " " + product.description_en, source="product.description")
    summary["untrusted_data"] = True
    summary["status"] = product.status
    return summary


async def _ai_recommendations(payload: RecommendationsIn, ctx: ToolContext) -> dict[str, Any]:
    rows = await ai_service.recommend_for_customer(
        ctx.session, ctx.user_id, limit=payload.limit, strategy=payload.strategy
    )
    return {
        "strategy": payload.strategy,
        "items": [{**_product_summary(product, score=score), "reason": reason} for product, score, reason in rows],
    }


async def _insights_forecast(payload: ForecastIn, ctx: ToolContext) -> dict[str, Any]:
    assert ctx.store_id is not None
    data = await insights_service.seller_forecast(ctx.session, ctx.store_id, days=payload.days)
    return _jsonable(data)


async def _insights_inventory_alerts(_payload: EmptyIn, ctx: ToolContext) -> dict[str, Any]:
    assert ctx.store_id is not None
    alerts = await insights_service.inventory_alerts(ctx.session, ctx.store_id)
    return _jsonable({"alerts": alerts})


async def _insights_pricing(_payload: EmptyIn, ctx: ToolContext) -> dict[str, Any]:
    assert ctx.store_id is not None
    suggestions = await insights_service.pricing_suggestions(ctx.session, ctx.store_id)
    return _jsonable({"suggestions": suggestions})


async def _insights_fraud(payload: FraudIn, ctx: ToolContext) -> dict[str, Any]:
    data = await insights_service.fraud_signals(ctx.session, limit=payload.limit)
    return _jsonable(data)


async def _orders_store_summary(_payload: EmptyIn, ctx: ToolContext) -> dict[str, Any]:
    assert ctx.store_id is not None
    rows = (await ctx.session.execute(select(Suborder).where(Suborder.store_id == ctx.store_id))).scalars()
    by_status: dict[str, int] = {}
    net_revenue = 0
    recent = 0
    now = utcnow()
    for suborder in rows:
        by_status[suborder.status] = by_status.get(suborder.status, 0) + 1
        if suborder.status not in {"pending_payment", "cancelled"}:
            net_revenue += int(suborder.seller_net_cents)
        if (now - ensure_utc(suborder.created_at)).days <= 30:
            recent += 1
    return {
        "orders": sum(by_status.values()),
        "by_status": by_status,
        "net_revenue_cents": net_revenue,
        "orders_last_30_days": recent,
        "scoped_to": "caller_store",
    }


async def _orders_support_lookup(payload: SupportLookupIn, ctx: ToolContext) -> dict[str, Any]:
    order = await ctx.session.get(Order, payload.order_id)
    if order is None:
        raise ToolDenied("not_found", "Order not found")
    suborders = (await ctx.session.execute(select(Suborder).where(Suborder.order_id == order.id))).scalars().all()
    items = (
        (
            await ctx.session.execute(
                select(OrderItem)
                .join(Suborder, Suborder.id == OrderItem.suborder_id)
                .where(Suborder.order_id == order.id)
            )
        )
        .scalars()
        .all()
    )
    return {
        "order_id": str(order.id),
        "status": order.status,
        "total_cents": order.total_cents,
        "currency": order.currency,
        "placed_at": ensure_utc(order.created_at).isoformat(),
        "suborders": [{"store_id": str(sub.store_id), "status": sub.status} for sub in suborders],
        "items": [
            {
                "name_ar": guard.sanitize_text(item.name_ar, max_len=200),
                "name_en": guard.sanitize_text(item.name_en, max_len=200),
                "quantity": item.quantity,
                "unit_price_cents": item.unit_price_cents,
            }
            for item in items
        ],
    }


async def _support_kb_search(payload: KbSearchIn, ctx: ToolContext) -> dict[str, Any]:
    query = ctx.inspect_text(payload.query, source="tool:support.kb_search.query")
    entries = kb.search(query, limit=payload.limit)
    return {"query": query, "entries": entries}


async def _memory_recall(payload: MemoryRecallIn, ctx: ToolContext) -> dict[str, Any]:
    scope = memory.scope_for(ctx.store_id, ctx.user_id)
    if scope is None:
        raise ToolDenied("scope_required", "No memory scope for this caller")
    value = await memory.recall(ctx.session, agent=ctx.agent, scope_kind=scope[0], scope_id=scope[1], key=payload.key)
    return {"key": payload.key, "found": value is not None, "value": value}


async def _memory_remember(payload: MemoryRememberIn, ctx: ToolContext) -> dict[str, Any]:
    scope = memory.scope_for(ctx.store_id, ctx.user_id)
    if scope is None:
        raise ToolDenied("scope_required", "No memory scope for this caller")
    if len(json.dumps(payload.value, ensure_ascii=False)) > 4000:
        raise ToolDenied("invalid_tool_input", "Memory value is too large")
    await memory.remember(
        ctx.session,
        agent=ctx.agent,
        scope_kind=scope[0],
        scope_id=scope[1],
        key=payload.key,
        value=payload.value,
    )
    return {"key": payload.key, "stored": True, "scope": scope[0]}


async def _proposal_create(payload: ProposalCreateIn, ctx: ToolContext) -> dict[str, Any]:
    if payload.kind not in ctx.proposal_kinds:
        raise ToolDenied("proposal_kind_not_allowed", "This agent cannot create that proposal kind")
    if payload.kind not in policies.HUMAN_APPROVAL_KINDS:
        raise ToolDenied("proposal_kind_not_allowed", "Proposal kind needs human approval policy")
    if len(json.dumps(payload.payload, ensure_ascii=False)) > 8000:
        raise ToolDenied("invalid_tool_input", "Proposal payload is too large")
    proposal = AgentProposal(
        run_id=ctx.run_id,
        agent=ctx.agent,
        store_id=ctx.store_id,
        requester_id=ctx.user_id,
        kind=payload.kind,
        title=guard.sanitize_text(payload.title, max_len=200),
        payload=payload.payload,
        reasons=[guard.sanitize_text(reason, max_len=300) for reason in payload.reasons],
        status="pending",
    )
    ctx.session.add(proposal)
    await ctx.session.flush()
    return {
        "proposal_id": str(proposal.id),
        "kind": proposal.kind,
        "status": "pending",
        "requires_human_approval": True,
    }


async def _visual_search(payload: VisualSearchIn, ctx: ToolContext) -> dict[str, Any]:
    if not ctx.image_bytes:
        raise ToolDenied("image_required", "Visual search needs an uploaded image")
    try:
        rows = await vision.search(ctx.session, ctx.image_bytes, limit=payload.limit)
    except ApiError as exc:
        raise ToolDenied("invalid_image", exc.message) from exc
    return {
        "model": vision.VISUAL_MODEL,
        "items": [{**_product_summary(product, score=score), "similarity": score} for product, score in rows],
        "stored_upload": False,
    }


async def _agents_list(_payload: EmptyIn, _ctx: ToolContext) -> dict[str, Any]:
    return {"agents": policies.public_directory()}


async def _agents_route(payload: RouteIn, ctx: ToolContext) -> dict[str, Any]:
    task = ctx.inspect_text(payload.task, source="tool:agents.route.task")
    return {"agent": policies.route_task(task), "method": "keyword_rules_v1"}


def _jsonable(value: Any) -> Any:
    """Convert UUIDs/datetimes from service payloads into JSON-safe values."""
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    return value


TOOLS: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (
        ToolSpec(
            "catalog.search", "Search published products (semantic/keyword/hybrid)", "read", SearchIn, _catalog_search
        ),
        ToolSpec("catalog.product", "Read one product visible to the caller", "read", ProductIn, _catalog_product),
        ToolSpec(
            "ai.recommendations",
            "Personal recommendations for the caller",
            "read",
            RecommendationsIn,
            _ai_recommendations,
        ),
        ToolSpec(
            "insights.forecast", "Seller demand forecast", "read", ForecastIn, _insights_forecast, requires_store=True
        ),
        ToolSpec(
            "insights.inventory_alerts",
            "Seller inventory alerts",
            "read",
            EmptyIn,
            _insights_inventory_alerts,
            requires_store=True,
        ),
        ToolSpec(
            "insights.pricing_suggestions",
            "Seller pricing suggestions",
            "read",
            EmptyIn,
            _insights_pricing,
            requires_store=True,
        ),
        ToolSpec("insights.fraud_signals", "Admin fraud signals", "read", FraudIn, _insights_fraud, admin_only=True),
        ToolSpec(
            "orders.store_summary",
            "Seller store order summary",
            "read",
            EmptyIn,
            _orders_store_summary,
            requires_store=True,
        ),
        ToolSpec(
            "orders.lookup_for_support", "Read one order for support", "read", SupportLookupIn, _orders_support_lookup
        ),
        ToolSpec(
            "support.kb_search", "Search the local support knowledge base", "read", KbSearchIn, _support_kb_search
        ),
        ToolSpec("memory.recall", "Recall scoped agent memory", "read", MemoryRecallIn, _memory_recall),
        ToolSpec("memory.remember", "Write scoped agent memory", "propose", MemoryRememberIn, _memory_remember),
        ToolSpec(
            "proposal.create",
            "Create a human-approved proposal (never a commerce write)",
            "propose",
            ProposalCreateIn,
            _proposal_create,
        ),
        ToolSpec(
            "visual.search",
            "Match an uploaded image against published product images",
            "read",
            VisualSearchIn,
            _visual_search,
        ),
        ToolSpec("agents.list", "List agents and their allowlisted tools", "read", EmptyIn, _agents_list),
        ToolSpec("agents.route", "Route a task to an agent", "read", RouteIn, _agents_route),
    )
}


@dataclass
class ToolResult:
    tool: str
    effect: str
    output: dict[str, Any]
    latency_ms: float


async def invoke_tool(
    name: str,
    payload: dict[str, Any] | BaseModel | None,
    ctx: ToolContext,
    allowed: frozenset[str],
) -> ToolResult:
    """Run one allowlisted tool after every guard (policy, schema, scope)."""
    import time

    if name in policies.FORBIDDEN_ACTIONS:
        raise ToolDenied("forbidden_action", f"Action {name} is forbidden for every agent")
    spec = TOOLS.get(name)
    if spec is None:
        raise ToolDenied("unknown_tool", f"Unknown tool: {name}")
    if name not in allowed:
        raise ToolDenied("tool_not_allowed", f"Tool {name} is not in this agent's allowlist")
    if spec.requires_store and ctx.store_id is None:
        raise ToolDenied("store_required", "This tool needs a store-scoped session")
    if spec.admin_only and not ctx.is_admin:
        raise ToolDenied("forbidden_action", "This tool is restricted to administrators")

    raw = payload.model_dump() if isinstance(payload, BaseModel) else (payload or {})
    if not isinstance(raw, dict):
        raise ToolDenied("invalid_tool_input", "Tool input must be an object")
    try:
        validated = spec.input_model.model_validate(raw)
    except ValidationError as exc:
        errors = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()]
        raise ToolDenied("invalid_tool_input", "Invalid tool input: " + "; ".join(errors[:3])) from exc

    started = time.perf_counter()
    output = await spec.handler(validated, ctx)
    elapsed = round((time.perf_counter() - started) * 1000, 2)
    return ToolResult(tool=name, effect=spec.effect, output=output, latency_ms=elapsed)
