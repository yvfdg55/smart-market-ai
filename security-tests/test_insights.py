"""Operational intelligence: forecast, inventory alerts, pricing suggestions, fraud signals."""

from __future__ import annotations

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


def _staff(app, email: str, role: str) -> tuple[TestClient, str]:
    client = TestClient(app)
    _, token = register_and_login(client, email, role="CUSTOMER")
    set_role(email, role)
    enroll = client.post(f"{API}/auth/mfa/enroll", headers=csrf(token)).json()
    assert client.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(enroll["secret"]).now()},
        headers=csrf(token),
    ).status_code == 200
    return client, token


def _buy(customer, token: str, product_id: str, quantity: int = 1) -> dict:
    assert customer.post(
        f"{API}/cart/items", json={"product_id": product_id, "quantity": quantity}, headers=csrf(token)
    ).status_code == 201
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(token)).json()
    assert customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(token)).status_code == 200
    return order


def test_forecast_is_scoped_to_the_seller_store(app) -> None:
    seller_a, token_a, _ = make_seller(app, "fc-a@example.com", "fc-shop-a")
    product = create_product(seller_a, token_a, "fc-item", price_cents=5000, stock=6)
    seller_b, _token_b, _ = make_seller(app, "fc-b@example.com", "fc-shop-b")
    create_product(seller_b, _token_b, "fc-other", price_cents=5000, stock=9)

    customer, ctoken = make_customer(app, "fc-cust@example.com")
    _buy(customer, ctoken, product["id"], quantity=5)

    forecast = seller_a.get(f"{API}/seller/forecast?days=14")
    assert forecast.status_code == 200, forecast.text
    body = forecast.json()
    assert body["method"] == "weekday_blend_v1"
    assert body["days"] == 14
    assert len(body["store_daily_forecast"]) == 14
    items = body["items"]
    assert items and items[0]["product_id"] == product["id"]
    item = items[0]
    assert item["current_stock"] == 1
    assert item["avg_daily_units"] > 0
    assert len(item["daily_forecast"]) == 14
    assert item["stockout_risk"] in {"high", "medium"}
    assert item["expected_units_lead_time"] > 0

    other = seller_b.get(f"{API}/seller/forecast").json()["items"]
    assert all(entry["product_id"] != product["id"] for entry in other)

    assert customer.get(f"{API}/seller/forecast").status_code == 403
    assert TestClient(app).get(f"{API}/seller/forecast").status_code == 401

    lonely = TestClient(app)
    _, ltoken = register_and_login(lonely, "fc-nostore@example.com", role="SELLER")
    assert lonely.get(f"{API}/seller/forecast").status_code == 409
    assert csrf(ltoken)  # token exists; store check is what blocks it


def test_inventory_alerts_flag_stockout_dead_stock_and_scope(app) -> None:
    seller, token, _ = make_seller(app, "inv-a@example.com", "inv-shop-a")
    fast = create_product(seller, token, "inv-fast", price_cents=5000, stock=6)
    dead = create_product(seller, token, "inv-dead", price_cents=5000, stock=20)
    empty = create_product(seller, token, "inv-empty", price_cents=5000, stock=0)
    customer, ctoken = make_customer(app, "inv-cust@example.com")
    _buy(customer, ctoken, fast["id"], quantity=5)

    response = seller.get(f"{API}/seller/inventory-alerts")
    assert response.status_code == 200, response.text
    alerts = {alert["product_id"]: alert for alert in response.json()}
    assert alerts[fast["id"]]["reason"] == "stockout_risk"
    assert alerts[fast["id"]]["severity"] == "high"
    assert alerts[fast["id"]]["suggested_reorder_units"] >= 1
    assert alerts[dead["id"]]["reason"] == "dead_stock"
    assert alerts[empty["id"]]["reason"] == "out_of_stock"
    assert alerts[empty["id"]]["severity"] == "high"

    # The suggestions never change stock.
    assert seller.get(f"{API}/seller/products/{fast['id']}").json()["stock_quantity"] == 1

    other_seller, other_token, _ = make_seller(app, "inv-b@example.com", "inv-shop-b")
    create_product(other_seller, other_token, "inv-b-item", price_cents=5000, stock=0)
    other = other_seller.get(f"{API}/seller/inventory-alerts").json()
    assert all(alert["product_id"] != fast["id"] for alert in other)
    assert customer.get(f"{API}/seller/inventory-alerts").status_code == 403


