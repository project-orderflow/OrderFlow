import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Alert, Button, Card, Empty, Form, Input, InputNumber, Select, Space, Table, Tag, Typography } from 'antd';
import type { TableColumnsType } from 'antd';
import { fetchInventory, receiveStock } from '../entities/inventory/api';
import type { InventoryItem, StockReceipt } from '../entities/inventory/api';
import { getStockErrorMessage } from '../entities/inventory/stockErrors';
import { useLocalInventory } from '../entities/inventory/useLocalInventory';
import { demoInventoryPath, demoOrdersPath, showLocalOrdersInDev } from '../entities/order/localMode';
import { useDemoCatalog, useProducts } from '../entities/product/useProducts';
import { ApiError } from '../shared/api/client';
import { useSession } from '../shared/auth/session';
import { DemoCatalogStatus } from './DemoCatalogStatus';
import { LocalStockReceiptForm } from './LocalStockReceiptForm';
import { UnauthorizedPage } from './UnauthorizedPage';

const LOW_STOCK_THRESHOLD = 5;
const PAGE_SIZE = 10;

const columns: TableColumnsType<InventoryItem> = [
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
  const client = useQueryClient();
  const catalog = useProducts(inventoryKey[1]);
  const products = catalog.isError ? [] : catalog.data ?? [];
  const receipt = useMutation({
    mutationFn: receiveStock,
    retry: false,
    onSuccess: async () => {
      form.resetFields();
      await client.invalidateQueries({ queryKey: inventoryKey });
    },
  });
  const error = receipt.error instanceof ApiError ? receipt.error : undefined;
  const errorMessage = error?.status === 403
    ? 'У вас нет прав на приёмку товара.'
    : error?.status === 404
      ? 'Товар с таким SKU не найден.'
      : getStockErrorMessage(error?.code) ?? 'Не удалось подтвердить приёмку. Проверьте остаток перед повторной отправкой.';

  return (
    <Card title="Ручная приёмка">
      {catalog.isError && <Alert showIcon type="error" title="Не удалось загрузить каталог товаров"
        action={<Button loading={catalog.isFetching} onClick={() => void catalog.refetch()}>Повторить</Button>} />}
      {receipt.isSuccess && <Alert type="success" showIcon title="Товар принят на склад" />}
      {receipt.isError && <Alert type="error" showIcon title={errorMessage} />}
      <Form<StockReceipt>
        form={form}
        layout="vertical"
        disabled={receipt.isPending}
        onFinish={({ sku, quantity }) => {
          if (!receipt.isPending && products.some(product => product.sku === sku)) receipt.mutate({ sku, quantity });
        }}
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
    </Card>
  );
}

export function InventoryPage() {
  const { data: user, sessionKey } = useSession();
  const inventoryKey = ['inventory', sessionKey] as const;
  const query = useQuery({
    queryKey: inventoryKey,
    queryFn: ({ signal }) => fetchInventory(signal),
    retry: false,
  });

  if (query.error instanceof ApiError && query.error.status === 403) return <UnauthorizedPage />;

  const canReceive = user?.permissions
    ? user.permissions.includes('inventory:receive')
    : (user?.roles ?? [user?.role]).some(role => role === 'admin' || role === 'manager' || role === 'operator');
  return (
    <Space orientation="vertical" size="large" style={{ width: '100%' }}>
      <Space wrap>
        <Typography.Title level={2} style={{ margin: 0 }}>Склад</Typography.Title>
        {showLocalOrdersInDev && <Link to={demoInventoryPath}>К тестовому складу</Link>}
      </Space>
      {query.isError ? (
        <Alert type="error" showIcon title="Не удалось загрузить остатки"
          action={<Button loading={query.isFetching} onClick={() => void query.refetch()}>Повторить</Button>} />
      ) : <InventoryTable items={query.data ?? []} loading={query.isPending} />}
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

function InventoryTable({ items, loading = false }: { items: InventoryItem[]; loading?: boolean }) {
  const [search, setSearch] = useState('');
  const [availability, setAvailability] = useState<'available' | 'unavailable'>();
  const [page, setPage] = useState(1);
  const term = search.trim().toLowerCase();
  const filtered = items.filter(item =>
    (item.sku.toLowerCase().includes(term) || item.name.toLowerCase().includes(term)) &&
    (!availability || (item.available > 0) === (availability === 'available')),
  );
  const currentPage = Math.min(page, Math.max(1, Math.ceil(filtered.length / PAGE_SIZE)));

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
      </Space>
      <Table<InventoryItem>
        rowKey="sku"
        columns={columns}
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
