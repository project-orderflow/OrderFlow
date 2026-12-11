import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Alert, Button, Card, Empty, Form, Input, InputNumber, Modal, Select, Space, Table, Tag, Typography } from 'antd';
import type { TableColumnsType } from 'antd';
import { fetchInventory, receiveStock } from '../entities/inventory/api';
import type { InventoryItem, ServerInventoryItem, StockReceipt } from '../entities/inventory/api';
import { getStockErrorMessage } from '../entities/inventory/stockErrors';
import { useLocalInventory } from '../entities/inventory/useLocalInventory';
import { demoInventoryPath, demoOrdersPath, showLocalOrdersInDev } from '../entities/order/localMode';
import { useDemoCatalog, useProducts } from '../entities/product/useProducts';
import { ApiError } from '../shared/api/client';
import { useSession } from '../shared/auth/session';
import { DemoCatalogStatus } from './DemoCatalogStatus';
import { InventoryMovements } from './InventoryMovements';
import { LocalStockReceiptForm } from './LocalStockReceiptForm';
import { UnauthorizedPage } from './UnauthorizedPage';

const LOW_STOCK_THRESHOLD = 5;
const PAGE_SIZE = 10;

const inventoryColumns = <T extends InventoryItem,>(): TableColumnsType<T> => [
  { title: 'SKU', dataIndex: 'sku' },
  { title: 'Название', dataIndex: 'name' },
  { title: 'Фактический остаток', dataIndex: 'on_hand', align: 'right' },
  { title: 'Зарезервировано', dataIndex: 'reserved', align: 'right' },
  {
    title: 'Доступно',
    dataIndex: 'available',
    align: 'right',
    render: (available: number) => {
      if (available <= 0) return <Tag color="red">{available} · Нет в наличии</Tag>;
      if (available <= LOW_STOCK_THRESHOLD) return <Tag color="gold">{available} · Низкий остаток</Tag>;
      return available;
    },
  },
];

function ReceiptForm({ inventoryKey }: { inventoryKey: readonly ['inventory', string | null] }) {
  const [form] = Form.useForm<StockReceipt>();
  const [draftReceipt, setDraftReceipt] = useState<StockReceipt>();
  const submitting = useRef(false);
  const client = useQueryClient();
  const catalog = useProducts(inventoryKey[1]);
  const products = catalog.isError ? [] : catalog.data ?? [];
  const receipt = useMutation({
    mutationFn: receiveStock,
    retry: false,
    onSuccess: async () => {
      form.resetFields();
      await Promise.all([
        client.invalidateQueries({ queryKey: inventoryKey, exact: true }),
        client.invalidateQueries({ queryKey: ['inventory-movements', inventoryKey[1]] }),
      ]);
    },
  });
  function submit({ sku, quantity }: StockReceipt) {
    if (submitting.current) return;
    setDraftReceipt(undefined);
    if (!products.some(product => product.sku === sku)) {
      form.setFields([{ name: 'sku', errors: ['Выберите товар из актуального каталога'] }]);
      return;
    }
    submitting.current = true;
    void receipt.mutateAsync({ sku, quantity })
      .catch(() => undefined)
      .finally(() => { submitting.current = false; });
  }

  return (
    <Card title="Ручная приёмка">
      {catalog.isError && <Alert showIcon type="error" title="Не удалось загрузить каталог товаров"
        action={<Button loading={catalog.isFetching} onClick={() => void catalog.refetch()}>Повторить</Button>} />}
      {receipt.isSuccess && <Alert type="success" showIcon title={`Товар принят на склад. Принято: ${receipt.data.received_quantity} шт.`} />}
      {receipt.isError && <Alert type="error" showIcon title={getReceiptErrorMessage(receipt.error)} />}
      <Form<StockReceipt>
        form={form}
        layout="vertical"
        disabled={receipt.isPending}
        onFinish={setDraftReceipt}
        style={{ maxWidth: 400 }}
      >
        <Form.Item name="sku" label="Товар из каталога" rules={[{ required: true, message: 'Выберите товар из каталога' }]}>
          <Select showSearch={{ optionFilterProp: 'label' }} placeholder="Название или SKU" loading={catalog.isPending}
            options={products.map(product => ({ value: product.sku, label: `${product.name} (${product.sku})` }))} />
        </Form.Item>
        <Form.Item name="quantity" label="Количество" rules={[
          { required: true, message: 'Введите количество' },
          { type: 'integer', min: 1, max: Number.MAX_SAFE_INTEGER, message: 'Введите положительное целое количество' },
        ]}>
          <InputNumber min={1} style={{ width: '100%' }} />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={receipt.isPending} disabled={!products.length}>Принять товар</Button>
      </Form>
      <Modal title="Подтвердить приёмку" open={Boolean(draftReceipt)} okText="Принять" cancelText="Отмена"
        onCancel={() => setDraftReceipt(undefined)} onOk={() => { if (draftReceipt) submit(draftReceipt); }}>
        {draftReceipt && <Typography.Text>{draftReceipt.sku} · {draftReceipt.quantity} шт.</Typography.Text>}
      </Modal>
    </Card>
  );
}

