import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Drawer, Empty, Table } from 'antd';
import { Link } from 'react-router-dom';
import { fetchInventoryMovements, INVENTORY_MOVEMENTS_PAGE_SIZE } from '../entities/inventory/api';
import type { InventoryMovement, ServerInventoryItem } from '../entities/inventory/api';
import { ApiError } from '../shared/api/client';

const movementLabels: Record<InventoryMovement['movement_type'], string> = {
  RECEIVE: 'Приёмка',
  RESERVE: 'Резервирование',
  RELEASE: 'Снятие резерва',
  PICK: 'Списание под заказ',
  RETURN: 'Возврат',
  RESTOCK: 'Возврат в остаток',
  WRITE_OFF: 'Списание',
};
const dateFormat = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' });

export function InventoryMovements({ item, sessionKey, onClose }: {
  item: ServerInventoryItem;
  sessionKey: string | null;
  onClose: () => void;
}) {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ['inventory-movements', sessionKey, item.product_id, page],
    queryFn: ({ signal }) => fetchInventoryMovements(item.product_id, page, signal),
    retry: false,
  });
  const status = query.error instanceof ApiError ? query.error.status : undefined;

  return (
    <Drawer open onClose={onClose} title={`История движений · ${item.sku}`} size="large">
      {query.isError ? <Alert type="error" showIcon
        title={status === 403 ? 'Нет доступа к истории движений' : status === 404 ? 'Товар не найден' : 'Не удалось загрузить историю движений'}
        action={status !== 403 && status !== 404 ? <Button loading={query.isFetching} onClick={() => void query.refetch()}>Повторить</Button> : undefined} /> : (
        <Table<InventoryMovement> rowKey="id" dataSource={query.data?.items} loading={query.isFetching}
          locale={{ emptyText: <Empty description="Движений пока нет" /> }}
          pagination={{ current: page, pageSize: INVENTORY_MOVEMENTS_PAGE_SIZE, total: query.data?.total, onChange: setPage, showSizeChanger: false }}
          columns={[
            { title: 'Время', dataIndex: 'created_at', render: (value: string) => dateFormat.format(new Date(value)) },
            { title: 'Операция', dataIndex: 'movement_type', render: (value: InventoryMovement['movement_type']) => movementLabels[value] },
            { title: 'Количество', dataIndex: 'quantity', align: 'right' },
            { title: 'Заказ', dataIndex: 'order_id', render: (value: string | null) => value
              ? <Link to={`/orders/${encodeURIComponent(value)}`} onClick={onClose}>Открыть заказ</Link>
              : '—' },
          ]} />
      )}
    </Drawer>
  );
}
