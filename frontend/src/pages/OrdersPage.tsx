import { useState } from 'react';
import type { ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Alert, Button, Empty, Input, Select, Space, Table, Tag, Typography } from 'antd';
import type { TableColumnsType } from 'antd';
import { fetchOrders } from '../entities/order/api';
import { readBrowserOrders, toDemoOrderRow } from '../entities/order/local';
import { demoInventoryPath, demoOrderCreatePath, demoOrdersPath, demoOrdersSearch, showLocalOrdersInDev, useDemoOrders } from '../entities/order/localMode';
import type { Order } from '../entities/order/api';
import { ApiError } from '../shared/api/client';
import { useSession } from '../shared/auth/session';
import { LocalOrdersTransfer } from './LocalOrdersPage';
import { UnauthorizedPage } from './UnauthorizedPage';

const ORDERS_REFRESH_INTERVAL_MS = 10_000;
const PAGE_SIZE = 10;

const amountFormat = new Intl.NumberFormat('ru-RU', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const dateFormat = new Intl.DateTimeFormat('ru-RU');
const calendarDateFormat = new Intl.DateTimeFormat('ru-RU', { timeZone: 'UTC' });
const updateTimeFormat = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'medium' });

const orderColumns = (search: string, ordersSearch: string): TableColumnsType<Order> => [
  { title: 'Номер', dataIndex: 'number', render: (number: Order['number'], order) => (
    <Space orientation="vertical" size={0}>
      <Link to={`/orders/${encodeURIComponent(order.id)}${search}`} state={{ ordersSearch }}>{number}</Link>
      {order.external_number != null && String(order.external_number) !== String(number) && (
        <Typography.Text type="secondary">Внешний № {order.external_number}</Typography.Text>
      )}
    </Space>
  ) },
  { title: 'Источник', dataIndex: 'source' },
  { title: 'Клиент', dataIndex: 'customer' },
  { title: 'Сумма', dataIndex: 'total', align: 'right', render: (total: number) => amountFormat.format(total) },
  { title: 'Статус', dataIndex: 'status', render: (status: string) => <Tag>{status}</Tag> },
  { title: 'Дата', dataIndex: 'created_at', render: (date: string) => (
    (date.includes('T') ? dateFormat : calendarDateFormat).format(new Date(date))
  ) },
];

function filterOptions(orders: Order[], field: 'status' | 'source') {
  return [...new Set(orders.map(order => order[field]))]
    .sort((a, b) => a.localeCompare(b, 'ru'))
    .map(value => ({ label: value, value }));
}

export function OrdersPage() {
  const demo = useDemoOrders();
  return demo ? <DemoOrdersPage /> : <ServerOrdersPage />;
}

function DemoOrdersPage() {
  const navigate = useNavigate();
  const [orders, setOrders] = useState(readBrowserOrders);

  return (
    <OrdersList
      orders={orders?.map(toDemoOrderRow)}
      linkSearch={demoOrdersSearch}
      actions={orders && (
        <>
          <Button type="primary" onClick={() => navigate(demoOrderCreatePath)}>Добавить тестовый заказ</Button>
          <Link to={demoInventoryPath}>К тестовому складу</Link>
          <LocalOrdersTransfer hasOrders={orders.length > 0} onImport={setOrders} />
        </>
      )}
      notice={!orders && <Alert type="error" showIcon title="Не удалось прочитать тестовые заказы из хранилища браузера." />}
    />
  );
}

function ServerOrdersPage() {
  const { sessionKey } = useSession();
  const query = useQuery({
    queryKey: ['orders', sessionKey],
    queryFn: ({ signal }) => fetchOrders(signal),
    refetchInterval: ({ state }) =>
      state.error instanceof ApiError && state.error.status === 403
        ? false
        : ORDERS_REFRESH_INTERVAL_MS,
    refetchOnWindowFocus: ({ state }) =>
      !(state.error instanceof ApiError && state.error.status === 403),
    retry: false,
  });

  if (query.error instanceof ApiError && query.error.status === 403) return <UnauthorizedPage />;

  const missingOrdersApi = query.error instanceof ApiError && query.error.status === 404;

  return (
    <OrdersList
      orders={query.data}
      loading={query.isPending && query.isFetching}
      actions={
        <>
          <Button loading={query.isFetching} onClick={() => void query.refetch()}>Обновить заказы</Button>
          {query.dataUpdatedAt > 0 && <Typography.Text type="secondary">
            Последняя загрузка {updateTimeFormat.format(query.dataUpdatedAt)}
          </Typography.Text>}
          {showLocalOrdersInDev && <Link to={demoOrdersPath}>Проверить заказы без БД</Link>}
        </>
      }
      notice={query.isError && (
        <Alert
          type={query.data ? 'warning' : 'error'}
          showIcon
          title={query.data
            ? 'Не удалось обновить заказы. Показан последний загруженный список.'
            : 'Не удалось загрузить заказы'}
          description={missingOrdersApi ? 'В запущенной версии backend нет API заказов.' : undefined}
        />
      )}
    />
  );
}

