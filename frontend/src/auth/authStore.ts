import { apiFetchRaw, parseApiError } from '../api/http';
import type { AuthResponse, UserSummary } from '../api/types';

export type AuthStatus = 'initializing' | 'authenticated' | 'unauthenticated';

export interface AuthState {
  status: AuthStatus;
  user: UserSummary | null;
  /** Held in module memory only. Never written to localStorage, sessionStorage, or a readable cookie. */
  accessToken: string | null;
  /** Transient reason for an intentional sign-out, used to build the login redirect notice. */
  notice: string | null;
}

type Listener = () => void;

const listeners = new Set<Listener>();
const INITIAL_STATE: AuthState = { status: 'initializing', user: null, accessToken: null, notice: null };

let state: AuthState = { ...INITIAL_STATE };
let initialized = false;
let initPromise: Promise<void> | null = null;
let refreshPromise: Promise<AuthResponse | null> | null = null;

function emit(next: AuthState): void {
  state = next;
  listeners.forEach((listener) => listener());
}

function setUnauthenticated(notice: string | null = null): void {
  initialized = true;
  emit({ status: 'unauthenticated', user: null, accessToken: null, notice });
}

function setAuthenticated(data: AuthResponse): void {
  initialized = true;
  emit({ status: 'authenticated', user: data.user, accessToken: data.access_token, notice: null });
}

/**
 * Refresh using the HttpOnly cookie. Single-flight: any number of concurrent
 * callers share one request, so rotating the refresh cookie never races.
 */
function refreshSession(): Promise<AuthResponse | null> {
  if (refreshPromise) {
    return refreshPromise;
  }
  refreshPromise = (async () => {
    try {
      const response = await apiFetchRaw('/api/auth/refresh', { method: 'POST' });
      if (!response.ok) {
        setUnauthenticated();
        return null;
      }
      const data = (await response.json()) as AuthResponse;
      setAuthenticated(data);
      return data;
    } catch {
      setUnauthenticated();
      return null;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}

export interface AuthStore {
  subscribe(listener: Listener): () => void;
  getState(): AuthState;
  /** Called once when a provider mounts: reset runtime state before restoring the session. */
  prepareInitialization(): void;
  startInitialization(): Promise<void>;
  refreshSession(): Promise<AuthResponse | null>;
  login(email: string, password: string): Promise<UserSummary>;
  logout(): Promise<void>;
  clearSession(notice?: string): void;
}

export const authStore: AuthStore = {
  subscribe(listener) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },

  getState() {
    return state;
  },

  prepareInitialization() {
    initPromise = null;
    refreshPromise = null;
    initialized = false;
    state = { ...INITIAL_STATE };
  },

  startInitialization() {
    if (initialized) {
      return Promise.resolve();
    }
    if (initPromise) {
      return initPromise;
    }
    initPromise = (async () => {
      try {
        const session = await refreshSession();
        if (!session) {
          setUnauthenticated();
        }
      } finally {
        initialized = true;
        initPromise = null;
      }
    })();
    return initPromise;
  },

  refreshSession,

  async login(email: string, password: string) {
    let response: Response;
    try {
      response = await apiFetchRaw('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email, password }),
      });
    } catch (error) {
      setUnauthenticated();
      throw error;
    }
    if (!response.ok) {
      const apiError = await parseApiError(response);
      setUnauthenticated();
      throw apiError;
    }
    const data = (await response.json()) as AuthResponse;
    setAuthenticated(data);
    return data.user;
  },

  async logout() {
    const token = state.accessToken;
    try {
      await apiFetchRaw('/api/auth/logout', {
        method: 'POST',
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      });
    } catch {
      // Even if the network call fails, local credentials must be dropped.
    } finally {
      setUnauthenticated('signed-out');
    }
  },

  clearSession(notice?: string) {
    setUnauthenticated(notice ?? null);
  },
};
