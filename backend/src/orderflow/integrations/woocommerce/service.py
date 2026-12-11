import hashlib
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import UUID, uuid4

from sqlalchemy import String, all_, any_, bindparam, delete, select
from sqlalchemy.dialects.postgresql import ARRAY, UUID as PostgreSQLUUID
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from orderflow.integrations.woocommerce.schemas import WooOrder, WooProduct
from orderflow.modules.catalog.models import ExternalProduct, Product
from orderflow.modules.inventory.schemas import ReservationResponse
from orderflow.modules.inventory.service import (
    RELEASING_ORDER_STATUSES,
    RESERVABLE_ORDER_STATUSES,
    OrderNotFoundError,
    apply_order_reservation,
    get_order_reservation,
)
from orderflow.modules.orders.models import ExternalOrder, Order, OrderItem
from orderflow.modules.payments.models import Payment
from orderflow.modules.payments.service import reconcile_succeeded_payment


CENT = Decimal("0.01")
MAX_PRICE = Decimal("9999999999.99")


class WooCommerceSyncConflictError(Exception):
    pass


class WooCommerceOrderConflictError(Exception):
    pass


@dataclass
class WooOrderEventResult:
    order_id: UUID
    created: bool
    reservation: ReservationResponse | None
    ignored: bool = False


def _money(value: Decimal) -> Decimal:
    if not value.is_finite() or abs(value) > MAX_PRICE:
        raise ValueError("Order amount exceeds the supported range")
    try:
        return value.quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation as error:
        raise ValueError("Order amount exceeds the supported range") from error


def _normalized_sku(value: str | None) -> str | None:
    normalized = value.strip().upper() if value else ""
    return normalized or None


def _fallback_sku(source: str, external_id: int) -> str:
    source_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()[:8].upper()
    return f"WC-{source_hash}-{external_id}"[:100]


async def sync_products(
    session: AsyncSession,
    source: str,
    products: list[WooProduct],
    *,
    replace_catalog: bool = False,
) -> dict[str, int]:
    created = 0
    updated = 0
    skipped = 0
    removed = 0
    remote_ids = {str(product.id) for product in products if product.status != "trash"}

    try:
        if replace_catalog:
            removed = await _remove_missing_products(session, source, remote_ids)
            removed += await _remove_other_catalog_products(session, source)

        for external_product in products:
            if external_product.status == "trash":
                continue
            name = external_product.name.strip()
            price = external_product.price
            if (
                not name
                or price is None
                or not price.is_finite()
                or price <= 0
                or price > MAX_PRICE
            ):
                skipped += 1
                continue

            normalized_price = _money(price)
            external_id = str(external_product.id)
            external_sku = _normalized_sku(external_product.sku)
            if external_sku is not None and len(external_sku) > 100:
                skipped += 1
                continue
            local_sku = external_sku or _fallback_sku(source, external_product.id)

            mapping = await session.scalar(
                select(ExternalProduct)
                .options(selectinload(ExternalProduct.product))
                .where(
                    ExternalProduct.external_system == source,
                    ExternalProduct.external_product_id == external_id,
                )
            )
            product = mapping.product if mapping is not None else None

            if product is None:
                product = await session.scalar(
                    select(Product).where(Product.sku == local_sku)
                )

            if product is not None and external_sku and product.sku != external_sku:
                sku_owner = await session.scalar(
                    select(Product.id).where(
                        Product.sku == external_sku,
                        Product.id != product.id,
                    )
                )
                if sku_owner is not None:
                    skipped += 1
                    continue
                product.sku = external_sku

            was_created = product is None
            if was_created:
                product = Product(sku=local_sku, name=name[:255], price=normalized_price)
                session.add(product)
                await session.flush()
                created += 1
            else:
                updated += 1
                product.name = name[:255]
                product.price = normalized_price

            product.active = external_product.status == "publish"

            if mapping is None:
                session.add(
                    ExternalProduct(
                        product_id=product.id,
                        external_system=source,
                        external_product_id=external_id,
                        external_sku=external_sku,
                    )
                )
            else:
                mapping.external_sku = external_sku

        if not replace_catalog:
            removed = await _remove_missing_products(session, source, remote_ids)
        await session.commit()
    except IntegrityError as error:
        await session.rollback()
        raise WooCommerceSyncConflictError from error

    return {"created": created, "updated": updated, "skipped": skipped, "removed": removed}


