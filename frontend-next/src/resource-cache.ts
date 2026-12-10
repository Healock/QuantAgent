type Loader = (key: string, signal: AbortSignal) => Promise<unknown>;
type Entry = { load: Loader; key: string; data: unknown; receivedAt: number; startedAt: number };

const retentionMs = 120_000;
const capacity = 64;
const entries: Entry[] = [];
let generation = 0;

export function clearResourceCache() {
  entries.length = 0;
  generation++;
}

export function readResourceCache<T>(load: (key: string, signal: AbortSignal) => Promise<T>, key: string) {
  const entry = entries.find(item => item.load === load && item.key === key);
  if (entry && performance.now() - entry.receivedAt < retentionMs) {
    return { data: entry.data as T, receivedAt: entry.receivedAt };
  }
}

export function cacheResourceRequest(load: Loader, key: string) {
  const requestGeneration = generation;
  const startedAt = performance.now();
  return (data: unknown) => {
    // Reads started before a write must not repopulate the cleared cache.
    if (requestGeneration !== generation) return;
    const index = entries.findIndex(item => item.load === load && item.key === key);
    if (index !== -1) {
      if (entries[index].startedAt > startedAt) return;
      entries.splice(index, 1);
    }
    entries.unshift({ load, key, data, receivedAt: performance.now(), startedAt });
    if (entries.length > capacity) entries.pop();
  };
}
