"""Marketplace business logic: checkout, payment, fulfilment and returns.

Money and stock safety rules implemented here:

- Checkout reserves stock atomically (conditional UPDATE) and records a
  ``StockReservation`` hold per line with an expiry deadline.
- Payment locks the order row, replays safely under a stable
  provider-side idempotency key, and consumes reservations only after the
  provider captures. A failed capture leaves the order payable until its
  reservation deadline; an unavailable gateway (503) rolls everything
  back so the client can simply retry.
- Cancelling an unpaid order or letting its deadline pass releases every
  hold exactly once (see ``inventory.service``).
- Approving a return runs a real provider refund first (idempotent per
  return), and only then posts the reversing ledger entries, restocks the
  returned units, and marks the return refunded. A failed provider refund
  leaves the return in ``refund_failed`` with no ledger or stock change,
  so the seller can retry the decision safely.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.timeutil import ensure_utc, utcnow
from app.modules.admin.models import PlatformSetting
from app.modules.cart.models import Cart, CartItem
from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.service import (
    consume_order_reservations,
    record_movement,
    record_status,
    release_order_reservations,
    reserve_stock_line,
)
from app.modules.ledger.service import (
    PLATFORM_CASH,
    PLATFORM_COMMISSION,
    LineInput,
    post_transaction,
    seller_payable_code,
)
from app.modules.notifications.service import notify
from app.modules.orders.models import (
    LedgerEntry,
    Order,
    OrderItem,
    Payment,
    Refund,
    ReturnRequest,
    Suborder,
)
from app.modules.orders.payments import CAPTURED, REQUIRES_ACTION, get_provider
from app.modules.orders.refunds import captured_payment_for_order, execute_refund, refund_idempotency_key
from app.modules.promotions.service import quote_coupon, redeem_coupon
from app.modules.stores.models import Store

PAID = "paid"
ACTIVE_RETURN_STATUSES = ("requested", "approved", "refund_failed")


async def _store_owner(session: AsyncSession, store_id: uuid.UUID) -> uuid.UUID | None:
    store = await session.get(Store, store_id)
    return store.owner_id if store is not None else None


async def _commission_rate_bps(session: AsyncSession) -> int:
    row = await session.get(PlatformSetting, 1)
    if row is not None:
        return row.commission_rate_bps
    return get_settings().commission_rate_bps


def payment_idempotency_key(order_id: uuid.UUID) -> str:
    """One logical capture per order: retries reuse the same provider key."""
    return f"order:{order_id}:capture"


async def checkout(
    session: AsyncSession,
    *,
    customer_id: uuid.UUID,
    ship_name: str,
    ship_phone: str,
    ship_address: str,
    ship_city: str,
    ship_country: str = "EG",
    ship_notes: str = "",
    coupon_code: str | None = None,
) -> Order:
    """Turn the customer's cart into one order split into per-store suborders."""
    settings = get_settings()
    # Serialize checkout attempts for this cart; a second transaction must see
    # the first transaction's cart-item deletion before it can create an order.
    cart_row = await session.execute(select(Cart).where(Cart.customer_id == customer_id).with_for_update())
    cart = cart_row.scalar_one_or_none()
    if cart is None:
        raise ApiError(409, "empty_cart", "Your cart is empty")
    cart_items = list((await session.execute(select(CartItem).where(CartItem.cart_id == cart.id))).scalars())
    if not cart_items:
        raise ApiError(409, "empty_cart", "Your cart is empty")

    rate_bps = await _commission_rate_bps(session)
    lines: list[tuple[Product, ProductVariant | None, int, int]] = []
    for item in cart_items:
        product = await session.get(Product, item.product_id)
        if product is None or product.status != "published":
            raise ApiError(409, "product_unavailable", "A product in your cart is no longer available")
        variant = next((v for v in product.variants if v.id == item.variant_id), None)
        if item.variant_id is not None and (variant is None or not variant.is_active):
            raise ApiError(409, "product_unavailable", "A product variant in your cart is no longer available")
        unit_price = (
            variant.price_cents if variant is not None and variant.price_cents is not None else product.price_cents
        )
        lines.append((product, variant, item.quantity, unit_price))

    currencies = {product.currency for product, _, _, _ in lines}
    if len(currencies) > 1:
        raise ApiError(409, "mixed_currencies", "All items in one order must share a currency")
    currency = currencies.pop() if currencies else settings.default_currency

    quote = None
    if coupon_code:
        quote = await quote_coupon(session, code=coupon_code, customer_id=customer_id, lines=lines, currency=currency)

    by_store: dict[uuid.UUID, list[tuple[Product, ProductVariant | None, int, int]]] = defaultdict(list)
    for line in lines:
        by_store[line[0].store_id].append(line)

    now = utcnow()
    expires_at = now + timedelta(minutes=settings.payment_reservation_ttl_minutes)
    order = Order(
        customer_id=customer_id,
        currency=currency,
        status="pending_payment",
        ship_name=ship_name,
        ship_phone=ship_phone,
        ship_address=ship_address,
        ship_city=ship_city,
        ship_country=ship_country,
        ship_notes=ship_notes,
        subtotal_cents=0,
        shipping_cents=0,
        discount_cents=0,
        total_cents=0,
        coupon_id=quote.coupon_id if quote is not None else None,
        coupon_code=quote.code if quote is not None else None,
        payment_expires_at=expires_at,
    )
    session.add(order)
    await session.flush()

    order_subtotal = 0
    order_shipping = 0
    created_suborders: list[Suborder] = []
    for store_id, store_lines in by_store.items():
        subtotal = sum(unit * quantity for _, _, quantity, unit in store_lines)
        shipping = settings.flat_shipping_cents
        store_discount = quote.per_store_discount.get(store_id, 0) if quote is not None else 0
        discounted_subtotal = subtotal - store_discount
        commission = (discounted_subtotal * rate_bps + 5000) // 10000
        suborder = Suborder(
            order_id=order.id,
            store_id=store_id,
            subtotal_cents=subtotal,
            shipping_cents=shipping,
            discount_cents=store_discount,
            commission_rate_bps=rate_bps,
            commission_cents=commission,
            seller_net_cents=discounted_subtotal + shipping - commission,
            total_cents=discounted_subtotal + shipping,
            status="pending_payment",
        )
        session.add(suborder)
        await session.flush()
        created_suborders.append(suborder)

        for product, variant, quantity, unit_price in store_lines:
            name_ar = product.name_ar
            name_en = product.name_en
            if variant is not None:
                name_ar = f"{product.name_ar} — {variant.name_ar}"
                name_en = f"{product.name_en} — {variant.name_en}"
            order_item = OrderItem(
                id=uuid.uuid4(),
                suborder_id=suborder.id,
                product_id=product.id,
                variant_id=variant.id if variant is not None else None,
                name_ar=name_ar[:200],
                name_en=name_en[:200],
                unit_price_cents=unit_price,
                quantity=quantity,
                line_total_cents=unit_price * quantity,
            )
            session.add(order_item)
            await session.flush()
            await reserve_stock_line(
                session,
                order_id=order.id,
                order_item_id=order_item.id,
                store_id=store_id,
                product_id=product.id,
                variant_id=variant.id if variant is not None else None,
                quantity=quantity,
                ttl_minutes=settings.payment_reservation_ttl_minutes,
            )
        owner_id = await _store_owner(session, store_id)
        if owner_id is not None:
            await notify(
                session,
                owner_id,
                type="order.created",
                title_ar="طلب جديد",
                title_en="New order",
                body_ar="وصل طلب جديد إلى متجرك بانتظار الدفع.",
                body_en="A new order arrived in your store and is awaiting payment.",
            )
        order_subtotal += subtotal
        order_shipping += shipping

    order.subtotal_cents = order_subtotal
    order.shipping_cents = order_shipping
    order.discount_cents = quote.discount_cents if quote is not None else 0
    order.total_cents = order_subtotal + order_shipping - order.discount_cents
    if quote is not None:
        await redeem_coupon(
            session,
            quote=quote,
            customer_id=customer_id,
            order_id=order.id,
            currency=currency,
        )
    record_status(session, order_id=order.id, from_status=None, to_status="pending_payment", note="checkout")
    for suborder in created_suborders:
        record_status(
            session,
            order_id=order.id,
            suborder_id=suborder.id,
            from_status=None,
            to_status="pending_payment",
            note="checkout",
        )

    for item in cart_items:
        await session.delete(item)
    await session.flush()
    return order


