import { clearResourceCache } from './resource-cache';

export async function getData<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal, cache: 'no-store' });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    redirectToLogin(body);
    const detail = body?.detail;
    throw new Error(typeof detail === 'string' ? detail : `请求失败（HTTP ${response.status}）`);
  }
  if (body?.status !== 'success' || !('data' in body)) {
    throw new Error('服务器未返回预期的 QuantAgent 数据。');
  }
  return body.data as T;
}
export function redirectToLogin(body: unknown) {
  if (typeof body === 'object' && body !== null && 'code' in body && body.code === 'LOGIN_REQUIRED') {
    clearResourceCache();
    if (window.location.pathname === '/login') return;
    const next = window.location.pathname + window.location.search + window.location.hash;
    window.location.replace('/login?next=' + encodeURIComponent(next));
  }
}

export async function sendAuth(path: string, data?: { token: string }) {
  const response = await fetch('/api/auth' + path, {
    method: 'POST', cache: 'no-store',
    ...(data ? {headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)} : {}),
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    redirectToLogin(body);
    throw new Error(body?.detail || `请求失败（HTTP ${response.status}）`);
  }
  clearResourceCache();
  return body;
}

// Beta resource routers return their JSON records directly.
export async function resourceRequest<T>(url: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(url, { cache: 'no-store', ...options });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    redirectToLogin(body);
    const detail = body?.detail;
    const message = typeof detail === 'string' ? detail : Array.isArray(detail)
      ? detail.map((item: { msg?: string }) => item.msg).filter(Boolean).join('；') : (detail?.message ?? detail?.error);
    throw new Error(message || `请求失败（HTTP ${response.status}）`);
  }
  if (body == null) throw new Error('服务器未返回预期的 QuantAgent 数据。');
  return body as T;
}

export const resourceRead = <T>(url: string, signal: AbortSignal) => resourceRequest<T>(url, { signal });
export async function resourceWrite<T>(url: string, method: string, data?: unknown) {
  const result = await resourceRequest<T>(url, {
    method, ...(data === undefined ? {} : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }),
  });
  clearResourceCache();
  return result;
}
