import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import { fetchInventory, fetchInventoryMovements, receiveStock } from '../src/entities/inventory/api.ts';
import { ApiError } from '../src/shared/api/client.ts';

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

test('posts the receipt by SKU and reads the updated stock levels', async () => {
  const receipt = { sku: 'WOO-ALBUM', quantity: 5 };
  const updatedRow = {
    product_id: '98eb3d94-6394-4453-8ad4-1564d43b7aef',
    sku: receipt.sku, name: 'Альбом', on_hand: 8, reserved: 2, available: 6, updated_at: null,
  };
  const updated = { ...updatedRow, received_quantity: 5, movement_id: 17 };
  globalThis.fetch = async (url, options) => {
    assert.equal(options.headers.get('Authorization'), 'Bearer test-token');
    if (options.method === 'POST') {
      assert.ok(url.endsWith('/inventory/receipts'));
      assert.equal(options.headers.get('Content-Type'), 'application/json');
      assert.deepEqual(JSON.parse(options.body), receipt);
      return Response.json(updated);
    }
    assert.ok(url.endsWith('/inventory'));
    return Response.json([updatedRow]);
  };

  assert.deepEqual(await receiveStock(receipt), updated);
  assert.deepEqual(await fetchInventory(), [updatedRow]);
});

test('reads the requested stock movement page and its server total', async () => {
  const productId = '98eb3d94-6394-4453-8ad4-1564d43b7aef';
  const item = { id: 1, movement_type: 'RELEASE', quantity: 5, order_id: productId, created_at: '2026-12-01T10:00:00Z' };
  globalThis.fetch = async url => {
    const request = new URL(url);
    assert.ok(request.pathname.endsWith(`/inventory/${productId}/movements`));
    assert.equal(request.searchParams.get('page'), '2');
    assert.equal(request.searchParams.get('page_size'), '20');
    return Response.json([item], { headers: { 'X-Total-Count': '21' } });
  };
  assert.deepEqual(await fetchInventoryMovements(productId, 2), { items: [item], total: 21 });
});

test('preserves the receipt error statuses for the form', async () => {
  for (const [status, detail] of [
    [403, 'Forbidden'],
    [404, 'Not Found'],
    [404, 'Product not found'],
    [422, [{ msg: 'Invalid quantity' }]],
  ]) {
    globalThis.fetch = async () => Response.json({ detail }, { status });
    await assert.rejects(receiveStock({ sku: 'WOO-ALBUM', quantity: 5 }),
      error => error instanceof ApiError && error.status === status &&
        error.detail === (typeof detail === 'string' ? detail : undefined));
  }
});