interface OrdersListProps {
  orders?: Order[];
  loading?: boolean;
  actions?: ReactNode;
  notice?: ReactNode;
  linkSearch?: string;
}

function OrdersList({ orders, loading, actions, notice, linkSearch = '' }: OrdersListProps) {
  const [params, setParams] = useSearchParams();
  const externalNumber = params.get('external') ?? '';
  const status = params.get('status') ?? undefined;
  const source = params.get('source') ?? undefined;
  const requestedPage = Number(params.get('page'));
  const page = Number.isSafeInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1;
  const allOrders = orders ?? [];
  const search = externalNumber.trim().toLowerCase();
  const filteredOrders = allOrders.filter(order =>
    (!search || String(order.external_number ?? '').toLowerCase().includes(search)) &&
    (!status || order.status === status) &&
    (!source || order.source === source),
  );
  const hasFilters = Boolean(search || status || source);
  const currentPage = Math.min(page, Math.max(1, Math.ceil(filteredOrders.length / PAGE_SIZE)));

  function resetFilters() {
    setParams(previous => {
      const next = new URLSearchParams(previous);
      for (const key of ['external', 'status', 'source', 'page']) next.delete(key);
      return next;
    }, { replace: true });
  }

  function updateFilter(key: string, value?: string) {
    setParams(previous => {
      const next = new URLSearchParams(previous);
      next.delete('page');
      if (value) next.set(key, value);
      else next.delete(key);
      return next;
    }, { replace: true });
  }

  return (
    <Space orientation="vertical" size="large" style={{ width: '100%' }}>
      <Space wrap>
        <Typography.Title level={2} style={{ margin: 0 }}>Заказы</Typography.Title>
        {orders && <Typography.Text type="secondary">Найдено заказов: {filteredOrders.length}</Typography.Text>}
        {actions}
      </Space>
      <Space wrap>
        <Input
          allowClear
          aria-label="Поиск по внешнему номеру"
          placeholder="Внешний номер"
          value={externalNumber}
          onChange={event => updateFilter('external', event.target.value)}
        />
        <Select
          allowClear
          aria-label="Статус заказа"
          placeholder="Все статусы"
          style={{ minWidth: 150 }}
          value={status}
          options={filterOptions(allOrders, 'status')}
          onChange={value => updateFilter('status', value)}
        />
        <Select
          allowClear
          aria-label="Источник заказа"
          placeholder="Все источники"
          style={{ minWidth: 150 }}
          value={source}
          options={filterOptions(allOrders, 'source')}
          onChange={value => updateFilter('source', value)}
        />
        {hasFilters && <Button onClick={resetFilters}>Сбросить фильтры</Button>}
      </Space>
      {notice}
      {(orders || loading) && (
        <Table<Order>
          rowKey="id"
          columns={orderColumns(linkSearch, params.toString())}
          dataSource={filteredOrders}
          loading={loading}
          scroll={{ x: 760 }}
          pagination={{ current: currentPage, pageSize: PAGE_SIZE, showSizeChanger: false, onChange: nextPage => {
            setParams(previous => {
              const next = new URLSearchParams(previous);
              if (nextPage > 1) next.set('page', String(nextPage));
              else next.delete('page');
              return next;
            }, { replace: true });
          } }}
          locale={{
            emptyText: !orders ? null : (
              <Empty description={orders.length === 0 ? 'Заказов пока нет' : 'Заказы по заданным условиям не найдены'}>
                {orders.length > 0 && hasFilters && <Button onClick={resetFilters}>Сбросить фильтры</Button>}
              </Empty>
            ),
          }}
        />
      )}
    </Space>
  );
}
