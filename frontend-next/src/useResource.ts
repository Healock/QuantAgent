import { useEffect, useRef, useState } from 'react';
import { cacheResourceRequest, readResourceCache } from './resource-cache';

type Loader<T> = (key: string, signal: AbortSignal) => Promise<T>;
type Snapshot<T> = { key: string; load: Loader<T>; data?: T; error?: string };
const freshMs = 15_000;

export function useResource<T>(key: string, load: Loader<T>, interval?: number, { cache = true } = {}) {
  const [snapshot, setSnapshot] = useState<Snapshot<T>>();
  const [revision, setRevision] = useState(0);
  const previousRevision = useRef(revision);
  const current = snapshot?.key === key && snapshot.load === load ? snapshot : undefined;
  const cached = !current && cache ? readResourceCache(load, key) : undefined;

  useEffect(() => {
    const controller = new AbortController();
    const cached = cache ? readResourceCache(load, key) : undefined;
    const forced = previousRevision.current !== revision;
    previousRevision.current = revision;
    let timer: number | undefined;

    async function refresh() {
      const store = cache ? cacheResourceRequest(load, key) : undefined;
      try {
        const data = await load(key, controller.signal);
        if (!controller.signal.aborted) {
          store?.(data);
          setSnapshot({ key, load, data });
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setSnapshot(previous => ({
            key, load,
            data: previous?.key === key && previous.load === load ? previous.data : cached?.data,
            error: error instanceof Error ? error.message : '请求失败',
          }));
        }
      } finally {
        if (interval && !controller.signal.aborted) timer = window.setTimeout(refresh, interval);
      }
    }

    const age = cached ? performance.now() - cached.receivedAt : Infinity;
    if (cached && !forced && age < Math.min(freshMs, interval ?? freshMs)) {
      setSnapshot({ key, load, data: cached.data });
      if (interval) timer = window.setTimeout(refresh, interval - age);
    } else {
      if (cached) setSnapshot(previous => previous?.key === key && previous.load === load ? previous : { key, load, data: cached.data });
      void refresh();
    }
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [key, interval, load, revision, cache]);

  return { data: current ? current.data : cached?.data, error: current?.error,
    loading: !current && !cached, reload: () => setRevision(value => value + 1) };
}
