"""Background worker configuration, tasks and maintenance jobs."""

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


def _db() -> sqlite3.Connection:
    path = os.environ["SMA_DATABASE_URL"].split("///", 1)[1]
    return sqlite3.connect(path)


def _embedding_count(product_id: str) -> int:
    connection = _db()
    try:
        row = connection.execute(
            "SELECT COUNT(*) FROM product_embeddings WHERE product_id = ?",
            (uuid.UUID(product_id).hex,),
        ).fetchone()
        return int(row[0])
    finally:
        connection.close()


def test_celery_configuration_is_hardened() -> None:
    from app.workers import tasks  # noqa: F401 - registers the tasks on the app
    from app.workers.celery_app import celery_app

    conf = celery_app.conf
    assert conf.task_serializer == "json"
    assert list(conf.accept_content) == ["json"]
    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True
    assert conf.task_time_limit == 120
    assert conf.task_soft_time_limit == 90
    assert conf.worker_prefetch_multiplier == 1
    assert conf.beat_schedule["cleanup-auth-tokens"]["task"] == (
        "smart_market.maintenance.cleanup_expired_tokens"
    )
    assert conf.beat_schedule["reindex-products"]["task"] == "smart_market.products.reindex"
    assert conf.task_routes["smart_market.products.*"]["queue"] == "indexing"
    for name in (
        "smart_market.products.index_product",
        "smart_market.products.reindex",
        "smart_market.maintenance.cleanup_expired_tokens",
        "smart_market.maintenance.cleanup_expired_idempotency_keys",
    ):
        assert name in celery_app.tasks


def test_index_product_task_is_idempotent(app) -> None:
    from app.workers import tasks

    seller, token, _ = make_seller(app, "wk-seller@example.com", "wk-shop")
    published = create_product(seller, token, "wk-item", price_cents=4000, stock=3)
    draft = create_product(
        seller, token, "wk-draft", price_cents=1000, stock=1, status="draft", name_ar="مسودة"
    )

    connection = _db()
    try:
        connection.execute("DELETE FROM product_embeddings")
        connection.commit()
    finally:
        connection.close()
    assert _embedding_count(published["id"]) == 0

    first = tasks.index_product.apply(args=[published["id"]])
    assert first.successful() and first.get() == 1
    second = tasks.index_product.apply(args=[published["id"]])
    assert second.get() == 1
    assert _embedding_count(published["id"]) == 1

    # Draft products stay unindexed; a missing product is a warning, not a failure.
    assert tasks.index_product.apply(args=[draft["id"]]).get() == 1
    assert _embedding_count(draft["id"]) == 0
    missing = tasks.index_product.apply(args=[str(uuid.uuid4())])
    assert missing.successful() and missing.get() == 0


def test_reindex_task_rebuilds_index(app) -> None:
    from app.workers import tasks

    seller, token, _ = make_seller(app, "wk2-seller@example.com", "wk2-shop")
    one = create_product(seller, token, "wk2-one", price_cents=3000, stock=2)
    create_product(seller, token, "wk2-draft", price_cents=3000, stock=2, status="draft")
    connection = _db()
    try:
        connection.execute("DELETE FROM product_embeddings")
        connection.commit()
    finally:
        connection.close()

    result = tasks.reindex_products.apply()
    assert result.successful()
    assert result.get() >= 1
    assert _embedding_count(one["id"]) == 1


def test_cleanup_tasks_remove_stale_rows(app) -> None:
    from app.workers import tasks

    register_and_login(TestClient(app), "wk-clean@example.com")
    seller, stoken, _ = make_seller(app, "wk3-seller@example.com", "wk3-shop")
    product = create_product(seller, stoken, "wk3-item", price_cents=2500, stock=4)
    customer, ctoken = make_customer(app, "wk3-cust@example.com")
    assert customer.post(
        f"{API}/cart/items", json={"product_id": product["id"], "quantity": 1}, headers=csrf(ctoken)
    ).status_code == 201
    order = customer.post(
        f"{API}/orders/checkout",
        json={"shipping": SHIPPING},
        headers={**csrf(ctoken), "Idempotency-Key": "cleanup-key-0001"},
    )
    assert order.status_code == 201

    connection = _db()
    try:
        connection.execute("UPDATE auth_tokens SET expires_at = '2000-01-01 00:00:00.000000'")
        connection.execute("UPDATE idempotency_keys SET created_at = '2000-01-01 00:00:00.000000'")
        connection.commit()
    finally:
        connection.close()

    token_result = tasks.cleanup_expired_tokens.apply()
    assert token_result.get() >= 1
    idem_result = tasks.cleanup_expired_idempotency_keys.apply()
    assert idem_result.get() >= 1

    connection = _db()
    try:
        assert connection.execute("SELECT COUNT(*) FROM auth_tokens").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM idempotency_keys").fetchone()[0] == 0
    finally:
        connection.close()


def test_background_rebuild_reports_unavailable_worker(app, monkeypatch) -> None:
    from app.core.errors import ApiError
    from app.modules.ai import router as ai_router

    admin = TestClient(app)
    _, atoken = register_and_login(admin, "wk-admin@example.com", role="CUSTOMER")
    set_role("wk-admin@example.com", "ADMIN")
    enroll = admin.post(f"{API}/auth/mfa/enroll", headers=csrf(atoken)).json()
    assert admin.post(
        f"{API}/auth/mfa/activate",
        json={"code": pyotp.TOTP(enroll["secret"]).now()},
        headers=csrf(atoken),
    ).status_code == 200

    def _boom(task, *args):
        raise ApiError(503, "worker_unavailable", "The background worker is not reachable right now")

    monkeypatch.setattr(ai_router, "enqueue", _boom)
    response = admin.post(f"{API}/ai/index/rebuild?background=true", headers=csrf(atoken))
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "worker_unavailable"

    # The synchronous rebuild still works without a worker.
    sync = admin.post(f"{API}/ai/index/rebuild", headers=csrf(atoken))
    assert sync.status_code == 200
    assert sync.json()["queued"] is False
    assert sync.json()["indexed"] is not None
    assert sync.json()["indexed"] >= 0

