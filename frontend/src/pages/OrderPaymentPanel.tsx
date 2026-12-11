import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Modal } from 'antd';
import type { OrderDetail } from '../entities/order/api';
import { isPendingPayment, parsePaymentAttempt, requestPayment } from '../entities/order/payment';
import type { PaymentAttempt } from '../entities/order/payment';
import { ApiError } from '../shared/api/client';
import { getSessionKey } from '../shared/auth/token';
import { OrderPaymentCard } from './OrderPaymentCard';

const paymentStoredEvent = 'orderflow:payment-stored';
const payableStatuses = new Set(['pending', 'on-hold', 'processing']);

function subscribeToPayments(notify: () => void) {
  window.addEventListener('storage', notify);
  window.addEventListener(paymentStoredEvent, notify);
  return () => {
    window.removeEventListener('storage', notify);
    window.removeEventListener(paymentStoredEvent, notify);
  };
}

function message(error: unknown) {
  if (error instanceof ApiError) {
    switch (error.status) {
      case 403: return 'Нет прав на оплату заказа.';
      case 404: return 'Заказ или API оплаты недоступен.';
      case 409: return 'Сервер отклонил действие. Проверьте резерв, статус заказа и наличие другого платежа.';
      case 422: return 'Сервер отклонил параметры платежа.';
      case 503: return 'ЮKassa сейчас недоступна. Проверьте настройки тестового стенда.';
    }
  }
  return 'Не удалось подтвердить результат запроса. Для повтора будет использован тот же ключ оплаты.';
}

export function OrderPaymentPanel({ order, accountId, role, sessionKey, orderUnavailable }: {
  order: OrderDetail; accountId: string | number; role?: string; sessionKey: string | null; orderUnavailable: boolean;
}) {
  const client = useQueryClient();
  const storageKey = `orderflow.payment.v1:${encodeURIComponent(accountId)}:${encodeURIComponent(order.id)}`;
  const readSnapshot = useCallback(() => {
    try { return localStorage.getItem(storageKey); }
    catch { return null; }
  }, [storageKey]);
  const attempt = parsePaymentAttempt(useSyncExternalStore(subscribeToPayments, readSnapshot));
  const payment = attempt?.payment;
  const canPay = role === 'ADMIN' || role === 'OPERATOR';
  const payableStatus = payableStatuses.has(order.status);
  const eligible = payableStatus && order.reservation_status === 'reserved';
  const pending = Boolean(payment?.test && isPendingPayment(payment));
  const [confirm, setConfirm] = useState(false);
  const [stoppedPollingKey, setStoppedPollingKey] = useState<string>();
  const pendingKey = pending ? attempt?.key : undefined;
  const submitting = useRef(false);

  useEffect(() => {
    if (!pendingKey) return;
    const timer = window.setTimeout(() => setStoppedPollingKey(pendingKey), 120_000);
    return () => window.clearTimeout(timer);
  }, [pendingKey]);

  function save(value: PaymentAttempt) {
    localStorage.setItem(storageKey, JSON.stringify(value));
    window.dispatchEvent(new Event(paymentStoredEvent));
  }

  function withPaymentLock<T>(task: () => Promise<T>) {
    return navigator.locks?.request(storageKey, task) ?? task();
  }

  function invalidateOrder() {
    return Promise.all([
      client.invalidateQueries({ queryKey: ['order', sessionKey, String(order.id)], exact: true }),
      client.invalidateQueries({ queryKey: ['orders', sessionKey], exact: true }),
      client.invalidateQueries({ queryKey: ['inventory', sessionKey], exact: true }),
    ]);
  }

  const create = useMutation({
    mutationFn: () => withPaymentLock(async () => {
      if (!sessionKey || sessionKey !== getSessionKey() || !canPay || !eligible || orderUnavailable) return;
      const current = parsePaymentAttempt(readSnapshot());
      if (current?.payment && (isPendingPayment(current.payment) || current.payment.status === 'succeeded')) return;
      const key = current && !current.payment ? current.key : crypto.randomUUID();
      save({ key });
      const result = await requestPayment(String(order.id), key, AbortSignal.timeout(25_000));
      if (getSessionKey() === sessionKey) save({ key, payment: result });
    }),
    retry: false,
    onSettled: invalidateOrder,
  });

  const status = useQuery({
    queryKey: ['payment-status', sessionKey, order.id, attempt?.key],
    enabled: canPay && pending,
    queryFn: ({ signal }) => withPaymentLock(async () => {
      const current = parsePaymentAttempt(readSnapshot());
      if (!sessionKey || getSessionKey() !== sessionKey || !current?.payment?.test ||
        current.key !== attempt?.key || !isPendingPayment(current.payment)) return null;
      signal.throwIfAborted();
      const result = await requestPayment(String(order.id), current.key,
        AbortSignal.any([signal, AbortSignal.timeout(25_000)]), current.payment.id);
      if (getSessionKey() === sessionKey && parsePaymentAttempt(readSnapshot())?.key === current.key) {
        save({ key: current.key, payment: result });
        if (result.status !== current.payment.status) void invalidateOrder();
      }
      return result;
    }),
    retry: false,
    refetchOnWindowFocus: 'always',
    refetchOnMount: 'always',
    refetchInterval: ({ state }) => !state.error && pendingKey && pendingKey !== stoppedPollingKey ? 5_000 : false,
  });

  const denied = create.error instanceof ApiError && [403, 409].includes(create.error.status);
  const canCreate = canPay && eligible && !denied && !isPendingPayment(payment) && payment?.status !== 'succeeded';
  let unavailableReason: string | undefined;
  if (canPay && !eligible) {
    unavailableReason = payableStatus
      ? 'Для создания тестового платежа нужен активный резерв товара.'
      : 'В текущем статусе заказ недоступен для оплаты.';
  }
  return (
    <>
      <OrderPaymentCard payment={payment} canCreate={canCreate} retrying={Boolean(attempt && !payment)}
        busy={create.isPending} refreshing={orderUnavailable} unavailableReason={unavailableReason}
        error={create.isError ? message(create.error) : status.isError ? 'Не удалось обновить статус. Показан последний ответ сервера.' : undefined}
        onCreate={() => setConfirm(true)}
        onRefresh={canPay && pending ? () => { void status.refetch(); } : undefined}
        refreshingStatus={status.isFetching} />
      <Modal title="Создать тестовый платёж?" open={confirm} okText="Подтвердить" cancelText="Отмена"
        onCancel={() => setConfirm(false)} onOk={() => {
          setConfirm(false);
          if (submitting.current || !canCreate || orderUnavailable) return;
          submitting.current = true;
          void create.mutateAsync().catch(() => undefined).finally(() => { submitting.current = false; });
        }}>
        Сумма заказа {order.total.toLocaleString('ru-RU', { minimumFractionDigits: 2 })}. Оплата откроется на стороне ЮKassa.
      </Modal>
    </>
  );
}
