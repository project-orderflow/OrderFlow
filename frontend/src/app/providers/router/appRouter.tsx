import { Button, Result } from 'antd';
import { createBrowserRouter, Link, Navigate } from 'react-router-dom';
import type { RouteObject } from 'react-router-dom';
import { LoginPage } from '../../../pages/LoginPage';
import { RegisterPage } from '../../../pages/RegisterPage';
import { UnauthorizedPage } from '../../../pages/UnauthorizedPage';
import { RequireAuth } from './RequireAuth';
import { ProductsPage } from '../../../pages/ProductsPage';
import { ProductFormPage } from '../../../pages/ProductFormPage';
import { MainLayout } from '../../../widgets/layout/ui/MainLayout';
import { DashboardPage } from '../../../pages/DashboardPage';
import { OrdersPage } from '../../../pages/OrdersPage';
import { OrderDetailPage } from '../../../pages/OrderDetailPage';
import { FulfillmentQueuePage } from '../../../pages/FulfillmentQueuePage';
import { ProblemsPage } from '../../../pages/ProblemsPage';
import { SettingsPage } from '../../../pages/SettingsPage';
import { isOfflineOrdersMode, showLocalOrdersInDev } from '../../../entities/order/localMode';
import { InventoryLayout, LegacyLocalOrders, OrderCreateRoute, OrdersLayout } from './DemoLayouts';

const ordersRoute: RouteObject = {
  path: '/orders',
  element: <OrdersLayout />,
  children: [
    { index: true, element: <OrdersPage /> },
    { path: ':id', element: <OrderDetailPage /> },
    ...(isOfflineOrdersMode || showLocalOrdersInDev ? [{ path: 'new', element: <OrderCreateRoute /> }] : []),
  ],
};
const inventoryRoute: RouteObject = { path: '/inventory', element: <InventoryLayout /> };

export const appRouter = createBrowserRouter(isOfflineOrdersMode ? [
  ordersRoute,
  inventoryRoute,
  { path: '*', element: <Navigate to="/orders" replace /> },
] : [
  { path: '/login', element: <LoginPage /> },
  { path: '/register', element: <RegisterPage /> },
  { path: '/unauthorized', element: <UnauthorizedPage /> },
  ordersRoute,
  inventoryRoute,
  ...(showLocalOrdersInDev ? [{ path: '/local/orders/:id?', element: <LegacyLocalOrders /> }] : []),
  { element: <RequireAuth />, children: [
  {
    path: '/',
    element: <MainLayout />,
    children: [
      { path: '/products', element: <ProductsPage /> },
      { path: '/products/new', element: <ProductFormPage /> },
      { path: '/products/:id/edit', element: <ProductFormPage /> },
      { path: '/dashboard', element: <Navigate to="/" replace /> },
      { path: '/', element: <DashboardPage /> },
      { path: '/picking', element: <FulfillmentQueuePage key="picking" stage="picking" /> },
      { path: '/packing', element: <FulfillmentQueuePage key="packing" stage="packing" /> },
      { path: '/problems', element: <ProblemsPage /> },
      { path: '/settings', element: <SettingsPage /> },
    ],
  },
  ] },
  { path: '*', element: <Result status="404" title="Страница не найдена"
    extra={<Link to="/"><Button type="primary">На главную</Button></Link>} /> },
]);
