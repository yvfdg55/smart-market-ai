"""Review expansion: verified purchase, images, votes, reports and moderation."""

from __future__ import annotations

import io
import os
import sqlite3
import uuid

import pyotp
from fastapi.testclient import TestClient
from PIL import Image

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
    assert (
        client.post(
            f"{API}/auth/mfa/activate",
            json={"code": pyotp.TOTP(enroll["secret"]).now()},
            headers=csrf(token),
        ).status_code
        == 200
    )
    return client, token


def _buy(customer, token: str, product_id: str) -> dict:
    assert (
        customer.post(
            f"{API}/cart/items",
            json={"product_id": product_id, "quantity": 1},
            headers=csrf(token),
        ).status_code
        == 201
    )
    order = customer.post(
        f"{API}/orders/checkout", json={"shipping": SHIPPING}, headers=csrf(token)
    ).json()
    assert customer.post(f"{API}/orders/{order['id']}/pay", headers=csrf(token)).status_code == 200
    return order


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (10, 120, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


def _db() -> sqlite3.Connection:
    path = os.environ["SMA_DATABASE_URL"].split("///", 1)[1]
    return sqlite3.connect(path, timeout=10)


def _post_review(app, customer, token, product_id, buyer=False, image_ids=None, rating=5):
    if buyer:
        _buy(customer, token, product_id)
    body = {"rating": rating, "comment": "Solid product", "image_media_ids": image_ids or []}
    return customer.post(
        f"{API}/catalog/products/{product_id}/reviews", json=body, headers=csrf(token)
    )


def test_review_is_verified_and_carries_owned_images(app) -> None:
    seller, stoken, _ = make_seller(app, "rm-img-s@example.com", "rm-img")
    product = create_product(seller, stoken, "rm-img-item", price_cents=3500, stock=5)
    buyer, btoken = make_customer(app, "rm-img-b@example.com")
    _buy(buyer, btoken, product["id"])

    upload = buyer.post(
        f"{API}/media",
        files={"file": ("photo.png", _png(), "image/png")},
        headers=csrf(btoken),
    )
    assert upload.status_code == 201, upload.text
    media_id = upload.json()["id"]

    other, otoken = make_customer(app, "rm-img-o@example.com")
    stolen = other.post(
        f"{API}/catalog/products/{product['id']}/reviews",
        json={"rating": 1, "comment": "Using someone else's image", "image_media_ids": [media_id]},
        headers=csrf(otoken),
    )
    assert stolen.status_code == 403  # purchase gate fires before image ownership

    posted = buyer.post(
        f"{API}/catalog/products/{product['id']}/reviews",
        json={"rating": 4, "comment": "Good", "image_media_ids": [media_id]},
        headers=csrf(btoken),
    )
    assert posted.status_code == 201, posted.text
    review = posted.json()
    assert review["is_verified_purchase"] is True
    assert review["image_ids"] == [media_id]

    listing = TestClient(app).get(f"{API}/catalog/products/{product['id']}/reviews").json()
    assert listing["items"][0]["image_ids"] == [media_id]
    assert listing["items"][0]["is_verified_purchase"] is True
    seller_view = seller.get(f"{API}/seller/reviews").json()
    assert seller_view[0]["status"] == "published"
    assert seller_view[0]["is_verified_purchase"] is True


def test_review_votes_are_one_per_user_and_idempotent(app) -> None:
    seller, stoken, _ = make_seller(app, "rm-vote-s@example.com", "rm-vote")
    product = create_product(seller, stoken, "rm-vote-item", price_cents=2500, stock=5)
    buyer, btoken = make_customer(app, "rm-vote-b@example.com")
    review = _post_review(app, buyer, btoken, product["id"], buyer=True).json()
    voter, vtoken = make_customer(app, "rm-vote-v@example.com")

    first = voter.post(
        f"{API}/reviews/{review['id']}/vote", json={"is_helpful": True}, headers=csrf(vtoken)
    )
    assert first.status_code == 200, first.text
    assert first.json()["helpful_count"] == 1
    again = voter.post(
        f"{API}/reviews/{review['id']}/vote", json={"is_helpful": True}, headers=csrf(vtoken)
    )
    assert again.json()["helpful_count"] == 1 and again.json()["total_votes"] == 1
    flipped = voter.post(
        f"{API}/reviews/{review['id']}/vote", json={"is_helpful": False}, headers=csrf(vtoken)
    )
    assert flipped.json()["helpful_count"] == 0 and flipped.json()["total_votes"] == 1

    listing = TestClient(app).get(f"{API}/catalog/products/{product['id']}/reviews").json()
    assert listing["items"][0]["helpful_count"] == 0
    assert TestClient(app).post(
        f"{API}/reviews/{review['id']}/vote", json={"is_helpful": True}
    ).status_code == 401
    assert buyer.post(
        f"{API}/reviews/{uuid.uuid4()}/vote", json={"is_helpful": True}, headers=csrf(btoken)
    ).status_code == 404


def test_review_reports_and_admin_moderation_with_history(app) -> None:
    seller, stoken, _ = make_seller(app, "rm-mod-s@example.com", "rm-mod")
    product = create_product(seller, stoken, "rm-mod-item", price_cents=2500, stock=5)
    buyer, btoken = make_customer(app, "rm-mod-b@example.com")
    review = _post_review(app, buyer, btoken, product["id"], buyer=True).json()
    reporter, rtoken = make_customer(app, "rm-mod-r@example.com")

    reported = reporter.post(
        f"{API}/reviews/{review['id']}/report",
        json={"reason": "Spam or misleading content"},
        headers=csrf(rtoken),
    )
    assert reported.status_code == 201, reported.text
    report_id = reported.json()["id"]
    duplicate = reporter.post(
        f"{API}/reviews/{review['id']}/report",
        json={"reason": "Again"},
        headers=csrf(rtoken),
    )
    assert duplicate.status_code == 409

    assert reporter.get(f"{API}/admin/reviews/reports").status_code == 403
    admin, admin_token = _staff(app, "rm-mod-admin@example.com", "ADMIN")
    reports = admin.get(f"{API}/admin/reviews/reports?status=open")
    assert reports.status_code == 200
    assert any(item["id"] == report_id for item in reports.json()["reports"])

    hidden = admin.post(
        f"{API}/admin/reviews/{review['id']}/moderate",
        json={"status": "hidden", "note": "Reported content under review"},
        headers=csrf(admin_token),
    )
    assert hidden.status_code == 200, hidden.text
    assert hidden.json()["status"] == "hidden"
    assert TestClient(app).get(f"{API}/catalog/products/{product['id']}/reviews").json()["count"] == 0

    republished = admin.post(
        f"{API}/admin/reviews/{review['id']}/moderate",
        json={"status": "published", "note": "No issue found"},
        headers=csrf(admin_token),
    )
    assert republished.status_code == 200
    assert TestClient(app).get(f"{API}/catalog/products/{product['id']}/reviews").json()["count"] == 1

    resolved = admin.post(
        f"{API}/admin/reviews/reports/{report_id}/resolve",
        json={"status": "dismissed"},
        headers=csrf(admin_token),
    )
    assert resolved.status_code == 200 and resolved.json()["status"] == "dismissed"
    assert admin.post(
        f"{API}/admin/reviews/reports/{report_id}/resolve",
        json={"status": "resolved"},
        headers=csrf(admin_token),
    ).status_code == 409

    connection = _db()
    try:
        history = connection.execute(
            "SELECT from_status, to_status FROM review_moderation WHERE review_id = ? ORDER BY id",
            (uuid.UUID(review["id"]).hex,),
        ).fetchall()
        assert history == [("published", "hidden"), ("hidden", "published")]
    finally:
        connection.close()

    connection = _db()
    try:
        actions = {
            row[0]
            for row in connection.execute(
                "SELECT action FROM audit_events WHERE action IN ('review.created', 'review.reported', 'review.moderated', 'review_report.resolved')"
            ).fetchall()
        }
        assert actions == {"review.created", "review.reported", "review.moderated", "review_report.resolved"}
    finally:
        connection.close()


def test_moderation_endpoints_require_admin_role_and_mfa(app) -> None:
    admin_no_mfa = TestClient(app)
    _, _token = register_and_login(admin_no_mfa, "rm-nomfa@example.com", role="CUSTOMER")
    set_role("rm-nomfa@example.com", "ADMIN")
    assert admin_no_mfa.get(f"{API}/admin/reviews/reports").status_code == 403
    customer, ctoken = make_customer(app, "rm-cust@example.com")
    assert customer.post(
        f"{API}/admin/reviews/{uuid.uuid4()}/moderate",
        json={"status": "hidden"},
        headers=csrf(ctoken),
    ).status_code == 403
