import { useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import { Alert, Button, Card, Form, Input, InputNumber, Select, Space, Typography } from 'antd';
import { Link, useNavigate } from 'react-router-dom';
import { LocalStockError, withLocalStockLock } from '../entities/inventory/local';
import type { LocalInventoryItem } from '../entities/inventory/local';
import { useLocalInventory } from '../entities/inventory/useLocalInventory';
import { createLocalOrder, exportLocalOrders, importLocalOrders, localOrderRequestSchema, orderTotalInCents, parseLocalOrderExport, readBrowserOrders, resolveLocalOrder } from '../entities/order/local';
import type { LocalOrder, LocalOrderRequest } from '../entities/order/local';
import { demoInventoryPath, demoOrdersPath } from '../entities/order/localMode';
import { useDemoCatalog } from '../entities/product/useProducts';
import { DemoCatalogStatus } from './DemoCatalogStatus';

const amount = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB' });

export function LocalOrdersTransfer({ hasOrders, onImport }: { hasOrders: boolean; onImport: (orders: LocalOrder[]) => void }) {
  const fileInput = useRef<HTMLInputElement>(null);
  const [transfer, setTransfer] = useState<{ type: 'error' | 'success' | 'info'; title: string }>();

  function downloadOrders() {
    const saved = readBrowserOrders();
    if (!saved) {
      setTransfer({ type: 'error', title: 'Не удалось прочитать локальные заказы.' });
      return;
    }
    const url = URL.createObjectURL(new Blob([exportLocalOrders(saved)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'orderflow-local-orders.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }

  async function loadOrders(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = '';
    if (!file) return;

    let incoming: LocalOrder[];
    try {
      incoming = parseLocalOrderExport(await file.text());
    } catch {
      setTransfer({ type: 'error', title: 'Не удалось прочитать файл. Выберите экспорт локальных заказов OrderFlow.' });
      return;
    }
    try {
      const { orders: updated, added } = await withLocalStockLock(() => importLocalOrders(window.localStorage, incoming));
      onImport(updated);
      setTransfer(added
        ? { type: 'success', title: `Импортировано заказов: ${added}. Складской резерв не перенесён.` }
        : { type: 'info', title: 'В файле нет новых заказов.' });
    } catch {
      setTransfer({ type: 'error', title: 'Не удалось сохранить импортированные заказы в браузере.' });
    }
  }

  return (
    <Space wrap>
      <Button onClick={downloadOrders} disabled={!hasOrders}>Экспортировать JSON</Button>
      <Button onClick={() => fileInput.current?.click()}>Импортировать JSON</Button>
      <input ref={fileInput} type="file" accept=".json,application/json" hidden onChange={event => void loadOrders(event)} />
      {transfer && <Alert type={transfer.type} showIcon title={transfer.title} />}
    </Space>
  );
}

export function LocalOrderCreatePage() {
  const catalog = useDemoCatalog();
  const [form] = Form.useForm<LocalOrderRequest>();
  const navigate = useNavigate();
  const { inventory, refresh } = useLocalInventory(catalog.products);
  const saving = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const draft = Form.useWatch([], form);
  const preview = inventory ? getPreviewTotal(draft, inventory) : null;
  const availableCount = inventory?.filter(item => item.status === 'active' && item.available > 0).length ?? 0;
  const items = draft?.items ?? [];

  async function submit(values: LocalOrderRequest) {
    if (saving.current) return;
    const parsed = localOrderRequestSchema.safeParse(values);
    if (!parsed.success) {
      setError('Проверьте данные клиента и позиции заказа.');
      return;
    }

    saving.current = true;
    setPending(true);
    setError('');
    try {
      await withLocalStockLock(() => createLocalOrder(window.localStorage, parsed.data, catalog.getCurrentProducts()));
      navigate(demoOrdersPath, { replace: true });
    } catch (cause) {
      refresh();
      setError(cause instanceof LocalStockError ? cause.message : 'Не удалось сохранить заказ в браузере. Проверьте доступность хранилища.');
    } finally {
      saving.current = false;
      setPending(false);
    }
  }

  return (
    <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
      <Space wrap>
        <Link to={demoOrdersPath}>К списку заказов</Link>
        <Link to={demoInventoryPath}>К тестовому складу</Link>
      </Space>
      <Typography.Title level={2} style={{ margin: 0 }}>Новый тестовый заказ</Typography.Title>
      <DemoCatalogStatus catalog={catalog} />
      {inventory === null && <Alert type="error" showIcon title="Не удалось прочитать тестовые остатки из хранилища браузера." />}
      {inventory && inventory.length > 0 && availableCount === 0 && (
        <Alert type="info" showIcon title="На тестовом складе нет доступных товаров"
          description="Выберите товар из каталога при приёмке на склад. Когда появится доступный остаток, его можно будет заказать."
          action={<Link to={demoInventoryPath}>К приёмке товара</Link>} />
      )}
      {error && <Alert type="error" showIcon title={error} />}
      {inventory && inventory.length > 0 && <Form<LocalOrderRequest> form={form} layout="vertical" disabled={pending} onFinish={submit}
        initialValues={{ items: [{ quantity: 1 }] }}>
        <Form.Item name="customer" label="Имя клиента" rules={[{ required: true, whitespace: true, max: 255, message: 'Укажите имя клиента до 255 символов' }]}>
          <Input autoComplete="off" />
        </Form.Item>
        <Form.Item name="externalNumber" label="Внешний номер (необязательно)"
          rules={[{ max: 100, message: 'Максимум 100 символов' }]}>
          <Input />
        </Form.Item>
        <Form.List name="items">
          {(fields, { add, remove }) => (
            <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
              {fields.map((field, index) => {
                const product = inventory.find(item => item.sku === items[field.name]?.sku);
                const available = product?.available ?? 0;
                const options = inventory.filter(item =>
                  !items.some((position, positionIndex) => positionIndex !== field.name && position?.sku === item.sku),
                );
                return (
                  <Card key={field.key} size="small" title={`Позиция ${index + 1}`}
                    extra={fields.length > 1 && <Button type="text" danger onClick={() => remove(field.name)}>Убрать позицию</Button>}>
                    <Space wrap align="start" size="middle">
                      <Form.Item name={[field.name, 'sku']} label="Товар со склада"
                        rules={[{ required: true, message: 'Выберите товар в наличии' }]}
                        extra={product && `Цена за единицу: ${amount.format(Number(product.unitPrice))}`}>
                        <Select showSearch={{ optionFilterProp: 'label' }} placeholder="Название или SKU" style={{ minWidth: 240 }}
                          options={options.map(item => ({
                            value: item.sku,
                            label: `${item.name} (${item.sku}) · ${item.status === 'inactive'
                              ? 'Неактивен' : item.available > 0 ? `${item.available} шт.` : 'Нет в наличии'}`,
                            disabled: item.status === 'inactive' || item.available <= 0,
                          }))} />
                      </Form.Item>
                      <Form.Item name={[field.name, 'quantity']} label="Количество"
                        extra={product && `Доступно: ${Math.max(available, 0)} шт.`}
                        rules={[
                          { type: 'integer', required: true, min: 1, message: 'Введите положительное целое количество' },
                          { type: 'number', max: available, message: `Доступно только ${Math.max(available, 0)} шт.` },
                        ]}>
                        <InputNumber min={1} disabled={!product || pending} />
                      </Form.Item>
                    </Space>
                  </Card>
                );
              })}
              <Button onClick={() => add({ quantity: 1 })}
                disabled={pending || fields.length >= Math.min(availableCount, 50)}>Добавить позицию</Button>
            </Space>
          )}
        </Form.List>
        <Space wrap style={{ marginTop: 16 }}>
          {preview !== null && <Typography.Text strong>Итого {amount.format(preview / 100)}</Typography.Text>}
          <Button type="primary" htmlType="submit" disabled={!availableCount} loading={pending}>Сохранить заказ</Button>
        </Space>
      </Form>}
    </Space>
  );
}

function getPreviewTotal(draft: unknown, inventory: LocalInventoryItem[]): number | null {
  const parsed = localOrderRequestSchema.safeParse(draft);
  if (!parsed.success) return null;
  try {
    return orderTotalInCents(resolveLocalOrder(parsed.data, inventory));
  } catch {
    return null;
  }
}
