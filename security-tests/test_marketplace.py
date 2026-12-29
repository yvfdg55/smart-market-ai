"""Marketplace flow: cart, multi-vendor checkout, payment, shipping, returns, notifications."""

from __future__ import annotations

from fastapi.testclient import TestClient

from testsupport import API, create_product, csrf, make_customer, make_seller

SHIPPING = {
    "name": "Customer Name",
    "phone": "+201000000000",
    "address": "12 Example Street",
    "city": "Cairo",
    "country": "EG",
}


def _add(customer, token, product_id, quantity=1):
    return customer.post(
        f"{API}/cart/items",
        json={"product_id": product_id, "quantity": quantity},
        headers=csrf(token),
    )


def test_checkout_splits_order_across_stores_and_records_commission(app) -> None:
    seller_a, token_a, store_a = make_seller(app, "mk-a@example.com", "mk-shop-a")
    seller_b, token_b, store_b = make_seller(app, "mk-b@example.com", "mk-shop-b")
    product_a = create_product(seller_a, token_a, "item-a", price_cents=10000, stock=5)
    product_b = create_product(seller_b, token_b, "item-b", price_cents=20000, stock=2)

    customer, ctoken = make_customer(app, "mk-cust@example.com")
    assert _add(customer, ctoken, product_a["id"], 2).status_code == 201
    cart = _add(customer, ctoken, product_b["id"], 1).json()
    assert cart["subtotal_cents"] == 40000
    assert len(cart["items"]) == 2

    checkout = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken))
    assert checkout.status_code == 201, checkout.text
    order = checkout.json()
    assert order["status"] == "pending_payment"
    assert order["subtotal_cents"] == 40000
    assert order["shipping_cents"] == 6000
    assert order["total_cents"] == 46000
    assert len(order["suborders"]) == 2

    sub_a = next(s for s in order["suborders"] if s["store_id"] == store_a)
    sub_b = next(s for s in order["suborders"] if s["store_id"] == store_b)
    assert sub_a["subtotal_cents"] == 20000
    assert sub_a["commission_rate_bps"] == 500
    assert sub_a["commission_cents"] == 1000
    assert sub_a["seller_net_cents"] == 22000
    assert sub_a["total_cents"] == 23000
    assert sub_b["commission_cents"] == 1000

    # The cart is empty and stock was reserved.
    assert customer.get(f"{API}/cart").json()["items"] == []
    assert seller_a.get(f"{API}/seller/products/{product_a['id']}").json()["stock_quantity"] == 3
    assert seller_b.get(f"{API}/seller/products/{product_b['id']}").json()["stock_quantity"] == 1

    # Pay with the local provider.
    paid = customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(ctoken))
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "paid"
    assert all(sub["status"] == "paid" for sub in paid.json()["suborders"])

    # Seller A's ledger: sale in, commission out, net equals seller_net.
    entries = seller_a.get(f"{API}/seller/transactions").json()
    net = sum(entry["amount_cents"] for entry in entries)
    assert net == sub_a["seller_net_cents"]
    assert {entry["entry_type"] for entry in entries} == {"sale", "commission"}

    # Seller B cannot see or ship seller A's suborder.
    b_subs = seller_b.get(f"{API}/seller/suborders").json()
    assert [s["id"] for s in b_subs] == [sub_b["id"]]
    forbidden = seller_b.patch(
        f"{API}/seller/suborders/{sub_a['id']}/ship",
        json={"tracking_code": "x"},
        headers=csrf(token_b),
    )
    assert forbidden.status_code == 404

    # Seller A ships; the customer confirms delivery.
    shipped = seller_a.patch(
        f"{API}/seller/suborders/{sub_a['id']}/ship",
        json={"tracking_code": "TRACK-1"},
        headers=csrf(token_a),
    )
    assert shipped.status_code == 200
    assert shipped.json()["status"] == "shipped"
    assert shipped.json()["tracking_code"] == "TRACK-1"

    partial = customer.get(f"{API}/orders/{order['id']}").json()
    assert partial["status"] == "partially_shipped"

    delivered = customer.post(f"{API}/orders/suborders/{sub_a['id']}/confirm-delivery", headers=csrf(ctoken))
    assert delivered.status_code == 200
    assert delivered.json()["status"] == "delivered"

    # Another customer cannot see the order or its suborders.
    stranger, stranger_token = make_customer(app, "mk-stranger@example.com")
    assert stranger.get(f"{API}/orders/{order['id']}").status_code == 404
    assert (
        stranger.post(f"{API}/orders/suborders/{sub_a['id']}/confirm-delivery", headers=csrf(stranger_token)).status_code
        == 404
    )
    assert stranger.post(f"{API}/orders/{order['id']}/pay", headers=csrf(stranger_token)).status_code == 404


