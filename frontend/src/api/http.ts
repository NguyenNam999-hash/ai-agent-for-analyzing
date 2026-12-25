export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '');

export interface ApiErrorPayload {
  code?: string;
  message?: string;
  fields?: Record<string, string>;
}

export class ApiError extends Error {
  status: number;
  code: string;
  fields: Record<string, string>;

  constructor(status: number, code: string, message: string, fields: Record<string, string> = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.fields = fields;
  }
}

export function apiUrl(path: string): string {
  return `${API_BASE_URL}${path}`;
}

/** Low-level fetch wrapper. Cookies are always included so the refresh cookie works. */
export function apiFetchRaw(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  return fetch(apiUrl(path), {
    credentials: 'include',
    ...init,
    headers,
  });
}

export async function parseApiError(response: Response): Promise<ApiError> {
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  const detail =
    payload && typeof payload === 'object' && 'detail' in payload
      ? (payload as { detail: unknown }).detail
      : null;

  if (detail && typeof detail === 'object') {
    const typed = detail as ApiErrorPayload;
    return new ApiError(
      response.status,
      typeof typed.code === 'string' ? typed.code : 'REQUEST_FAILED',
      typeof typed.message === 'string' ? typed.message : 'The request could not be completed.',
      typed.fields && typeof typed.fields === 'object' ? typed.fields : {},
    );
  }

  const fallback =
    response.status >= 500
      ? 'The server could not complete the request. Please try again.'
      : 'The request could not be completed.';
  return new ApiError(response.status, 'REQUEST_FAILED', fallback);
}

export function networkErrorMessage(): string {
  return 'Unable to reach the server. Check your connection and try again.';
}
