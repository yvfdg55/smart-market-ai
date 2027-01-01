"""Secure upload: type sniffing, ownership-checked download, auth required."""

from __future__ import annotations

from fastapi.testclient import TestClient

from testsupport import API, csrf, register_and_login, set_role


def _png_bytes() -> bytes:
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (2, 2), color=(10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


def _jpeg_bytes() -> bytes:
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (2, 2), color=(30, 20, 10)).save(buffer, format="JPEG")
    return buffer.getvalue()


PNG_BYTES = _png_bytes()
JPEG_BYTES = _jpeg_bytes()


def _upload(client, token: str, data: bytes, filename: str = "photo.png", content_type: str = "image/png"):
    return client.post(
        f"{API}/media",
        files={"file": (filename, data, content_type)},
        headers=csrf(token),
    )


def test_upload_requires_authentication(client) -> None:
    response = client.post(
        f"{API}/media",
        files={"file": ("photo.png", PNG_BYTES, "image/png")},
    )
    assert response.status_code == 401


def test_png_upload_is_stored_and_owner_can_download(client) -> None:
    _, token = register_and_login(client, "up1@example.com")
    created = _upload(client, token, PNG_BYTES)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["content_type"] == "image/png"
    assert body["size_bytes"] == len(PNG_BYTES)

    downloaded = client.get(f"{API}/media/{body['id']}")
    assert downloaded.status_code == 200
    assert downloaded.content == PNG_BYTES
    assert downloaded.headers["content-type"] == "image/png"
    assert downloaded.headers["x-content-type-options"] == "nosniff"


def test_content_type_is_sniffed_from_bytes_not_filename(client) -> None:
    _, token = register_and_login(client, "up2@example.com")
    # A text payload pretending to be a PNG must be refused.
    rejected = _upload(client, token, b"<script>alert(1)</script>", filename="evil.png", content_type="image/png")
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "unsupported_media_type"

    # Real JPEG bytes with a wrong filename are still stored as JPEG.
    accepted = _upload(client, token, JPEG_BYTES, filename="weird.txt", content_type="text/plain")
    assert accepted.status_code == 201
    assert accepted.json()["content_type"] == "image/jpeg"


def test_other_users_cannot_download_someone_elses_media(client, app) -> None:
    owner = client
    _, owner_token = register_and_login(owner, "up3@example.com")
    media_id = _upload(owner, owner_token, PNG_BYTES).json()["id"]

    stranger = TestClient(app)
    register_and_login(stranger, "up4@example.com")
    response = stranger.get(f"{API}/media/{media_id}")
    assert response.status_code == 404

    admin = TestClient(app)
    register_and_login(admin, "media-admin-no-mfa@example.com")
    set_role("media-admin-no-mfa@example.com", "ADMIN")
    forbidden = admin.get(f"{API}/media/{media_id}")
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "mfa_required"


def test_published_product_image_is_public_and_draft_is_not(app) -> None:
    from testsupport import create_product, make_seller

    seller, token, _ = make_seller(app, "pubimg@example.com", "pubimg-shop")
    png = PNG_BYTES

    published_media = _upload(seller, token, png).json()
    create_product(seller, token, "with-image", price_cents=1000, status="published")
    product = seller.get(f"{API}/seller/products").json()[0]
    attached = seller.post(
        f"{API}/seller/products/{product['id']}/images",
        json={"media_id": published_media["id"], "position": 0},
        headers=csrf(token),
    )
    assert attached.status_code == 201

    anon = TestClient(app)
    assert anon.get(f"{API}/media/{published_media['id']}").status_code == 200

    # An image attached only to a draft product stays private.
    draft_media = _upload(seller, token, png, filename="draft.png").json()
    draft = create_product(seller, token, "draft-image", price_cents=1000, status="draft")
    seller.post(
        f"{API}/seller/products/{draft['id']}/images",
        json={"media_id": draft_media["id"], "position": 0},
        headers=csrf(token),
    )
    assert anon.get(f"{API}/media/{draft_media['id']}").status_code == 404