async def _already_captured(session: AsyncSession, order_id: uuid.UUID) -> Payment | None:
    return (
        await session.execute(
            select(Payment).where(Payment.order_id == order_id, Payment.status == CAPTURED)
        )
    ).scalar_one_or_none()


async def pay_order(session: AsyncSession, order: Order, *, idempotency_key: str | None = None) -> Order:
    """Capture payment under a row lock and record the seller ledger entries.

    Concurrent calls serialize on the order row: the loser re-reads the
    status after the winner commits and either replays (same logical
    capture) or is refused. The provider always sees the same stable
    idempotency key, so a retry after a lost response cannot double-charge.
    """
    # populate_existing: a concurrent loser must re-read the winner's
    # committed status after acquiring the row lock, not its stale copy.
    locked = await session.get(Order, order.id, populate_existing=True, with_for_update=True)
    if locked is None:
        raise ApiError(404, "not_found", "Order not found")
    order = locked

    key = idempotency_key.strip() if idempotency_key else payment_idempotency_key(order.id)
    existing = (
        await session.execute(select(Payment).where(Payment.idempotency_key == key))
    ).scalar_one_or_none()
    if existing is not None and (
        existing.order_id != order.id
        or existing.amount_cents != order.total_cents
        or existing.currency != order.currency
    ):
        raise ApiError(409, "idempotency_key_conflict", "This payment key is already bound to another operation")

    if order.status == PAID or await _already_captured(session, order.id) is not None:
        return order
    if order.status != "pending_payment":
        raise ApiError(409, "invalid_state", "This order cannot be paid in its current state")
    if order.payment_expires_at is not None and ensure_utc(order.payment_expires_at) <= utcnow():
        await release_order_reservations(session, order.id, reason="expired")
        order.status = "cancelled"
        order.payment_expires_at = None
        record_status(
            session, order_id=order.id, from_status="pending_payment", to_status="cancelled", note="payment expired"
        )
        await session.flush()
        raise ApiError(409, "payment_expired", "This order expired before payment and was cancelled")

    provider_key = payment_idempotency_key(order.id)
    provider = get_provider()
    now = utcnow()
    if existing is not None and existing.status == CAPTURED:
        result_status = CAPTURED
        payment_row = existing
    else:
        result = await provider.capture(
            order_id=order.id,
            amount_cents=order.total_cents,
            currency=order.currency,
            idempotency_key=provider_key,
        )
        if result.status == CAPTURED and not result.provider_ref.strip():
            raise ApiError(502, "payment_gateway_error", "The payment gateway returned no charge reference")
        if existing is None:
            payment_row = Payment(
                order_id=order.id,
                provider=provider.name,
                provider_ref=result.provider_ref,
                amount_cents=order.total_cents,
                currency=order.currency,
                status=result.status,
                idempotency_key=key,
                attempts=1,
                decline_code=result.decline_code,
                captured_at=now if result.status == CAPTURED else None,
            )
            try:
                async with session.begin_nested():
                    session.add(payment_row)
                    await session.flush()
            except IntegrityError:
                # A concurrent request with the same key committed first
                # (SQLite has no row locks, so the unique constraint is the
                # arbiter). Replay its outcome instead of double-charging.
                winner = (
                    await session.execute(select(Payment).where(Payment.idempotency_key == key))
                ).scalar_one_or_none()
                if winner is not None and winner.status == CAPTURED:
                    return order
                raise ApiError(409, "payment_in_progress", "A payment for this order is already in progress") from None
        else:
            existing.attempts += 1
            existing.provider = provider.name
            existing.provider_ref = result.provider_ref or existing.provider_ref
            existing.status = result.status
            existing.decline_code = result.decline_code
            if result.status == CAPTURED:
                existing.captured_at = now
            payment_row = existing
            await session.flush()
        result_status = result.status

    if result_status == CAPTURED and not (payment_row.provider_ref or "").strip():
        raise ApiError(502, "payment_gateway_error", "A captured payment must have a provider reference")
    if result_status == REQUIRES_ACTION:
        raise ApiError(402, "payment_requires_action", "The payment needs additional customer action")
    if result_status != CAPTURED:
        raise ApiError(402, "payment_failed", "The payment could not be completed")

    order.status = PAID
    order.paid_at = now
    order.payment_expires_at = None
    record_status(session, order_id=order.id, from_status="pending_payment", to_status=PAID, note="payment captured")
    await consume_order_reservations(session, order.id)

    suborders = list((await session.execute(select(Suborder).where(Suborder.order_id == order.id))).scalars())
    for suborder in suborders:
        record_status(
            session,
            order_id=order.id,
            suborder_id=suborder.id,
            from_status=suborder.status,
            to_status=PAID,
            note="payment captured",
        )
        suborder.status = PAID
        session.add(
            LedgerEntry(
                store_id=suborder.store_id,
                order_id=order.id,
                suborder_id=suborder.id,
                entry_type="sale",
                amount_cents=suborder.total_cents,
                currency=order.currency,
                description="Order sale",
            )
        )
        session.add(
            LedgerEntry(
                store_id=suborder.store_id,
                order_id=order.id,
                suborder_id=suborder.id,
                entry_type="commission",
                amount_cents=-suborder.commission_cents,
                currency=order.currency,
                description="Platform commission",
            )
        )
        sale_lines = [
            LineInput(PLATFORM_CASH, "debit", suborder.total_cents),
            LineInput(seller_payable_code(suborder.store_id), "credit", suborder.seller_net_cents),
        ]
        if suborder.commission_cents > 0:
            sale_lines.append(LineInput(PLATFORM_COMMISSION, "credit", suborder.commission_cents))
        await post_transaction(
            session,
            kind="sale",
            currency=order.currency,
            order_id=order.id,
            suborder_id=suborder.id,
            store_id=suborder.store_id,
            lines=sale_lines,
            memo="Order sale",
            idempotency_key=f"sale:{payment_row.id}:{suborder.id}",
        )
        owner_id = await _store_owner(session, suborder.store_id)
        if owner_id is not None:
            await notify(
                session,
                owner_id,
                type="order.paid",
                title_ar="تم دفع الطلب",
                title_en="Order paid",
                body_ar="الطلب مدفوع وجاهز للتجهيز.",
                body_en="The order is paid and ready to fulfil.",
            )
    await notify(
        session,
        order.customer_id,
        type="order.paid",
        title_ar="تم تأكيد الدفع",
        title_en="Payment confirmed",
        body_ar="تم استلام دفعتك وسيبدأ البائعون بتجهيز طلبك.",
        body_en="Your payment was received and sellers will prepare your order.",
    )
    await session.flush()
    return order


