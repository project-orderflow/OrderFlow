import { useEffect, useMemo, useReducer } from 'react';
import { localOrdersStorageKey, readLocalInventory } from '../order/local';
import type { Product } from '../product/model';
import { localStockStorageKey } from './local';

function readBrowserInventory(products: Product[]) {
  try {
    return readLocalInventory(window.localStorage, products);
  } catch {
    return null;
  }
}

export function useLocalInventory(products: Product[] | undefined) {
  const [revision, refresh] = useReducer(value => value + 1, 0);
  const inventory = useMemo(() => ({ revision, items: products ? readBrowserInventory(products) : undefined }), [products, revision]).items;

  useEffect(() => {
    function onStorage(event: StorageEvent) {
      if (event.key === null || event.key === localStockStorageKey || event.key === localOrdersStorageKey) refresh();
    }

    window.addEventListener('storage', onStorage);
    window.addEventListener('pageshow', refresh);
    return () => {
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('pageshow', refresh);
    };
  }, [refresh]);

  return { inventory, refresh };
}
