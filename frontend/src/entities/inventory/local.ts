import { z } from 'zod';
import type { InventoryItem } from './api.ts';
import type { Product } from '../product/model.ts';

export const localStockStorageKey = 'orderflow.local-inventory.v1';

export const localSkuSchema = z.string().trim().min(1).max(100);
export const localUnitPriceSchema = z.string().regex(/^\d{1,10}(\.\d{1,2})?$/);
export const localQuantitySchema = z.number().int().positive();
const localStockSchema = z.object({
  sku: localSkuSchema,
  productId: z.string().min(1).optional(),
  legacySku: localSkuSchema.optional(),
  onHand: localQuantitySchema,
});
const localStockListSchema = z.array(localStockSchema);
const localReceiptSchema = z.object({
  sku: localSkuSchema,
  quantity: localQuantitySchema,
});

export type LocalReceipt = z.infer<typeof localReceiptSchema>;
export type LocalStockItem = z.infer<typeof localStockSchema>;
export type LocalInventoryItem = InventoryItem & { productId: string; unitPrice: string; status: Product['status'] };

export class LocalStockError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'LocalStockError';
  }
}

export function withLocalStockLock<T>(operation: () => T): Promise<T> {
  const locks = globalThis.navigator?.locks;
  return locks ? locks.request('orderflow.local-stock', operation) : Promise.resolve().then(operation);
}

export function readLocalStock(storage: Storage): LocalStockItem[] {
  const saved = storage.getItem(localStockStorageKey);
  return saved === null ? [] : localStockListSchema.parse(JSON.parse(saved));
}

export function findLocalStock(stock: LocalStockItem[], product: Product) {
  return stock.find(item => item.productId === String(product.id))
    ?? stock.find(item => item.productId === undefined && item.sku === product.sku);
}

export function receiveLocalStock(storage: Storage, receipt: LocalReceipt, products: Product[]) {
  const { sku, quantity } = localReceiptSchema.parse(receipt);
  const product = products.find(item => item.sku === sku);
  if (!product) throw new LocalStockError(`Товара с SKU «${sku}» нет в каталоге. Обновите список товаров.`);

  const stock = readLocalStock(storage);
  const existing = findLocalStock(stock, product);

  const onHand = (existing?.onHand ?? 0) + quantity;
  if (!Number.isSafeInteger(onHand)) throw new LocalStockError('Количество превышает допустимый остаток.');

  const legacySku = existing?.legacySku ?? (existing?.productId === undefined ? existing?.sku : undefined);
  const updated = { sku, legacySku, productId: String(product.id), onHand };
  storage.setItem(localStockStorageKey, JSON.stringify(existing
    ? stock.map(item => item === existing ? updated : item)
    : [...stock, updated]));
}
