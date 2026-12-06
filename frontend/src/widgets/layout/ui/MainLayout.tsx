import { Layout } from 'antd';
import type { ReactNode } from 'react';
import { Outlet } from 'react-router-dom';
import { Sidebar } from '../../sidebar/ui/Sidebar';
import { TopBar } from '../../topbar/ui/TopBar';

const { Content } = Layout;

export const MainLayout = ({ children, showAccount = true }: { children?: ReactNode; showAccount?: boolean }) => {
  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sidebar />
      <Layout>
        <TopBar showAccount={showAccount} />
        <Content style={{ margin: '24px', minHeight: 280 }}>
          {children ?? <Outlet />}
        </Content>
      </Layout>
    </Layout>
  );
};
