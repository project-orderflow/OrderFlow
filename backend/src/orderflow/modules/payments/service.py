from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import and_, exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from orderflow.integrations.yookassa.adapter import (
    YooKassaAdapter,
    YooKassaAPIError,
)
from orderflow.integrations.yookassa.schemas import YooKassaPaymentResponse
from orderflow.modules.inventory.models import Reservation
from orderflow.modules.inventory.schemas import ReservationResponse
from orderflow.modules.inventory.service import (
    RELEASING_ORDER_STATUSES,
    RESERVABLE_ORDER_STATUSES,
    consume_order_reservation,
    flag_payment_reservation_exception,
    get_order_reservation,
    release_order_reservation,
)
from orderflow.modules.orders.models import Order
from orderflow.modules.payments.models import Payment


PAYMENT_PROVIDER = "yookassa"
PAYMENT_RESERVATION_TTL = timedelta(minutes=30)
PAYMENT_EXPIRATION_BATCH_SIZE = 20
PAYMENT_BLOCKING_STATUSES = frozenset(
    {"CREATING", "pending", "waiting_for_capture", "succeeded"}
)
PAYMENT_PENDING_STATUSES = frozenset({"pending", "waiting_for_capture"})
PAYMENT_WITHOUT_RESERVATION_CODE = "PAYMENT_SUCCEEDED_WITHOUT_ACTIVE_RESERVE"
PAYMENT_CLOSED_ORDER_CODE = "PAYMENT_SUCCEEDED_FOR_CLOSED_ORDER"
PAYMENT_RESERVATION_EXPIRED_CODE = "PAYMENT_RESERVATION_EXPIRED"


class PaymentOrderNotFoundError(Exception):
    pass


class PaymentReservationRequiredError(Exception):
    pass


class PaymentConflictError(Exception):
    pass


class PaymentProviderResponseError(Exception):
    pass


class InvalidPaymentIdempotencyKeyError(Exception):
    pass


class PaymentWebhookMismatchError(Exception):
    pass