def test_insufficient_stock_blocks_checkout(app) -> None:
    seller, token, _ = make_seller(app, "stk@example.com", "stk-shop")
    product = create_product(seller, token, "rare-item", price_cents=5000, stock=2)

    customer, ctoken = make_customer(app, "stk-cust@example.com")
    assert _add(customer, ctoken, product["id"], 2).status_code == 201
    # Stock drops below what the cart holds before checkout.
    seller.patch(
        f"{API}/seller/products/{product['id']}",
        json={"stock_quantity": 1},
        headers=csrf(token),
    )
    response = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "insufficient_stock"
    # The transaction rolled back: stock unchanged and cart still has the item.
    assert seller.get(f"{API}/seller/products/{product['id']}").json()["stock_quantity"] == 1
    assert len(customer.get(f"{API}/cart").json()["items"]) == 1


def test_return_refunds_item_restores_stock_and_updates_ledger(app) -> None:
    seller, token, _ = make_seller(app, "ret@example.com", "ret-shop")
    product = create_product(seller, token, "returnable", price_cents=10000, stock=4)

    customer, ctoken = make_customer(app, "ret-cust@example.com")
    _add(customer, ctoken, product["id"], 2)
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken)).json()
    customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(ctoken))

    item = order["suborders"][0]["items"][0]
    requested = customer.post(
        f"{API}/orders/items/{item['id']}/returns",
        json={"reason": "Damaged on arrival"},
        headers=csrf(ctoken),
    )
    assert requested.status_code == 201, requested.text
    return_id = requested.json()["id"]

    # Someone else's seller cannot decide this return.
    other_seller, other_token, _ = make_seller(app, "ret-other@example.com", "ret-shop-2")
    assert (
        other_seller.patch(
            f"{API}/seller/returns/{return_id}",
            json={"decision": "approve"},
            headers=csrf(other_token),
        ).status_code
        == 404
    )

    approved = seller.patch(
        f"{API}/seller/returns/{return_id}",
        json={"decision": "approve"},
        headers=csrf(token),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "refunded"

    # Stock is restored and the ledger reflects the refund.
    assert seller.get(f"{API}/seller/products/{product['id']}").json()["stock_quantity"] == 4
    entries = seller.get(f"{API}/seller/transactions").json()
    types = [entry["entry_type"] for entry in entries]
    assert types.count("refund") == 1
    assert types.count("commission_reversal") == 1
    refund = next(entry for entry in entries if entry["entry_type"] == "refund")
    assert refund["amount_cents"] == -20000

    updated = customer.get(f"{API}/orders/{order['id']}").json()
    assert updated["status"] == "refunded"
    assert updated["suborders"][0]["status"] == "refunded"

    # The same item cannot be returned twice.
    again = customer.post(
        f"{API}/orders/items/{item['id']}/returns",
        json={"reason": "Again"},
        headers=csrf(ctoken),
    )
    assert again.status_code == 409


def test_notifications_are_private_to_their_owner(app) -> None:
    seller, token, _ = make_seller(app, "ntf@example.com", "ntf-shop")
    product = create_product(seller, token, "notify-item", price_cents=5000, stock=2)
    customer, ctoken = make_customer(app, "ntf-cust@example.com")

    _add(customer, ctoken, product["id"], 1)
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(ctoken)).json()
    customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(ctoken))

    seller_notifications = seller.get(f"{API}/notifications").json()
    assert {n["type"] for n in seller_notifications} >= {"order.created", "order.paid"}

    customer_notifications = customer.get(f"{API}/notifications").json()
    assert any(n["type"] == "order.paid" for n in customer_notifications)

    # A different user can neither read nor acknowledge someone else's notification.
    stranger, stranger_token = make_customer(app, "ntf-stranger@example.com")
    assert stranger.get(f"{API}/notifications").json() == []
    notification_id = seller_notifications[0]["id"]
    assert stranger.post(f"{API}/notifications/{notification_id}/read", headers=csrf(stranger_token)).status_code == 404

    read = seller.post(f"{API}/notifications/{notification_id}/read", headers=csrf(token))
    assert read.status_code == 200
    assert read.json()["is_read"] is True


def test_role_boundaries_on_cart_and_orders(app) -> None:
    seller, _, _ = make_seller(app, "rb-seller@example.com", "rb-shop")
    # Sellers have no cart capability.
    assert seller.get(f"{API}/cart").status_code == 403
    # A customer cannot list a seller's suborders.
    customer, _ = make_customer(app, "rb-cust@example.com")
    assert customer.get(f"{API}/seller/suborders").status_code == 403
    assert customer.get(f"{API}/seller/transactions").status_code == 403
    # Anonymous access is refused.
    anon = TestClient(app)
    assert anon.get(f"{API}/cart").status_code == 401
    assert anon.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}).status_code == 401
