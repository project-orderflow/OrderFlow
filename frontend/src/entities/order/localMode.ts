import { useMatch, useSearchParams } from 'react-router-dom';

export const isOfflineOrdersMode = import.meta.env.DEV && import.meta.env.MODE === 'offline-orders';
export const showLocalOrdersInDev = import.meta.env.DEV && import.meta.env.MODE === 'local-api';
export const demoOrdersSearch = isOfflineOrdersMode ? '' : '?mode=demo';
export const demoOrdersPath = '/orders';
export const demoOrderCreatePath = `${demoOrdersPath}/new${demoOrdersSearch}`;
export const serverOrdersPath = showLocalOrdersInDev ? '/orders?mode=api' : '/orders';
export const demoInventoryPath = '/inventory';
export const serverInventoryPath = '/inventory?mode=api';

export function useDemoOrders() {
  const [params] = useSearchParams();
  const isOrdersList = useMatch('/orders') !== null;
  const mode = params.get('mode');
  return isOfflineOrdersMode || (showLocalOrdersInDev && (
    mode === 'demo' || (mode !== 'api' && isOrdersList)
  ));
}
