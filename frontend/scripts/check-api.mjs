import { API_URL, ApiError, fetchApi } from '../src/shared/api/client.ts';
import { isTokenPair, setSession } from '../src/shared/auth/token.ts';
import { fetchOrderDetail, fetchOrderReservation, fetchOrders } from '../src/entities/order/api.ts';
import { fetchInventory, fetchInventoryMovements } from '../src/entities/inventory/api.ts';
import { createProductsApi } from '../src/entities/product/api.ts';

const target = new URL(process.argv[2] ?? 'http://127.0.0.1:8000');
if (!['http:', 'https:'].includes(target.protocol) || target.username || target.password || target.search || target.hash) {
  throw new Error('Укажите HTTP(S)-адрес API без логина, пароля и параметров.');
}

const baseUrl = target.href.replace(/\/$/, '');
const nativeFetch = globalThis.fetch;
const storage = new Map();
globalThis.localStorage = {
  getItem: key => storage.get(key) ?? null,
  setItem: (key, value) => storage.set(key, value),
  removeItem: key => storage.delete(key),
};

// Use the browser's API client and schemas, with a temporary session and URL for this process.
globalThis.fetch = (url, options) => {
  if (typeof url !== 'string' || !url.startsWith(`${API_URL}/`)) {
    throw new Error('Неожиданный адрес запроса.');
  }
  const timeout = AbortSignal.timeout(10_000);
  return nativeFetch(`${baseUrl}${url.slice(API_URL.length)}`, {
    ...options,
    redirect: 'error',
    signal: options?.signal ? AbortSignal.any([options.signal, timeout]) : timeout,
  });
};

async function check(label, action) {
  try {
    const result = await action();
    console.log(`OK  ${label}`);
    return result;
  } catch (error) {
    let details = error instanceof Error ? error.message : 'неизвестная ошибка';
    if (error instanceof ApiError) details = `HTTP ${error.status}`;
    else if (error instanceof SyntaxError) details = 'сервер вернул некорректный JSON';
    else if (error?.name === 'ZodError') details = 'JSON не соответствует схеме frontend';
    else if (error instanceof TypeError) details = 'API недоступен или адрес перенаправляет запрос';
    console.error(`FAIL  ${label}: ${details}`);
    process.exitCode = 1;
    return undefined;
  }
}

console.log(`API: ${baseUrl}`);
await check('GET /health', async () => {
  const health = await fetchApi('/health');
  if (health?.status !== 'ok') throw new Error('Сервер не подтвердил готовность.');
});

const paths = await check('GET /openapi.json', async () => {
  const spec = await fetchApi('/openapi.json');
  if (!spec?.paths || typeof spec.paths !== 'object') throw new Error('Ответ не содержит OpenAPI-маршрутов.');
  return Object.fromEntries(Object.entries(spec.paths).map(([path, methods]) => [path.replace(/\{[^}]+\}/g, '{id}'), methods]));
});

if (paths) {
  for (const [method, path] of [
    ['post', '/auth/login'],
    ['post', '/auth/register'],
    ['post', '/auth/refresh'],
    ['get', '/auth/me'],
    ['patch', '/auth/me'],
    ['patch', '/auth/me/password'],
    ['get', '/products'],
    ['get', '/products/{id}'],
    ['post', '/products'],
    ['patch', '/products/{id}'],
    ['delete', '/products/{id}'],
    ['get', '/orders'],
    ['get', '/orders/{id}'],
    ['get', '/orders/{id}/reservation'],
    ['post', '/orders/{id}/payments'],
    ['get', '/inventory'],
    ['post', '/inventory/receipts'],
    ['get', '/inventory/{id}/movements'],
    ['get', '/integrations/woocommerce/connection'],
    ['post', '/integrations/woocommerce/connection'],
    ['post', '/integrations/woocommerce/sync/products'],
    ['post', '/integrations/woocommerce/sync/products/full'],
    ['post', '/webhooks/woocommerce/order-created'],
    ['post', '/webhooks/woocommerce/order-updated'],
  ]) {
    await check(`Контракт ${method.toUpperCase()} ${path}`, () => {
      if (!paths[path]?.[method]) throw new Error('операция отсутствует в OpenAPI');
    });
  }
}

const { ORDERFLOW_CHECK_EMAIL: email, ORDERFLOW_CHECK_PASSWORD: password } = process.env;
if (!email || !password) {
  console.log('SKIP  Вход и проверка ответов. Укажите ORDERFLOW_CHECK_EMAIL и ORDERFLOW_CHECK_PASSWORD.');
} else if (await check('Вход тестового пользователя', async () => {
  const tokens = await fetchApi('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  });
  if (!isTokenPair(tokens)) throw new Error('Сервер не вернул пару токенов.');
  setSession(tokens);
  return true;
})) {
  await check('GET /auth/me с токеном', async () => {
    const user = await fetchApi('/auth/me');
    if (user?.id == null || typeof user.email !== 'string') throw new Error('Неожиданный формат профиля.');
  });
  await check('GET /products через адаптер frontend', () => createProductsApi(true).list());
  const inventory = await check('GET /inventory через адаптер frontend', () => fetchInventory());
  if (inventory?.length) {
    await check('GET /inventory/{id}/movements через адаптер frontend',
      () => fetchInventoryMovements(inventory[0].product_id, 1));
  }
  const orders = await check('GET /orders через адаптер frontend', () => fetchOrders());
  if (orders?.length) {
    const id = String(orders[0].id);
    const detail = await check('GET /orders/{id} через адаптер frontend', () => fetchOrderDetail(id));
    if (detail && detail.reservation_status !== 'not_reserved') {
      await check('GET /orders/{id}/reservation через адаптер frontend', () => fetchOrderReservation(id));
    }
  } else if (orders) {
    console.log('SKIP  Карточка заказа. Серверный список пуст.');
  }
  setSession(null);
}