async def cancel_order(session: AsyncSession, order: Order, *, reason: str = "cancelled_by_customer") -> Order:
    """Cancel an unpaid order and release its stock holds exactly once."""
    locked = await session.get(
        Order, order.id, populate_existing=True, with_for_update=True
    )
    if locked is None:
        raise ApiError(404, "not_found", "Order not found")
    order = locked
    if order.status != "pending_payment":
        raise ApiError(409, "invalid_state", "Only an unpaid order can be cancelled")
    await release_order_reservations(session, order.id, reason=reason)
    suborders = list((await session.execute(select(Suborder).where(Suborder.order_id == order.id))).scalars())
    for suborder in suborders:
        if suborder.status == "pending_payment":
            record_status(
                session,
                order_id=order.id,
                suborder_id=suborder.id,
                from_status=suborder.status,
                to_status="cancelled",
                note=reason,
            )
            suborder.status = "cancelled"
    order.status = "cancelled"
    order.payment_expires_at = None
    record_status(
        session, order_id=order.id, from_status="pending_payment", to_status="cancelled", note=reason
    )
    await session.flush()
    return order


async def ship_suborder(
    session: AsyncSession, suborder_id: uuid.UUID, store_id: uuid.UUID, tracking_code: str
) -> Suborder:
    suborder = await session.get(Suborder, suborder_id)
    if suborder is None or suborder.store_id != store_id:
        raise ApiError(404, "not_found", "Order not found")
    if suborder.status != PAID:
        raise ApiError(409, "invalid_state", "Only paid orders can be shipped")
    record_status(
        session,
        order_id=suborder.order_id,
        suborder_id=suborder.id,
        from_status=suborder.status,
        to_status="shipped",
        note="shipped",
    )
    suborder.status = "shipped"
    suborder.shipped_at = utcnow()
    suborder.tracking_code = tracking_code[:80] or None
    await _refresh_order_status(session, suborder.order_id)
    order = await session.get(Order, suborder.order_id)
    if order is not None:
        await notify(
            session,
            order.customer_id,
            type="order.shipped",
            title_ar="تم شحن جزء من طلبك",
            title_en="Part of your order shipped",
            body_ar="أحد المتاجر أرسل شحنتك.",
            body_en="A store has shipped your order.",
        )
    await session.flush()
    return suborder


