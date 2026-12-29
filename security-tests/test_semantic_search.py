"""Semantic search, similar products and recommendations: ranking, visibility and isolation."""

from __future__ import annotations

import os
import sqlite3
import uuid

import pyotp
from fastapi.testclient import TestClient

from testsupport import (
    API,
    create_product,
    csrf,
    make_customer,
    make_seller,
    register_and_login,
    set_role,
)

SHIPPING = {
    "name": "Customer Name",
    "phone": "+201000000000",
    "address": "12 Example Street",
    "city": "Cairo",
    "country": "EG",
}


def _embedding_count(product_id: str) -> int:
    path = os.environ["SMA_DATABASE_URL"].split("///", 1)[1]
    connection = sqlite3.connect(path)
    try:
        row = connection.execute(
            "SELECT COUNT(*) FROM product_embeddings WHERE product_id = ?", (uuid.UUID(product_id).hex,)
        ).fetchone()
        return int(row[0])
    finally:
        connection.close()


def _seed_catalog(app):
    seller, token, _ = make_seller(app, "sem-seller@example.com", "sem-shop")
    coffee = create_product(
        seller, token, "sem-coffee", price_cents=6000, stock=10, name_ar="قهوة عربية فاخرة", description_ar="بن محمص طازج"
    )
    tea = create_product(
        seller, token, "sem-tea", price_cents=4500, stock=10, name_ar="شاي أخضر عضوي", description_ar="أوراق شاي طبيعية"
    )
    phone = create_product(
        seller, token, "sem-phone", price_cents=25000, stock=5, name_ar="هاتف ذكي حديث", description_ar="شاشة كبيرة"
    )
    return seller, token, coffee, tea, phone


def test_semantic_search_beats_substring_baseline_and_hides_unpublished(app) -> None:
    seller, token, coffee, tea, _phone = _seed_catalog(app)
    draft = create_product(
        seller, token, "sem-draft", price_cents=1000, stock=3, status="draft", name_ar="قهوة سرية", description_ar="مخفية"
    )

    anon = TestClient(app)
    # Reordered query: substring baseline finds nothing, semantic search finds the coffee.
    baseline = anon.get(f"{API}/search/products?q=فاخرة%20قهوة&mode=keyword").json()
    assert baseline["items"] == []

    semantic = anon.get(f"{API}/search/products?q=فاخرة%20قهوة&mode=semantic")
    assert semantic.status_code == 200, semantic.text
    items = semantic.json()["items"]
    assert items, "semantic search returned no candidates"
    assert items[0]["id"] == coffee["id"]
    assert all(item["id"] != draft["id"] for item in items)

    hybrid = anon.get(f"{API}/search/products?q=قهوة%20عربية&mode=hybrid").json()
    assert hybrid["items"][0]["id"] == coffee["id"]

    for mode in ("semantic", "keyword", "hybrid"):
        results = anon.get(f"{API}/search/products?q=قهوة&mode={mode}").json()["items"]
        assert all(item["id"] != draft["id"] for item in results)

    # Only published products carry an embedding row.
    assert _embedding_count(coffee["id"]) == 1
    assert _embedding_count(draft["id"]) == 0

    # Archiving removes the product from the index and from search.
    archived = seller.delete(f"{API}/seller/products/{tea['id']}", headers=csrf(token))
    assert archived.status_code == 200, archived.text
    assert _embedding_count(tea["id"]) == 0
    after = anon.get(f"{API}/search/products?q=شاي%20أخضر&mode=semantic").json()["items"]
    assert all(item["id"] != tea["id"] for item in after)


