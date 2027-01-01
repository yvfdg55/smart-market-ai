"""Marketplace business logic: checkout, payment, fulfilment and returns."""

from __future__ import annotations

import uuid
from collections import defaultdict

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.timeutil import utcnow
from app.modules.admin.models import PlatformSetting
from app.modules.cart.models import Cart, CartItem
from app.modules.catalog.models import Product, ProductVariant
from app.modules.inventory.service import record_movement, record_status
from app.modules.ledger.service import (
    PLATFORM_CASH,
    PLATFORM_COMMISSION,
    LineInput,
    post_transaction,
    seller_payable_code,
)
from app.modules.notifications.service import notify
from app.modules.orders.models import LedgerEntry, Order, OrderItem, Payment, ReturnRequest, Suborder
from app.modules.orders.payments import get_provider
from app.modules.promotions.service import quote_coupon, redeem_coupon
from app.modules.stores.models import Store

PAID = "paid"


async def _store_owner(session: AsyncSession, store_id: uuid.UUID) -> uuid.UUID | None:
    store = await session.get(Store, store_id)
    return store.owner_id if store is not None else None


async def _commission_rate_bps(session: AsyncSession) -> int:
    row = await session.get(PlatformSetting, 1)
    if row is not None:
        return row.commission_rate_bps
    return get_settings().commission_rate_bps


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
            if variant is not None:
                stock_update = (
                    update(ProductVariant)
                    .where(ProductVariant.id == variant.id, ProductVariant.stock_quantity >= quantity)
                    .values(stock_quantity=ProductVariant.stock_quantity - quantity)
                )
            else:
                stock_update = (
                    update(Product)
                    .where(Product.id == product.id, Product.stock_quantity >= quantity)
                    .values(stock_quantity=Product.stock_quantity - quantity)
                )
            result = await session.execute(stock_update)
            if result.rowcount != 1:
                raise ApiError(409, "insufficient_stock", "Not enough stock for one of the products")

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
            record_movement(
                session,
                store_id=store_id,
                product_id=product.id,
                variant_id=variant.id if variant is not None else None,
                order_id=order.id,
                order_item_id=order_item.id,
                movement_type="sale",
                quantity_delta=-quantity,
                reason="order checkout",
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


async def pay_order(session: AsyncSession, order: Order) -> Order:
    """Capture payment locally and record the seller ledger entries."""
    if order.status != "pending_payment":
        raise ApiError(409, "invalid_state", "This order cannot be paid in its current state")

    provider = get_provider()
    result = await provider.capture(order_id=order.id, amount_cents=order.total_cents, currency=order.currency)
    now = utcnow()
    session.add(
        Payment(
            order_id=order.id,
            provider=provider.name,
            provider_ref=result.provider_ref,
            amount_cents=order.total_cents,
            currency=order.currency,
            status=result.status,
            captured_at=now if result.status == "captured" else None,
        )
    )
    if result.status != "captured":
        raise ApiError(402, "payment_failed", "The payment could not be completed")

    order.status = PAID
    order.paid_at = now
    record_status(session, order_id=order.id, from_status="pending_payment", to_status=PAID, note="payment captured")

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


async def request_return(
    session: AsyncSession, order_item_id: uuid.UUID, customer_id: uuid.UUID, reason: str
) -> ReturnRequest:
    item = await session.get(OrderItem, order_item_id)
    if item is None:
        raise ApiError(404, "not_found", "Order item not found")
    suborder = await session.get(Suborder, item.suborder_id)
    order = await session.get(Order, suborder.order_id) if suborder is not None else None
    if suborder is None or order is None or order.customer_id != customer_id:
        raise ApiError(404, "not_found", "Order item not found")
    if order.status not in (PAID, "shipped", "delivered", "partially_refunded"):
        raise ApiError(409, "invalid_state", "This order cannot be returned in its current state")

    existing = await session.execute(
        select(ReturnRequest).where(
            ReturnRequest.order_item_id == order_item_id,
            ReturnRequest.status.in_(["requested", "refunded"]),
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise ApiError(409, "return_exists", "A return for this item already exists")

    request = ReturnRequest(
        order_item_id=order_item_id,
        order_id=order.id,
        store_id=suborder.store_id,
        customer_id=customer_id,
        reason=reason[:1000],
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


async def decide_return(
    session: AsyncSession, return_id: uuid.UUID, store_id: uuid.UUID, decision: str, decided_by: uuid.UUID
) -> ReturnRequest:
    request = await session.get(ReturnRequest, return_id)
    if request is None or request.store_id != store_id:
        raise ApiError(404, "not_found", "Return request not found")
    if request.status != "requested":
        raise ApiError(409, "invalid_state", "This return has already been decided")
    if decision == "reject":
        request.status = "rejected"
        request.decided_at = utcnow()
        request.decided_by = decided_by
        await session.flush()
        return request
    if decision != "approve":
        raise ApiError(422, "invalid_decision", "decision must be approve or reject")

    item = await session.get(OrderItem, request.order_item_id)
    suborder = await session.get(Suborder, item.suborder_id) if item is not None else None
    order = await session.get(Order, request.order_id)
    if item is None or suborder is None or order is None:
        raise ApiError(404, "not_found", "Order item not found")

    # Refund the line (after its share of any order discount) and reverse the proportional commission.
    if suborder.discount_cents > 0 and suborder.subtotal_cents > 0:
        refundable_line = (
            item.line_total_cents * (suborder.subtotal_cents - suborder.discount_cents) // suborder.subtotal_cents
        )
    else:
        refundable_line = item.line_total_cents
    commission_reversal = (refundable_line * suborder.commission_rate_bps + 5000) // 10000
    session.add(
        LedgerEntry(
            store_id=suborder.store_id,
            order_id=order.id,
            suborder_id=suborder.id,
            entry_type="refund",
            amount_cents=-refundable_line,
            currency=order.currency,
            description="Customer refund",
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
    refund_lines = [
        LineInput(seller_payable_code(suborder.store_id), "debit", refundable_line - commission_reversal),
        LineInput(PLATFORM_CASH, "credit", refundable_line),
    ]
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
    )

    # Put the stock back and record the inventory movement.
    if item.variant_id is not None:
        await session.execute(
            update(ProductVariant)
            .where(ProductVariant.id == item.variant_id)
            .values(stock_quantity=ProductVariant.stock_quantity + item.quantity)
        )
    elif item.product_id is not None:
        await session.execute(
            update(Product)
            .where(Product.id == item.product_id)
            .values(stock_quantity=Product.stock_quantity + item.quantity)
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
            quantity_delta=item.quantity,
            reason="return refunded",
        )

    request.status = "refunded"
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


async def _refresh_suborder_refund_state(session: AsyncSession, suborder_id: uuid.UUID) -> None:
    suborder = await session.get(Suborder, suborder_id)
    if suborder is None:
        return
    previous = suborder.status
    items = list((await session.execute(select(OrderItem).where(OrderItem.suborder_id == suborder_id))).scalars())
    refunded_ids = set(
        (
            await session.execute(
                select(ReturnRequest.order_item_id).where(
                    ReturnRequest.store_id == suborder.store_id,
                    ReturnRequest.status == "refunded",
                )
            )
        ).scalars()
    )
    refunded_items = [item for item in items if item.id in refunded_ids]
    new_status = previous
    if refunded_items and len(refunded_items) == len(items):
        new_status = "refunded"
    elif refunded_items:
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
        new_status = "refunded"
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
