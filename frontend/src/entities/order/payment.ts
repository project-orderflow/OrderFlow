import { z } from 'zod';
import { fetchApiResponse } from '../../shared/api/client.ts';

export const paymentSchema = z.object({
  id: z.uuid(),
  order_id: z.uuid(),
  amount: z.union([z.number(), z.string().regex(/^\d+(?:\.\d+)?$/).transform(Number)]).pipe(z.number().positive()),
  provider: z.string().min(1),
  status: z.enum(['pending', 'waiting_for_capture', 'succeeded', 'canceled', 'failed']),
  external_payment_id: z.string().min(1),
  currency: z.string().regex(/^[A-Z]{3}$/),
  confirmation_url: z.string().nullable(),
  test: z.boolean(),
  created_at: z.iso.datetime({ offset: true }),
});

export type OrderPayment = z.infer<typeof paymentSchema>;

export function isPendingPayment(payment?: OrderPayment) {
  return payment?.status === 'pending' || payment?.status === 'waiting_for_capture';
}

export async function requestPayment(orderId: string, key: string, signal?: AbortSignal, knownPaymentId?: string) {
  const response = await fetchApiResponse(`/orders/${encodeURIComponent(orderId)}/payments`, {
    method: 'POST',
    headers: { 'Idempotence-Key': key },
    signal,
  });
  const payment = paymentSchema.parse(await response.json());
  if (payment.order_id !== orderId || (knownPaymentId && (response.status !== 200 || payment.id !== knownPaymentId))) {
    throw new Error('Unexpected payment returned by API');
  }
  return payment;
}

const attemptSchema = z.object({ key: z.uuid(), payment: paymentSchema.optional() });
export type PaymentAttempt = z.infer<typeof attemptSchema>;

export function parsePaymentAttempt(saved: string | null): PaymentAttempt | undefined {
  if (!saved) return undefined;
  try {
    const result = attemptSchema.safeParse(JSON.parse(saved));
    if (result.success) return result.data;
  } catch {
    return undefined;
  }
}
