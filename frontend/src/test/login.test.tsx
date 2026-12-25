import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { authStore } from '../auth/authStore';
import { FakeBackend } from './fakeBackend';
import { renderApp } from './renderApp';

const EMAIL = 'example@example.com';
const USERNAME = 'hai_nam';
const STRONG = 'StrongPassword123!';

function setupBackend() {
  const backend = new FakeBackend();
  backend.addUser({ email: EMAIL, username: USERNAME, password: STRONG });
  return backend;
}

describe('Login page', () => {
  it('validates required fields before calling the API', async () => {
    const backend = setupBackend();
    const user = userEvent.setup();
    renderApp(backend, '/login');
    await screen.findByRole('heading', { name: 'Sign in to Lattice' });

    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByText('Email is required.')).toBeInTheDocument();
    expect(screen.getByText('Password is required.')).toBeInTheDocument();
    expect(backend.requestsTo('/api/auth/login')).toHaveLength(0);
  });

  it('shows the generic API error for incorrect credentials', async () => {
    const backend = setupBackend();
    const user = userEvent.setup();
    renderApp(backend, '/login');
    await screen.findByRole('heading', { name: 'Sign in to Lattice' });

    await user.type(screen.getByLabelText(/Email/), EMAIL);
    await user.type(screen.getByLabelText(/Password/), 'WrongPassword123!');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByText('Invalid email or password.')).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/login');
    expect(authStore.getState().accessToken).toBeNull();
  });

  it('logs in, navigates to the dashboard, and keeps the access token only in memory', async () => {
    const backend = setupBackend();
    const user = userEvent.setup();
    renderApp(backend, '/login');
    await screen.findByRole('heading', { name: 'Sign in to Lattice' });

    await user.type(screen.getByLabelText(/Email/), EMAIL);
    await user.type(screen.getByLabelText(/Password/), STRONG);
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` })).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/dashboard');

    const authState = authStore.getState();
    expect(authState.status).toBe('authenticated');
    expect(authState.accessToken).toBeTruthy();
    expect(authState.user?.email).toBe(EMAIL);

    // The token lives in memory only: never in localStorage, sessionStorage, or readable cookies.
    const token = authState.accessToken as string;
    expect(JSON.stringify(window.localStorage)).not.toContain(token);
    expect(JSON.stringify(window.sessionStorage)).not.toContain(token);
    expect(document.cookie).not.toContain(token);
    // The only persistent preference is the non-sensitive theme choice.
    expect(window.localStorage.getItem('lattice-theme')).toBe('light');
    expect(JSON.stringify(window.localStorage)).not.toContain(token);

    const loginRequest = backend.requestsTo('/api/auth/login', 'POST')[0];
    expect(loginRequest.credentials).toBe('include');
  });

  it('returns to the originally requested protected page after login', async () => {
    const backend = setupBackend();
    const user = userEvent.setup();
    renderApp(backend, '/account?tab=security');

    // Startup refresh fails, so the guard redirects to login with next preserved.
    expect(await screen.findByRole('heading', { name: 'Sign in to Lattice' })).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/login?next=%2Faccount%3Ftab%3Dsecurity');

    await user.type(screen.getByLabelText(/Email/), EMAIL);
    await user.type(screen.getByLabelText(/Password/), STRONG);
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByRole('heading', { level: 1, name: 'Account settings' })).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/account?tab=security');
  });

  it('ignores an external next parameter', async () => {
    const backend = setupBackend();
    const user = userEvent.setup();
    renderApp(backend, '/login?next=%2F%2Fevil.example%2Fsteal');
    await screen.findByRole('heading', { name: 'Sign in to Lattice' });

    await user.type(screen.getByLabelText(/Email/), EMAIL);
    await user.type(screen.getByLabelText(/Password/), STRONG);
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` })).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/dashboard');
  });

  it('renders header identity and can switch between light and dark themes', async () => {
    const backend = setupBackend();
    backend.seedSession(EMAIL);
    const user = userEvent.setup();
    renderApp(backend, '/dashboard');

    expect(await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` })).toBeInTheDocument();
    const header = screen.getByRole('banner');
    expect(within(header).getByText('HN')).toBeInTheDocument();
    expect(within(header).getByText(USERNAME)).toBeInTheDocument();
    expect(within(header).getByText(EMAIL)).toBeInTheDocument();

    expect(document.documentElement.dataset.theme).toBe('light');
    const toDark = within(header).getByRole('button', { name: 'Switch to dark theme' });
    await user.click(toDark);
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(window.localStorage.getItem('lattice-theme')).toBe('dark');
    expect(within(header).getByRole('button', { name: 'Switch to light theme' })).toBeInTheDocument();

    await user.click(within(header).getByRole('button', { name: 'Switch to light theme' }));
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(window.localStorage.getItem('lattice-theme')).toBe('light');
  });
});
