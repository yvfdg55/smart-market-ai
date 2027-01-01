"""Agent API: run graph-backed agents, inspect traces, decide proposals, visual search."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.agents import policies, service
from app.modules.identity.deps import AuthContext, AuthDep
from app.modules.identity.rbac import Role
from app.modules.media.router import sniff_content_type

router = APIRouter(prefix="/ai/agents", tags=["agents"])
visual_router = APIRouter(prefix="/ai", tags=["agents"])
DB = Annotated[AsyncSession, Depends(get_db)]
MAX_VISUAL_UPLOAD_BYTES = 2 * 1024 * 1024
AGENT_RUN_LIMIT = 60
VISUAL_SEARCH_LIMIT = 30


def _require_admin_mfa(auth: AuthContext) -> None:
    if Role(auth.user.role) in {Role.ADMIN, Role.SUPER_ADMIN} and not auth.user.mfa_enabled:
        raise ApiError(403, "mfa_required", "Enable two-factor authentication to access administrative agent data")


async def _within_limit(scope: str, request: Request, auth: AuthContext, limit: int) -> bool:
    key = f"{scope}:{rate_limit.client_key(request, str(auth.user.id))}"
    window = get_settings().login_rate_limit_window_seconds
    return await rate_limit.hit(key, window) <= limit


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: str = Field(min_length=1, max_length=40)
    task: str = Field(default="", max_length=4000)
    params: dict[str, Any] = Field(default_factory=dict)


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=1, le=5)
    note: str | None = Field(default=None, max_length=300)


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=400)


@router.get("")
async def list_agents(_auth: AuthDep) -> dict[str, Any]:
    return {
        "method": "deterministic_planner_v1",
        "graph_runtime": "local_state_graph",
        "agents": policies.public_directory(),
        "forbidden_actions": sorted(policies.FORBIDDEN_ACTIONS),
    }


@router.post("/run")
async def run_agent_endpoint(
    payload: RunIn,
    request: Request,
    auth: AuthDep,
    session: DB,
) -> dict[str, Any]:
    if not await _within_limit("agent_run", request, auth, AGENT_RUN_LIMIT):
        raise ApiError(429, "rate_limited", "Too many agent runs, try again later")
    run = await service.run_agent(
        session,
        auth=auth,
        agent=payload.agent,
        task=payload.task,
        params=payload.params,
        request=request,
    )
    steps = await service.list_steps(session, run.id)
    proposals = await service.list_run_proposals(session, run.id)
    return service.serialize_run(run, steps, proposals)


@router.get("/runs")
async def list_runs_endpoint(
    auth: AuthDep,
    session: DB,
    limit: int = 20,
) -> dict[str, Any]:
    _require_admin_mfa(auth)
    limit = max(1, min(limit, 50))
    runs = await service.list_runs(session, auth, limit=limit)
    return {
        "runs": [
            {
                "id": str(run.id),
                "agent": run.agent,
                "status": run.status,
                "task": run.task,
                "steps_count": run.steps_count,
                "duration_ms": run.duration_ms,
                "created_at": run.created_at.isoformat() if run.created_at else None,
                "flags": run.flags or {},
            }
            for run in runs
        ]
    }


@router.get("/runs/{run_id}")
async def get_run_endpoint(run_id: uuid.UUID, auth: AuthDep, session: DB) -> dict[str, Any]:
    _require_admin_mfa(auth)
    run = await service.get_run(session, auth, run_id)
    steps = await service.list_steps(session, run.id)
    proposals = await service.list_run_proposals(session, run.id)
    return service.serialize_run(run, steps, proposals)


@router.post("/runs/{run_id}/feedback")
async def feedback_endpoint(
    run_id: uuid.UUID,
    payload: FeedbackIn,
    request: Request,
    auth: AuthDep,
    session: DB,
) -> dict[str, Any]:
    run = await service.record_feedback(
        session, auth=auth, run_id=run_id, rating=payload.rating, note=payload.note, request=request
    )
    return {"id": str(run.id), "flags": run.flags}


@router.get("/proposals")
async def list_proposals_endpoint(
    auth: AuthDep,
    session: DB,
    status: Literal["pending", "approved", "rejected"] | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    _require_admin_mfa(auth)
    proposals = await service.list_proposals(session, auth, status=status, limit=max(1, min(limit, 100)))
    return {"proposals": [service.serialize_proposal(proposal) for proposal in proposals]}


@router.post("/proposals/{proposal_id}/decision")
async def decide_proposal_endpoint(
    proposal_id: uuid.UUID,
    payload: DecisionIn,
    request: Request,
    auth: AuthDep,
    session: DB,
) -> dict[str, Any]:
    _require_admin_mfa(auth)
    proposal = await service.decide_proposal(
        session,
        auth=auth,
        proposal_id=proposal_id,
        decision=payload.decision,
        note=payload.note,
        request=request,
    )
    return service.serialize_proposal(proposal)


@visual_router.post("/visual-search")
async def visual_search_endpoint(
    request: Request,
    file: Annotated[UploadFile, File()],
    auth: AuthDep,
    session: DB,
) -> dict[str, Any]:
    if not await _within_limit("visual_search", request, auth, VISUAL_SEARCH_LIMIT):
        raise ApiError(429, "rate_limited", "Too many visual searches, try again later")
    data = await file.read(MAX_VISUAL_UPLOAD_BYTES + 1)
    if not data:
        raise ApiError(422, "empty_file", "The uploaded file is empty")
    if len(data) > MAX_VISUAL_UPLOAD_BYTES:
        raise ApiError(413, "file_too_large", "Visual search accepts images up to 2 MB")
    if sniff_content_type(data) is None:
        raise ApiError(422, "unsupported_media_type", "Only JPEG, PNG or WebP images are accepted")

    run = await service.run_agent(
        session,
        auth=auth,
        agent="visual_search",
        task="visual search",
        params={},
        image_bytes=data,
        request=request,
    )
    steps = await service.list_steps(session, run.id)
    proposals = await service.list_run_proposals(session, run.id)
    return service.serialize_run(run, steps, proposals)
