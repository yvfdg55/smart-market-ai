"""Roles, capabilities and the deny-by-default capability matrix.

The matrix is the single place that decides what a role may do. Adding a
capability means naming it here and giving it to the roles that need it;
anything not listed is refused.
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    SUPER_ADMIN = "SUPER_ADMIN"
    ADMIN = "ADMIN"
    SELLER = "SELLER"
    CUSTOMER = "CUSTOMER"
    SUPPORT = "SUPPORT"
    AI_AGENT = "AI_AGENT"


class Capability(StrEnum):
    CATALOG_BROWSE = "catalog.browse"
    CART_MANAGE = "cart.manage"
    ORDER_PLACE = "order.place"
    ORDER_READ_OWN = "order.read_own"
    ORDER_RETURN_REQUEST = "order.return.request"

    SELLER_STORE_READ = "seller.store.read"
    SELLER_STORE_WRITE = "seller.store.write"
    SELLER_PRODUCT_MANAGE = "seller.product.manage"
    SELLER_ORDER_READ = "seller.order.read"
    SELLER_ANALYTICS_READ = "seller.analytics.read"
    SELLER_RETURN_MANAGE = "seller.return.manage"
    SELLER_COUPON_MANAGE = "seller.coupon.manage"

    ADMIN_USER_READ = "admin.user.read"
    ADMIN_USER_MANAGE = "admin.user.manage"
    ADMIN_ROLE_ASSIGN = "admin.role.assign"
    ADMIN_STORE_READ = "admin.store.read"
    ADMIN_AUDIT_READ = "admin.audit.read"
    ADMIN_ORDER_READ = "admin.order.read"
    ADMIN_COMMISSION_READ = "admin.commission.read"
    ADMIN_CATEGORY_MANAGE = "admin.category.manage"
    ADMIN_ANALYTICS_READ = "admin.analytics.read"
    ADMIN_PRODUCT_MODERATE = "admin.product.moderate"
    ADMIN_SETTINGS_MANAGE = "admin.settings.manage"
    ADMIN_AI_MANAGE = "admin.ai.manage"
    ADMIN_FRAUD_READ = "admin.fraud.read"
    ADMIN_COUPONS_MANAGE = "admin.coupons.manage"
    ADMIN_REVIEW_MODERATE = "admin.review.moderate"
    ADMIN_REFUND_EXECUTE = "admin.refund.execute"
    AI_RECOMMEND_READ = "ai.recommend"

    SUPPORT_TICKET_READ = "support.ticket.read"
    WISHLIST_MANAGE = "wishlist.manage"
    REVIEW_WRITE = "review.write"
    QUESTION_ASK = "question.ask"
    QUESTION_ANSWER = "question.answer"
    ADDRESS_MANAGE = "address.manage"
    SUPPORT_TICKET_CREATE = "support.ticket.create"
    SUPPORT_TICKET_MANAGE = "support.ticket.manage"

    AI_TOOL_INVOKE = "ai.tool.invoke"


ROLE_CAPABILITIES: dict[Role, frozenset[Capability]] = {
    Role.SUPER_ADMIN: frozenset(Capability),
    Role.ADMIN: frozenset(
        {
            Capability.CATALOG_BROWSE,
            Capability.ADMIN_USER_READ,
            Capability.ADMIN_USER_MANAGE,
            Capability.ADMIN_STORE_READ,
            Capability.ADMIN_AUDIT_READ,
            Capability.ADMIN_ORDER_READ,
            Capability.ADMIN_COMMISSION_READ,
            Capability.ADMIN_CATEGORY_MANAGE,
            Capability.ADMIN_ANALYTICS_READ,
            Capability.ADMIN_PRODUCT_MODERATE,
            Capability.ADMIN_AI_MANAGE,
            Capability.ADMIN_FRAUD_READ,
            Capability.ADMIN_COUPONS_MANAGE,
            Capability.ADMIN_REVIEW_MODERATE,
            Capability.ADMIN_REFUND_EXECUTE,
        }
    ),
    Role.SELLER: frozenset(
        {
            Capability.CATALOG_BROWSE,
            Capability.ORDER_READ_OWN,
            Capability.SELLER_STORE_READ,
            Capability.SELLER_STORE_WRITE,
            Capability.SELLER_PRODUCT_MANAGE,
            Capability.SELLER_ORDER_READ,
            Capability.SELLER_ANALYTICS_READ,
            Capability.SELLER_RETURN_MANAGE,
            Capability.SELLER_COUPON_MANAGE,
            Capability.SUPPORT_TICKET_CREATE,
            Capability.SUPPORT_TICKET_READ,
            Capability.QUESTION_ANSWER,
        }
    ),
    Role.CUSTOMER: frozenset(
        {
            Capability.CATALOG_BROWSE,
            Capability.CART_MANAGE,
            Capability.ORDER_PLACE,
            Capability.ORDER_READ_OWN,
            Capability.ORDER_RETURN_REQUEST,
            Capability.SUPPORT_TICKET_CREATE,
            Capability.SUPPORT_TICKET_READ,
            Capability.WISHLIST_MANAGE,
            Capability.REVIEW_WRITE,
            Capability.QUESTION_ASK,
            Capability.ADDRESS_MANAGE,
            Capability.AI_RECOMMEND_READ,
        }
    ),
    Role.SUPPORT: frozenset(
        {
            Capability.CATALOG_BROWSE,
            Capability.SUPPORT_TICKET_READ,
            Capability.SUPPORT_TICKET_MANAGE,
        }
    ),
    Role.AI_AGENT: frozenset(
        {
            Capability.CATALOG_BROWSE,
            Capability.AI_TOOL_INVOKE,
        }
    ),
}

# Roles that must have second-factor authentication before using their capabilities.
MFA_REQUIRED_ROLES: frozenset[Role] = frozenset({Role.ADMIN, Role.SUPER_ADMIN, Role.SUPPORT})

# Roles a person may take at public registration (elevated roles are granted, never self-chosen).
SELF_REGISTRATION_ROLES: frozenset[Role] = frozenset({Role.CUSTOMER, Role.SELLER})

# Roles that may also act as a customer (all of them can browse; sellers buy too).
SHOPPING_ROLES: frozenset[Role] = frozenset({Role.CUSTOMER, Role.SELLER})


def capabilities_for(role: Role) -> frozenset[Capability]:
    """Capabilities held by ``role`` (never raises for unknown roles)."""
    return ROLE_CAPABILITIES.get(role, frozenset())


def has_capability(role: Role, capability: Capability) -> bool:
    """Deny by default: only capabilities explicitly granted are allowed."""
    return capability in ROLE_CAPABILITIES.get(role, frozenset())
