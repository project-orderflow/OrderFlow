import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Col, Descriptions, Empty, Result, Row, Space, Spin, Table, Tag, Typography } from 'antd';
import type { TableColumnsType } from 'antd';
import { Link, useLocation, useParams } from 'react-router-dom';
import { fetchOrderDetail, fetchOrderReservation } from '../entities/order/api';
import type { OrderDetail } from '../entities/order/api';
import { readBrowserOrders, toDemoOrderDetail } from '../entities/order/local';
import { demoOrdersPath, serverOrdersPath, useDemoOrders } from '../entities/order/localMode';
import { getStockErrorMessage } from '../entities/inventory/stockErrors';
import { ApiError } from '../shared/api/client';
import { useSession } from '../shared/auth/session';
import { UnauthorizedPage } from './UnauthorizedPage';
import { OrderPaymentPanel } from './OrderPaymentPanel';
import { OrderTimelineCard } from './OrderTimelineCard';

type OrderItem = OrderDetail['items'][number];

const amountFormat = new Intl.NumberFormat('ru-RU', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const orderDate = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'medium' });

const reservationLabels = {
  reserved: { text: 'Зарезервирован', color: 'success' },
  failed: { text: 'Не удалось зарезервировать', color: 'error' },
  released: { text: 'Резерв снят', color: 'default' },
  consumed: { text: 'Списан', color: 'default' },
  not_reserved: { text: 'Резерв не создавался', color: 'default' },
} satisfies Record<OrderDetail['reservation_status'], { text: string; color: string }>;

const itemColumns: TableColumnsType<OrderItem> = [
  { title: 'Название', dataIndex: 'name' },
  { title: 'SKU', dataIndex: 'sku', render: (sku: OrderItem['sku']) => sku || '—' },
  { title: 'Количество', dataIndex: 'quantity', align: 'right' },
  {
    title: 'Выделено заказу',
    dataIndex: 'reserved_quantity',
    align: 'right',
  },
  { title: 'Цена за единицу', dataIndex: 'unit_price', align: 'right', render: (value: number) => amountFormat.format(value) },
  { title: 'Сумма', dataIndex: 'total', align: 'right', render: (value: number) => amountFormat.format(value) },
];

const RESERVATION_REFRESH_INTERVAL_MS = 10_000;

function getOrderKey(sessionKey: string | null, orderId?: string) {
  return ['order', sessionKey, orderId] as const;
}

function OrderSummary({ order, paymentCard, reservationDetails, demo = false }: {
  order: OrderDetail; paymentCard?: ReactNode; reservationDetails?: ReactNode; demo?: boolean;
}) {
  const isWooCommerce = order.source.trim().toLowerCase() === 'woocommerce';
  const reservation = reservationLabels[order.reservation_status];
  const hasHistoricalReservation = order.reservation_status === 'released' || order.reservation_status === 'consumed';
  const amounts = [
    { label: 'Стоимость товаров', value: order.subtotal },
    { label: 'Доставка', value: order.shipping },
    { label: 'Скидка', value: order.discount },
    { label: 'Налог', value: order.tax },
  ];

  return (
    <Space orientation="vertical" size="large" style={{ width: '100%' }}>
      <Space wrap>
        <Typography.Title level={2} style={{ margin: 0 }}>Заказ № {order.number}</Typography.Title>
        <Tag>{order.status}</Tag>
      </Space>
      <Row gutter={[16, 16]}>
        <Col xs={24} md={12}>
          <Card title="Клиент">
            <Descriptions column={1} items={[
              { key: 'name', label: 'Имя', children: order.customer.name },
              { key: 'email', label: 'Email', children: order.customer.email || '—' },
              { key: 'phone', label: 'Телефон', children: order.customer.phone || '—' },
            ]} />
          </Card>
        </Col>
        <Col xs={24} md={12}>
          <Card title="Источник">
            <Descriptions column={1} items={[
              { key: 'source', label: 'Канал', children: isWooCommerce ? <Tag color="purple">WooCommerce</Tag> : order.source },
              { key: 'id', label: 'Внутренний ID', children: order.id },
              { key: 'date', label: 'Дата заказа', children: orderDate.format(new Date(order.created_at)) },
              { key: 'external-id', label: 'Внешний ID', children: order.external_id ?? '—' },
              ...(order.external_number != null
                ? [{ key: 'external-number', label: 'Внешний номер', children: order.external_number }]
                : []),
            ]} />
          </Card>
        </Col>
      </Row>
      <Card title="Позиции заказа">
        <Space orientation="vertical" style={{ width: '100%' }}>
          <Space wrap>
            <Typography.Text strong>Статус резерва</Typography.Text>
            <Tag color={reservation.color}>{reservation.text}</Tag>
          </Space>
          {hasHistoricalReservation && <Typography.Text type="secondary">В таблице показано количество, выделенное ранее.</Typography.Text>}
          {order.reservation_error !== null && (
            <Alert type="warning" showIcon title="Проблема с резервом" description={
              <Space orientation="vertical" size={4}>
                <Typography.Text>{getStockErrorMessage(order.reservation_error) ?? 'Сервер сообщил об ошибке резервирования.'}</Typography.Text>
                <Typography.Text code>{order.reservation_error}</Typography.Text>
              </Space>
            } />
          )}
          {reservationDetails}
          <Table<OrderItem>
            rowKey="id"
            columns={itemColumns}
            dataSource={order.items}
            pagination={false}
            scroll={{ x: 800 }}
            locale={{ emptyText: <Empty description="В заказе нет позиций" /> }}
          />
        </Space>
      </Card>
      {paymentCard}
      <Card title="Итоги">
        <Descriptions column={1} items={[
          ...amounts.flatMap(({ label, value }) => value == null ? [] : [
            { key: label, label, children: amountFormat.format(value) },
          ]),
          { key: 'total', label: 'Итого', children: <Typography.Text strong>{amountFormat.format(order.total)}</Typography.Text> },
        ]} />
      </Card>
      {!demo && <OrderTimelineCard events={order.events} />}
    </Space>
  );
}

