type CacheEntry<T> = {
  data: T;
  expiresAt: number;
  updatedAt: number;
};

type CachedRequestOptions = {
  ttlMs: number;
  forceRefresh?: boolean;
};

const cache = new Map<string, CacheEntry<unknown>>();
const inflight = new Map<string, Promise<unknown>>();
const versions = new Map<string, number>();

function versionOf(key: string): number {
  return versions.get(key) || 0;
}

function bumpVersion(key: string): void {
  versions.set(key, versionOf(key) + 1);
}

function stableValue(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (Array.isArray(value)) return `[${value.map(stableValue).join(',')}]`;
  if (typeof value === 'object') {
    return `{${Object.entries(value as Record<string, unknown>)
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([key, item]) => `${key}:${stableValue(item)}`)
      .join(',')}}`;
  }
  return String(value);
}

export function makeCacheKey(namespace: string, params?: Record<string, unknown>): string {
  if (!params || Object.keys(params).length === 0) return namespace;
  return `${namespace}?${stableValue(params)}`;
}

export function getCachedData<T>(key: string): T | undefined {
  return cache.get(key)?.data as T | undefined;
}

export function hasFreshCache(key: string): boolean {
  const entry = cache.get(key);
  return Boolean(entry && entry.expiresAt > Date.now());
}

export function setCachedData<T>(key: string, data: T, ttlMs: number): T {
  cache.set(key, {
    data,
    updatedAt: Date.now(),
    expiresAt: Date.now() + ttlMs,
  });
  return data;
}

export async function cachedRequest<T>(
  key: string,
  fetcher: () => Promise<T>,
  options: CachedRequestOptions,
): Promise<T> {
  if (!options.forceRefresh && hasFreshCache(key)) {
    return getCachedData<T>(key) as T;
  }

  const current = inflight.get(key);
  if (current) {
    return current as Promise<T>;
  }

  const requestVersion = versionOf(key);
  const request = fetcher()
    .then(data => {
      if (versionOf(key) !== requestVersion) {
        return data;
      }
      return setCachedData(key, data, options.ttlMs);
    })
    .finally(() => {
      inflight.delete(key);
    });
  inflight.set(key, request);
  return request;
}

export function invalidateCache(key: string): void {
  bumpVersion(key);
  cache.delete(key);
  inflight.delete(key);
}

export function invalidateCachePrefix(prefix: string): void {
  Array.from(cache.keys()).forEach(key => {
    if (key.startsWith(prefix)) {
      bumpVersion(key);
      cache.delete(key);
    }
  });
  Array.from(inflight.keys()).forEach(key => {
    if (key.startsWith(prefix)) {
      bumpVersion(key);
      inflight.delete(key);
    }
  });
}

export function clearApiCache(): void {
  cache.clear();
  inflight.clear();
  versions.clear();
}

export const cacheTtl = {
  logs: 3_000,
  live: 10_000,
  dashboard: 10_000,
  bots: 15_000,
  market: 30_000,
  config: 60_000,
  staticList: 60_000,
  chart: 300_000,
};
