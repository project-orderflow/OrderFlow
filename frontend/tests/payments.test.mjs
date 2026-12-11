import assert from 'node:assert/strict';
import { test } from 'node:test';
import { isPendingPayment, parsePaymentAttempt, requestPayment } from '../src/entities/order/payment.ts';

const orderId = '98eb3d94-6394-4453-8ad4-1564d43b7aef';
const paymentId = '894989be-8031-4d61-94a9-80bf794730e6';
const key = '698dc1bf-90f1-4e49-96a0-ff6d68acd59c';
const response = {
  id: paymentId, order_id: orderId, external_payment_id: 'payment-from-yookassa',
  amount: '12.50', currency: 'RUB', provider: 'yookassa', status: 'pending', test: true,
  confirmation_url: 'https://yookassa.ru/checkout', created_at: '2026-12-01T10:00:00Z',
};

test('preserves the key on timeout, retry and lookup of the same payment', async t => {
  const originalStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: () => null } });
  t.after(() => {
    if (originalStorage) Object.defineProperty(globalThis, 'localStorage', originalStorage);
    else delete globalThis.localStorage;
  });
  let call = 0;
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.ok(url.endsWith(`/orders/${orderId}/payments`));
    assert.equal(options.method, 'POST');
    assert.equal(options.headers.get('Idempotence-Key'), key);
    assert.equal(options.body, undefined);
    call++;
    if (call === 1) return Response.json({ detail: 'Timed out' }, { status: 504 });
    if (call === 2) return Response.json(response, { status: 201 });
    return Response.json({ ...response, status: 'succeeded' }, { status: 200 });
  });

  await assert.rejects(requestPayment(orderId, key), { status: 504 });
  const payment = await requestPayment(orderId, key);
  assert.equal(payment.amount, 12.5);
  assert.equal(isPendingPayment(payment), true);
  assert.deepEqual(parsePaymentAttempt(JSON.stringify({ key, payment })), { key, payment });
  const updated = await requestPayment(orderId, key, undefined, payment.id);
  assert.equal(updated.status, 'succeeded');
  assert.equal(isPendingPayment(updated), false);
});
