import { getData, redirectToLogin } from '../api';
import { clearResourceCache } from '../resource-cache';

export type Provider = {
  id: string; name: string; base_url: string; description: string | null;
  has_api_key: boolean; api_key_masked: string; last_models: string[];
};
export type Scene = { id: string; name: string; description: string | null; is_builtin: boolean };

const sceneLabels: Record<string, string> = {
  strategy_research: '策略研究', real_time_analysis: '实时分析', risk_management: '风险管理',
  data_processing: '数据处理', backtest_optimization: '回测优化', compliance: '合规检查',
};
export const sceneLabel = (scene: Scene) => (scene.is_builtin && sceneLabels[scene.name]) || scene.name;
export type Binding = { scene_id: string; provider_id: string; model_name: string };
type Fallback = Binding & { priority: number; enabled: boolean };
export type ModelGroup = {
  id: string; name: string; description: string | null; is_default: boolean; config_status: string;
  bindings: (Binding & { scene_name: string; provider_name: string })[];
  fallbacks: Fallback[];
};

const base = '/api/models';
export const modelPath = (kind: 'providers' | 'scenes' | 'groups', id?: string) =>
  `${base}/${kind}${id ? `/${encodeURIComponent(id)}` : ''}`;
export const loadProviders = (_: string, signal: AbortSignal) => getData<Provider[]>(modelPath('providers'), signal);
export const loadScenes = (_: string, signal: AbortSignal) => getData<Scene[]>(modelPath('scenes'), signal);
export const loadGroups = (_: string, signal: AbortSignal) => getData<ModelGroup[]>(modelPath('groups'), signal);

export async function saveModel<T>(url: string, method: 'POST' | 'PUT', data?: unknown): Promise<T> {
  const response = await fetch(url, { method, cache: 'no-store', ...(data === undefined ? {} : {
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
  }) });
  const result = await response.json().catch(() => null);
  if (!response.ok) redirectToLogin(result);
  if (!response.ok || result?.status !== 'success') {
    // Do not print raw provider responses, validation inputs, or request URLs.
    throw new Error(`请求失败（HTTP ${response.status}）${response.status === 409 ? '，请检查名称是否重复。' : '。'}`);
  }
  clearResourceCache();
  return result.data as T;
}