async def confirm_delivery(session: AsyncSession, suborder_id: uuid.UUID, customer_id: uuid.UUID) -> Suborder:
    suborder = await session.get(Suborder, suborder_id)
    if suborder is None:
        raise ApiError(404, "not_found", "Order not found")
    order = await session.get(Order, suborder.order_id)
    if order is None or order.customer_id != customer_id:
        raise ApiError(404, "not_found", "Order not found")
    if suborder.status != "shipped":
        raise ApiError(409, "invalid_state", "Only shipped orders can be confirmed")
    record_status(
        session,
        order_id=order.id,
        suborder_id=suborder.id,
        from_status=suborder.status,
        to_status="delivered",
        note="delivery confirmed",
    )
    suborder.status = "delivered"
    suborder.delivered_at = utcnow()
    await _refresh_order_status(session, order.id)
    await session.flush()
    return suborder


async def _returned_quantity(session: AsyncSession, order_item_id: uuid.UUID) -> int:
    total = (
        await session.execute(
            select(func.coalesce(func.sum(ReturnRequest.quantity), 0)).where(
                ReturnRequest.order_item_id == order_item_id,
                ReturnRequest.status.in_(["requested", "approved", "refunded", "refund_failed"]),
            )
        )
    ).scalar_one()
    return int(total or 0)


