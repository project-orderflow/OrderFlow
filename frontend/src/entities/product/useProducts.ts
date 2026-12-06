import { useSyncExternalStore } from 'react';
import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { ApiError } from '../../shared/api/client';
import { getSessionKey, subscribeToken } from '../../shared/auth/token';
import { showLocalOrdersInDev } from '../order/localMode';
import { productsApi } from './api';
import { productResponseSchema } from './model';

const catalogKey = 'orderflow.demo-catalog.v1';
const catalogSchema = z.object({ sessionKey: z.string(), products: z.array(productResponseSchema) });

function readCatalog(sessionKey: string | null) {
  if (!sessionKey) return undefined;
  try {
    const saved = window.localStorage.getItem(catalogKey);
    if (!saved) return undefined;
    const catalog = catalogSchema.safeParse(JSON.parse(saved));
    if (catalog.success && catalog.data.sessionKey === sessionKey) return catalog.data.products;
  } catch {
    // A readable API response can still be used when browser storage is unavailable.
  }
}

function denied(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403);
}

export function useProducts(sessionKey: string | null) {
  return useQuery({
    queryKey: ['products', sessionKey],
    enabled: Boolean(sessionKey),
    retry: false,
    queryFn: async ({ signal }) => {
      try {
        const products = await productsApi.list(signal);
        if (showLocalOrdersInDev && getSessionKey() === sessionKey) {
          try {
            window.localStorage.setItem(catalogKey, JSON.stringify({ sessionKey, products }));
          } catch {
            // Catalog access should still work when the offline copy cannot be written.
          }
        }
        return products;
      } catch (error) {
        if (showLocalOrdersInDev && denied(error) && getSessionKey() === sessionKey) {
          try {
            window.localStorage.removeItem(catalogKey);
          } catch {
            // The caller handles the permission error.
          }
        }
        throw error;
      }
    },
  });
}

export function useDemoCatalog() {
  const sessionKey = useSyncExternalStore(subscribeToken, getSessionKey);
  const query = useProducts(sessionKey);
  const accessDenied = denied(query.error);
  const snapshot = accessDenied ? undefined : readCatalog(sessionKey);
  const products = sessionKey && !accessDenied ? query.data ?? snapshot : undefined;

  return {
    products,
    signedIn: Boolean(sessionKey),
    accessDenied,
    loading: query.isFetching && products === undefined,
    usingSavedCatalog: snapshot !== undefined && (query.isError || query.isPaused),
    refresh: () => { if (sessionKey) void query.refetch(); },
    getCurrentProducts: () => {
      if (!sessionKey || accessDenied || getSessionKey() !== sessionKey) return [];
      return readCatalog(sessionKey) ?? query.data ?? [];
    },
  };
}
