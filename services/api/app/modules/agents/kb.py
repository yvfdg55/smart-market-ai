"""Local support knowledge base (offline, no external content)."""

from __future__ import annotations

import re

_KB_ENTRIES: tuple[dict[str, object], ...] = (
    {
        "id": "kb-returns",
        "title": "Return a product",
        "keywords": ("return", "refund", "إرجاع", "ارجاع", "استرداد", "مرتجع"),
        "body": "A customer can request a return from the order page within the return window. "
        "The seller reviews the request; a refund is issued only after the seller approves it. "
        "A support agent may explain the process but cannot approve a refund.",
    },
    {
        "id": "kb-shipping",
        "title": "Shipping and tracking",
        "keywords": ("shipping", "delivery", "tracking", "شحن", "توصيل", "تتبع"),
        "body": "Each store ships its own suborder and receives a tracking code when marked shipped. "
        "Shipping cost is a flat per-store fee shown at checkout.",
    },
    {
        "id": "kb-payment",
        "title": "Payment methods",
        "keywords": ("payment", "card", "cash", "دفع", "بطاقة", "كاش"),
        "body": "Payment is captured through the local payment simulator; an order stays pending "
        "payment until captured. No agent can transfer or refund money; only a human with the "
        "right permission can.",
    },
    {
        "id": "kb-account",
        "title": "Account recovery",
        "keywords": ("password", "login", "account", "كلمة المرور", "دخول", "حساب"),
        "body": "Password reset is requested from the login page and confirmed from the local mail "
        "sink link. Support never asks for a password or a verification code.",
    },
    {
        "id": "kb-seller",
        "title": "Seller store questions",
        "keywords": ("store", "product", "listing", "متجر", "منتج", "نشر"),
        "body": "Sellers create a store, add products as drafts, then publish them. Published "
        "products appear in search and recommendations after indexing.",
    },
    {
        "id": "kb-privacy",
        "title": "Privacy and data",
        "keywords": ("privacy", "data", "delete account", "خصوصية", "بيانات", "حذف الحساب"),
        "body": "Account deletion and data requests are handled by an administrator; agents never "
        "delete accounts or change roles.",
    },
)

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def search(query: str, limit: int = 3) -> list[dict[str, object]]:
    """Keyword match over the local knowledge base, deterministic by entry order."""
    tokens = {token.lower() for token in _TOKEN_RE.findall(query or "")}
    scored: list[tuple[int, int, dict[str, object]]] = []
    for index, entry in enumerate(_KB_ENTRIES):
        haystack = " ".join([str(entry["title"]), str(entry["body"]), " ".join(entry["keywords"])]).lower()
        score = sum(1 for token in tokens if token and token in haystack)
        if score > 0:
            scored.append((score, -index, entry))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [
        {"id": entry["id"], "title": entry["title"], "body": entry["body"]} for _score, _index, entry in scored[:limit]
    ]