async def request_return(
    session: AsyncSession,
    order_item_id: uuid.UUID,
    customer_id: uuid.UUID,
    reason: str,
    *,
    quantity: int | None = None,
) -> ReturnRequest:
    """Open a return for ``quantity`` units (default: the full line).

    The row lock on the order plus the aggregate check prevent duplicate
    or over-quantity returns under concurrency: units already covered by
    an open or completed return cannot be returned again.
    """
    item = await session.get(OrderItem, order_item_id)
    if item is None:
        raise ApiError(404, "not_found", "Order item not found")
    suborder = await session.get(Suborder, item.suborder_id)
    order = await session.get(Order, suborder.order_id) if suborder is not None else None
    if suborder is None or order is None or order.customer_id != customer_id:
        raise ApiError(404, "not_found", "Order item not found")
    locked = await session.get(
        Order, order.id, populate_existing=True, with_for_update=True
    )
    if locked is None:
        raise ApiError(404, "not_found", "Order item not found")
    order = locked
    if order.status not in (PAID, "shipped", "delivered", "partially_refunded", "partially_shipped"):
        raise ApiError(409, "invalid_state", "This order cannot be returned in its current state")

    requested = item.quantity if quantity is None else quantity
    if requested < 1:
        raise ApiError(422, "invalid_quantity", "Return quantity must be positive")
    already = await _returned_quantity(session, item.id)
    if already >= item.quantity:
        raise ApiError(409, "return_exists", "This item has already been returned")
    if already + requested > item.quantity:
        raise ApiError(409, "return_quantity_exceeded", "Return quantity exceeds the purchased quantity")

    request = ReturnRequest(
        order_item_id=order_item_id,
        order_id=order.id,
        store_id=suborder.store_id,
        customer_id=customer_id,
        reason=reason[:1000],
        quantity=requested,
        refund_amount_cents=0,
        status="requested",
    )
    session.add(request)
    await session.flush()
    owner_id = await _store_owner(session, suborder.store_id)
    if owner_id is not None:
        await notify(
            session,
            owner_id,
            type="return.requested",
            title_ar="طلب إرجاع",
            title_en="Return requested",
            body_ar="طلب عميل إرجاع أحد المنتجات.",
            body_en="A customer requested a return for an item.",
        )
    return request


