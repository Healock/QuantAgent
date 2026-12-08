import { useCallback, useEffect, useRef, useState } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import { cachedRequest, getCachedData, hasFreshCache } from './apiCache';
import { apiErrorMessage } from './apiClient';

type UseCachedQueryOptions<T> = {
  enabled?: boolean;
  initialData?: T;
  ttlMs: number;
};

type UseCachedQueryResult<T> = {
  data: T | undefined;
  loading: boolean;
  refreshing: boolean;
  error: string | null;
  reload: (forceRefresh?: boolean) => void;
  setData: Dispatch<SetStateAction<T | undefined>>;
};

export function useCachedQuery<T>(
  key: string | null,
  fetcher: () => Promise<T>,
  options: UseCachedQueryOptions<T>,
): UseCachedQueryResult<T> {
  const enabled = options.enabled ?? true;
  const fetcherRef = useRef(fetcher);
  const forceRefreshRef = useRef(false);
  const [version, setVersion] = useState(0);
  const [data, setData] = useState<T | undefined>(() => {
    if (!key) return options.initialData;
    return getCachedData<T>(key) ?? options.initialData;
  });
  const [loading, setLoading] = useState(() => Boolean(enabled && key && !getCachedData<T>(key) && !options.initialData));
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  fetcherRef.current = fetcher;

  const reload = useCallback((forceRefresh = true) => {
    forceRefreshRef.current = forceRefresh;
    setVersion(current => current + 1);
  }, []);

  useEffect(() => {
    if (!enabled || !key) {
      setLoading(false);
      setRefreshing(false);
      return;
    }

    let cancelled = false;
    const cached = getCachedData<T>(key);
    const hasCachedData = cached !== undefined;

    if (hasCachedData) {
      setData(cached);
    }
    setLoading(!hasCachedData);
    setRefreshing(hasCachedData);
    setError(null);

    const forceRefresh = forceRefreshRef.current;
    forceRefreshRef.current = false;

    if (!forceRefresh && hasCachedData && hasFreshCache(key)) {
      setRefreshing(false);
      return;
    }

    cachedRequest<T>(key, () => fetcherRef.current(), {
      ttlMs: options.ttlMs,
      forceRefresh,
    })
      .then(nextData => {
        if (cancelled) return;
        setData(nextData);
      })
      .catch(err => {
        if (cancelled) return;
        setError(apiErrorMessage(err));
      })
      .finally(() => {
        if (cancelled) return;
        setLoading(false);
        setRefreshing(false);
      });

    return () => {
      cancelled = true;
    };
  }, [enabled, key, options.ttlMs, version]);

  return { data, loading, refreshing, error, reload, setData };
}
