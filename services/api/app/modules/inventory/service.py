"""Recording helpers for inventory movements and order status history."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.models import InventoryMovement, OrderStatusHistory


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
    if movement_type not in {"initial", "adjustment", "sale", "return"}:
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