def _refundable_amount(
    suborder: Suborder,
    item: OrderItem,
    quantity: int,
    *,
    previously_refunded_quantity: int = 0,
) -> tuple[int, int]:
    """Return the incremental cents and commission for returned units.

    Cumulative integer allocation preserves every cent of a discounted line
    when its units are returned in separate requests.
    """
    if suborder.discount_cents > 0 and suborder.subtotal_cents > 0:
        discounted_line = (
            item.line_total_cents * (suborder.subtotal_cents - suborder.discount_cents) // suborder.subtotal_cents
        )
    else:
        discounted_line = item.line_total_cents
    prior = min(max(previously_refunded_quantity, 0), item.quantity)
    after = min(item.quantity, prior + quantity)
    refundable = (discounted_line * after // item.quantity) - (discounted_line * prior // item.quantity)
    commission_reversal = (refundable * suborder.commission_rate_bps + 5000) // 10000
    return refundable, commission_reversal


async def decide_return(
    session: AsyncSession, return_id: uuid.UUID, store_id: uuid.UUID, decision: str, decided_by: uuid.UUID
) -> ReturnRequest:
    """Approve (with a real provider refund) or reject a return request.

    Approval is idempotent: the provider refund uses a stable key per
    return, and ledger/stock effects run only when the provider confirms
    and the return has not been finalized yet. Re-deciding a refunded
    return simply returns it unchanged.
    """
    candidate = await session.get(ReturnRequest, return_id)
    if candidate is None or candidate.store_id != store_id:
        raise ApiError(404, "not_found", "Return request not found")
    # Use the same order -> payment lock order as manual refunds. Locking the
    # return row first can deadlock with a manual refund that holds the order.
    order = await session.get(Order, candidate.order_id, populate_existing=True, with_for_update=True)
    if order is None:
        raise ApiError(404, "not_found", "Return request not found")
    request = (
        await session.execute(
            select(ReturnRequest).where(ReturnRequest.id == return_id).with_for_update()
        )
    ).scalar_one_or_none()
    if request is None or request.store_id != store_id or request.order_id != order.id:
        raise ApiError(404, "not_found", "Return request not found")
    if request.status == "refunded":
        return request
    if request.status == "rejected":
        raise ApiError(409, "invalid_state", "This return has already been decided")
    if decision == "reject":
        if request.status != "requested":
            raise ApiError(409, "invalid_state", "This return has already been decided")
        request.status = "rejected"
        request.decided_at = utcnow()
        request.decided_by = decided_by
        await session.flush()
        return request
    if decision != "approve":
        raise ApiError(422, "invalid_decision", "decision must be approve or reject")
    if request.status not in ("requested", "approved", "refund_failed"):
        raise ApiError(409, "invalid_state", "This return has already been decided")

    item = await session.get(OrderItem, request.order_item_id)
    suborder = await session.get(Suborder, item.suborder_id) if item is not None else None
    if item is None or suborder is None or suborder.order_id != order.id:
        raise ApiError(404, "not_found", "Order item not found")

    payment = await captured_payment_for_order(session, order.id)
    previously_refunded_quantity = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(ReturnRequest.quantity), 0)).where(
                    ReturnRequest.order_item_id == item.id,
                    ReturnRequest.status == "refunded",
                )
            )
        ).scalar_one()
        or 0
    )
    quantity = request.quantity or item.quantity
    refundable_line, commission_reversal = _refundable_amount(
        suborder,
        item,
        quantity,
        previously_refunded_quantity=previously_refunded_quantity,
    )
    if refundable_line <= 0:
        raise ApiError(422, "invalid_amount", "Nothing refundable for this return")
    commission_already_reversed = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(LedgerEntry.amount_cents), 0)).where(
                    LedgerEntry.suborder_id == suborder.id,
                    LedgerEntry.entry_type == "commission_reversal",
                )
            )
        ).scalar_one()
        or 0
    )
    commission_reversal = min(
        max(0, suborder.commission_cents - commission_already_reversed), commission_reversal
    )
    refund = await execute_refund(
        session,
        payment=payment,
        order_id=order.id,
        amount_cents=refundable_line,
        currency=order.currency,
        idempotency_key=refund_idempotency_key(request.id),
        suborder_id=suborder.id,
        return_request_id=request.id,
    )
    if refund.status != "refunded":
        request.status = "refund_failed"
        request.decided_at = utcnow()
        request.decided_by = decided_by
        await session.flush()
        # This definitive provider outcome must survive the error response;
        # otherwise request-scoped rollback erases the retry/audit state.
        await session.commit()
        raise ApiError(502, "refund_failed", "The provider could not complete the refund; no money was moved")

    already_posted = (
        await session.execute(
            select(func.count(LedgerEntry.id)).where(
                LedgerEntry.order_id == order.id,
                LedgerEntry.suborder_id == suborder.id,
                LedgerEntry.entry_type == "refund",
                LedgerEntry.description == f"Customer refund {refund.id}",
            )
        )
    ).scalar_one()
    if int(already_posted or 0) == 0:
        session.add(
            LedgerEntry(
                store_id=suborder.store_id,
                order_id=order.id,
                suborder_id=suborder.id,
                entry_type="refund",
                amount_cents=-refundable_line,
                currency=order.currency,
                description=f"Customer refund {refund.id}",
            )
        )
        session.add(
            LedgerEntry(
                store_id=suborder.store_id,
                order_id=order.id,
                suborder_id=suborder.id,
                entry_type="commission_reversal",
                amount_cents=commission_reversal,
                currency=order.currency,
                description="Commission returned on refund",
            )
        )
        seller_share = refundable_line - commission_reversal
        refund_lines = [LineInput(PLATFORM_CASH, "credit", refundable_line)]
        if seller_share > 0:
            refund_lines.append(LineInput(seller_payable_code(suborder.store_id), "debit", seller_share))
        if commission_reversal > 0:
            refund_lines.append(LineInput(PLATFORM_COMMISSION, "debit", commission_reversal))
        await post_transaction(
            session,
            kind="refund",
            currency=order.currency,
            order_id=order.id,
            suborder_id=suborder.id,
            store_id=suborder.store_id,
            lines=refund_lines,
            memo="Return refund",
            idempotency_key=f"refund:{refund.id}:{suborder.id}",
        )

        if item.variant_id is not None:
            await session.execute(
                update(ProductVariant)
                .where(ProductVariant.id == item.variant_id)
                .values(stock_quantity=ProductVariant.stock_quantity + quantity)
            )
        elif item.product_id is not None:
            await session.execute(
                update(Product)
                .where(Product.id == item.product_id)
                .values(stock_quantity=Product.stock_quantity + quantity)
            )
        if item.product_id is not None:
            record_movement(
                session,
                store_id=suborder.store_id,
                product_id=item.product_id,
                variant_id=item.variant_id,
                order_id=order.id,
                order_item_id=item.id,
                movement_type="return",
                quantity_delta=quantity,
                reason="return refunded",
            )

    request.status = "refunded"
    request.refund_amount_cents = refundable_line
    request.decided_at = utcnow()
    request.decided_by = decided_by
    await _refresh_suborder_refund_state(session, suborder.id)
    await _refresh_order_status(session, order.id)
    await notify(
        session,
        order.customer_id,
        type="return.approved",
        title_ar="تم قبول الإرجاع",
        title_en="Return approved",
        body_ar="تم استرداد قيمة المنتج المرتجع.",
        body_en="The returned item has been refunded.",
    )
    await session.flush()
    return request


