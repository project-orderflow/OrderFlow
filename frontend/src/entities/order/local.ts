import { z } from 'zod';
import type { Order, OrderDetail } from './api.ts';
import { findLocalStock, LocalStockError, localQuantitySchema, localSkuSchema, localUnitPriceSchema, readLocalStock } from '../inventory/local.ts';
import type { LocalInventoryItem } from '../inventory/local.ts';
import type { Product } from '../product/model.ts';

export const localOrdersStorageKey = 'orderflow.local-orders.v1';

const itemSchema = z.object({
  name: z.string().trim().min(1).max(255),
  sku: z.string().trim().max(100).optional(),
  productId: z.string().min(1).optional(),
  quantity: localQuantitySchema,
  unitPrice: localUnitPriceSchema,
});

const localOrderDraftSchema = z.object({
  customer: z.string().trim().min(1).max(255),
  externalNumber: z.string().trim().max(100).optional(),
  items: z.array(itemSchema).min(1).max(50),
});

export const localOrderRequestSchema = localOrderDraftSchema.extend({
  items: z.array(z.object({ sku: localSkuSchema, quantity: localQuantitySchema })).min(1).max(50),
});

const localOrderSchema = localOrderDraftSchema.extend({
  id: z.uuid(),
  createdAt: z.iso.datetime(),
  stockReserved: z.literal(true).optional(),
});
const localOrdersSchema = z.array(localOrderSchema);
const exportSchema = z.object({
  format: z.literal(localOrdersStorageKey),
  orders: localOrdersSchema,
});

type LocalOrderDraft = z.infer<typeof localOrderDraftSchema>;
export type LocalOrderRequest = z.infer<typeof localOrderRequestSchema>;
export type LocalOrder = z.infer<typeof localOrderSchema>;

export function readLocalOrders(storage: Storage): LocalOrder[] {
  const saved = storage.getItem(localOrdersStorageKey);
  return saved === null ? [] : localOrdersSchema.parse(JSON.parse(saved));
}

export function readBrowserOrders(): LocalOrder[] | null {
  try {
    return readLocalOrders(window.localStorage);
  } catch {
    return null;
  }
}

export function toDemoOrderRow(order: LocalOrder): Order {
  return {
    id: order.id,
    number: `ЛОК-${order.id.slice(0, 8).toUpperCase()}`,
    external_number: order.externalNumber || undefined,
    source: 'Тестовые данные',
    customer: order.customer,
    total: orderTotalInCents(order) / 100,
    status: 'Новый',
    created_at: order.createdAt,
  };
}

export function toDemoOrderDetail(order: LocalOrder): OrderDetail {
  return {
    ...toDemoOrderRow(order),
    customer: { name: order.customer },
    reservation_status: order.stockReserved ? 'reserved' : 'not_reserved',
    reservation_error: null,
    items: order.items.map((item, index) => ({
      id: index + 1,
      name: item.name,
      sku: item.sku,
      quantity: item.quantity,
      reserved_quantity: order.stockReserved ? item.quantity : 0,
      unit_price: Number(item.unitPrice),
      total: lineTotalInCents(item) / 100,
    })),
  };
}

export function readLocalInventory(storage: Storage, products: Product[], orders = readLocalOrders(storage)): LocalInventoryItem[] {
  const reservations = new Map<string, number>();
  const legacyReservations = new Map<string, number>();
  for (const order of orders) {
    if (!order.stockReserved) continue;
    for (const { productId, sku, quantity } of order.items) {
      if (productId) reservations.set(productId, (reservations.get(productId) ?? 0) + quantity);
      else if (sku) legacyReservations.set(sku, (legacyReservations.get(sku) ?? 0) + quantity);
    }
  }
  const stock = readLocalStock(storage);
  return products.map(product => {
    const { sku, name, status, price } = product;
    const productId = String(product.id);
    const received = findLocalStock(stock, product);
    const onHand = received?.onHand ?? 0;
    const legacySku = received?.legacySku ?? (received?.productId === undefined ? received?.sku : undefined);
    const reserved = (reservations.get(productId) ?? 0) + (legacySku ? legacyReservations.get(legacySku) ?? 0 : 0);
    return { productId, sku, name, status, unitPrice: price.toFixed(2), on_hand: onHand, reserved, available: onHand - reserved };
  });
}

export function resolveLocalOrder(request: LocalOrderRequest, inventory: LocalInventoryItem[]): LocalOrderDraft {
  const products = new Map(inventory.map(product => [product.sku, product]));
  const selected = new Set<string>();
  const items = request.items.map(({ sku, quantity }) => {
    const product = products.get(sku);
    if (selected.has(sku)) throw new LocalStockError(`Товар «${sku}» уже есть в заказе. Укажите количество в одной позиции.`);
    if (product?.status === 'inactive') throw new LocalStockError(`Товар «${product.name}» неактивен в каталоге.`);
    if (!product || quantity > product.available) {
      throw new LocalStockError(`Недостаточно товара «${product?.name ?? sku}». Доступно: ${Math.max(0, product?.available ?? 0)} шт.`);
    }
    selected.add(sku);
    return { name: product.name, sku, productId: product.productId, unitPrice: product.unitPrice, quantity };
  });
  const draft = { ...request, items };
  if (!Number.isSafeInteger(orderTotalInCents(draft))) throw new LocalStockError('Сумма заказа слишком велика.');
  return draft;
}

export function createLocalOrder(storage: Storage, request: LocalOrderRequest, products: Product[]): LocalOrder {
  const parsed = localOrderRequestSchema.parse(request);
  const orders = readLocalOrders(storage);
  const draft = resolveLocalOrder(parsed, readLocalInventory(storage, products, orders));
  const order = localOrderSchema.parse({
    ...draft,
    id: crypto.randomUUID(),
    createdAt: new Date().toISOString(),
    stockReserved: true,
  });
  storage.setItem(localOrdersStorageKey, JSON.stringify([order, ...orders]));
  return order;
}

export function exportLocalOrders(orders: LocalOrder[]): string {
  return JSON.stringify({ format: localOrdersStorageKey, orders }, null, 2);
}

export function parseLocalOrderExport(text: string): LocalOrder[] {
  return exportSchema.parse(JSON.parse(text)).orders;
}

export function importLocalOrders(storage: Storage, incoming: LocalOrder[]) {
  const saved = readLocalOrders(storage);
  const byId = new Map(saved.map(order => [order.id, order]));
  for (const order of incoming) {
    if (!byId.has(order.id)) byId.set(order.id, { ...order, stockReserved: undefined });
  }
  const added = byId.size - saved.length;
  const orders = added ? [...byId.values()].sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt)) : saved;
  if (added) storage.setItem(localOrdersStorageKey, JSON.stringify(orders));
  return { orders, added };
}

export function lineTotalInCents(item: LocalOrderDraft['items'][number]): number {
  const [whole, fraction = ''] = item.unitPrice.split('.');
  return (Number(whole) * 100 + Number(fraction.padEnd(2, '0'))) * item.quantity;
}

export function orderTotalInCents(order: LocalOrderDraft): number {
  return order.items.reduce((total, item) => total + lineTotalInCents(item), 0);
}
