import { Alert, Button, Card, Descriptions, Space, Spin, Tag } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { fetchApi } from '../shared/api/client';

const systemSchema = z.object({ name: z.string(), version: z.string(), environment: z.string() });
const healthSchema = z.object({ status: z.literal('ok') });

export function SystemInfo() {
  const health = useQuery({
    queryKey: ['system-health'],
    queryFn: async ({ signal }) => healthSchema.parse(await fetchApi('/health', { signal })),
    retry: false,
  });
  const info = useQuery({
    queryKey: ['system-info'],
    queryFn: async ({ signal }) => systemSchema.parse(await fetchApi('/api/v1/system/info', { signal })),
    retry: false,
  });

  return (
    <Card title="О системе">
      <Space orientation="vertical" style={{ width: '100%' }}>
        <Descriptions column={1} items={[
          { key: 'state', label: 'Доступность API', children: health.isPending ? <Spin size="small" /> :
            <Tag color={health.isError ? 'error' : 'success'}>{health.isError ? 'Недоступен' : 'Доступен'}</Tag> },
          ...(info.data ? [
            { key: 'name', label: 'Сервис', children: info.data.name },
            { key: 'version', label: 'Версия Backend', children: info.data.version },
            { key: 'environment', label: 'Окружение', children: info.data.environment },
          ] : []),
        ]} />
        {info.isPending && <Spin size="small" aria-label="Загрузка сведений о системе" />}
        {info.isError && <Alert type="warning" showIcon title="Не удалось загрузить сведения о системе" />}
        <Button loading={health.isFetching || info.isFetching} onClick={() => {
          void Promise.all([health.refetch(), info.refetch()]);
        }}>Обновить</Button>
      </Space>
    </Card>
  );
}