async def refund_order_amount(
    session: AsyncSession,
    *,
    order_id: uuid.UUID,
    amount_cents: int,
    idempotency_key: str,
    actor_id: uuid.UUID | None = None,
) -> Refund:
    """Manual (finance) partial/full refund of a captured order.

    Used by the admin/finance surface. The provider call is idempotent
    under the caller-supplied key; ledger effects post only on provider
    confirmation and only once per refund row.
    """
    if amount_cents <= 0:
        raise ApiError(422, "invalid_amount", "Refund amount must be positive")
    order = await session.get(Order, order_id, populate_existing=True, with_for_update=True)
    if order is None:
        raise ApiError(404, "not_found", "Order not found")
    existing = (
        await session.execute(select(Refund).where(Refund.idempotency_key == idempotency_key))
    ).scalar_one_or_none()
    if existing is not None and (
        existing.order_id != order.id
        or existing.amount_cents != amount_cents
        or existing.currency != order.currency
    ):
        raise ApiError(409, "idempotency_key_conflict", "This refund key is already bound to another operation")
    if existing is not None and existing.status == "refunded":
        return existing
    payment = await captured_payment_for_order(session, order.id)
    refund = await execute_refund(
        session,
        payment=payment,
        order_id=order.id,
        amount_cents=amount_cents,
        currency=order.currency,
        idempotency_key=idempotency_key,
    )
    if refund.status != "refunded":
        # Preserve the provider's definitive failed attempt while keeping all
        # ledger effects absent; middleware rolls back failed HTTP responses.
        await session.commit()
        raise ApiError(502, "refund_failed", "The provider could not complete the refund; no money was moved")
    posted = (
        await session.execute(
            select(func.count(LedgerEntry.id)).where(
                LedgerEntry.order_id == order.id,
                LedgerEntry.entry_type == "refund",
                LedgerEntry.description == f"Customer refund {refund.id}",
            )
        )
    ).scalar_one()
    if int(posted or 0) == 0:
        suborders = list(
            (await session.execute(select(Suborder).where(Suborder.order_id == order.id))).scalars()
        )
        remaining = amount_cents
        for suborder in suborders:
            if remaining <= 0:
                break
            share = min(remaining, suborder.total_cents)
            already_reversed = int(
                (
                    await session.execute(
                        select(func.coalesce(func.sum(LedgerEntry.amount_cents), 0)).where(
                            LedgerEntry.suborder_id == suborder.id,
                            LedgerEntry.entry_type == "commission_reversal",
                        )
                    )
                ).scalar_one()
                or 0
            )
            commission_remaining = max(0, suborder.commission_cents - already_reversed)
            commission_reversal = min(
                commission_remaining, (share * suborder.commission_rate_bps + 5000) // 10000
            )
            session.add(
                LedgerEntry(
                    store_id=suborder.store_id,
                    order_id=order.id,
                    suborder_id=suborder.id,
                    entry_type="refund",
                    amount_cents=-share,
                    currency=order.currency,
                    description=f"Customer refund {refund.id}",
                )
            )
            session.add(
                LedgerEntry(
                    store_id=suborder.store_id,
                    order_id=order.id,
                    suborder_id=suborder.id,
                    entry_type="commission_reversal",
                    amount_cents=commission_reversal,
                    currency=order.currency,
                    description="Commission returned on refund",
                )
            )
            seller_share = share - commission_reversal
            lines = [LineInput(PLATFORM_CASH, "credit", share)]
            if seller_share > 0:
                lines.append(LineInput(seller_payable_code(suborder.store_id), "debit", seller_share))
            if commission_reversal > 0:
                lines.append(LineInput(PLATFORM_COMMISSION, "debit", commission_reversal))
            await post_transaction(
                session,
                kind="refund",
                currency=order.currency,
                order_id=order.id,
                suborder_id=suborder.id,
                store_id=suborder.store_id,
                lines=lines,
                memo="Manual refund",
                idempotency_key=f"refund:{refund.id}:{suborder.id}",
            )
            remaining -= share
        await _refresh_manual_refund_states(session, order.id)
    await _refresh_order_status(session, order.id)
    await session.flush()
    return refund