export function OrderDetailPage() {
  const demo = useDemoOrders();
  return demo ? <DemoOrderDetailPage /> : <ServerOrderDetailPage />;
}

function OrdersBackLink({ demo = false }: { demo?: boolean }) {
  const { state } = useLocation();
  const search = new URLSearchParams(typeof state?.ordersSearch === 'string' ? state.ordersSearch : '');
  const destination = demo ? demoOrdersPath : serverOrdersPath;
  for (const [key, value] of new URLSearchParams(destination.split('?')[1])) search.set(key, value);
  return <Link to={{ pathname: destination.split('?')[0], search: search.toString() }}>К списку заказов</Link>;
}

function ReservationFailure({ id, sessionKey, code }: { id: string; sessionKey: string | null; code: string | null }) {
  const query = useQuery({
    queryKey: ['order-reservation', sessionKey, id, code],
    queryFn: ({ signal }) => fetchOrderReservation(id, signal),
    retry: false,
  });
  if (query.isPending) return <Spin size="small" aria-label="Загрузка подробностей резерва" />;
  if (query.isError) {
    const status = query.error instanceof ApiError ? query.error.status : undefined;
    return <Alert type="warning" showIcon
      title={status === 404 ? 'Подробности резерва недоступны' : status === 403 ? 'Нет доступа к подробностям резерва' : 'Не удалось загрузить подробности резерва'}
      action={status !== 404 && status !== 403 ? <Button loading={query.isFetching} onClick={() => void query.refetch()}>Повторить</Button> : undefined} />;
  }
  const details = query.data.failure_details ?? [];
  if (!details.length) return null;
  return (
    <ul style={{ margin: 0 }}>
      {details.map((item, index) => (
        <li key={index}>
          {item.name || item.sku || (item.order_item_id != null ? `Позиция № ${item.order_item_id}` : 'Позиция заказа')}
          {item.sku && item.name ? ` (${item.sku})` : ''}
          {item.requested != null ? ` · Требуется ${item.requested} шт.` : ''}
          {item.available != null ? ` · Доступно ${item.available} шт.` : ''}
          {item.quantity != null ? ` · Количество в заказе ${item.quantity}` : ''}
        </li>
      ))}
    </ul>
  );
}

function DemoOrderDetailPage() {
  const { id } = useParams();
  const [orders] = useState(readBrowserOrders);
  const backLink = <OrdersBackLink demo />;

  if (!orders) return <Result status="error" title="Не удалось прочитать тестовые заказы" extra={backLink} />;
  const order = orders.find(item => item.id === id);
  if (!order) return <Result status="404" title="Заказ не найден" extra={backLink} />;

  return (
    <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
      {backLink}
      <OrderSummary order={toDemoOrderDetail(order)} demo />
    </Space>
  );
}

function ServerOrderDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { sessionKey, data: user } = useSession();
  const query = useQuery({
    queryKey: getOrderKey(sessionKey, id),
    queryFn: ({ signal }) => fetchOrderDetail(id!, signal),
    enabled: Boolean(id),
    retry: false,
    refetchOnMount: 'always',
    refetchOnWindowFocus: ({ state }) => !hasTerminalOrderError(state.error),
    refetchInterval: ({ state }) => {
      if (hasTerminalOrderError(state.error)) return false;
      return state.data?.reservation_status === 'reserved' ? RESERVATION_REFRESH_INTERVAL_MS : false;
    },
  });
  const { refetch } = query;
  useEffect(() => {
    function refreshRestoredPage(event: PageTransitionEvent) {
      if (event.persisted) void refetch({ cancelRefetch: false });
    }

    window.addEventListener('pageshow', refreshRestoredPage);
    return () => window.removeEventListener('pageshow', refreshRestoredPage);
  }, [refetch]);

  const status = query.error instanceof ApiError ? query.error.status : undefined;
  const stockError = query.error instanceof ApiError ? getStockErrorMessage(query.error.code) : undefined;

  if (status === 403) return <UnauthorizedPage />;

  const backLink = <OrdersBackLink />;
  if (!id || status === 404) return <Result status="404" title="Заказ не найден" extra={backLink} />;

  const order = query.data;
  return (
    <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
      {backLink}
      {query.isError && (
        <Alert
          type={order ? 'warning' : 'error'}
          showIcon
          title={stockError ? 'Проблема с остатками' : order ? 'Не удалось обновить заказ' : 'Не удалось загрузить заказ'}
          description={stockError}
          action={<Button loading={query.isFetching} onClick={() => void query.refetch()}>Повторить</Button>}
        />
      )}
      {query.isPending && (
        <Spin tip="Загрузка заказа"><div style={{ minHeight: 160 }} /></Spin>
      )}
      {order && (
        <OrderSummary order={order} reservationDetails={order.reservation_status === 'failed' &&
          <ReservationFailure id={id} sessionKey={sessionKey} code={order.reservation_error} />} paymentCard={
          user && <OrderPaymentPanel key={`${sessionKey}:${id}`} order={order} accountId={user.id}
            role={user.role} sessionKey={sessionKey} orderUnavailable={query.isError} />
        } />
      )}
    </Space>
  );
}

function hasTerminalOrderError(error: unknown) {
  return error instanceof ApiError && (error.status === 403 || error.status === 404);
}
