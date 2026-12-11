import { z } from 'zod';
import { fetchApi, fetchApiResponse } from '../../shared/api/client.ts';

const stockLevelsSchema = z.object({
  on_hand: z.number().int(),
  reserved: z.number().int().nonnegative(),
  available: z.number().int(),
});

const inventoryItemSchema = stockLevelsSchema.extend({
  sku: z.string().min(1),
  name: z.string().min(1),
});
const serverInventoryItemSchema = inventoryItemSchema.extend({
  product_id: z.uuid(),
  updated_at: z.iso.datetime({ offset: true }).nullable(),
});
const receiptResponseSchema = serverInventoryItemSchema.extend({
  received_quantity: z.number().int().positive(),
  movement_id: z.number().int().positive(),
});
const movementsSchema = z.array(z.object({
  id: z.number().int(),
  movement_type: z.enum(['RECEIVE', 'RESERVE', 'RELEASE', 'PICK', 'RETURN', 'RESTOCK', 'WRITE_OFF']),
  quantity: z.number().int(),
  order_id: z.uuid().nullable(),
  created_at: z.iso.datetime({ offset: true }),
}));

export type InventoryItem = z.infer<typeof inventoryItemSchema>;
export type ServerInventoryItem = z.infer<typeof serverInventoryItemSchema>;
export type InventoryMovement = z.infer<typeof movementsSchema>[number];
export const INVENTORY_MOVEMENTS_PAGE_SIZE = 20;
export interface StockReceipt {
  sku: string;
  quantity: number;
}

export async function fetchInventory(signal?: AbortSignal): Promise<ServerInventoryItem[]> {
  return z.array(serverInventoryItemSchema).parse(await fetchApi<unknown>('/inventory', { signal }));
}

export async function receiveStock({ sku, quantity }: StockReceipt) {
  const response = await fetchApi<unknown>('/inventory/receipts', {
    method: 'POST',
    body: JSON.stringify({ sku, quantity }),
  });
  return receiptResponseSchema.parse(response);
}

export async function fetchInventoryMovements(productId: string, page: number, signal?: AbortSignal) {
  const response = await fetchApiResponse(
    `/inventory/${encodeURIComponent(productId)}/movements?page=${page}&page_size=${INVENTORY_MOVEMENTS_PAGE_SIZE}`,
    { signal },
  );
  const items = movementsSchema.parse(await response.json());
  const total = Number(response.headers.get('X-Total-Count'));
  if (!response.headers.has('X-Total-Count') || !Number.isSafeInteger(total) || total < 0) {
    throw new Error('Invalid inventory movement count');
  }
  return { items, total };
}