async def _refresh_suborder_refund_state(session: AsyncSession, suborder_id: uuid.UUID) -> None:
    suborder = await session.get(Suborder, suborder_id)
    if suborder is None:
        return
    previous = suborder.status
    refunded_cents = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(-LedgerEntry.amount_cents), 0)).where(
                    LedgerEntry.suborder_id == suborder.id,
                    LedgerEntry.entry_type == "refund",
                    LedgerEntry.amount_cents < 0,
                )
            )
        ).scalar_one()
        or 0
    )
    items = list((await session.execute(select(OrderItem).where(OrderItem.suborder_id == suborder_id))).scalars())
    returned_quantities = list(
        (
            await session.execute(
                select(ReturnRequest.order_item_id, ReturnRequest.quantity).where(
                    ReturnRequest.store_id == suborder.store_id,
                    ReturnRequest.status == "refunded",
                )
            )
        ).all()
    )
    returned_by_item: dict[uuid.UUID, int] = defaultdict(int)
    for item_id, quantity in returned_quantities:
        returned_by_item[item_id] += int(quantity or 0)
    all_units_returned = bool(items) and all(
        returned_by_item.get(item.id, 0) >= item.quantity for item in items
    )
    any_units_returned = any(returned_by_item.get(item.id, 0) > 0 for item in items)
    new_status = previous
    if all_units_returned or refunded_cents >= suborder.total_cents:
        new_status = "refunded"
    elif any_units_returned or refunded_cents > 0:
        new_status = "partially_refunded"
    if new_status != previous:
        suborder.status = new_status
        record_status(
            session,
            order_id=suborder.order_id,
            suborder_id=suborder.id,
            from_status=previous,
            to_status=new_status,
            note="return decision",
        )


async def _refresh_order_status(session: AsyncSession, order_id: uuid.UUID) -> None:
    order = await session.get(Order, order_id)
    if order is None:
        return
    previous = order.status
    statuses = [
        suborder.status
        for suborder in (await session.execute(select(Suborder).where(Suborder.order_id == order_id))).scalars()
    ]
    if not statuses:
        return
    new_status = previous
    if all(status in ("refunded", "cancelled") for status in statuses):
        new_status = "refunded" if any(status == "refunded" for status in statuses) else previous
    elif any(status in ("refunded", "partially_refunded") for status in statuses):
        new_status = "partially_refunded"
    elif all(status == "delivered" for status in statuses):
        new_status = "delivered"
    elif all(status in ("shipped", "delivered") for status in statuses):
        new_status = "shipped"
    elif any(status in ("shipped", "delivered") for status in statuses):
        new_status = "partially_shipped"
    elif all(status == PAID for status in statuses):
        new_status = PAID
    elif all(status == "pending_payment" for status in statuses):
        new_status = "pending_payment"
    if new_status != previous:
        order.status = new_status
        record_status(
            session,
            order_id=order.id,
            from_status=previous,
            to_status=new_status,
            note="aggregated from suborders",
        )


async def _refresh_manual_refund_states(session: AsyncSession, order_id: uuid.UUID) -> None:
    """Derive suborder refund states from posted monetary ledger entries."""
    suborders = list((await session.execute(select(Suborder).where(Suborder.order_id == order_id))).scalars())
    for suborder in suborders:
        await _refresh_suborder_refund_state(session, suborder.id)
