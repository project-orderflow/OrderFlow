import { Alert, Button } from 'antd';
import { Link, useLocation } from 'react-router-dom';
import type { useDemoCatalog } from '../entities/product/useProducts';

export function DemoCatalogStatus({ catalog }: { catalog: ReturnType<typeof useDemoCatalog> }) {
  const location = useLocation();
  if (!catalog.signedIn) return (
    <Alert type="info" showIcon title="Войдите, чтобы загрузить каталог товаров"
      action={<Link to="/login" state={{ from: location.pathname + location.search }}>Войти</Link>} />
  );
  if (catalog.accessDenied) return <Alert type="error" showIcon title="Нет доступа к каталогу товаров" />;
  if (catalog.loading) return <Alert type="info" showIcon title="Загружаем каталог товаров" />;
  if (!catalog.products) return (
    <Alert type="error" showIcon title="Не удалось загрузить каталог товаров"
      action={<Button onClick={catalog.refresh}>Повторить</Button>} />
  );
  if (!catalog.products.length) return (
    <Alert type="info" showIcon title="В каталоге пока нет товаров" action={<Link to="/products">К товарам</Link>} />
  );
  return catalog.usingSavedCatalog
    ? <Alert type="info" showIcon title="Открыта сохранённая копия каталога" />
    : null;
}
