import { Space, Typography } from 'antd';
import { Link } from 'react-router-dom';

export const DashboardPage = () => (
  <div>
    <Typography.Title level={2}>Дашборд</Typography.Title>
    <Space wrap>
      <Link to="/orders">Заказы</Link>
      <Link to="/inventory">Склад</Link>
      <Link to="/products">Товары</Link>
    </Space>
  </div>
);
