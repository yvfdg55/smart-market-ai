"""Recording helpers for inventory movements and order status history."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import ensure_utc, utcnow
from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.models import InventoryMovement, OrderStatusHistory
from app.modules.orders.models import StockReservation


def record_movement(
    session: AsyncSession,
    *,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    movement_type: str,
    quantity_delta: int,
    variant_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    order_item_id: uuid.UUID | None = None,
    reason: str = "",
) -> InventoryMovement:
    """Append one stock movement; caller commits with the same transaction."""
    if quantity_delta == 0:
        raise ValueError("quantity_delta must be non-zero")
    if movement_type not in {"initial", "adjustment", "sale", "return", "reserve", "release", "expire"}:
        raise ValueError(f"unknown movement type: {movement_type}")
    movement = InventoryMovement(
        store_id=store_id,
        product_id=product_id,
        variant_id=variant_id,
        order_id=order_id,
        order_item_id=order_item_id,
        movement_type=movement_type,
        quantity_delta=quantity_delta,
        reason=reason[:200],
    )
    session.add(movement)
    return movement


def record_status(
    session: AsyncSession,
    *,
    order_id: uuid.UUID,
    from_status: str | None,
    to_status: str,
    suborder_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    note: str = "",
) -> OrderStatusHistory | None:
    """Append one status transition (no-op when the status did not change)."""
    if from_status == to_status:
        return None
    history = OrderStatusHistory(
        order_id=order_id,
        suborder_id=suborder_id,
        from_status=from_status,
        to_status=to_status,
        actor_id=actor_id,
        note=note[:200],
    )
    session.add(history)
    return history


# --- Stock reservations -----------------------------------------------------
# Checkout holds stock atomically (conditional UPDATE + reservation row).
# Payment consumes the hold; failure, cancellation or expiry releases it
# exactly once. Every transition is guarded by a row lock plus the
# consumed/released timestamps, and mirrored by an append-only movement.


async def reserve_stock_line(
    session: AsyncSession,
    *,
    order_id: uuid.UUID,
    order_item_id: uuid.UUID,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    variant_id: uuid.UUID | None,
    quantity: int,
    ttl_minutes: int,
) -> StockReservation:
    """Decrement sellable stock for one line and record its hold.

    The conditional UPDATE makes overselling impossible: two concurrent
    checkouts cannot both take the last unit because the second UPDATE
    matches zero rows once the first has committed its decrement.
    """
    if variant_id is not None:
        result = await session.execute(
            update(ProductVariant)
            .where(ProductVariant.id == variant_id, ProductVariant.stock_quantity >= quantity)
            .values(stock_quantity=ProductVariant.stock_quantity - quantity)
        )
    else:
        result = await session.execute(
            update(Product)
            .where(Product.id == product_id, Product.stock_quantity >= quantity)
            .values(stock_quantity=Product.stock_quantity - quantity)
        )
    if result.rowcount != 1:
        from app.core.errors import ApiError

        raise ApiError(409, "insufficient_stock", "Not enough stock for one of the products")
    reservation = StockReservation(
        order_id=order_id,
        order_item_id=order_item_id,
        store_id=store_id,
        product_id=product_id,
        variant_id=variant_id,
        quantity=quantity,
        expires_at=utcnow() + timedelta(minutes=ttl_minutes),
    )
    session.add(reservation)
    record_movement(
        session,
        store_id=store_id,
        product_id=product_id,
        variant_id=variant_id,
        order_id=order_id,
        order_item_id=order_item_id,
        movement_type="reserve",
        quantity_delta=-quantity,
        reason="stock reserved at checkout",
    )
    return reservation


async def _restore_stock(
    session: AsyncSession, reservation: StockReservation
) -> None:
    if reservation.variant_id is not None:
        await session.execute(
            update(ProductVariant)
            .where(ProductVariant.id == reservation.variant_id)
            .values(stock_quantity=ProductVariant.stock_quantity + reservation.quantity)
        )
    else:
        await session.execute(
            update(Product)
            .where(Product.id == reservation.product_id)
            .values(stock_quantity=Product.stock_quantity + reservation.quantity)
        )


async def release_reservation(
    session: AsyncSession, reservation_id: uuid.UUID, *, reason: str
) -> bool:
    """Release one hold exactly once. Returns True when this call released it."""
    row = (
        await session.execute(
            select(StockReservation).where(StockReservation.id == reservation_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None or row.released_at is not None or row.consumed_at is not None:
        return False
    await _restore_stock(session, row)
    row.released_at = utcnow()
    row.release_reason = reason[:80]
    record_movement(
        session,
        store_id=row.store_id,
        product_id=row.product_id,
        variant_id=row.variant_id,
        order_id=row.order_id,
        order_item_id=row.order_item_id,
        movement_type="expire" if reason == "expired" else "release",
        quantity_delta=row.quantity,
        reason=f"stock released: {reason}",
    )
    return True


async def release_order_reservations(
    session: AsyncSession, order_id: uuid.UUID, *, reason: str
) -> int:
    """Release every still-open hold of an order (idempotent)."""
    ids = list(
        (
            await session.execute(
                select(StockReservation.id).where(
                    StockReservation.order_id == order_id,
                    StockReservation.released_at.is_(None),
                    StockReservation.consumed_at.is_(None),
                )
            )
        ).scalars()
    )
    released = 0
    for reservation_id in ids:
        if await release_reservation(session, reservation_id, reason=reason):
            released += 1
    return released


async def consume_order_reservations(session: AsyncSession, order_id: uuid.UUID) -> int:
    """Mark all open holds of an order as consumed by a captured payment."""
    rows = list(
        (
            await session.execute(
                select(StockReservation)
                .where(
                    StockReservation.order_id == order_id,
                    StockReservation.released_at.is_(None),
                    StockReservation.consumed_at.is_(None),
                )
                .with_for_update()
            )
        ).scalars()
    )
    now = utcnow()
    for row in rows:
        row.consumed_at = now
        record_movement(
            session,
            store_id=row.store_id,
            product_id=row.product_id,
            variant_id=row.variant_id,
            order_id=row.order_id,
            order_item_id=row.order_item_id,
            movement_type="sale",
            quantity_delta=-row.quantity,
            reason="payment captured (reservation consumed)",
        )
    return len(rows)


async def expire_due_reservations(session: AsyncSession, *, now=None) -> int:
    """Release holds whose deadline passed and cancel their unpaid orders."""
    from app.modules.orders.models import Order, Suborder

    moment = now or utcnow()
    due_order_ids = sorted(
        (
            await session.execute(
                select(StockReservation.order_id)
                .where(
                    StockReservation.released_at.is_(None),
                    StockReservation.consumed_at.is_(None),
                    StockReservation.expires_at <= moment,
                )
                .distinct()
            )
        ).scalars()
    )
    released = 0
    for order_id in due_order_ids:
        # Match pay_order/cancel_order lock ordering (order before holds).
        # Locking a reservation first can deadlock with payment capture, which
        # holds the order while consuming the same reservation rows.
        order = (
            await session.execute(
                select(Order)
                .where(Order.id == order_id)
                .execution_options(populate_existing=True)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if order is None or order.status != "pending_payment":
            continue
        if order.payment_expires_at is not None and ensure_utc(order.payment_expires_at) > moment:
            continue
        rows = list(
            (
                await session.execute(
                    select(StockReservation)
                    .where(
                        StockReservation.order_id == order_id,
                        StockReservation.released_at.is_(None),
                        StockReservation.consumed_at.is_(None),
                    )
                    .with_for_update()
                )
            ).scalars()
        )
        if not rows or not any(ensure_utc(row.expires_at) <= moment for row in rows):
            continue
        for row in rows:
            if await release_reservation(session, row.id, reason="expired"):
                released += 1
        suborders = list(
            (await session.execute(select(Suborder).where(Suborder.order_id == order.id))).scalars()
        )
        for suborder in suborders:
            if suborder.status == "pending_payment":
                record_status(
                    session,
                    order_id=order.id,
                    suborder_id=suborder.id,
                    from_status=suborder.status,
                    to_status="cancelled",
                    note="payment reservation expired",
                )
                suborder.status = "cancelled"
        order.status = "cancelled"
        order.payment_expires_at = None
        record_status(
            session,
            order_id=order.id,
            from_status="pending_payment",
            to_status="cancelled",
            note="payment reservation expired",
        )
    return released
