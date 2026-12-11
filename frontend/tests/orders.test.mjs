import { afterEach, beforeEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { fetchOrderDetail, fetchOrderReservation, fetchOrders } from '../src/entities/order/api.ts';

const originalFetch = globalThis.fetch;
const originalStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');

beforeEach(() => {
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: { getItem: key => key === 'orderflow.accessToken' ? 'test-token' : null },
  });
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  if (originalStorage) Object.defineProperty(globalThis, 'localStorage', originalStorage);
  else delete globalThis.localStorage;
});

function order(id) {
  return {
    id: `order-${id}`,
    number: String(id),
    external_number: `WC-${id}`,
    source: 'woocommerce',
    customer: 'Покупатель',
    total: 12.5,
    status: 'processing',
    created_at: '2026-12-01T10:00:00Z',
  };
}

test('loads all server pages so orders beyond the first page reach the filters', async () => {
  const pages = [];
  const signal = new AbortController().signal;
  const firstPage = Array.from({ length: 100 }, (_, index) => order(index + 1));
  globalThis.fetch = async (url, options) => {
    const request = new URL(url);
    const page = Number(request.searchParams.get('page'));
    pages.push(page);
    assert.equal(request.searchParams.get('page_size'), '100');
    assert.equal(options.headers.get('Authorization'), 'Bearer test-token');
    assert.equal(options.signal, signal);
    return Response.json(page === 1 ? firstPage : [order(101)], {
      headers: { 'X-Total-Count': '101', 'X-Page-Size': '100' },
    });
  };

  const orders = await fetchOrders(signal);
  assert.deepEqual(pages, [1, 2]);
  assert.equal(orders.length, 101);
  assert.equal(orders[100].external_number, 'WC-101');
});

test('loads the next page without pagination headers and removes duplicates', async () => {
  const pages = [];
  const firstPage = Array.from({ length: 100 }, (_, index) => order(index + 1));
  globalThis.fetch = async url => {
    const page = Number(new URL(url).searchParams.get('page'));
    pages.push(page);
    return Response.json(page === 1 ? firstPage : [order(100), order(101)]);
  };

  const orders = await fetchOrders();
  assert.deepEqual(pages, [1, 2]);
  assert.equal(orders.length, 101);
  assert.equal(orders.filter(item => item.id === 'order-100').length, 1);
});

test('reads details with a customer object and decimal totals from the API', async () => {
  globalThis.fetch = async url => {
    assert.ok(url.endsWith('/orders/order-1'));
    return Response.json({
      ...order(1),
      customer: { name: 'Покупатель', email: 'buyer@example.test', phone: null },
      reservation_status: 'reserved',
      reservation_error: null,
      items: [{ id: 1, name: 'Товар', sku: 'WC-1', quantity: 1, reserved_quantity: 1, unit_price: 10, total: 10 }],
      subtotal: '10.00',
      shipping: '2.50',
      discount: null,
    });
  };

  const detail = await fetchOrderDetail('order-1');
  assert.equal(detail.customer.name, 'Покупатель');
  assert.equal(detail.items[0].sku, 'WC-1');
  assert.equal(detail.subtotal, 10);
  assert.equal(detail.shipping, 2.5);
  assert.equal(detail.discount, null);
});

test('reads all reservation states without discarding historical quantities', async () => {
  for (const [status, quantity, code] of [
    ['reserved', 2, null],
    ['failed', 0, 'OUT_OF_STOCK'],
    ['released', 2, null],
    ['consumed', 2, null],
    ['not_reserved', 0, null],
  ]) {
    globalThis.fetch = async () => Response.json({
      ...order(1),
      status: status === 'released' ? 'cancelled' : 'processing',
      customer: { name: 'Покупатель' },
      reservation_status: status,
      reservation_error: code,
      items: [{ id: 123, name: 'Альбом', quantity: 2, reserved_quantity: quantity, unit_price: 5, total: 10 }],
    });

    const detail = await fetchOrderDetail('order-1');
    assert.equal(detail.reservation_status, status);
    assert.equal(detail.reservation_error, code);
    assert.equal(detail.items[0].reserved_quantity, quantity);
  }
});

test('reads reservation shortage details from the dedicated order endpoint', async () => {
  const details = [{ sku: 'WOO-ALBUM', name: 'Альбом', requested: 5, available: 2 }];
  globalThis.fetch = async url => {
    assert.ok(url.endsWith('/orders/order-1/reservation'));
    return Response.json({ failure_code: 'OUT_OF_STOCK', failure_details: details });
  };
  assert.deepEqual(await fetchOrderReservation('order-1'), { failure_code: 'OUT_OF_STOCK', failure_details: details });
});

test('rejects unknown reservation states and missing or invalid allocated quantities', async () => {
  const item = { id: 123, name: 'Альбом', quantity: 2, reserved_quantity: 0, unit_price: 5, total: 10 };
  const detail = {
    ...order(1),
    customer: { name: 'Покупатель' },
    reservation_status: 'not_reserved',
    reservation_error: null,
    items: [item],
  };
  for (const patch of [
    { reservation_status: 'pending' },
    { reservation_error: undefined },
    ...[undefined, null, -1, 0.5].map(reserved_quantity => ({ items: [{ ...item, reserved_quantity }] })),
  ]) {
    globalThis.fetch = async () => Response.json({ ...detail, ...patch });
    await assert.rejects(fetchOrderDetail('order-1'), { name: 'ZodError' });
  }
});
