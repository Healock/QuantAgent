import axios, { AxiosRequestConfig } from 'axios';

export const apiClient = axios.create();

export function requireLogin() {
  const next = window.location.pathname + window.location.search + window.location.hash;
  window.location.replace('/login?next=' + encodeURIComponent(next));
}

apiClient.interceptors.response.use(undefined, error => {
  if (error.response?.data?.code === 'LOGIN_REQUIRED') requireLogin();
  return Promise.reject(error);
});

export function unwrapApiData<T>(payload: any): T {
  if (payload && typeof payload === 'object' && 'data' in payload) {
    if (!('status' in payload) && import.meta.env.DEV) {
      console.warn('API response uses data wrapper without status field.', payload);
    }
    return payload.data as T;
  }
  return payload as T;
}

export async function apiGet<T>(url: string, config?: AxiosRequestConfig): Promise<T> {
  const response = await apiClient.get(url, config);
  return unwrapApiData<T>(response.data);
}

export function apiErrorMessage(error: any): string {
  return error?.response?.data?.detail || error?.message || 'Request failed';
}
