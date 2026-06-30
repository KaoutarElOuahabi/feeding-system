import axios from 'axios';
import type { AxiosRequestConfig } from 'axios';

import { tokenStorage } from '../auth/tokenStorage';

// baseURL "/api" -> Vite proxy (dev) / reverse proxy (prod) -> backend root.
export const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? '/api',
  headers: { 'Content-Type': 'application/json' },
});

// Attach the JWT access token to every request.
apiClient.interceptors.request.use((config) => {
  const token = tokenStorage.getAccess();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

type RetriableRequestConfig = AxiosRequestConfig & { _retry?: boolean };

let refreshPromise: Promise<string | null> | null = null;

async function refreshAccessToken(): Promise<string | null> {
  const refreshToken = tokenStorage.getRefresh();
  if (!refreshToken) return null;
  if (!refreshPromise) {
    refreshPromise = apiClient
      .post('/auth/refresh', { refresh_token: refreshToken })
      .then((response) => {
        const access = response.data?.access_token as string | undefined;
        const refresh = response.data?.refresh_token as string | undefined;
        if (!access || !refresh) {
          tokenStorage.clear();
          return null;
        }
        tokenStorage.set(access, refresh);
        return access;
      })
      .catch(() => {
        tokenStorage.clear();
        return null;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

// On 401, drop tokens and bounce to the login page (unless already there).
apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const status = error.response?.status;
    const originalRequest = error.config as RetriableRequestConfig | undefined;

    if (
      status === 401 &&
      originalRequest &&
      !originalRequest._retry &&
      !String(originalRequest.url ?? '').includes('/auth/login') &&
      !String(originalRequest.url ?? '').includes('/auth/refresh')
    ) {
      originalRequest._retry = true;
      const newAccess = await refreshAccessToken();
      if (newAccess) {
        originalRequest.headers = {
          ...(originalRequest.headers ?? {}),
          Authorization: `Bearer ${newAccess}`,
        };
        return apiClient(originalRequest);
      }
    }

    if (status === 401) {
      tokenStorage.clear();
      if (window.location.pathname !== '/login') {
        window.location.assign('/login');
      }
    }

    return Promise.reject(error);
  },
);
