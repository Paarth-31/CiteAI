export interface ApiUser {
  id: string;
  name: string;
  email: string;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface ExternalInferenceResultCase {
  case_id: string;
  title: string;
  year?: number | null;
  jurisdiction?: string;
  similarity_score: number;
  context_fit: number;
  jurisdiction_score: number;
  internal_confidence: number;
  uncertainty: number;
  trs: number;
  alignment_type?: string;
  justification: string;
  spans: { target_span: string; candidate_span: string };
}

export interface ExternalInferenceResponse {
  document_id?: string;
  top_k?: number;
  source: string;
  retrieved_cases: ExternalInferenceResultCase[];
  overall_external_coherence_score: number;
  short_summary: string;
  cached?: boolean;
}

type InferencePayload = ExternalInferenceResponse | { error: string };

function cookie(name: string): string | undefined {
  if (typeof document === 'undefined') return undefined;
  return document.cookie.split('; ').find((value) => value.startsWith(name + '='))?.slice(name.length + 1);
}

export function clearLegacyTokens() {
  if (typeof window === 'undefined') return;
  for (const storage of [localStorage, sessionStorage]) {
    storage.removeItem('access_token');
    storage.removeItem('refresh_token');
  }
}

function csrfHeader(headers: Headers, path: string) {
  const refresh = path === '/api/auth/refresh' || path === '/api/auth/logout';
  const value = cookie(refresh ? 'csrf_refresh_token' : 'csrf_access_token');
  if (value) headers.set('X-CSRF-TOKEN', value);
}

async function fetchWithTimeout(path: string, init: RequestInit): Promise<Response> {
  const controller = new AbortController();
  const abort = () => controller.abort(init.signal?.reason);
  if (init.signal?.aborted) abort();
  else init.signal?.addEventListener('abort', abort, { once: true });
  const longRequest = /\/api\/(ocr|inference)\//.test(path) || path.endsWith('/add-to-db') || path.endsWith('/cite-violations');
  const timer = setTimeout(() => controller.abort(new DOMException('Request timed out. Please retry.', 'TimeoutError')), longRequest ? 300000 : 20000);
  try {
    return await fetch(path, { ...init, credentials: 'same-origin', signal: controller.signal });
  } catch (error) {
    if (error instanceof TypeError) throw new Error('Cannot reach the backend. Check that Flask is running and retry.');
    throw error;
  } finally {
    clearTimeout(timer);
    init.signal?.removeEventListener('abort', abort);
  }
}

let refreshInFlight: Promise<boolean> | null = null;

async function renewAccessToken(): Promise<boolean> {
  if (refreshInFlight) return refreshInFlight;
  if (!cookie('csrf_refresh_token')) return false;
  const headers = new Headers();
  csrfHeader(headers, '/api/auth/refresh');
  refreshInFlight = (async () => {
    const response = await fetchWithTimeout('/api/auth/refresh', { method: 'POST', headers });
    if (response.status === 401 || response.status === 422) return false;
    if (!response.ok) throw new Error('Session renewal failed. Please retry.');
    return true;
  })().finally(() => { refreshInFlight = null; });
  return refreshInFlight;
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const changesState = !['GET', 'HEAD', 'OPTIONS'].includes((init.method || 'GET').toUpperCase());
  if (changesState) csrfHeader(headers, path);
  const initialCsrf = cookie('csrf_access_token');
  let response = await fetchWithTimeout(path, { ...init, headers });
  const canRefresh = !/^\/api\/auth\/(login|register|refresh|logout)$/.test(path);
  if (response.status === 401 && canRefresh && !init.signal?.aborted) {
    const currentCsrf = cookie('csrf_access_token');
    if ((currentCsrf && currentCsrf !== initialCsrf) || await renewAccessToken()) {
      if (changesState) csrfHeader(headers, path);
      response = await fetchWithTimeout(path, { ...init, headers });
    } else if (typeof window !== 'undefined') {
      window.dispatchEvent(new Event('citeai:session-expired'));
    }
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload?.error || payload?.message || payload?.msg || `Request failed (${response.status})`);
  }
  return payload as T;
}

export async function fetchExternalInference(
  documentId: string,
  options: { topK: number; signal?: AbortSignal; force?: boolean },
): Promise<ExternalInferenceResponse> {
  const response = await apiFetch<{
    document_id: string;
    top_k: number;
    results: { legal?: InferencePayload };
  }>(`/api/inference/similar/${documentId}`, {
    method: 'POST',
    signal: options.signal,
    body: JSON.stringify({ top_k: options.topK, force: Boolean(options.force) }),
  });
  const legal = response.results?.legal;
  if (!legal || 'error' in legal) {
    throw new Error((legal as { error?: string } | undefined)?.error || 'Inference did not return a legal result');
  }
  return { ...legal, document_id: response.document_id, top_k: response.top_k };
}

type Job = { id: string; status: 'queued' | 'running' | 'completed' | 'failed'; error: string | null };

export async function runDocumentJob(path: string): Promise<void> {
  const started = await apiFetch<{ job?: Job }>(path, { method: 'POST' });
  if (!started.job) return;
  let job = started.job;
  const deadline = Date.now() + 20 * 60_000;
  while (job.status === 'queued' || job.status === 'running') {
    if (Date.now() >= deadline) throw new Error('Processing is still pending. Check the document or restart the worker.');
    await new Promise<void>((resolve) => setTimeout(resolve, 1200));
    const update: { job: Job } = await apiFetch('/api/documents/jobs/' + job.id);
    job = update.job;
  }
  if (job.status === 'failed') throw new Error(job.error || 'Document processing failed.');
}