async def _remove_other_catalog_products(session: AsyncSession, source: str) -> int:
    has_store_mapping = (
        select(ExternalProduct.id)
        .where(
            ExternalProduct.product_id == Product.id,
            ExternalProduct.external_system == source,
            ExternalProduct.external_product_id.is_not(None),
        )
        .correlate(Product)
        .exists()
    )
    other_ids = select(Product.id).where(~has_store_mapping)
    await session.execute(delete(ExternalProduct).where(ExternalProduct.product_id.in_(other_ids)))
    deleted_ids = await session.scalars(
        delete(Product).where(~has_store_mapping).returning(Product.id)
    )
    return len(deleted_ids.all())


async def _remove_missing_products(
    session: AsyncSession, source: str, remote_ids: set[str],
) -> int:
    ids = bindparam("remote_ids", list(remote_ids), type_=ARRAY(String))
    detached_product_ids = (
        await session.scalars(
            delete(ExternalProduct)
            .where(
                ExternalProduct.external_system == source,
                ExternalProduct.external_product_id.is_not(None),
                ExternalProduct.external_product_id != all_(ids),
            )
            .returning(ExternalProduct.product_id)
        )
    ).all()
    if not detached_product_ids:
        return 0

    detached_ids = bindparam(
        "detached_ids", list(set(detached_product_ids)), type_=ARRAY(PostgreSQLUUID(as_uuid=True))
    )
    has_other_mapping = (
        select(ExternalProduct.id).where(ExternalProduct.product_id == Product.id).exists()
    )
    deleted_ids = (
        await session.scalars(
            delete(Product)
            .where(Product.id == any_(detached_ids), ~has_other_mapping)
            .returning(Product.id)
        )
    ).all()
    return len(deleted_ids)


async def receive_order(
    session: AsyncSession,
    source: str,
    payload: WooOrder,
    event_metadata: dict[str, str],
) -> tuple[UUID, bool]:
    external_id = str(payload.id)
    existing_order_id = await session.scalar(
        select(ExternalOrder.order_id).where(
            ExternalOrder.external_system == source,
            ExternalOrder.external_order_id == external_id,
        )
    )
    if existing_order_id is not None:
        return existing_order_id, False

    billing_name = " ".join(
        part.strip()
        for part in (payload.billing.first_name, payload.billing.last_name)
        if part and part.strip()
    )
    email = (payload.billing.email or "").strip() or None
    order = Order(
        id=uuid4(),
        number=(payload.number or external_id)[:100],
        status=(payload.status or "pending")[:30],
        currency=payload.currency.upper(),
        total=_money(payload.total),
        customer_name=billing_name[:255] or None,
        customer_email=email[:320] if email else None,
    )
    session.add(order)

    try:
        for item in payload.line_items:
            quantity = item.quantity
            line_total = _money(
                item.total
                if item.total is not None
                else (item.price or Decimal("0")) * quantity
            )
            unit_price = _money(
                item.price if item.price is not None else line_total / quantity
            )
            sku = _normalized_sku(item.sku)
            external_product_id = item.product_id or item.variation_id
            product_id = await _find_local_product(
                session,
                source,
                external_product_id,
                sku,
            )
            session.add(
                OrderItem(
                    order_id=order.id,
                    product_id=product_id,
                    external_product_id=(str(external_product_id) if external_product_id else None),
                    external_sku=sku,
                    name=(item.name.strip() or "WooCommerce item")[:255],
                    quantity=quantity,
                    unit_price=unit_price,
                    line_total=line_total,
                )
            )

        session.add(
            ExternalOrder(
                order_id=order.id,
                external_system=source,
                external_order_id=external_id,
                raw_event_metadata=event_metadata,
                external_modified_at=payload.date_modified_gmt,
            )
        )
        await session.commit()
        return order.id, True
    except IntegrityError:
        await session.rollback()
        duplicate_id = await session.scalar(
            select(ExternalOrder.order_id).where(
                ExternalOrder.external_system == source,
                ExternalOrder.external_order_id == external_id,
            )
        )
        if duplicate_id is not None:
            return duplicate_id, False
        raise


