"""Secure media upload and download.

Files are stored on local disk (never in the database, never under a
web-served directory). The type is decided from the file's bytes, not its
name or the client-provided content type, and every download re-checks
ownership.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.audit import record_audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.catalog.models import Product, ProductImage
from app.modules.identity.deps import AuthContext, AuthDep, get_auth_optional
from app.modules.identity.rbac import Role
from app.modules.media.models import MediaAsset

router = APIRouter(prefix="/media", tags=["media"])
DB = Annotated[AsyncSession, Depends(get_db)]

_SIGNATURES: tuple[tuple[str, bytes, str], ...] = (
    ("image/jpeg", b"\xff\xd8\xff", "jpg"),
    ("image/png", b"\x89PNG\r\n\x1a\n", "png"),
    ("image/webp", b"RIFF", "webp"),
)
_ALLOWED_ROLES_FOR_ANY_DOWNLOAD = frozenset({Role.ADMIN, Role.SUPER_ADMIN})


class MediaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    content_type: str
    size_bytes: int
    sha256: str


def sniff_content_type(data: bytes) -> tuple[str, str] | None:
    """Return (content_type, extension) from magic bytes, or None."""
    for content_type, signature, extension in _SIGNATURES:
        if data.startswith(signature):
            if content_type == "image/webp" and data[8:12] != b"WEBP":
                continue
            return content_type, extension
    return None


@router.post("", status_code=201, response_model=MediaOut)
async def upload_media(
    request: Request,
    file: Annotated[UploadFile, File()],
    auth: AuthDep,
    session: DB,
) -> MediaAsset:
    settings = get_settings()
    if not await rate_limit.check("upload", request, extra=str(auth.user.id)):
        raise ApiError(429, "rate_limited", "Too many uploads, try again later")

    data = await file.read(settings.upload_max_bytes + 1)
    if len(data) > settings.upload_max_bytes:
        raise ApiError(413, "file_too_large", "The file exceeds the upload size limit")
    if not data:
        raise ApiError(422, "empty_file", "The uploaded file is empty")

    sniffed = sniff_content_type(data)
    if sniffed is None:
        raise ApiError(422, "unsupported_media_type", "Only JPEG, PNG or WebP images are accepted")
    content_type, extension = sniffed

    # Magic bytes alone can hide a polyglot/corrupt file; require the image
    # to actually decode (and strip nothing: the stored bytes stay as sent,
    # but undecodable payloads never reach disk).
    try:
        from io import BytesIO

        from PIL import Image

        with Image.open(BytesIO(data)) as image:
            image.verify()
    except Exception as exc:  # noqa: BLE001 - any decode failure is a bad upload
        raise ApiError(422, "unsupported_media_type", "The uploaded file is not a valid image") from exc

    asset_id = uuid.uuid4()
    relative_path = f"{asset_id}.{extension}"
    root = settings.media_root
    root.mkdir(parents=True, exist_ok=True, mode=0o750)
    target = root / relative_path

    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except Exception:
        target.unlink(missing_ok=True)
        raise

    asset = MediaAsset(
        id=asset_id,
        owner_id=auth.user.id,
        store_id=auth.store_id,
        storage_path=relative_path,
        content_type=content_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        original_name=(file.filename or "")[:255] or None,
    )
    session.add(asset)
    await session.flush()
    await record_audit(
        session,
        action="media.uploaded",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="media",
        resource_id=asset.id,
        store_id=auth.store_id,
        request=request,
        details={"content_type": content_type, "size_bytes": len(data)},
    )
    return asset


async def _is_public_storefront_image(session: AsyncSession, media_id: uuid.UUID) -> bool:
    """An image attached to a published product is part of the public storefront."""
    result = await session.execute(
        select(ProductImage.id)
        .join(Product, Product.id == ProductImage.product_id)
        .where(ProductImage.media_id == media_id, Product.status == "published")
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


@router.get("/{media_id}")
async def download_media(
    media_id: uuid.UUID,
    session: DB,
    auth: Annotated[AuthContext | None, Depends(get_auth_optional)] = None,
) -> FileResponse:
    asset = await session.get(MediaAsset, media_id)
    if asset is None:
        raise ApiError(404, "not_found", "File not found")

    is_owner = auth is not None and asset.owner_id == auth.user.id
    is_admin = auth is not None and Role(auth.user.role) in _ALLOWED_ROLES_FOR_ANY_DOWNLOAD
    if is_admin and auth is not None and not auth.user.mfa_enabled:
        raise ApiError(403, "mfa_required", "Enable two-factor authentication to access administrative media")
    is_public = False
    if not (is_owner or is_admin) and asset.content_type.startswith("image/"):
        is_public = await _is_public_storefront_image(session, asset.id)
    if not (is_owner or is_admin or is_public):
        # Same answer as a missing file: never confirm that someone else's media exists.
        raise ApiError(404, "not_found", "File not found")

    root = get_settings().media_root.resolve()
    path = (root / asset.storage_path).resolve()
    if path.parent != root or not path.is_file():
        raise ApiError(404, "not_found", "File not found")

    return FileResponse(
        path,
        media_type=asset.content_type,
        filename=asset.original_name or f"{asset.id}",
        content_disposition_type="inline",
    )
