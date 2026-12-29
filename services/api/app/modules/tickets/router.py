"""Support ticket API.

Customers open tickets and read their own; support staff see every ticket,
can reply publicly or add internal notes (never visible to the customer),
and can change status, priority and assignment.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.errors import ApiError
from app.core.timeutil import utcnow
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability, Role
from app.modules.orders.models import Order
from app.modules.tickets.models import Ticket, TicketMessage
from app.modules.tickets.schemas import (
    TicketCreate,
    TicketDetailOut,
    TicketMessageCreate,
    TicketMessageOut,
    TicketOut,
    TicketUpdate,
)

router = APIRouter(prefix="/support", tags=["support"])
DB = Annotated[AsyncSession, Depends(get_db)]

STAFF_ROLES = frozenset({Role.SUPPORT, Role.ADMIN, Role.SUPER_ADMIN})


def _is_staff(auth: AuthContext) -> bool:
    return Role(auth.user.role) in STAFF_ROLES


async def _visible_ticket(session: AsyncSession, ticket_id: uuid.UUID, auth: AuthContext) -> Ticket:
    ticket = await session.get(Ticket, ticket_id)
    if ticket is None:
        raise ApiError(404, "not_found", "Ticket not found")
    if not _is_staff(auth) and ticket.customer_id != auth.user.id:
        # Someone else's ticket looks exactly like a missing one.
        raise ApiError(404, "not_found", "Ticket not found")
    return ticket


@router.post("/tickets", status_code=201, response_model=TicketOut)
async def create_ticket(
    payload: TicketCreate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SUPPORT_TICKET_CREATE))],
    session: DB,
) -> Ticket:
    if payload.order_id is not None:
        order = await session.get(Order, payload.order_id)
        if order is None or order.customer_id != auth.user.id:
            raise ApiError(404, "not_found", "Order not found")

    ticket = Ticket(
        customer_id=auth.user.id,
        order_id=payload.order_id,
        subject=" ".join(payload.subject.split()),
    )
    session.add(ticket)
    await session.flush()
    session.add(
        TicketMessage(
            ticket_id=ticket.id,
            author_id=auth.user.id,
            author_role=auth.user.role,
            body=payload.body,
        )
    )
    await session.flush()
    await record_audit(
        session,
        action="ticket.created",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="ticket",
        resource_id=ticket.id,
    )
    return ticket


@router.get("/tickets", response_model=list[TicketOut])
async def list_tickets(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SUPPORT_TICKET_READ))],
    session: DB,
) -> list[Ticket]:
    statement = select(Ticket).order_by(Ticket.updated_at.desc())
    if not _is_staff(auth):
        statement = statement.where(Ticket.customer_id == auth.user.id)
    result = await session.execute(statement)
    return list(result.scalars().all())


@router.get("/tickets/{ticket_id}", response_model=TicketDetailOut)
async def get_ticket(
    ticket_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SUPPORT_TICKET_READ))],
    session: DB,
) -> TicketDetailOut:
    ticket = await _visible_ticket(session, ticket_id, auth)
    statement = select(TicketMessage).where(TicketMessage.ticket_id == ticket.id).order_by(TicketMessage.created_at)
    if not _is_staff(auth):
        # Internal notes never leave the support team.
        statement = statement.where(TicketMessage.is_internal.is_(False))
    messages = list((await session.execute(statement)).scalars())
    detail = TicketDetailOut.model_validate(ticket)
    detail.messages = [TicketMessageOut.model_validate(message) for message in messages]
    return detail


@router.post("/tickets/{ticket_id}/messages", status_code=201, response_model=TicketMessageOut)
async def add_message(
    ticket_id: uuid.UUID,
    payload: TicketMessageCreate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SUPPORT_TICKET_READ))],
    session: DB,
) -> TicketMessage:
    ticket = await _visible_ticket(session, ticket_id, auth)
    if payload.is_internal and not _is_staff(auth):
        raise ApiError(403, "forbidden", "Internal notes are reserved to support staff")
    message = TicketMessage(
        ticket_id=ticket.id,
        author_id=auth.user.id,
        author_role=auth.user.role,
        body=payload.body,
        is_internal=payload.is_internal,
    )
    session.add(message)
    if _is_staff(auth) and not payload.is_internal and ticket.status == "open":
        ticket.status = "pending"
    ticket.updated_at = utcnow()
    await session.flush()
    return message


@router.patch("/tickets/{ticket_id}", response_model=TicketOut)
async def update_ticket(
    ticket_id: uuid.UUID,
    payload: TicketUpdate,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SUPPORT_TICKET_MANAGE))],
    session: DB,
) -> Ticket:
    ticket = await _visible_ticket(session, ticket_id, auth)
    if payload.status is not None:
        ticket.status = payload.status
    if payload.priority is not None:
        ticket.priority = payload.priority
    if payload.assign_to_me:
        ticket.assigned_to = auth.user.id
    ticket.updated_at = utcnow()
    await session.flush()
    await record_audit(
        session,
        action="ticket.updated",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="ticket",
        resource_id=ticket.id,
        details={
            "status": payload.status,
            "priority": payload.priority,
            "assigned_to_me": payload.assign_to_me,
        },
    )
    return ticket
