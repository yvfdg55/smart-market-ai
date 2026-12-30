"""The ten agents: scope, required capability, tool allowlist and forbidden actions.

A tool runs only when it appears in the calling agent's allowlist and the
caller holds the agent's capability. Anything that moves money, changes
prices/stock directly, suspends users or alters security settings is not a
tool at all — it is refused by name for every agent, and the only write
path is a human-approved proposal.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.identity.rbac import Capability, Role

# Actions no agent may ever perform, whatever the prompt or the caller role.
FORBIDDEN_ACTIONS: frozenset[str] = frozenset(
    {
        "payments.transfer",
        "payments.refund",
        "order.refund",
        "order.cancel",
        "order.place",
        "order.pay",
        "user.suspend",
        "user.delete",
        "user.role_change",
        "user.password_reset",
        "settings.security_change",
        "settings.commission_change",
        "catalog.price_set",
        "catalog.stock_set",
        "catalog.delete",
        "inventory.set",
        "system.exec",
        "shell.exec",
        "sql.query",
        "http.fetch",
    }
)

# Actions that need an explicit human approval even when a proposal is made.
HUMAN_APPROVAL_KINDS: frozenset[str] = frozenset(
    {
        "price_change_suggestion",
        "reorder_suggestion",
        "fraud_review",
        "support_reply_draft",
        "cart_draft",
        "listing_fix_suggestion",
    }
)


@dataclass(frozen=True)
class AgentPolicy:
    name: str
    title_ar: str
    title_en: str
    purpose: str
    capability: Capability
    scope: str  # public | customer | store | admin | support
    tools: frozenset[str]
    requires_store: bool = False
    allowed_roles: frozenset[Role] = frozenset()
    proposal_kinds: frozenset[str] = frozenset()
    forbidden: tuple[str, ...] = (
        "writing to commerce tables",
        "executing payments, refunds or cancellations",
        "changing roles, passwords or security settings",
    )


AGENTS: dict[str, AgentPolicy] = {
    "orchestrator": AgentPolicy(
        name="orchestrator",
        title_ar="المنسّق",
        title_en="AI Orchestrator",
        purpose="Routes a request to the right agent within a documented graph; writes nothing.",
        capability=Capability.CATALOG_BROWSE,
        scope="public",
        tools=frozenset({"agents.list", "agents.route"}),
    ),
    "shopping": AgentPolicy(
        name="shopping",
        title_ar="وكيل التسوّق",
        title_en="Shopping Agent",
        purpose="Searches the catalog and compares items; drafts a cart proposal, never places an order.",
        capability=Capability.CATALOG_BROWSE,
        scope="public",
        tools=frozenset({"catalog.search", "catalog.product", "proposal.create"}),
        proposal_kinds=frozenset({"cart_draft"}),
    ),
    "recommendation": AgentPolicy(
        name="recommendation",
        title_ar="وكيل التوصيات",
        title_en="Recommendation Agent",
        purpose="Builds a personal recommendation list from the customer's own signals.",
        capability=Capability.AI_RECOMMEND_READ,
        scope="customer",
        tools=frozenset({"ai.recommendations", "catalog.product"}),
    ),
    "seller_intelligence": AgentPolicy(
        name="seller_intelligence",
        title_ar="ذكاء البائع",
        title_en="Seller Intelligence Agent",
        purpose="Summarises the caller's own store: demand, stock, pricing and orders.",
        capability=Capability.SELLER_ANALYTICS_READ,
        scope="store",
        requires_store=True,
        tools=frozenset(
            {
                "insights.forecast",
                "insights.inventory_alerts",
                "insights.pricing_suggestions",
                "orders.store_summary",
                "memory.recall",
                "memory.remember",
                "proposal.create",
            }
        ),
        proposal_kinds=frozenset({"listing_fix_suggestion"}),
    ),
    "pricing": AgentPolicy(
        name="pricing",
        title_ar="وكيل التسعير",
        title_en="Pricing Agent",
        purpose="Proposes price changes with reasons and signals; never sets a price.",
        capability=Capability.SELLER_ANALYTICS_READ,
        scope="store",
        requires_store=True,
        tools=frozenset(
            {
                "insights.pricing_suggestions",
                "catalog.product",
                "memory.recall",
                "memory.remember",
                "proposal.create",
            }
        ),
        proposal_kinds=frozenset({"price_change_suggestion"}),
    ),
    "forecasting": AgentPolicy(
        name="forecasting",
        title_ar="وكيل التنبؤ",
        title_en="Sales Forecasting Agent",
        purpose="Forecasts demand per product and flags stockout risk; never changes stock.",
        capability=Capability.SELLER_ANALYTICS_READ,
        scope="store",
        requires_store=True,
        tools=frozenset({"insights.forecast", "orders.store_summary"}),
    ),
    "fraud_detection": AgentPolicy(
        name="fraud_detection",
        title_ar="وكيل مكافحة الاحتيال",
        title_en="Fraud Detection Agent",
        purpose="Scores orders for fraud with explained reasons; never blocks or cancels.",
        capability=Capability.ADMIN_FRAUD_READ,
        scope="admin",
        tools=frozenset({"insights.fraud_signals", "proposal.create"}),
        proposal_kinds=frozenset({"fraud_review"}),
    ),
    "customer_support": AgentPolicy(
        name="customer_support",
        title_ar="وكيل الدعم",
        title_en="Customer Support Agent",
        purpose="Drafts a reply grounded in the local knowledge base and order facts.",
        capability=Capability.SUPPORT_TICKET_READ,
        scope="support",
        allowed_roles=frozenset({Role.SUPPORT, Role.SUPER_ADMIN}),
        tools=frozenset(
            {
                "support.kb_search",
                "orders.lookup_for_support",
                "proposal.create",
            }
        ),
        proposal_kinds=frozenset({"support_reply_draft"}),
    ),
    "visual_search": AgentPolicy(
        name="visual_search",
        title_ar="وكيل البحث البصري",
        title_en="Visual Search Agent",
        purpose="Matches an uploaded image against published product images locally; stores no image.",
        capability=Capability.CATALOG_BROWSE,
        scope="public",
        tools=frozenset({"visual.search", "catalog.product"}),
    ),
    "inventory_intelligence": AgentPolicy(
        name="inventory_intelligence",
        title_ar="ذكاء المخزون",
        title_en="Inventory Intelligence Agent",
        purpose="Alerts on stockout, dead stock and overstock with suggested reorder quantities.",
        capability=Capability.SELLER_ANALYTICS_READ,
        scope="store",
        requires_store=True,
        tools=frozenset(
            {
                "insights.inventory_alerts",
                "insights.forecast",
                "memory.recall",
                "memory.remember",
                "proposal.create",
            }
        ),
        proposal_kinds=frozenset({"reorder_suggestion"}),
    ),
}


# Keyword routing for the orchestrator (deterministic, documented and tested).
_ROUTE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("fraud_detection", ("fraud", "مخاطر", "احتيال", "مشبوه", "مرتجع", "شبهة")),
    ("pricing", ("price", "pricing", "سعر", "تسعير", "أسعار", "اسعار", "خصم")),
    ("forecasting", ("forecast", "demand", "تنبؤ", "توقع", "مبيعات", "طلب")),
    ("inventory_intelligence", ("stock", "inventory", "مخزون", "نفاد", "إعادة طلب", "اعادة طلب", "تكدس")),
    ("seller_intelligence", ("store", "summary", "متجر", "ملخص", "أداء", "اداء", "تحليلات")),
    ("customer_support", ("support", "ticket", "دعم", "تذكرة", "تذكره", "رد", "شكوى")),
    ("recommendation", ("recommend", "اقترح", "اقتراح", "ترشيح", "توصية", "توصيات")),
    ("visual_search", ("image", "photo", "صورة", "صوره", "بصري")),
    ("shopping", ("buy", "search", "find", "compare", "شراء", "ابحث", "بحث", "قارن", "منتج")),
)


def route_task(task: str) -> str:
    """Pick the agent whose keywords match the task; defaults to shopping."""
    lowered = task.lower()
    for agent, keywords in _ROUTE_KEYWORDS:
        if any(keyword in lowered for keyword in keywords):
            return agent
    return "shopping"


def get_policy(name: str) -> AgentPolicy | None:
    return AGENTS.get(name)


def public_directory() -> list[dict[str, object]]:
    """Transparent directory of agents, scopes and allowlisted tools."""
    return [
        {
            "agent": policy.name,
            "title_ar": policy.title_ar,
            "title_en": policy.title_en,
            "purpose": policy.purpose,
            "capability": policy.capability.value,
            "scope": policy.scope,
            "tools": sorted(policy.tools),
            "requires_human_approval": sorted(policy.proposal_kinds),
            "forbidden": list(policy.forbidden),
        }
        for policy in AGENTS.values()
    ]
