import { z } from 'zod';
import { fetchApi, fetchApiResponse } from '../../shared/api/client.ts';
import { paymentSchema } from './payment.ts';

const API_PAGE_SIZE = 100;
const amountSchema = z.union([
  z.number(),
  z.string().regex(/^-?\d+(?:\.\d+)?$/).transform(Number).pipe(z.number()),
]);

const orderSchema = z.object({
  id: z.union([z.string().min(1), z.number()]),
  number: z.union([z.string().min(1), z.number()]),
  external_number: z.union([z.string(), z.number()]).nullish(),
  source: z.string().min(1),
  customer: z.string().min(1),
  total: z.number(),
  status: z.string().min(1),
  created_at: z.union([z.iso.datetime({ offset: true }), z.iso.date()]),
});

const ordersSchema = z.array(orderSchema);
export type Order = z.infer<typeof orderSchema>;

const orderEventSchema = z.object({
  id: orderSchema.shape.id,
  category: z.enum(['order', 'payment', 'reservation', 'picking', 'packing']),
  occurred_at: z.iso.datetime({ offset: true }),
  title: z.string().min(1),
  description: z.string().nullish(),
});

export type OrderEvent = z.infer<typeof orderEventSchema>;

const orderDetailSchema = orderSchema.extend({
  events: z.array(orderEventSchema).nullish(),
  payment: paymentSchema.nullish(),
  can_create_test_payment: z.boolean().optional(),
  external_id: z.union([z.string().min(1), z.number()]).nullish(),
  reservation_status: z.string().min(1).nullish(),
  reservation_error: z.string().nullish(),
  customer: z.object({
    name: z.string().min(1),
    email: z.string().nullish(),
    phone: z.string().nullish(),
  }),
  items: z.array(z.object({
    id: orderSchema.shape.id,
    name: z.string().min(1),
    sku: z.string().nullish(),
    quantity: z.number().int().positive(),
    reserved_quantity: z.number().int().nonnegative().nullish(),
    unit_price: z.number(),
    total: z.number(),
  })),
  subtotal: amountSchema.nullish(),
  shipping: amountSchema.nullish(),
  discount: amountSchema.nullish(),
  tax: amountSchema.nullish(),
});

export type OrderDetail = z.infer<typeof orderDetailSchema>;

function paginationNumber(header: string | null): number | undefined {
  if (header === null || !/^\d+$/.test(header)) return undefined;
  const value = Number(header);
  return Number.isSafeInteger(value) ? value : undefined;
}

export async function fetchOrders(signal?: AbortSignal): Promise<Order[]> {
  const orders = new Map<string, Order>();
  for (let page = 1; ; page++) {
    signal?.throwIfAborted();
    const response = await fetchApiResponse(`/orders?page=${page}&page_size=${API_PAGE_SIZE}`, { signal });
    const batch = ordersSchema.parse(await response.json());
    const previousSize = orders.size;
    for (const order of batch) {
      const id = String(order.id);
      if (!orders.has(id)) orders.set(id, order);
    }

    const pageSize = paginationNumber(response.headers.get('X-Page-Size')) || API_PAGE_SIZE;
    const total = paginationNumber(response.headers.get('X-Total-Count'));
    const lastPage = total === undefined ? batch.length < pageSize : page >= Math.ceil(total / pageSize);
    if (lastPage || orders.size === previousSize) return [...orders.values()];
  }
}

export async function fetchOrderDetail(id: string, signal?: AbortSignal): Promise<OrderDetail> {
  const response = await fetchApi<unknown>(`/orders/${encodeURIComponent(id)}`, { signal });
  return orderDetailSchema.parse(response);
}