def test_similar_products_rank_nearest_published_excluding_self(app) -> None:
    seller, token, coffee, tea, phone = _seed_catalog(app)
    coffee2 = create_product(
        seller, token, "sim-coffee2", price_cents=7000, stock=8, name_ar="قهوة تركية محمصة", description_ar="بن محمص"
    )
    anon = TestClient(app)

    similar = anon.get(f"{API}/catalog/products/{coffee['id']}/similar")
    assert similar.status_code == 200, similar.text
    rows = similar.json()["items"]
    assert rows, "no similar products returned"
    ids = [row["id"] for row in rows]
    assert all(item_id != coffee["id"] for item_id in ids)
    # The second coffee (shared name words and description) ranks first.
    assert ids[0] == coffee2["id"]
    assert {tea["id"], phone["id"]} <= set(ids)

    # Draft and archived products are not recommended and have no similar page.
    draft = create_product(
        seller, token, "sim-draft", price_cents=2000, stock=1, status="draft", name_ar="منتج مسودة"
    )
    assert anon.get(f"{API}/catalog/products/{draft['id']}/similar").status_code == 404
    assert anon.get(f"{API}/catalog/products/00000000-0000-0000-0000-000000000000/similar").status_code == 404
    assert draft["id"] not in ids


def test_recommendations_use_customer_signals_and_fall_back_to_popular(app) -> None:
    seller, _token, coffee, tea, phone = _seed_catalog(app)
    seller_b, token_b, _ = make_seller(app, "sem-seller-b@example.com", "sem-shop-b")
    hidden = create_product(
        seller_b, token_b, "sem-hidden", price_cents=9000, stock=4, status="draft", name_ar="قهوة مخفية"
    )

    customer, ctoken = make_customer(app, "sem-cust@example.com")
    assert customer.post(
        f"{API}/cart/items", json={"product_id": coffee["id"], "quantity": 1}, headers=csrf(ctoken)
    ).status_code == 201
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken)).json()
    assert customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(ctoken)).status_code == 200

    recs = customer.get(f"{API}/ai/recommendations")
    assert recs.status_code == 200, recs.text
    items = recs.json()["items"]
    assert items, "recommendations were empty"
    assert all(item["id"] not in (coffee["id"], hidden["id"]) for item in items)
    assert items[0]["reason"] == "content"
    assert items[0]["id"] == tea["id"] or items[0]["id"] == phone["id"]

    # A fresh customer has no signals: popular items, still never unpublished ones.
    other, _ = make_customer(app, "sem-cust-2@example.com")
    popular = other.get(f"{API}/ai/recommendations").json()["items"]
    assert popular and all(item["reason"] == "popular" for item in popular)
    assert all(item["id"] != hidden["id"] for item in popular)
    assert coffee["id"] in {item["id"] for item in popular}

    assert TestClient(app).get(f"{API}/ai/recommendations").status_code == 401
    assert seller.get(f"{API}/ai/recommendations").status_code == 403


def test_reindex_is_admin_only_and_restores_missing_vectors(app) -> None:
    seller, token, coffee, _tea, _phone = _seed_catalog(app)
    draft = create_product(
        seller, token, "re-draft", price_cents=1500, stock=2, status="draft", name_ar="مسودة فهرسة"
    )

    customer, ctoken = make_customer(app, "re-cust@example.com")
    assert customer.post(f"{API}/ai/index/rebuild", headers=csrf(ctoken)).status_code == 403
    assert TestClient(app).post(f"{API}/ai/index/rebuild").status_code == 401

    # Simulate a lost vector (e.g. a crashed indexing job).
    path = os.environ["SMA_DATABASE_URL"].split("///", 1)[1]
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "DELETE FROM product_embeddings WHERE product_id = ?", (uuid.UUID(coffee["id"]).hex,)
        )
        connection.commit()
    finally:
        connection.close()
    assert _embedding_count(coffee["id"]) == 0

    admin = TestClient(app)
    _, atoken = register_and_login(admin, "re-admin@example.com", role="CUSTOMER")
    set_role("re-admin@example.com", "ADMIN")
    enroll = admin.post(f"{API}/auth/mfa/enroll", headers=csrf(atoken)).json()
    assert admin.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(enroll["secret"]).now()},
        headers=csrf(atoken),
    ).status_code == 200
    rebuilt = admin.post(f"{API}/ai/index/rebuild", headers=csrf(atoken))
    assert rebuilt.status_code == 200, rebuilt.text
    assert rebuilt.json()["indexed"] >= 3
    assert _embedding_count(coffee["id"]) == 1
    assert _embedding_count(draft["id"]) == 0

    anon = TestClient(app)
    items = anon.get(f"{API}/search/products?q=قهوة%20عربية&mode=semantic").json()["items"]
    assert items and items[0]["id"] == coffee["id"]


