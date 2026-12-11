import type { ReactNode } from 'react';
import { Alert, Button, Spin } from 'antd';
import { Link, Navigate, Outlet, useLocation } from 'react-router-dom';
import { demoOrdersPath, showLocalOrdersInDev } from '../../../entities/order/localMode';
import { useSession, useSignOut } from '../../../shared/auth/session';
import { wasSessionExpired } from '../../../shared/auth/token';
import { ApiError } from '../../../shared/api/client';
export function RequireAuth({ children }: { children?: ReactNode }) {
  const session = useSession();
  const signOut = useSignOut();
  const location = useLocation();
  if (!session.sessionKey) return <Navigate to="/login" state={{
    from: location.pathname + location.search + location.hash,
    sessionExpired: wasSessionExpired(),
  }} replace />;
  if (session.isPending) return <Spin fullscreen tip="Восстановление сессии…" />;
  if (session.error instanceof ApiError && session.error.status === 403) return <Navigate to="/unauthorized" replace />;
  if (session.isError) return <div style={{ padding: 24 }}>
    <Alert type="error" title="Не удалось восстановить сессию. Проверьте соединение и повторите попытку." />
    <Button onClick={() => void session.refetch()} loading={session.isFetching}>Повторить</Button>
    <Button onClick={signOut}>Выйти</Button>
    {showLocalOrdersInDev && <Link to={demoOrdersPath}>Проверить заказы без БД</Link>}
  </div>;
  return children ?? <Outlet />;
}
