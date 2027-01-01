"""Orders API: checkout and payment for customers, fulfilment for sellers."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.db import get_db
from app.core.errors import ApiError
from app.modules.identity.deps import AuthContext, require_capability
from app.modules.identity.rbac import Capability
from app.modules.orders import service
from app.modules.orders.models import IdempotencyRecord, LedgerEntry, Order, OrderItem, ReturnRequest, Suborder
from app.modules.orders.schemas import (
    CheckoutIn,
    LedgerOut,
    OrderItemOut,
    OrderOut,
    ReturnDecisionIn,
    ReturnIn,
    ReturnOut,
    ShipIn,
    SuborderOut,
)

customer_router = APIRouter(prefix="/orders", tags=["orders"])
seller_router = APIRouter(prefix="/seller", tags=["seller-orders"])
DB = Annotated[AsyncSession, Depends(get_db)]


async def order_out(session: AsyncSession, order: Order) -> OrderOut:
    suborders = list(
        (
            await session.execute(select(Suborder).where(Suborder.order_id == order.id).order_by(Suborder.created_at))
        ).scalars()
    )
    sub_out: list[SuborderOut] = []
    for suborder in suborders:
        items = list((await session.execute(select(OrderItem).where(OrderItem.suborder_id == suborder.id))).scalars())
        payload = SuborderOut.model_validate(suborder)
        payload.items = [OrderItemOut.model_validate(item) for item in items]
        sub_out.append(payload)
    payload = OrderOut.model_validate(order)
    payload.suborders = sub_out
    return payload


async def _own_order(session: AsyncSession, order_id: uuid.UUID, customer_id: uuid.UUID) -> Order:
    order = await session.get(Order, order_id)
    if order is None or order.customer_id != customer_id:
        raise ApiError(404, "not_found", "Order not found")
    return order


def _require_store(auth: AuthContext) -> uuid.UUID:
    if auth.store_id is None:
        raise ApiError(409, "store_required", "Create your store first")
    return auth.store_id


# --- Customer ---------------------------------------------------------------

IDEMPOTENCY_SCOPE = "order_checkout"


def _checkout_fingerprint(payload: CheckoutIn) -> str:
    canonical = json.dumps(
        {**payload.shipping.model_dump(), "coupon_code": payload.coupon_code},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@customer_router.post("/checkout", status_code=201, response_model=OrderOut)
async def checkout(
    payload: CheckoutIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ORDER_PLACE))],
    session: DB,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> OrderOut:
    key: str | None = None
    record: IdempotencyRecord | None = None
    fingerprint = ""
    if idempotency_key is not None:
        key = idempotency_key.strip()
        if len(key) < 8 or len(key) > 128:
            raise ApiError(422, "invalid_idempotency_key", "Idempotency-Key must be 8 to 128 characters")
        fingerprint = _checkout_fingerprint(payload)
        record = (
            await session.execute(
                select(IdempotencyRecord).where(
                    IdempotencyRecord.customer_id == auth.user.id,
                    IdempotencyRecord.scope == IDEMPOTENCY_SCOPE,
                    IdempotencyRecord.key == key,
                )
            )
        ).scalar_one_or_none()
        if record is not None:
            return _replay_idempotent(record, fingerprint)
        record = IdempotencyRecord(
            customer_id=auth.user.id,
            scope=IDEMPOTENCY_SCOPE,
            key=key,
            request_hash=fingerprint,
        )
        try:
            async with session.begin_nested():
                session.add(record)
                await session.flush()
        except IntegrityError:
            existing = (
                await session.execute(
                    select(IdempotencyRecord).where(
                        IdempotencyRecord.customer_id == auth.user.id,
                        IdempotencyRecord.scope == IDEMPOTENCY_SCOPE,
                        IdempotencyRecord.key == key,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                raise
            return _replay_idempotent(existing, fingerprint)

    order = await service.checkout(
        session,
        customer_id=auth.user.id,
        ship_name=payload.shipping.name,
        ship_phone=payload.shipping.phone,
        ship_address=payload.shipping.address,
        ship_city=payload.shipping.city,
        ship_country=payload.shipping.country,
        ship_notes=payload.shipping.notes,
        coupon_code=payload.coupon_code,
    )
    await record_audit(
        session,
        action="order.placed",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="order",
        resource_id=order.id,
        details={
            "total_cents": order.total_cents,
            "discount_cents": order.discount_cents,
            "currency": order.currency,
        },
    )
    out = await order_out(session, order)
    if record is not None:
        record.response_status = 201
        record.response_json = out.model_dump(mode="json")
        await session.flush()
    return out


def _replay_idempotent(record: IdempotencyRecord, fingerprint: str) -> OrderOut:
    if record.request_hash != fingerprint:
        raise ApiError(
            409,
            "idempotency_key_reused",
            "This Idempotency-Key was already used with a different request",
        )
    if record.response_json is None:
        raise ApiError(409, "idempotency_in_progress", "A request with this Idempotency-Key is still in progress")
    return OrderOut.model_validate(record.response_json)


@customer_router.get("", response_model=list[OrderOut])
async def list_my_orders(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ORDER_READ_OWN))],
    session: DB,
) -> list[OrderOut]:
    orders = list(
        (
            await session.execute(
                select(Order).where(Order.customer_id == auth.user.id).order_by(Order.created_at.desc())
            )
        ).scalars()
    )
    return [await order_out(session, order) for order in orders]


@customer_router.get("/returns", response_model=list[ReturnOut])
async def list_my_returns(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ORDER_READ_OWN))],
    session: DB,
) -> list[ReturnRequest]:
    result = await session.execute(
        select(ReturnRequest).where(ReturnRequest.customer_id == auth.user.id).order_by(ReturnRequest.created_at.desc())
    )
    return list(result.scalars().all())


@customer_router.get("/{order_id}", response_model=OrderOut)
async def get_my_order(
    order_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ORDER_READ_OWN))],
    session: DB,
) -> OrderOut:
    order = await _own_order(session, order_id, auth.user.id)
    return await order_out(session, order)


@customer_router.post("/{order_id}/pay", response_model=OrderOut)
async def pay_my_order(
    order_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ORDER_PLACE))],
    session: DB,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> OrderOut:
    order = await _own_order(session, order_id, auth.user.id)
    order = await service.pay_order(session, order, idempotency_key=idempotency_key)
    await record_audit(
        session,
        action="order.paid",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="order",
        resource_id=order.id,
    )
    return await order_out(session, order)


@customer_router.post("/{order_id}/cancel", response_model=OrderOut)
async def cancel_my_order(
    order_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ORDER_PLACE))],
    session: DB,
) -> OrderOut:
    order = await _own_order(session, order_id, auth.user.id)
    order = await service.cancel_order(session, order)
    await record_audit(
        session,
        action="order.cancelled",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="order",
        resource_id=order.id,
    )
    return await order_out(session, order)


@customer_router.post("/suborders/{suborder_id}/confirm-delivery", response_model=SuborderOut)
async def confirm_delivery(
    suborder_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ORDER_READ_OWN))],
    session: DB,
) -> SuborderOut:
    suborder = await service.confirm_delivery(session, suborder_id, auth.user.id)
    items = list((await session.execute(select(OrderItem).where(OrderItem.suborder_id == suborder.id))).scalars())
    payload = SuborderOut.model_validate(suborder)
    payload.items = [OrderItemOut.model_validate(item) for item in items]
    return payload


@customer_router.post("/items/{order_item_id}/returns", status_code=201, response_model=ReturnOut)
async def request_return(
    order_item_id: uuid.UUID,
    payload: ReturnIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.ORDER_RETURN_REQUEST))],
    session: DB,
) -> ReturnRequest:
    request = await service.request_return(
        session, order_item_id, auth.user.id, payload.reason, quantity=payload.quantity
    )
    await record_audit(
        session,
        action="return.requested",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="return",
        resource_id=request.id,
        store_id=request.store_id,
    )
    return request


# --- Seller -----------------------------------------------------------------


@seller_router.get("/suborders", response_model=list[SuborderOut])
async def list_store_suborders(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_ORDER_READ))],
    session: DB,
) -> list[SuborderOut]:
    store_id = _require_store(auth)
    suborders = list(
        (
            await session.execute(
                select(Suborder).where(Suborder.store_id == store_id).order_by(Suborder.created_at.desc())
            )
        ).scalars()
    )
    result: list[SuborderOut] = []
    for suborder in suborders:
        items = list((await session.execute(select(OrderItem).where(OrderItem.suborder_id == suborder.id))).scalars())
        payload = SuborderOut.model_validate(suborder)
        payload.items = [OrderItemOut.model_validate(item) for item in items]
        result.append(payload)
    return result


@seller_router.get("/suborders/{suborder_id}", response_model=SuborderOut)
async def get_store_suborder(
    suborder_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_ORDER_READ))],
    session: DB,
) -> SuborderOut:
    store_id = _require_store(auth)
    suborder = await session.get(Suborder, suborder_id)
    if suborder is None or suborder.store_id != store_id:
        raise ApiError(404, "not_found", "Suborder not found")
    items = list((await session.execute(select(OrderItem).where(OrderItem.suborder_id == suborder.id))).scalars())
    out = SuborderOut.model_validate(suborder)
    out.items = [OrderItemOut.model_validate(item) for item in items]
    return out


@seller_router.patch("/suborders/{suborder_id}/ship", response_model=SuborderOut)
async def ship_suborder(
    suborder_id: uuid.UUID,
    payload: ShipIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_ORDER_READ))],
    session: DB,
) -> SuborderOut:
    suborder = await service.ship_suborder(session, suborder_id, _require_store(auth), payload.tracking_code)
    await record_audit(
        session,
        action="order.shipped",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="suborder",
        resource_id=suborder.id,
        store_id=suborder.store_id,
    )
    items = list((await session.execute(select(OrderItem).where(OrderItem.suborder_id == suborder.id))).scalars())
    out = SuborderOut.model_validate(suborder)
    out.items = [OrderItemOut.model_validate(item) for item in items]
    return out


@seller_router.get("/transactions", response_model=list[LedgerOut])
async def list_store_transactions(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_ANALYTICS_READ))],
    session: DB,
) -> list[LedgerEntry]:
    store_id = _require_store(auth)
    result = await session.execute(
        select(LedgerEntry).where(LedgerEntry.store_id == store_id).order_by(LedgerEntry.created_at.desc())
    )
    return list(result.scalars().all())


@seller_router.get("/returns", response_model=list[ReturnOut])
async def list_store_returns(
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_RETURN_MANAGE))],
    session: DB,
) -> list[ReturnRequest]:
    store_id = _require_store(auth)
    result = await session.execute(
        select(ReturnRequest).where(ReturnRequest.store_id == store_id).order_by(ReturnRequest.created_at.desc())
    )
    return list(result.scalars().all())


@seller_router.patch("/returns/{return_id}", response_model=ReturnOut)
async def decide_return(
    return_id: uuid.UUID,
    payload: ReturnDecisionIn,
    auth: Annotated[AuthContext, Depends(require_capability(Capability.SELLER_RETURN_MANAGE))],
    session: DB,
) -> ReturnRequest:
    request = await service.decide_return(session, return_id, _require_store(auth), payload.decision, auth.user.id)
    await record_audit(
        session,
        action=f"return.{payload.decision}d",
        actor_id=auth.user.id,
        actor_role=auth.user.role,
        resource_type="return",
        resource_id=request.id,
        store_id=request.store_id,
    )
    return request
