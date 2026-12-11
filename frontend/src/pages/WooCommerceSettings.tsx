import { useState } from 'react';
import { Alert, Button, Card, Flex, Form, Input, Modal, Select, Skeleton, Typography } from 'antd';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, fetchApi } from '../shared/api/client';
import { getSessionKey } from '../shared/auth/token';

const connectionEndpoint = '/integrations/woocommerce/connection';
const syncEndpoint = '/integrations/woocommerce/sync/products';
const fullSyncEndpoint = '/integrations/woocommerce/sync/products/full';

interface StoreConnection {
  base_url: string | null;
  allowed_urls: string[];
}

interface StoreCredentials {
  base_url: string;
  consumer_key: string;
  consumer_secret: string;
}

interface SyncResult {
  created: number;
  updated: number;
  skipped: number;
  removed: number;
}

function storeLabel(url: string) {
  return url === 'http://wordpress' ? 'Локальный WooCommerce (http://localhost:8080)' : url;
}
const syncTime = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'short' });

function syncError(error: unknown, connecting: boolean, replacing: boolean) {
  if (error instanceof ApiError) {
    switch (error.status) {
      case 400: return 'Проверьте адрес магазина и формат ключей WooCommerce.';
      case 403: return 'Управлять подключением может администратор OrderFlow.';
      case 409: return replacing
        ? 'Подключение изменилось или товары конфликтуют с каталогом. Проверьте настройки и повторите попытку.'
        : 'Товары магазина конфликтуют с текущим каталогом.';
      case 502: return 'WooCommerce не ответил или отклонил запрос. Проверьте магазин и ключи с правом чтения.';
      case 503: return 'Настройки подключения недоступны. Подключите магазин заново.';
    }
  }
  return connecting ? 'Не удалось подключить магазин.' : 'Не удалось синхронизировать товары.';
}