async def create_order_payment(
    session: AsyncSession,
    adapter: YooKassaAdapter,
    *,
    order_id: UUID,
    idempotency_key: str,
    return_url: str,
) -> tuple[Payment, bool]:
    if not idempotency_key.strip() or len(idempotency_key) > 64:
        raise InvalidPaymentIdempotencyKeyError

    # Authentication reads the user with the same request-scoped session.
    # End that read transaction before opening the short payment transaction.
    if session.in_transaction():
        await session.rollback()

    payment_id: UUID | None = None
    is_new_payment = False
    payment_amount: Decimal
    currency: str
    description: str
    cached_payment: Payment | None = None

    async with session.begin():
        order = await session.scalar(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        if order is None:
            raise PaymentOrderNotFoundError

        payment = await session.scalar(
            select(Payment)
            .where(
                Payment.provider == PAYMENT_PROVIDER,
                Payment.idempotency_key == idempotency_key,
            )
            .with_for_update()
        )

        if payment is not None:
            if payment.order_id != order_id:
                raise PaymentConflictError("Idempotency key belongs to another order")
            if payment.external_payment_id is not None:
                cached_payment = payment
            else:
                if payment.amount != order.total or payment.currency != order.currency:
                    raise PaymentConflictError(
                        "Order payment data changed; the existing attempt cannot be retried"
                    )
                if payment.status != "CREATING":
                    raise PaymentConflictError("Payment attempt cannot be retried")
                reservation = await session.scalar(
                    select(Reservation)
                    .where(Reservation.order_id == order_id)
                    .with_for_update()
                )
                if (
                    order.status not in RESERVABLE_ORDER_STATUSES
                    or reservation is None
                    or reservation.status != "ACTIVE"
                ):
                    raise PaymentReservationRequiredError
                payment_id = payment.id
                payment_amount = payment.amount
                currency = payment.currency
                return_url = payment.return_url
                description = f"OrderFlow order {order.id}"
        else:
            reservation = await session.scalar(
                select(Reservation)
                .where(Reservation.order_id == order_id)
                .with_for_update()
            )
            if (
                order.status not in RESERVABLE_ORDER_STATUSES
                or reservation is None
                or reservation.status != "ACTIVE"
            ):
                raise PaymentReservationRequiredError

            blocking_payment = await session.scalar(
                select(Payment)
                .where(
                    Payment.order_id == order_id,
                    Payment.status.in_(PAYMENT_BLOCKING_STATUSES),
                )
                .order_by(Payment.created_at.desc())
                .limit(1)
                .with_for_update()
            )
            if blocking_payment is not None:
                raise PaymentConflictError(
                    "Order already has a non-terminal or successful payment"
                )

            payment_id = uuid4()
            payment_amount = order.total
            currency = order.currency
            description = f"OrderFlow order {order.id}"
            result = await session.execute(
                postgresql_insert(Payment)
                .values(
                    id=payment_id,
                    order_id=order_id,
                    provider=PAYMENT_PROVIDER,
                    external_payment_id=None,
                    status="CREATING",
                    amount=payment_amount,
                    currency=currency,
                    idempotency_key=idempotency_key,
                    return_url=return_url,
                    confirmation_url=None,
                    is_test=False,
                )
                .on_conflict_do_nothing(
                    constraint="uq_payments_provider_idempotency_key"
                )
                .returning(Payment.id)
            )
            if result.scalar_one_or_none() is None:
                raise PaymentConflictError(
                    "Idempotence-Key is already used by another payment"
                )
            is_new_payment = True

        if cached_payment is None:
            try:
                adapter.validate_create_payment_request(
                    amount=payment_amount,
                    currency=currency,
                    idempotency_key=idempotency_key,
                    return_url=return_url,
                )
            except ValueError as error:
                raise PaymentConflictError(
                    "Order or payment configuration is not valid for checkout"
                ) from error

    if cached_payment is not None:
        return cached_payment, False
    if payment_id is None:
        raise PaymentProviderResponseError("Payment attempt was not persisted")

    try:
        provider_payment = await adapter.create_payment(
            amount=payment_amount,
            currency=currency,
            idempotency_key=idempotency_key,
            return_url=return_url,
            description=description,
        )
    except YooKassaAPIError as error:
        if error.status_code is not None and 400 <= error.status_code < 500:
            async with session.begin():
                payment = await session.scalar(
                    select(Payment).where(Payment.id == payment_id).with_for_update()
                )
                if payment is not None and payment.external_payment_id is None:
                    payment.status = "failed"
        # Ambiguous timeout/5xx outcomes keep CREATING for safe same-key retry.
        raise

    if (
        provider_payment.amount.value != payment_amount
        or provider_payment.amount.currency != currency
    ):
        raise PaymentProviderResponseError(
            "YooKassa payment amount or currency does not match the order"
        )
    if provider_payment.confirmation_url is None:
        raise PaymentProviderResponseError(
            "YooKassa did not return a confirmation URL"
        )

    async with session.begin():
        order = await session.scalar(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        if order is None:
            raise PaymentProviderResponseError("Persisted order was not found")
        payment = await session.scalar(
            select(Payment).where(Payment.id == payment_id).with_for_update()
        )
        if payment is None:
            raise PaymentProviderResponseError("Persisted payment attempt was not found")
        if (
            payment.external_payment_id is not None
            and payment.external_payment_id != provider_payment.id
        ):
            raise PaymentProviderResponseError(
                "YooKassa returned conflicting IDs for one idempotent request"
            )
        if (
            payment.status in {"succeeded", "canceled"}
            and payment.status != provider_payment.status
        ):
            raise PaymentProviderResponseError(
                "YooKassa returned a status conflicting with the stored payment"
            )
        payment.external_payment_id = provider_payment.id
        if payment.status not in {"succeeded", "canceled"}:
            payment.status = provider_payment.status
        payment.amount = provider_payment.amount.value
        payment.currency = provider_payment.amount.currency
        payment.confirmation_url = provider_payment.confirmation_url
        payment.is_test = provider_payment.test
        if payment.status == "succeeded":
            await reconcile_succeeded_payment(session, order)
        elif payment.status == "canceled":
            if order.status in RESERVABLE_ORDER_STATUSES:
                order.status = "pending"
            await release_order_reservation(session, order.id)

    return payment, is_new_payment


async def process_yookassa_webhook(
    session: AsyncSession,
    adapter: YooKassaAdapter,
    *,
    event: str,
    external_payment_id: str,
) -> Literal["updated", "already_processed", "ignored"]:
    if event not in {"payment.succeeded", "payment.canceled"}:
        return "ignored"

    if session.in_transaction():
        await session.rollback()

    payment = await session.scalar(
        select(Payment).where(
            Payment.provider == PAYMENT_PROVIDER,
            Payment.external_payment_id == external_payment_id,
        )
    )
    if payment is None:
        await session.rollback()
        return "ignored"

    payment_id = payment.id
    order_id = payment.order_id
    await session.rollback()

    provider_payment = await adapter.get_payment(external_payment_id)
    if provider_payment.status not in {"succeeded", "canceled"}:
        return "ignored"

    return await _apply_verified_provider_payment(
        session,
        payment_id=payment_id,
        order_id=order_id,
        external_payment_id=external_payment_id,
        provider_payment=provider_payment,
    )


async def expire_stale_payment_reservations(
    session_factory: async_sessionmaker[AsyncSession],
    adapter: YooKassaAdapter,
    *,
    now: datetime | None = None,
    ttl: timedelta = PAYMENT_RESERVATION_TTL,
) -> int:
    """Release stale unpaid reservations after checking the provider outside DB locks."""
    current_time = now or datetime.now(timezone.utc)
    cutoff = current_time - ttl

    async with session_factory() as session:
        candidates = (
            await session.execute(
                select(
                    Payment.id,
                    Payment.order_id,
                    Payment.external_payment_id,
                )
                .where(
                    Payment.provider == PAYMENT_PROVIDER,
                    Payment.created_at <= cutoff,
                    or_(
                        and_(
                            Payment.external_payment_id.is_not(None),
                            Payment.status.in_(PAYMENT_PENDING_STATUSES),
                        ),
                        and_(
                            Payment.external_payment_id.is_(None),
                            Payment.status == "failed",
                            exists().where(
                                Reservation.order_id == Payment.order_id,
                                Reservation.status == "ACTIVE",
                            ),
                        ),
                    ),
                )
                .order_by(Payment.updated_at, Payment.created_at, Payment.id)
                .limit(PAYMENT_EXPIRATION_BATCH_SIZE)
            )
        ).all()

    expired_count = 0
    for payment_id, order_id, external_payment_id in candidates:
        if external_payment_id is None:
            async with session_factory() as session:
                did_expire = await _expire_failed_payment_attempt(
                    session,
                    payment_id=payment_id,
                    order_id=order_id,
                    cutoff=cutoff,
                    ttl=ttl,
                    checked_at=current_time,
                )
            expired_count += int(did_expire)
            continue
        try:
            provider_payment = await adapter.get_payment(external_payment_id)
            if provider_payment.id != external_payment_id:
                raise PaymentWebhookMismatchError
            if provider_payment.status in {"succeeded", "canceled"}:
                async with session_factory() as session:
                    result = await _apply_verified_provider_payment(
                        session,
                        payment_id=payment_id,
                        order_id=order_id,
                        external_payment_id=external_payment_id,
                        provider_payment=provider_payment,
                    )
                if result == "updated":
                    expired_count += 1
            elif provider_payment.status in PAYMENT_PENDING_STATUSES:
                async with session_factory() as session:
                    did_expire = await _expire_stale_payment(
                        session,
                        payment_id=payment_id,
                        order_id=order_id,
                        external_payment_id=external_payment_id,
                        provider_payment=provider_payment,
                        cutoff=cutoff,
                        ttl=ttl,
                        checked_at=current_time,
                    )
                expired_count += int(did_expire)
            else:
                await _defer_payment_check(
                    session_factory,
                    payment_id=payment_id,
                    external_payment_id=external_payment_id,
                    checked_at=current_time,
                )
        except (YooKassaAPIError, PaymentWebhookMismatchError):
            # Keep the reservation while provider state is unavailable or unverifiable.
            await _defer_payment_check(
                session_factory,
                payment_id=payment_id,
                external_payment_id=external_payment_id,
                checked_at=current_time,
            )
            continue

    return expired_count


async def _defer_payment_check(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    payment_id: UUID,
    external_payment_id: str,
    checked_at: datetime,
) -> None:
    async with session_factory() as session:
        await session.execute(
            update(Payment)
            .where(
                Payment.id == payment_id,
                Payment.external_payment_id == external_payment_id,
                Payment.status.in_(PAYMENT_PENDING_STATUSES),
            )
            .values(updated_at=checked_at)
        )
        await session.commit()


async def _apply_verified_provider_payment(
    session: AsyncSession,
    *,
    payment_id: UUID,
    order_id: UUID,
    external_payment_id: str,
    provider_payment: YooKassaPaymentResponse,
) -> Literal["updated", "already_processed", "ignored"]:
    if session.in_transaction():
        await session.rollback()

    async with session.begin():
        order = await session.scalar(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        if order is None:
            return "ignored"
        payment = await session.scalar(
            select(Payment).where(Payment.id == payment_id).with_for_update()
        )
        if (
            payment is None
            or payment.provider != PAYMENT_PROVIDER
            or payment.external_payment_id != external_payment_id
        ):
            return "ignored"
        if (
            provider_payment.id != external_payment_id
            or payment.amount != provider_payment.amount.value
            or payment.currency != provider_payment.amount.currency
        ):
            raise PaymentWebhookMismatchError
        if payment.status in {"succeeded", "canceled"}:
            if payment.status == provider_payment.status:
                return "already_processed"
            raise PaymentWebhookMismatchError

        payment.status = provider_payment.status
        if provider_payment.status == "succeeded":
            await reconcile_succeeded_payment(session, order)
        elif provider_payment.status == "canceled":
            if order.status in RESERVABLE_ORDER_STATUSES:
                order.status = "pending"
            await release_order_reservation(session, order.id)
        else:
            return "ignored"

    return "updated"


async def _expire_stale_payment(
    session: AsyncSession,
    *,
    payment_id: UUID,
    order_id: UUID,
    external_payment_id: str,
    provider_payment: YooKassaPaymentResponse,
    cutoff: datetime,
    ttl: timedelta,
    checked_at: datetime,
) -> bool:
    if session.in_transaction():
        await session.rollback()

    async with session.begin():
        order = await session.scalar(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        payment = await session.scalar(
            select(Payment).where(Payment.id == payment_id).with_for_update()
        )
        if (
            order is None
            or payment is None
            or payment.provider != PAYMENT_PROVIDER
            or payment.external_payment_id != external_payment_id
            or payment.status not in PAYMENT_PENDING_STATUSES
            or payment.created_at > cutoff
        ):
            return False
        if (
            provider_payment.id != external_payment_id
            or payment.amount != provider_payment.amount.value
            or payment.currency != provider_payment.amount.currency
            or provider_payment.status not in PAYMENT_PENDING_STATUSES
        ):
            raise PaymentWebhookMismatchError

        reservation = await session.scalar(
            select(Reservation)
            .where(Reservation.order_id == order.id)
            .with_for_update()
        )
        if (
            reservation is not None
            and reservation.status == "RELEASED"
            and reservation.failure_code == PAYMENT_RESERVATION_EXPIRED_CODE
        ):
            payment.updated_at = checked_at
            return False

        if order.status in RESERVABLE_ORDER_STATUSES:
            order.status = "on-hold"
        await release_order_reservation(session, order.id)
        await flag_payment_reservation_exception(
            session,
            order.id,
            failure_code=PAYMENT_RESERVATION_EXPIRED_CODE,
            failure_details=[{"expired_after_minutes": int(ttl.total_seconds() // 60)}],
        )
        payment.updated_at = checked_at

    return True


async def _expire_failed_payment_attempt(
    session: AsyncSession,
    *,
    payment_id: UUID,
    order_id: UUID,
    cutoff: datetime,
    ttl: timedelta,
    checked_at: datetime,
) -> bool:
    if session.in_transaction():
        await session.rollback()

    async with session.begin():
        order = await session.scalar(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        payment = await session.scalar(
            select(Payment).where(Payment.id == payment_id).with_for_update()
        )
        if (
            order is None
            or payment is None
            or payment.provider != PAYMENT_PROVIDER
            or payment.external_payment_id is not None
            or payment.status != "failed"
            or payment.created_at > cutoff
        ):
            return False

        latest_payment_id = await session.scalar(
            select(Payment.id)
            .where(Payment.order_id == order_id)
            .order_by(Payment.created_at.desc(), Payment.id.desc())
            .limit(1)
        )
        if latest_payment_id != payment_id:
            payment.updated_at = checked_at
            return False

        reservation = await session.scalar(
            select(Reservation)
            .where(Reservation.order_id == order.id)
            .with_for_update()
        )
        if reservation is None or reservation.status != "ACTIVE":
            return False

        if order.status in RESERVABLE_ORDER_STATUSES:
            order.status = "on-hold"
        await release_order_reservation(session, order.id)
        await flag_payment_reservation_exception(
            session,
            order.id,
            failure_code=PAYMENT_RESERVATION_EXPIRED_CODE,
            failure_details=[{"expired_after_minutes": int(ttl.total_seconds() // 60)}],
        )

    return True


async def reconcile_succeeded_payment(
    session: AsyncSession,
    order: Order,
    *,
    allow_exception_resolution: bool = False,
) -> ReservationResponse | None:
    """Apply payment/order/reservation transitions inside the caller's transaction."""
    reservation = await session.scalar(
        select(Reservation).where(Reservation.order_id == order.id).with_for_update()
    )

    if order.status in RELEASING_ORDER_STATUSES:
        previous_status = order.status
        order.status = "on-hold"
        return await flag_payment_reservation_exception(
            session,
            order.id,
            failure_code=PAYMENT_CLOSED_ORDER_CODE,
            failure_details=[{"order_status_before_review": previous_status}],
        )

    if order.status in RESERVABLE_ORDER_STATUSES:
        if reservation is None or reservation.status not in {"ACTIVE", "CONSUMED"}:
            order.status = "on-hold"
            return await flag_payment_reservation_exception(
                session,
                order.id,
                failure_code=PAYMENT_WITHOUT_RESERVATION_CODE,
                failure_details=[{"reason": "No active stock reservation at payment time"}],
            )
        if (
            reservation.failure_code
            in {PAYMENT_WITHOUT_RESERVATION_CODE, PAYMENT_CLOSED_ORDER_CODE}
            and not allow_exception_resolution
        ):
            order.status = "on-hold"
            return await get_order_reservation(session, order.id)
        order.status = "processing"
        if reservation.status == "ACTIVE":
            reservation.failure_code = None
            reservation.failure_details = None
        return await get_order_reservation(session, order.id)

    if order.status == "completed":
        if reservation is not None and reservation.status == "ACTIVE":
            return await consume_order_reservation(session, order.id)
        if reservation is not None and reservation.status == "CONSUMED":
            return await get_order_reservation(session, order.id)

    previous_status = order.status
    order.status = "on-hold"
    return await flag_payment_reservation_exception(
        session,
        order.id,
        failure_code=PAYMENT_CLOSED_ORDER_CODE,
        failure_details=[{"order_status_before_review": previous_status}],
    )