def test_pricing_suggestions_are_bounded_and_read_only(app) -> None:
    admin, atoken = _staff(app, "pr-admin@example.com", "ADMIN")
    category = admin.post(
        f"{API}/admin/categories",
        json={"slug": "insights-cat", "name_ar": "أجهزة", "name_en": "Devices"},
        headers=csrf(atoken),
    )
    assert category.status_code == 201, category.text
    category_id = category.json()["id"]

    seller_market_a, token_a, _ = make_seller(app, "pr-market-a@example.com", "pr-market-a")
    seller_market_b, token_b, _ = make_seller(app, "pr-market-b@example.com", "pr-market-b")
    for client, token, slug in (
        (seller_market_a, token_a, "pr-med-1"),
        (seller_market_b, token_b, "pr-med-2"),
    ):
        response = client.post(
            f"{API}/seller/products",
            json={
                "slug": slug,
                "name_ar": "منتج مرجعي",
                "name_en": slug,
                "price_cents": 10000,
                "stock_quantity": 5,
                "status": "published",
                "category_id": category_id,
            },
            headers=csrf(token),
        )
        assert response.status_code == 201, response.text

    seller, token, _ = make_seller(app, "pr-seller@example.com", "pr-shop")

    def _create(slug: str, price: int) -> dict:
        response = seller.post(
            f"{API}/seller/products",
            json={
                "slug": slug,
                "name_ar": f"منتج {slug}",
                "name_en": slug,
                "price_cents": price,
                "stock_quantity": 10,
                "status": "published",
                "category_id": category_id,
            },
            headers=csrf(token),
        )
        assert response.status_code == 201, response.text
        return response.json()

    expensive = _create("pr-expensive", 30000)
    cheap = _create("pr-cheap", 5000)

    response = seller.get(f"{API}/seller/pricing-suggestions")
    assert response.status_code == 200, response.text
    by_id = {item["product_id"]: item for item in response.json()}
    assert set(by_id) == {expensive["id"], cheap["id"]}

    high = by_id[expensive["id"]]
    assert high["action"] == "lower"
    assert high["reason"] == "above_market"
    # Clamped to a 15% cut and never applied to the product itself.
    assert high["suggested_price_cents"] == round(30000 * 0.85)

    low = by_id[cheap["id"]]
    assert low["action"] == "raise"
    assert low["reason"] == "below_market"
    assert low["suggested_price_cents"] <= round(5000 * 1.15)
    assert low["signals"]["market_median_cents"] == 10000

    assert seller.get(f"{API}/seller/products/{expensive['id']}").json()["price_cents"] == 30000
    outsider, _ = make_customer(app, "pr-cust@example.com")
    assert outsider.get(f"{API}/seller/pricing-suggestions").status_code == 403


def test_fraud_signals_flag_only_suspicious_orders_without_writes(app) -> None:
    admin, _atoken = _staff(app, "fr-admin@example.com", "ADMIN")
    seller, stoken, _ = make_seller(app, "fr-seller@example.com", "fr-shop")
    expensive = create_product(seller, stoken, "fr-big", price_cents=60000, stock=5)
    cheap = create_product(seller, stoken, "fr-small", price_cents=2000, stock=5)

    big_buyer, btoken = make_customer(app, "fr-big-cust@example.com")
    big_order = _buy(big_buyer, btoken, expensive["id"])
    assert big_order["total_cents"] >= 50000
    small_buyer, stoken2 = make_customer(app, "fr-small-cust@example.com")
    _buy(small_buyer, stoken2, cheap["id"])

    assert TestClient(app).get(f"{API}/admin/fraud-signals").status_code == 401
    assert big_buyer.get(f"{API}/admin/fraud-signals").status_code == 403
    assert seller.get(f"{API}/admin/fraud-signals").status_code == 403

    default_view = admin.get(f"{API}/admin/fraud-signals")
    assert default_view.status_code == 200, default_view.text
    payload = default_view.json()
    assert payload["scanned_orders"] == 2
    # One signal (new account + high value) scores below the default threshold.
    assert all(flag["order_id"] != big_order["id"] for flag in payload["flagged"])

    sensitive = admin.get(f"{API}/admin/fraud-signals?threshold=30").json()
    flagged = {flag["order_id"]: flag for flag in sensitive["flagged"]}
    assert big_order["id"] in flagged
    assert "new_account_high_value" in flagged[big_order["id"]]["reasons"]
    assert flagged[big_order["id"]]["score"] >= 40

    # Nothing was cancelled or changed: the flagged order is still paid.
    orders = big_buyer.get(f"{API}/orders").json()
    assert len(orders) == 1
    assert orders[0]["status"] == "paid"

