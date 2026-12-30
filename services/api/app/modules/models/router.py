"""Local model registry API (admin.ai.manage + MFA)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.models import registry

router = APIRouter(prefix="/admin/models", tags=["models"])
DB = Annotated[AsyncSession, Depends(get_db)]
AdminAI = Annotated[AuthContext, Depends(require_capability(Capability.ADMIN_AI_MANAGE))]


@router.get("")
async def list_local_models(_auth: AdminAI) -> dict[str, Any]:
    return {
        "runtime": "local",
        "offline_only": True,
        "external_dependencies": [],
        "models": [registry.serialize_model(model) for model in registry.list_models()],
    }


@router.post("/{model_id}/verify")
async def verify_local_model(
    model_id: str,
    request: Request,
    auth: AdminAI,
    session: DB,
) -> dict[str, Any]:
    if registry.get_model(model_id) is None:
        raise ApiError(404, "not_found", "Local model not found")
    result = registry.verify_model(model_id)
    await record_audit(
        session,
        action="admin.model.verify",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="local_model",
        resource_id=model_id,
        request=request,
        details={"ok": result["ok"], "checks": len(result["checks"]), "offline": True},
    )
    return result