export function WooCommerceSettings({ sessionKey }: { sessionKey: string }) {
  const queryClient = useQueryClient();
  const queryKey = ['woocommerce-connection', sessionKey];
  const connection = useQuery({
    queryKey,
    queryFn: ({ signal }) => fetchApi<StoreConnection>(connectionEndpoint, { signal }),
    retry: false,
  });
  const [open, setOpen] = useState(false);
  const [fullSyncStore, setFullSyncStore] = useState<string>();
  const [working, setWorking] = useState<'connect' | 'sync' | 'full'>();
  const [error, setError] = useState('');
  const [result, setResult] = useState<SyncResult>();
  const [lastSync, setLastSync] = useState<number>();

  async function sync(credentials?: StoreCredentials, replaceUrl?: string) {
    if (getSessionKey() !== sessionKey || working) return;
    setWorking(credentials ? 'connect' : replaceUrl ? 'full' : 'sync');
    setError('');
    setResult(undefined);

    try {
      const synced = credentials
        ? await fetchApi<SyncResult>(connectionEndpoint, {
          method: 'POST',
          body: JSON.stringify({
            ...credentials,
            consumer_key: credentials.consumer_key.trim(),
            consumer_secret: credentials.consumer_secret.trim(),
          }),
        })
        : replaceUrl
          ? await fetchApi<SyncResult>(fullSyncEndpoint, {
            method: 'POST',
            body: JSON.stringify({ base_url: replaceUrl }),
          })
          : await fetchApi<SyncResult>(syncEndpoint, { method: 'POST' });
      if (getSessionKey() !== sessionKey) return;
      setOpen(false);
      setFullSyncStore(undefined);
      setResult(synced);
      setLastSync(Date.now());
      await Promise.all([
        queryClient.invalidateQueries({ queryKey }),
        queryClient.invalidateQueries({ queryKey: ['products'] }),
        queryClient.invalidateQueries({ queryKey: ['product'] }),
      ]);
    } catch (cause) {
      setError(syncError(cause, !!credentials, !!replaceUrl));
    } finally {
      setWorking(undefined);
    }
  }

  if (connection.isPending) {
    return <Card title="WooCommerce"><Skeleton active paragraph={{ rows: 1 }} /></Card>;
  }
  if (connection.isError) {
    return (
      <Card title="WooCommerce">
        <Alert type="error" showIcon title="Не удалось загрузить настройки подключения."
          action={<Button onClick={() => void connection.refetch()} loading={connection.isFetching}>Повторить</Button>} />
      </Card>
    );
  }

  const { base_url: baseUrl, allowed_urls: urls } = connection.data;
  const connectLabel = baseUrl ? 'Изменить подключение' : 'Добавить магазин';

  function openForm() {
    setError('');
    setOpen(true);
  }

  function closeForm() {
    setError('');
    setOpen(false);
  }

  return (
    <Card title="WooCommerce">
      <Flex vertical gap={16}>
        <Typography.Text>{baseUrl ? storeLabel(baseUrl) : 'Магазин ещё не подключён.'}</Typography.Text>
        {lastSync && <Typography.Text type="secondary">Последняя синхронизация на этой странице {syncTime.format(lastSync)}</Typography.Text>}
        {urls.length === 0 && <Alert type="info" showIcon title="Укажите адрес магазина в WOOCOMMERCE_BASE_URL." />}
        {!open && !fullSyncStore && error && <Alert type="error" showIcon title={error} />}
        {result && (
          <Alert type="success" showIcon title="Товары синхронизированы"
            description={`Добавлено ${result.created}, обновлено ${result.updated}, удалено ${result.removed ?? 0}, пропущено ${result.skipped}.`} />
        )}
        <Flex gap={8} wrap>
          {baseUrl && <>
            <Button type="primary" loading={working === 'sync'} disabled={!!working || open || !!fullSyncStore}
              onClick={() => void sync()}>Синхронизировать товары</Button>
            <Button danger disabled={!!working || open || !!fullSyncStore} onClick={() => {
              setError('');
              setFullSyncStore(baseUrl);
            }}>Полная синхронизация</Button>
          </>}
          <Button type={baseUrl ? 'default' : 'primary'} onClick={openForm} disabled={!urls.length || !!working || !!fullSyncStore}>{connectLabel}</Button>
        </Flex>
      </Flex>
      <Modal title="Заменить каталог OrderFlow?" open={!!fullSyncStore} okText="Заменить каталог" cancelText="Отмена"
        okButtonProps={{ danger: true }} confirmLoading={working === 'full'} cancelButtonProps={{ disabled: !!working }}
        closable={!working} keyboard={!working} mask={{ closable: !working }}
        onOk={() => void sync(undefined, fullSyncStore)} onCancel={() => {
          setError('');
          setFullSyncStore(undefined);
        }}>
        <Typography.Paragraph>
          В OrderFlow останутся только товары магазина {fullSyncStore ? storeLabel(fullSyncStore) : ''}.
          Товары, созданные вручную, и позиции из других магазинов будут удалены. Если магазин пуст, каталог будет очищен.
        </Typography.Paragraph>
        {error && <Alert type="error" showIcon title={error} />}
      </Modal>
      <Modal open={open} title={connectLabel} onCancel={closeForm} footer={null}
        destroyOnHidden closable={!working} keyboard={!working} mask={{ closable: !working }}>
        <Flex vertical gap={16}>
          <Typography.Text type="secondary">В WooCommerce откройте «Настройки → Дополнительно → REST API» и создайте ключ с правом чтения.</Typography.Text>
          {error && <Alert type="error" showIcon title={error} />}
          <Form<StoreCredentials> layout="vertical" initialValues={{ base_url: baseUrl ?? urls[0] }}
            onFinish={(values) => void sync(values)} disabled={!!working} clearOnDestroy>
            <Form.Item label="Адрес магазина" name="base_url" rules={[{ required: true, message: 'Выберите магазин' }]}>
              <Select options={urls.map((url) => ({ value: url, label: storeLabel(url) }))} />
            </Form.Item>
            <Form.Item label="Consumer key" name="consumer_key" rules={[
              { required: true, message: 'Введите ключ WooCommerce' },
              { pattern: /^\s*ck_[0-9a-fA-F]{40}\s*$/, message: 'Введите ключ, который начинается с ck_' },
            ]}>
              <Input.Password autoComplete="off" spellCheck={false} />
            </Form.Item>
            <Form.Item label="Consumer secret" name="consumer_secret" rules={[
              { required: true, message: 'Введите секрет WooCommerce' },
              { pattern: /^\s*cs_[0-9a-fA-F]{40}\s*$/, message: 'Введите секрет, который начинается с cs_' },
            ]}>
              <Input.Password autoComplete="off" spellCheck={false} />
            </Form.Item>
            <Flex justify="end" gap={8}>
              <Button onClick={closeForm}>Отмена</Button>
              <Button type="primary" htmlType="submit" loading={working === 'connect'}>Подключить и импортировать</Button>
            </Flex>
          </Form>
        </Flex>
      </Modal>
    </Card>
  );
}
