"""Wishlist, reviews and addresses: private per customer, reviews purchase-gated."""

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


def _paid_order_for(app, product_id: str, email: str):
    customer, token = make_customer(app, email)
    added = customer.post(
        f"{API}/cart/items",
        json={"product_id": product_id, "quantity": 1},
        headers=csrf(token),
    )
    assert added.status_code == 201
    order = customer.post(f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(token)).json()
    assert customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(token)).status_code == 200
    return customer, token, order


def test_wishlist_is_private_to_each_customer(app) -> None:
    seller, stoken, _ = make_seller(app, "wl-seller@example.com", "wl-shop")
    product = create_product(seller, stoken, "wish-item", price_cents=2000, stock=3)

    alice, atoken = make_customer(app, "wl-alice@example.com")
    bob, btoken = make_customer(app, "wl-bob@example.com")

    assert alice.post(f"{API}/wishlist/{product['id']}", headers=csrf(atoken)).status_code == 201
    assert [p["id"] for p in alice.get(f"{API}/wishlist").json()] == [product["id"]]
    assert bob.get(f"{API}/wishlist").json() == []

    # Bob removing the same product from his wishlist touches nothing of Alice's.
    assert bob.delete(f"{API}/wishlist/{product['id']}", headers=csrf(btoken)).status_code == 200
    assert [p["id"] for p in alice.get(f"{API}/wishlist").json()] == [product["id"]]

    # And Bob cannot remove Alice's entry through any id: the endpoint is product-scoped per owner.
    assert alice.delete(f"{API}/wishlist/{product['id']}", headers=csrf(atoken)).status_code == 200
    assert alice.get(f"{API}/wishlist").json() == []


def test_reviews_require_a_purchase_and_are_public_to_read(app) -> None:
    seller, stoken, _ = make_seller(app, "rv-seller@example.com", "rv-shop")
    product = create_product(seller, stoken, "review-item", price_cents=3000, stock=5)

    anon = TestClient(app)
    initial = anon.get(f"{API}/catalog/products/{product['id']}/reviews")
    assert initial.status_code == 200
    assert initial.json()["count"] == 0

    not_buyer, nb_token = make_customer(app, "rv-nobuyer@example.com")
    refused = not_buyer.post(
        f"{API}/catalog/products/{product['id']}/reviews",
        json={"rating": 5, "comment": "Great"},
        headers=csrf(nb_token),
    )
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "purchase_required"
    assert anon.post(f"{API}/catalog/products/{product['id']}/reviews", json={"rating": 5}).status_code == 401

    buyer, btoken, _order = _paid_order_for(app, product["id"], "rv-paid@example.com")
    posted = buyer.post(
        f"{API}/catalog/products/{product['id']}/reviews",
        json={"rating": 4, "comment": "Good value"},
        headers=csrf(btoken),
    )
    assert posted.status_code == 201, posted.text
    assert posted.json()["rating"] == 4
    assert posted.json()["author"] == "Test"

    again = buyer.post(
        f"{API}/catalog/products/{product['id']}/reviews",
        json={"rating": 1, "comment": "Changed my mind"},
        headers=csrf(btoken),
    )
    assert again.status_code == 409

    listing = anon.get(f"{API}/catalog/products/{product['id']}/reviews").json()
    assert listing["count"] >= 1
    assert listing["average"] == round(
        sum(item["rating"] for item in listing["items"]) / listing["count"], 2
    )


def test_addresses_are_private_to_each_customer(app) -> None:
    alice, atoken = make_customer(app, "ad-alice@example.com")
    bob, btoken = make_customer(app, "ad-bob@example.com")

    created = alice.post(
        f"{API}/addresses",
        json={"name": "Alice", "phone": "+201111111111", "line1": "1 Main Street", "city": "Cairo"},
        headers=csrf(atoken),
    )
    assert created.status_code == 201, created.text
    address = created.json()
    assert address["is_default"] is True  # first address becomes the default
    assert [a["id"] for a in alice.get(f"{API}/addresses").json()] == [address["id"]]
    assert bob.get(f"{API}/addresses").json() == []

    # Bob cannot delete Alice's address.
    assert bob.delete(f"{API}/addresses/{address['id']}", headers=csrf(btoken)).status_code == 404
    assert len(alice.get(f"{API}/addresses").json()) == 1

    # Alice can delete her own.
    assert alice.delete(f"{API}/addresses/{address['id']}", headers=csrf(atoken)).status_code == 200
    assert alice.get(f"{API}/addresses").json() == []
