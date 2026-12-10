import { getData, redirectToLogin, resourceWrite } from '../api';
import { clearResourceCache } from '../resource-cache';
import type { DataSource } from '../data-sources/api';

import type { FactorDependency } from '../factors/page';

export type StrategyVersion = { id: string; version: string; validation_errors: string[]; factor_dependencies?: Record<string, FactorDependency> };
type Promotion = { group_id: string; account_id: string };
type CatalogVersion = StrategyVersion & { validation_status: string; strategy_json: { promotion?: Promotion } };
export type StrategyCatalogItem = { id: string; name: string; source: string; latest_version: CatalogVersion | null };
export type Strategy = StrategyCatalogItem & { name: string; bot: { id: string } | null; is_active: boolean; current_version_id: string | null; versions: StrategyVersion[] };
export { loadSources } from '../data-sources/api';
export type { DataSource } from '../data-sources/api';
export type Backtest = {
  id: string; strategy_version_id: string | null; status: string; reason: string | null;
  trade_count: number | null; total_return: number | null; max_drawdown: number | null;
  metrics: { net_return?: number; provenance?: unknown }; created_at: string | null;
  dataset: { data_source_name?: string; provider?: string; symbol?: string; timeframe?: string };
};
type Execution = { trade_id: string; phase: string; time: string; price: number; direction: string; pnl_percent?: number };

const strategyPath = (id: string) => `/api/strategies/${encodeURIComponent(id)}`;
const backtestsPath = (id: string) => `${strategyPath(id)}/backtests`;
export const groupStrategyPath = (groupId: string, id: string) =>
  `/groups/${encodeURIComponent(groupId)}/settings/strategies/${encodeURIComponent(id)}`;
export const loadGroupDrafts = (groupId: string, signal: AbortSignal) =>
  getData<StrategyCatalogItem[]>(`/api/strategies/group-drafts?group_id=${encodeURIComponent(groupId)}`, signal);
export const loadAccountStrategies = (accountId: string, signal: AbortSignal) =>
  getData<StrategyCatalogItem[]>(`/api/strategies/?bot_id=${encodeURIComponent(accountId)}`, signal);
export const promoteGroupDraft = (id: string, versionId: string, accountId: string) =>
  resourceWrite<{ data: { id: string } }>(`/api/strategies/group-drafts/${encodeURIComponent(id)}/versions/${encodeURIComponent(versionId)}/promote`,
    'POST', { account_id: accountId });
export const activateVersion = (id: string, versionId: string, backtestId: string) =>
  resourceWrite(`${strategyPath(id)}/versions/${encodeURIComponent(versionId)}/activate`, 'POST', { backtest_id: backtestId });
export const loadStrategy = (id: string, signal: AbortSignal) => getData<Strategy>(strategyPath(id), signal);
export const loadBacktests = (id: string, signal: AbortSignal) => getData<Backtest[]>(`${backtestsPath(id)}?limit=10`, signal);
export const loadExecutions = (path: string, signal: AbortSignal) => getData<{ signals: Execution[] }>(path, signal);
export const executionsPath = (id: string, runId: string) => `${backtestsPath(id)}/${encodeURIComponent(runId)}/chart`;

export async function runBacktest(id: string, versionId: string, source: DataSource): Promise<Backtest> {
  const response = await fetch(backtestsPath(id), {
    method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ version_id: versionId, data_source_id: source.id,
      // Use the mock scenario loader rather than the exchange-only candle cache.
      ...(source.provider === 'mock' ? { force_refresh: true } : {}),
    }),
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) redirectToLogin(body);
  if (!response.ok || body?.status !== 'success' || !body.data) {
    throw new Error(typeof body?.detail === 'string' ? body.detail : `回测请求失败（HTTP ${response.status}）`);
  }
  clearResourceCache();
  return body.data as Backtest;
}
