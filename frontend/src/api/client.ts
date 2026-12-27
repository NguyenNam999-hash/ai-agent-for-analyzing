import { authStore } from '../auth/authStore';
import { apiFetchRaw, parseApiError } from './http';
import type {
  Account,
  AnalyticsDataset,
  ChangePasswordPayload,
  EvidenceDetail,
  EvidenceItem,
  RunCreated,
  RunDetail,
  RunEventList,
  RunList,
  SignupPayload,
  UserSummary,
} from './types';

async function authorizedFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = authStore.getState().accessToken;
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  return apiFetchRaw(path, { ...init, headers });
}

/**
 * Authenticated raw fetch helper.
 * A 401 triggers at most one shared refresh and one retry of the original request.
 */
export async function apiFetchWithAuth(path: string, init: RequestInit = {}): Promise<Response> {
  let response = await authorizedFetch(path, init);

  if (response.status === 401) {
    const refreshed = await authStore.refreshSession();
    if (refreshed) {
      response = await authorizedFetch(path, init);
    }
  }

  if (!response.ok) {
    throw await parseApiError(response);
  }
  return response;
}

/** Authenticated JSON request helper built on apiFetchWithAuth. */
export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await apiFetchWithAuth(path, init);
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const accountApi = {
  getMe(): Promise<Account> {
    return apiRequest<Account>('/api/account/me');
  },
  changePassword(payload: ChangePasswordPayload): Promise<void> {
    return apiRequest<void>('/api/auth/change-password', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },
};

export const analyticsApi = {
  getDataset(): Promise<AnalyticsDataset> {
    return apiRequest<AnalyticsDataset>('/api/analytics/dataset');
  },
  createRun(payload: { mode: 'full' | 'question'; question?: string; language?: 'auto' | 'en' | 'vi' }): Promise<RunCreated> {
    return apiRequest<RunCreated>('/api/analytics/runs', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },
  listRuns(
    limit = 20,
    offset = 0,
    status?: string,
    filters: { createdDate?: string; duration?: string; tokens?: string; cost?: string } = {},
  ): Promise<RunList> {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (status) params.set('status', status);
    if (filters.createdDate) params.set('created_date', filters.createdDate);
    if (filters.duration) params.set('duration', filters.duration);
    if (filters.tokens) params.set('tokens', filters.tokens);
    if (filters.cost) params.set('cost', filters.cost);
    return apiRequest<RunList>(`/api/analytics/runs?${params.toString()}`);
  },
  getRun(runId: string): Promise<RunDetail> {
    return apiRequest<RunDetail>(`/api/analytics/runs/${runId}`);
  },
  cancelRun(runId: string): Promise<{ run_id: string; status: string }> {
    return apiRequest<{ run_id: string; status: string }>(`/api/analytics/runs/${runId}/cancel`, { method: 'POST' });
  },
  listEvents(runId: string, limit = 100, offset = 0): Promise<RunEventList> {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    return apiRequest<RunEventList>(`/api/analytics/runs/${runId}/events?${params.toString()}`);
  },
  listEvidence(runId: string): Promise<{ items: EvidenceItem[] }> {
    return apiRequest<{ items: EvidenceItem[] }>(`/api/analytics/runs/${runId}/evidence`);
  },
  getEvidence(runId: string, evidenceId: string): Promise<EvidenceDetail> {
    return apiRequest<EvidenceDetail>(`/api/analytics/runs/${runId}/evidence/${evidenceId}`);
  },
  async exportMarkdown(runId: string): Promise<string> {
    const response = await apiFetchWithAuth(`/api/analytics/runs/${runId}/export?format=markdown`);
    return response.text();
  },
};

export const authApi = {
  async signup(payload: SignupPayload): Promise<UserSummary> {
    const response = await apiFetchRaw('/api/auth/signup', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw await parseApiError(response);
    }
    const data = (await response.json()) as { user: UserSummary };
    return data.user;
  },
};
