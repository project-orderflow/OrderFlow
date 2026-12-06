import assert from 'node:assert/strict';
import { test } from 'node:test';
import { receiveLocalStock } from '../src/entities/inventory/local.ts';
import { createLocalOrder, exportLocalOrders, importLocalOrders, localOrdersStorageKey, orderTotalInCents, parseLocalOrderExport, readLocalInventory, readLocalOrders, toDemoOrderDetail, toDemoOrderRow } from '../src/entities/order/local.ts';

const draft = {
  customer: 'Тестовый клиент',
  items: [
    { sku: 'FIRST', quantity: 3 },
    { sku: 'TEST', quantity: 1 },
  ],
};
const products = [
  { id: 'product-1', sku: 'FIRST', name: 'Позиция 1', price: 0.1, status: 'active', source: 'Каталог' },
  { id: 'product-2', sku: 'TEST', name: 'Позиция 2', price: 4.99, status: 'active', source: 'Каталог' },
];

function memoryStorage(withStock = false) {
  const data = new Map();
  const storage = {
    getItem: key => data.get(key) ?? null,
    setItem: (key, value) => data.set(key, value),
  };
  if (withStock) {
    receiveLocalStock(storage, { sku: 'FIRST', quantity: 6 }, products);
    receiveLocalStock(storage, { sku: 'TEST', quantity: 2 }, products);
  }
  return storage;
}

test('local orders survive a new read and totals use integer cents', () => {
  const storage = memoryStorage(true);
  const first = createLocalOrder(storage, draft, products);
  const second = createLocalOrder(storage, draft, products);
  assert.notEqual(first.id, second.id);
  assert.deepEqual(readLocalOrders(storage), [second, first]);
  assert.equal(orderTotalInCents(first), 529);
  assert.deepEqual(readLocalOrders(memoryStorage()), []);
});

test('invalid input or saved data cannot replace an existing local order', () => {
  const storage = memoryStorage(true);
  const first = createLocalOrder(storage, draft, products);
  assert.throws(() => createLocalOrder(storage, { ...draft, items: [] }, products));
  assert.throws(() => createLocalOrder(storage, { ...draft, items: [{ ...draft.items[0], quantity: 1.5 }] }, products));
  assert.deepEqual(readLocalOrders(storage), [first]);
  assert.throws(() => createLocalOrder({
    getItem: () => 'invalid json',
    setItem: () => assert.fail('Corrupt storage must not be overwritten'),
  }, draft, products), SyntaxError);
});

test('orders can move between browser origins without overwriting existing orders', () => {
  const offline = memoryStorage(true);
  const development = memoryStorage(true);
  const original = createLocalOrder(offline, draft, products);
  const existing = createLocalOrder(development, { ...draft, customer: 'Другой клиент' }, products);
  const incoming = parseLocalOrderExport(exportLocalOrders(readLocalOrders(offline)));

  assert.equal(importLocalOrders(development, incoming).added, 1);
  assert.equal(importLocalOrders(development, incoming).added, 0);
  const saved = readLocalOrders(development);
  assert.equal(saved.length, 2);
  assert.deepEqual(saved.find(order => order.id === existing.id), existing);
  const imported = saved.find(order => order.id === original.id);
  assert.deepEqual({ ...imported, stockReserved: true }, original);
  assert.equal(imported.stockReserved, undefined);
  assert.equal(readLocalInventory(development, products)[0].reserved, 3);
  assert.throws(() => parseLocalOrderExport('{"format":"unrelated","orders":[]}'));
});

test('a saved demo order provides the same identity and total to the orders table and detail page', () => {
  const storage = memoryStorage(true);
  const saved = createLocalOrder(storage, { ...draft, externalNumber: ' TEST-1052 ' }, products);
  const [stored] = readLocalOrders(storage);
  const row = toDemoOrderRow(stored);
  const detail = toDemoOrderDetail(stored);

  assert.equal(row.id, saved.id);
  assert.equal(row.source, 'Тестовые данные');
  assert.equal(row.external_number, 'TEST-1052');
  assert.equal(row.total, 5.29);
  assert.equal(detail.id, row.id);
  assert.equal(detail.total, row.total);
  assert.equal(detail.customer.name, row.customer);
  assert.equal(detail.items.length, 2);
  assert.equal(detail.items[0].total, 0.3);
  assert.equal(detail.can_create_test_payment, undefined);
  assert.equal(detail.reservation_status, 'reserved');
  assert.equal(detail.items[0].reserved_quantity, 3);
});

test('only available inventory can be reserved and replenishment makes more units available', () => {
  const storage = memoryStorage(true);
  const singleProduct = quantity => ({ ...draft, items: [{ sku: 'TEST', quantity }] });
  assert.throws(() => createLocalOrder(storage, singleProduct(3), products), /Доступно: 2 шт/);
  assert.throws(() => createLocalOrder(storage, { ...draft, items: [{ sku: 'MISSING', quantity: 1 }] }, products), /Доступно: 0 шт/);
  assert.throws(() => createLocalOrder(storage, { ...draft, items: [...singleProduct(1).items, ...singleProduct(1).items] }, products), /уже есть в заказе/);
  assert.deepEqual(readLocalOrders(storage), []);

  createLocalOrder(storage, singleProduct(2), products);
  assert.deepEqual(readLocalInventory(storage, products)[1], {
    productId: 'product-2', sku: 'TEST', name: 'Позиция 2', status: 'active', unitPrice: '4.99', on_hand: 2, reserved: 2, available: 0,
  });
  assert.throws(() => createLocalOrder(storage, singleProduct(1), products), /Доступно: 0 шт/);
  receiveLocalStock(storage, { sku: 'TEST', quantity: 1 }, products);
  assert.equal(readLocalInventory(storage, products)[1].available, 1);
  createLocalOrder(storage, singleProduct(1), products);
  assert.equal(readLocalInventory(storage, products)[1].available, 0);
});

test('legacy orders remain readable without reserving stock', () => {
  const storage = memoryStorage(true);
  storage.setItem(localOrdersStorageKey, JSON.stringify([{
    id: crypto.randomUUID(),
    customer: 'Прежний клиент',
    createdAt: new Date().toISOString(),
    items: [{ sku: 'TEST', name: 'Прежний товар', quantity: 1, unitPrice: '10' }],
  }]));
  assert.equal(readLocalOrders(storage).length, 1);
  assert.equal(readLocalInventory(storage, products)[1].available, 2);
});

test('catalog items without receipts appear at zero and arbitrary receipt SKUs are rejected', () => {
  const storage = memoryStorage();
  assert.deepEqual(readLocalInventory(storage, products).map(item => [item.sku, item.available]), [['FIRST', 0], ['TEST', 0]]);
  assert.throws(() => receiveLocalStock(storage, { sku: 'MISSING', quantity: 1 }, products), /нет в каталоге/);
  receiveLocalStock(storage, { sku: 'TEST', quantity: 2 }, products);
  const order = createLocalOrder(storage, { ...draft, items: [{ sku: 'TEST', quantity: 1 }] }, products);
  assert.equal(order.items[0].unitPrice, '4.99');
  const renamed = [{ ...products[1], sku: 'RENAMED', name: 'Новое название' }];
  assert.equal(readLocalInventory(storage, renamed)[0].available, 1);
  assert.equal(readLocalInventory(storage, []).length, 0);
  assert.throws(() => createLocalOrder(storage,
    { ...draft, items: [{ sku: 'RENAMED', quantity: 1 }] }, [{ ...renamed[0], status: 'inactive' }]), /неактивен/);
});