async def process_order_event(
    session: AsyncSession,
    source: str,
    payload: WooOrder,
    event_metadata: dict[str, str],
    *,
    is_update: bool,
) -> WooOrderEventResult:
    event_metadata = {**event_metadata, "upstream_status": payload.status[:30]}
    order_id, created = await receive_order(session, source, payload, event_metadata)
    # Import is idempotent; a duplicate lookup may have left a read transaction open.
    if session.in_transaction():
        await session.rollback()

    allow_paid_exception_resolution = False
    async with session.begin():
        order = await session.scalar(
            select(Order)
            .options(selectinload(Order.items), selectinload(Order.external_order))
            .where(Order.id == order_id)
            .with_for_update()
        )
        if order is None:
            raise OrderNotFoundError
        external_order = order.external_order
        assert external_order is not None

        if is_update and not created:
            modified_at = payload.date_modified_gmt
            if modified_at is None:
                raise ValueError("Order updates require date_modified_gmt")
            previous_version = external_order.external_modified_at
            allow_paid_exception_resolution = (
                payload.status in RESERVABLE_ORDER_STATUSES
                and (previous_version is None or modified_at > previous_version)
            )
            if previous_version is not None:
                if modified_at < previous_version:
                    return WooOrderEventResult(
                        order_id, False, await get_order_reservation(session, order_id),
                        ignored=True,
                    )
                previous_upstream_status = external_order.raw_event_metadata.get(
                    "upstream_status"
                )
                if (
                    modified_at == previous_version
                    and payload.status != order.status
                    and payload.status != previous_upstream_status
                ):
                    # GMT timestamps have second precision. Do not guess event order
                    # when two conflicting statuses have exactly the same version.
                    raise WooCommerceOrderConflictError(
                        "Conflicting order statuses have the same date_modified_gmt"
                    )

            if payload.status not in RELEASING_ORDER_STATUSES:
                stored_items = Counter(
                    (item.external_product_id, item.external_sku, item.quantity)
                    for item in order.items
                )
                incoming_items = Counter(
                    (
                        str(item.product_id or item.variation_id)
                        if item.product_id or item.variation_id else None,
                        _normalized_sku(item.sku),
                        item.quantity,
                    )
                    for item in payload.line_items
                )
                if stored_items != incoming_items:
                    raise WooCommerceOrderConflictError(
                        "Changing imported order items is not supported; cancel and create a new order"
                    )

            order.status = payload.status[:30]
            external_order.external_modified_at = modified_at
            external_order.raw_event_metadata = event_metadata

        # Duplicate order.created deliveries use the stored current status; an old
        # creation event must never reactivate a cancelled/completed reservation.
        latest_payment_status = await session.scalar(
            select(Payment.status)
            .where(
                Payment.order_id == order.id,
                Payment.provider == "yookassa",
            )
            .order_by(Payment.created_at.desc(), Payment.id.desc())
            .limit(1)
        )
        if latest_payment_status == "succeeded":
            reservation = await reconcile_succeeded_payment(
                session,
                order,
                allow_exception_resolution=allow_paid_exception_resolution,
            )
        elif latest_payment_status == "canceled" and not is_update:
            # A duplicate order.created must not reopen a hold released by payment cancel.
            reservation = await get_order_reservation(session, order.id)
        else:
            reservation = await apply_order_reservation(session, order)
        return WooOrderEventResult(order_id, created, reservation)


async def _find_local_product(
    session: AsyncSession,
    source: str,
    external_product_id: int | None,
    sku: str | None,
) -> UUID | None:
    if external_product_id:
        mapped_product_id = await session.scalar(
            select(ExternalProduct.product_id).where(
                ExternalProduct.external_system == source,
                ExternalProduct.external_product_id == str(external_product_id),
            )
        )
        if mapped_product_id is not None:
            return mapped_product_id

    if sku:
        return await session.scalar(select(Product.id).where(Product.sku == sku))
    return None
