import { Alert, Space } from 'antd';
import type { ReactNode } from 'react';
import { Link, Navigate, Outlet, useParams, useSearchParams } from 'react-router-dom';
import { demoOrdersPath, demoOrdersSearch, isOfflineOrdersMode, serverInventoryPath, serverOrdersPath, showLocalOrdersInDev, useDemoOrders } from '../../../entities/order/localMode';
import { DemoInventoryPage, InventoryPage } from '../../../pages/InventoryPage';
import { LocalOrderCreatePage } from '../../../pages/LocalOrdersPage';
import { OrderDetailPage } from '../../../pages/OrderDetailPage';
import { MainLayout } from '../../../widgets/layout/ui/MainLayout';
import { RequireAuth } from './RequireAuth';

export function OrdersLayout() {
  const demo = useDemoOrders();
  if (!demo) return <RequireAuth><MainLayout /></RequireAuth>;

  return <DemoLayout serverPath={serverOrdersPath} serverLabel="К серверным заказам"><Outlet /></DemoLayout>;
}

export function InventoryLayout() {
  const [params] = useSearchParams();
  const demo = isOfflineOrdersMode || (showLocalOrdersInDev && params.get('mode') !== 'api');
  if (!demo) return <RequireAuth><MainLayout><InventoryPage /></MainLayout></RequireAuth>;

  return <DemoLayout serverPath={serverInventoryPath} serverLabel="К серверному складу"><DemoInventoryPage /></DemoLayout>;
}

function DemoLayout({ children, serverPath, serverLabel }: { children: ReactNode; serverPath: string; serverLabel: string }) {
  const content = (
    <Space orientation="vertical" size="large" style={{ width: '100%' }}>
      <Alert type="info" showIcon title="Тестовый режим без БД"
        description="Тестовые остатки и заказы сохраняются в этом браузере."
        action={showLocalOrdersInDev && <Link to={serverPath}>{serverLabel}</Link>} />
      {children}
    </Space>
  );
  return showLocalOrdersInDev
    ? <MainLayout showAccount={false}>{content}</MainLayout>
    : <main style={{ maxWidth: 1200, margin: '0 auto', padding: 24 }}>{content}</main>;
}

export function OrderCreateRoute() {
  const demo = useDemoOrders();
  return demo ? <LocalOrderCreatePage /> : <OrderDetailPage />;
}

export function LegacyLocalOrders() {
  const { id } = useParams();
  const path = id ? `/orders/${encodeURIComponent(id)}${demoOrdersSearch}` : demoOrdersPath;
  return <Navigate to={path} replace />;
}
