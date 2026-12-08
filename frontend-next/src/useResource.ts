import { useEffect, useState } from 'react';

type Snapshot<T> = { key: string; data?: T; error?: string };

export function useResource<T>(key: string, load: (key: string, signal: AbortSignal) => Promise<T>, interval?: number) {
  const [snapshot, setSnapshot] = useState<Snapshot<T>>();
  const [revision, setRevision] = useState(0);
  const visible = snapshot?.key === key ? snapshot : undefined;

  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;

    async function refresh() {
      try {
        const data = await load(key, controller.signal);
        if (!controller.signal.aborted) setSnapshot({ key, data });
      } catch (error) {
        if (!controller.signal.aborted) {
          setSnapshot(previous => ({
            key,
            data: previous?.key === key ? previous.data : undefined,
            error: error instanceof Error ? error.message : '请求失败',
          }));
        }
      } finally {
        if (interval && !controller.signal.aborted) timer = window.setTimeout(refresh, interval);
      }
    }

    void refresh();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [key, interval, load, revision]);

  return { ...visible, loading: !visible, reload: () => setRevision(value => value + 1) };
}
