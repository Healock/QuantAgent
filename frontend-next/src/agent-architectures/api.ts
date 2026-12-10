import { getData, redirectToLogin } from '../api';
import { clearResourceCache } from '../resource-cache';

const endpoint = '/api/agent-architectures';

export type Architecture = {
  id: string;
  name: string;
  version: string | null;
  runtime: 'container' | 'process' | 'remote_http' | 'cli_agent' | null;
  status: 'adapter_verified' | 'group_available' | 'not_integrated' | 'legacy_only' | 'registered';
};
export type Registered = Architecture & { version: string; status: 'registered' };

export function loadArchitectures(_: string, signal: AbortSignal) {
  return getData<{ builtins: Architecture[]; custom: Registered[] }>(endpoint, signal);
}

export function address(item: Registered) {
  return `${endpoint}/${encodeURIComponent(item.id)}/${encodeURIComponent(item.version)}`;
}

export function loadManifest(path: string, signal: AbortSignal) {
  return getData<{ manifest: string }>(path, signal);
}

export async function changeRegistry(method: 'POST' | 'DELETE', url: string, source?: string) {
  const response = await fetch(url, { method, cache: 'no-store',
    ...(source === undefined ? {} : { headers: { 'Content-Type': 'text/plain; charset=utf-8' }, body: source }),
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    redirectToLogin(body);
    throw new Error(typeof body?.detail === 'string' ? body.detail : `请求失败（HTTP ${response.status}）`);
  }
  if (body?.status !== 'success') throw new Error('服务器未返回预期的 QuantAgent 数据。');
  clearResourceCache();
}

export const register = (source: string) => changeRegistry('POST', endpoint, source);
export const remove = (item: Registered) => changeRegistry('DELETE', address(item));