def _buy(customer, token: str, product_id: str) -> None:
    assert customer.post(
        f"{API}/cart/items", json={"product_id": product_id, "quantity": 1}, headers=csrf(token)
    ).status_code == 201
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(token)).json()
    assert customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(token)).status_code == 200


def test_collaborative_recommendations_follow_co_purchases(app) -> None:
    _seller, _token, coffee, tea, phone = _seed_catalog(app)
    first, ftoken = make_customer(app, "cf-first@example.com")
    second, stoken = make_customer(app, "cf-second@example.com")
    target, ttoken = make_customer(app, "cf-target@example.com")

    # Two earlier buyers of coffee; one of them also bought tea.
    _buy(first, ftoken, coffee["id"])
    _buy(second, stoken, coffee["id"])
    _buy(second, stoken, tea["id"])
    _buy(target, ttoken, coffee["id"])

    collab = target.get(f"{API}/ai/recommendations?strategy=collaborative")
    assert collab.status_code == 200, collab.text
    payload = collab.json()
    assert payload["strategy"] == "collaborative"
    items = payload["items"]
    assert items, "no collaborative recommendations"
    assert items[0]["id"] == tea["id"]
    assert items[0]["reason"] == "collaborative"
    assert all(item["id"] != coffee["id"] for item in items)

    content = target.get(f"{API}/ai/recommendations?strategy=content").json()
    assert content["strategy"] == "content"
    assert all(item["reason"] == "content" for item in content["items"][:2])
    assert all(item["id"] != coffee["id"] for item in content["items"])

    hybrid = target.get(f"{API}/ai/recommendations").json()
    assert hybrid["strategy"] == "hybrid"
    assert hybrid["items"][0]["id"] == tea["id"]
    assert hybrid["items"][0]["reason"] in {"hybrid", "content", "collaborative"}

    # A customer with no purchases of their own gets no cross-customer leakage:
    # only public, published products, and popular fallback.
    new_customer, _ = make_customer(app, "cf-new@example.com")
    fresh = new_customer.get(f"{API}/ai/recommendations").json()
    assert all(item["reason"] == "popular" for item in fresh["items"])
    assert {item["id"] for item in fresh["items"]} <= {coffee["id"], tea["id"], phone["id"]}


def test_search_sort_options_order_results(app) -> None:
    _seller, _token, coffee, tea, phone = _seed_catalog(app)
    anon = TestClient(app)

    asc = anon.get(f"{API}/search/products?q=منتج&mode=semantic&sort=price_asc").json()
    assert asc["sort"] == "price_asc"
    prices = [item["price_cents"] for item in asc["items"]]
    assert prices == sorted(prices)
    desc = anon.get(f"{API}/search/products?q=منتج&mode=semantic&sort=price_desc").json()
    assert [item["price_cents"] for item in desc["items"]] == sorted(prices, reverse=True)
    newest = anon.get(f"{API}/search/products?q=منتج&mode=semantic&sort=newest").json()
    assert newest["sort"] == "newest"
    assert {item["id"] for item in newest["items"]} == {coffee["id"], tea["id"], phone["id"]}
    bad_sort = anon.get(f"{API}/search/products?q=منتج&sort=random")
    assert bad_sort.status_code == 422
