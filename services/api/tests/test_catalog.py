"""Catalog API: categories, products, variants, images and public visibility."""

from __future__ import annotations

import pyotp
from fastapi.testclient import TestClient
from testsupport import API, csrf, register_and_login, set_role


def make_admin(app, email: str):
    admin = TestClient(app)
    _, token = register_and_login(admin, email, role="CUSTOMER")
    set_role(email, "ADMIN")
    enroll = admin.post(f"{API}/auth/mfa/enroll", headers=csrf(token)).json()
    activated = admin.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(enroll["secret"]).now()},
        headers=csrf(token),
    )
    assert activated.status_code == 200
    return admin, token


def make_seller(app, email: str, slug: str):
    seller_client = TestClient(app)
    _, token = register_and_login(seller_client, email, role="SELLER")
    created = seller_client.post(
        f"{API}/seller/store",
        json={"name": f"Shop {slug}", "slug": slug},
        headers=csrf(token),
    )
    assert created.status_code == 201, created.text
    return seller_client, token, created.json()["id"]


def test_seller_publishes_product_and_public_can_browse(app) -> None:
    admin, admin_token = make_admin(app, "cat-admin@example.com")
    category = admin.post(
        f"{API}/admin/categories",
        json={"slug": "electronics", "name_ar": "إلكترونيات", "name_en": "Electronics"},
        headers=csrf(admin_token),
    )
    assert category.status_code == 201
    category_id = category.json()["id"]

    seller, token, store_id = make_seller(app, "cat-seller@example.com", "cat-shop")
    created = seller.post(
        f"{API}/seller/products",
        json={
            "slug": "phone-x",
            "name_ar": "هاتف إكس",
            "name_en": "Phone X",
            "price_cents": 150000,
            "stock_quantity": 5,
            "category_id": category_id,
            "status": "published",
            "variants": [
                {"name_ar": "أسود", "name_en": "Black", "price_cents": 160000, "stock_quantity": 3}
            ],
        },
        headers=csrf(token),
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["store_id"] == store_id
    assert len(body["variants"]) == 1

    draft = seller.post(
        f"{API}/seller/products",
        json={"slug": "draft-item", "name_ar": "مسودة", "name_en": "Draft", "price_cents": 1000},
        headers=csrf(token),
    )
    assert draft.status_code == 201

    anon = TestClient(app)
    page = anon.get(f"{API}/catalog/products").json()
    assert page["total"] == 1
    assert page["items"][0]["slug"] == "phone-x"

    detail = anon.get(f"{API}/catalog/products/{body['id']}")
    assert detail.status_code == 200
    assert detail.json()["name_en"] == "Phone X"

    # A draft must never be visible through the public path.
    hidden = anon.get(f"{API}/catalog/products/{draft.json()['id']}")
    assert hidden.status_code == 404

    filtered = anon.get(f"{API}/catalog/products", params={"q": "هاتف"}).json()
    assert filtered["total"] == 1
    no_match = anon.get(f"{API}/catalog/products", params={"q": "zzz"}).json()
    assert no_match["total"] == 0


def test_seller_cannot_touch_another_sellers_product(app) -> None:
    seller_a, token_a, _ = make_seller(app, "iso-a@example.com", "iso-shop-a")
    seller_b, token_b, _ = make_seller(app, "iso-b@example.com", "iso-shop-b")

    product = seller_a.post(
        f"{API}/seller/products",
        json={"slug": "a-item", "name_ar": "منتج", "name_en": "Item", "price_cents": 5000},
        headers=csrf(token_a),
    ).json()

    assert seller_b.get(f"{API}/seller/products/{product['id']}").status_code == 404
    assert (
        seller_b.patch(
            f"{API}/seller/products/{product['id']}",
            json={"price_cents": 1},
            headers=csrf(token_b),
        ).status_code
        == 404
    )
    assert seller_b.delete(f"{API}/seller/products/{product['id']}", headers=csrf(token_b)).status_code == 404

    # And seller B's own listing stays empty.
    assert seller_b.get(f"{API}/seller/products").json() == []


def test_product_image_must_belong_to_the_seller(app) -> None:
    seller_a, token_a, _ = make_seller(app, "img-a@example.com", "img-shop-a")
    seller_b, token_b, _ = make_seller(app, "img-b@example.com", "img-shop-b")

    from io import BytesIO

    from PIL import Image

    _buffer = BytesIO()
    Image.new("RGB", (2, 2), color=(10, 20, 30)).save(_buffer, format="PNG")
    png = _buffer.getvalue()
    media_b = seller_b.post(
        f"{API}/media",
        files={"file": ("photo.png", png, "image/png")},
        headers=csrf(token_b),
    ).json()

    product = seller_a.post(
        f"{API}/seller/products",
        json={"slug": "a-item", "name_ar": "منتج", "name_en": "Item", "price_cents": 5000},
        headers=csrf(token_a),
    ).json()

    # Seller A tries to attach seller B's media to their own product.
    hijack = seller_a.post(
        f"{API}/seller/products/{product['id']}/images",
        json={"media_id": media_b["id"], "position": 0},
        headers=csrf(token_a),
    )
    assert hijack.status_code == 422
    assert hijack.json()["error"]["code"] == "unknown_media"

    # Attaching their own media works.
    own = seller_a.post(
        f"{API}/media",
        files={"file": ("photo.png", png, "image/png")},
        headers=csrf(token_a),
    ).json()
    attached = seller_a.post(
        f"{API}/seller/products/{product['id']}/images",
        json={"media_id": own["id"], "position": 0},
        headers=csrf(token_a),
    )
    assert attached.status_code == 201
    assert attached.json()["image_ids"] == [own["id"]]


def test_customer_cannot_create_products(app) -> None:
    customer = TestClient(app)
    _, token = register_and_login(customer, "cust-cat@example.com")
    response = customer.post(
        f"{API}/seller/products",
        json={"slug": "nope", "name_ar": "لا", "name_en": "No", "price_cents": 100},
        headers=csrf(token),
    )
    assert response.status_code == 403