function getReceiptErrorMessage(error: unknown) {
  if (error instanceof ApiError) {
    switch (error.status) {
      case 401: return 'Сессия истекла. Войдите снова, чтобы принять товар.';
      case 403: return 'У вас нет прав на приёмку товара.';
      case 404: return error.detail === 'Product not found'
        ? 'Товар с таким SKU не найден. Обновите каталог и выберите товар снова.'
        : 'Сервер не нашёл маршрут приёмки. Проверьте версию Backend.';
      case 422: return 'Проверьте SKU и укажите положительное целое количество.';
    }
    const stockError = getStockErrorMessage(error.code);
    if (stockError) return stockError;
  }
  return 'Не удалось подтвердить приёмку. Проверьте остаток перед повторной отправкой.';
}

export function InventoryPage() {
  const { data: user, sessionKey } = useSession();
  const [movementItem, setMovementItem] = useState<ServerInventoryItem>();
  const inventoryKey = ['inventory', sessionKey] as const;
  const query = useQuery({
    queryKey: inventoryKey,
    queryFn: ({ signal }) => fetchInventory(signal),
    retry: false,
  });

  const status = query.error instanceof ApiError ? query.error.status : undefined;
  if (status === 403) return <UnauthorizedPage />;

  const missingInventoryApi = status === 404;
  const canReceive = !missingInventoryApi && query.data !== undefined &&
    (user?.role === 'ADMIN' || user?.role === 'WAREHOUSE');
  return (
    <Space orientation="vertical" size="large" style={{ width: '100%' }}>
      <Space wrap>
        <Typography.Title level={2} style={{ margin: 0 }}>Склад</Typography.Title>
        <Button loading={query.isFetching} onClick={() => void query.refetch()}>Обновить</Button>
        {showLocalOrdersInDev && <Link to={demoInventoryPath}>К тестовому складу</Link>}
      </Space>
      {query.isError && <Alert type={query.data ? 'warning' : 'error'} showIcon
        title={query.data ? 'Не удалось обновить остатки. Показаны последние загруженные данные.' : 'Не удалось загрузить остатки'}
        description={missingInventoryApi ? 'В запущенной версии Backend нет API склада. Обновите и пересоберите Backend, затем нажмите «Обновить».' : undefined} />}
      {(query.data || query.isPending) && <InventoryTable items={query.data ?? []} loading={query.isPending}
        onHistory={setMovementItem} />}
      {movementItem && <InventoryMovements key={movementItem.product_id} item={movementItem} sessionKey={sessionKey}
        onClose={() => setMovementItem(undefined)} />}
      {canReceive && <ReceiptForm inventoryKey={inventoryKey} />}
    </Space>
  );
}

export function DemoInventoryPage() {
  const catalog = useDemoCatalog();
  const { inventory, refresh } = useLocalInventory(catalog.products);
  return (
    <Space orientation="vertical" size="large" style={{ width: '100%' }}>
      <Space wrap>
        <Typography.Title level={2} style={{ margin: 0 }}>Склад</Typography.Title>
        <Link to={demoOrdersPath}>К тестовым заказам</Link>
        <Button onClick={() => { catalog.refresh(); refresh(); }}>Обновить</Button>
      </Space>
      <DemoCatalogStatus catalog={catalog} />
      {inventory === null && <Alert type="error" showIcon title="Не удалось прочитать тестовые остатки из хранилища браузера." />}
      {inventory && <InventoryTable items={inventory} />}
      {catalog.products && catalog.products.length > 0 && inventory && (
        <LocalStockReceiptForm products={catalog.products} getCurrentProducts={catalog.getCurrentProducts} onReceived={refresh} />
      )}
    </Space>
  );
}

function InventoryTable<T extends InventoryItem>({ items, loading = false, onHistory }: {
  items: T[]; loading?: boolean; onHistory?: (item: T) => void;
}) {
  const [search, setSearch] = useState('');
  const [availability, setAvailability] = useState<'available' | 'unavailable'>();
  const [page, setPage] = useState(1);
  const term = search.trim().toLowerCase();
  const filtered = items.filter(item =>
    (item.sku.toLowerCase().includes(term) || item.name.toLowerCase().includes(term)) &&
    (!availability || (item.available > 0) === (availability === 'available')),
  );
  const currentPage = Math.min(page, Math.max(1, Math.ceil(filtered.length / PAGE_SIZE)));
  const columns = inventoryColumns<T>();

  return (
    <Space orientation="vertical" size="large" style={{ width: '100%' }}>
      <Space wrap>
        <Input allowClear aria-label="Поиск по SKU или названию" placeholder="SKU или название"
          value={search} onChange={event => { setSearch(event.target.value); setPage(1); }} />
        <Select allowClear aria-label="Наличие" placeholder="Все остатки" style={{ minWidth: 170 }}
          value={availability} onChange={value => { setAvailability(value); setPage(1); }}
          options={[
            { value: 'available', label: 'В наличии' },
            { value: 'unavailable', label: 'Нет в наличии' },
          ]} />
        {(search || availability) && <Button onClick={() => { setSearch(''); setAvailability(undefined); setPage(1); }}>
          Сбросить фильтры
        </Button>}
      </Space>
      <Table<T>
        rowKey="sku"
        columns={onHistory ? [...columns, {
          title: 'Действия', key: 'history', render: (_, item) => <Button onClick={() => onHistory(item)}>История движений</Button>,
        }] : columns}
        dataSource={filtered}
        loading={loading}
        scroll={{ x: 700 }}
        pagination={{ current: currentPage, pageSize: PAGE_SIZE, showSizeChanger: false, onChange: setPage }}
        locale={{
          emptyText: !loading && (
            <Empty description={items.length ? 'Товары по заданным условиям не найдены' : 'Складских остатков пока нет'} />
          ),
        }}
      />
    </Space>
  );
}
