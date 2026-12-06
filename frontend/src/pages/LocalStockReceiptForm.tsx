import { useRef, useState } from 'react';
import { Alert, Button, Card, Form, InputNumber, Select } from 'antd';
import { LocalStockError, receiveLocalStock, withLocalStockLock } from '../entities/inventory/local';
import type { LocalReceipt } from '../entities/inventory/local';
import type { Product } from '../entities/product/model';

interface Props {
  products: Product[];
  getCurrentProducts: () => Product[];
  onReceived: () => void;
}

export function LocalStockReceiptForm({ products, getCurrentProducts, onReceived }: Props) {
  const [form] = Form.useForm<LocalReceipt>();
  const submitting = useRef(false);
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState<{ type: 'success' | 'error'; title: string }>();

  async function submit(receipt: LocalReceipt) {
    if (submitting.current) return;
    submitting.current = true;
    setPending(true);
    setNotice(undefined);

    try {
      await withLocalStockLock(() => receiveLocalStock(window.localStorage, receipt, getCurrentProducts()));
      form.resetFields();
      onReceived();
      setNotice({ type: 'success', title: 'Товар принят на тестовый склад' });
    } catch (error) {
      onReceived();
      setNotice({ type: 'error', title: error instanceof LocalStockError ? error.message : 'Не удалось сохранить приёмку в браузере.' });
    } finally {
      submitting.current = false;
      setPending(false);
    }
  }

  return (
    <Card title="Тестовая приёмка">
      {notice && <Alert showIcon type={notice.type} title={notice.title} style={{ marginBottom: 16 }} />}
      <Form<LocalReceipt> form={form} layout="vertical" disabled={pending} onFinish={submit}
        initialValues={{ quantity: 1 }} style={{ maxWidth: 420 }}>
        <Form.Item name="sku" label="Товар из каталога" rules={[{ required: true, message: 'Выберите товар из каталога' }]}>
          <Select showSearch={{ optionFilterProp: 'label' }} placeholder="Название или SKU"
            options={products.map(item => ({ value: item.sku, label: `${item.name} (${item.sku})` }))} />
        </Form.Item>
        <Form.Item name="quantity" label="Количество" rules={[
          { type: 'integer', required: true, min: 1, max: Number.MAX_SAFE_INTEGER, message: 'Введите положительное целое количество' },
        ]}><InputNumber min={1} style={{ width: '100%' }} /></Form.Item>
        <Button type="primary" htmlType="submit" loading={pending} disabled={!products.length}>Принять товар</Button>
      </Form>
    </Card>
  );
}
