import { apiFetch, type ApiUser } from './api';

export async function register(name: string, email: string, password: string) {
  return apiFetch<{ user: ApiUser }>('/api/auth/register', {
    method: 'POST', body: JSON.stringify({ name, email, password }),
  });
}

export async function login(email: string, password: string, remember = true) {
  return apiFetch<{ user: ApiUser }>('/api/auth/login', {
    method: 'POST', body: JSON.stringify({ email, password, remember }),
  });
}

export async function fetchCurrentUser() {
  return apiFetch<{ user: ApiUser }>('/api/auth/me');
}

export async function logout() {
  await apiFetch<{ success: boolean }>('/api/auth/logout', { method: 'POST' });
}
