import { beforeEach, describe, expect, it, vi } from 'vitest';
import { accountApi } from '../api/client';
import { ApiError } from '../api/http';
import { authStore } from '../auth/authStore';
import { FakeBackend } from './fakeBackend';

const EMAIL = 'example@example.com';
const PASSWORD = 'StrongPassword123!';

function setupBackend() {
  const backend = new FakeBackend();
  backend.addUser({ email: EMAIL, username: 'hai_nam', password: PASSWORD });
  vi.stubGlobal('fetch', vi.fn(backend.handle));
  return backend;
}

describe('Auth store and API client', () => {
  beforeEach(() => {
    authStore.prepareInitialization();
  });

  it('restores the session with one refresh and keeps the access token out of persistent storage', async () => {
    const backend = setupBackend();
    backend.seedSession(EMAIL);

    await authStore.startInitialization();

    const state = authStore.getState();
    expect(state.status).toBe('authenticated');
    expect(state.user?.username).toBe('hai_nam');
    expect(state.accessToken).toMatch(/^access-/);
    expect(backend.refreshCalls).toBe(1);

    // Starting initialization again during the same app lifetime does not call refresh again.
    await authStore.startInitialization();
    expect(backend.refreshCalls).toBe(1);

    const token = state.accessToken as string;
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    expect(document.cookie).not.toContain(token);
  });

  it('logs in with credentials included and clears state when logout is called', async () => {
    const backend = setupBackend();

    const user = await authStore.login(EMAIL, PASSWORD);
    expect(user.username).toBe('hai_nam');
    expect(authStore.getState().accessToken).toBeTruthy();
    expect(backend.requestsTo('/api/auth/login', 'POST')[0].credentials).toBe('include');

    await authStore.logout();

    expect(authStore.getState()).toMatchObject({ status: 'unauthenticated', user: null, accessToken: null });
    expect(backend.refreshCookie).toBeNull();
    expect(backend.requestsTo('/api/auth/logout', 'POST')[0].credentials).toBe('include');
  });

  it('rejects login with an ApiError and leaves state unauthenticated', async () => {
    setupBackend();
    await expect(authStore.login(EMAIL, 'WrongPassword123!')).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
      code: 'INVALID_CREDENTIALS',
    });
    expect(authStore.getState().accessToken).toBeNull();
    expect(authStore.getState().status).toBe('unauthenticated');
  });

  it('clears the session when startup refresh fails', async () => {
    const backend = setupBackend();
    await authStore.startInitialization();
    expect(authStore.getState().status).toBe('unauthenticated');
    expect(backend.refreshCalls).toBe(1);
  });

  it('refreshes once for concurrent 401 responses and retries each request once', async () => {
    const backend = setupBackend();
    backend.seedSession(EMAIL);
    await authStore.startInitialization();
    expect(backend.refreshCalls).toBe(1);

    backend.expireAccessTokens();
    const [first, second] = await Promise.all([accountApi.getMe(), accountApi.getMe()]);

    expect(first.username).toBe('hai_nam');
    expect(second.username).toBe('hai_nam');
    // One shared refresh for both failed requests.
    expect(backend.refreshCalls).toBe(2);
    // Two original 401s plus two successful retries.
    expect(backend.requestsTo('/api/account/me', 'GET')).toHaveLength(4);
    expect(authStore.getState().status).toBe('authenticated');
  });

  it('does not retry in a loop when refresh also fails', async () => {
    const backend = setupBackend();
    backend.seedSession(EMAIL);
    await authStore.startInitialization();
    backend.expireAccessTokens();
    backend.invalidateRefresh();

    const error = await accountApi.getMe().catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(401);
    expect(backend.requestsTo('/api/account/me', 'GET')).toHaveLength(1);
    expect(backend.refreshCalls).toBe(2);
    expect(authStore.getState()).toMatchObject({ status: 'unauthenticated', user: null, accessToken: null });
  });
});
