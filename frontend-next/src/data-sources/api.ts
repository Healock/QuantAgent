import { getData, redirectToLogin } from '../api';
import { clearResourceCache } from '../resource-cache';

const path = '/api/data-sources';
export const sourcesPath = '/data-sources';
export type DataSource = {
  id: string; name: string; provider: 'ccxt' | 'mock'; enabled: boolean; is_default: boolean;
  exchange: string | null; mock_scenario: string | null; seed: number | null;
  config: { symbol?: string; [key: string]: unknown };
};
type Settings = Pick<DataSource, 'name' | 'provider' | 'enabled' | 'exchange' | 'mock_scenario' | 'seed' | 'config'>;
type Options = { exchanges: string[]; mock_scenarios: { id: string; label: string }[] };
type Markets = { symbols: string[]; timeframes: string[]; more: boolean };
export const loadSources = (_: string, signal: AbortSignal) => getData<DataSource[]>(path, signal);
export const loadOptions = (_: string, signal: AbortSignal) => getData<Options>(`${path}/options`, signal);
export const marketsKey = (id: string, query: string) => id ? `${path}/${encodeURIComponent(id)}/markets?${new URLSearchParams({ q: query })}` : '';
export const loadMarkets = (key: string, signal: AbortSignal) => key ? getData<Markets>(key, signal) : Promise.resolve(null);

export async function saveSource(id: string | undefined, data: Settings) {
  const response = await fetch(id ? `${path}/${encodeURIComponent(id)}` : path, {
    method: id ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) redirectToLogin(body);
  if (!response.ok || body?.status !== 'success') {
    throw new Error(typeof body?.detail === 'string' ? body.detail : `保存失败（HTTP ${response.status}）`);
  }
  clearResourceCache();
}
