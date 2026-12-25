import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { FakeBackend } from './fakeBackend';
import { renderApp } from './renderApp';

function deferred() {
  let resolve!: () => void;
  const promise = new Promise<void>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

describe('Session restoration and route guards', () => {
  it('shows a loader, attempts one refresh with credentials, then redirects unauthenticated users', async () => {
    const backend = new FakeBackend();
    const gate = deferred();
    backend.refreshHook = () => gate.promise;
    renderApp(backend, '/dashboard');

    expect(screen.getByText('Restoring your session…')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /welcome back/i })).not.toBeInTheDocument();

    gate.resolve();
    expect(await screen.findByRole('heading', { name: 'Sign in to Lattice' })).toBeInTheDocument();

    const refreshCalls = backend.requestsTo('/api/auth/refresh', 'POST');
    expect(refreshCalls).toHaveLength(1);
    expect(refreshCalls[0].credentials).toBe('include');
    expect(screen.getByTestId('location')).toHaveTextContent('/login?next=%2Fdashboard');
  });

  it('restores the session from the refresh cookie and renders the protected dashboard', async () => {
    const backend = new FakeBackend();
    backend.addUser({ email: 'example@example.com', username: 'hai_nam' });
    backend.seedSession('example@example.com');
    renderApp(backend, '/dashboard');

    expect(await screen.findByRole('heading', { name: 'Welcome back, hai_nam!' })).toBeInTheDocument();
    expect(backend.refreshCalls).toBe(1);
    expect(screen.getByTestId('location')).toHaveTextContent('/dashboard');
    expect(screen.getByText('Workspace snapshot')).toBeInTheDocument();
    expect(screen.getByText(/Live facts about this template/i)).toBeInTheDocument();
  });

  it('sends authenticated users away from the login page', async () => {
    const backend = new FakeBackend();
    backend.addUser({ email: 'example@example.com', username: 'hai_nam' });
    backend.seedSession('example@example.com');
    renderApp(backend, '/login');

    expect(await screen.findByRole('heading', { name: 'Welcome back, hai_nam!' })).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/dashboard');
  });

  it('shows the signup page to unauthenticated visitors', async () => {
    const backend = new FakeBackend();
    renderApp(backend, '/signup');
    expect(await screen.findByRole('heading', { name: 'Start with a clean slate' })).toBeInTheDocument();
    expect(backend.refreshCalls).toBe(1);
  });

  it('renders placeholder modules without fabricating metrics', async () => {
    const backend = new FakeBackend();
    backend.addUser({ email: 'example@example.com', username: 'hai_nam' });
    backend.seedSession('example@example.com');
    renderApp(backend, '/settings');

    expect(await screen.findByRole('heading', { level: 1, name: 'Settings' })).toBeInTheDocument();
    expect(screen.getByText('Placeholder module')).toBeInTheDocument();
    expect(screen.getByText('Nothing here yet — on purpose.')).toBeInTheDocument();
    expect(screen.getByText(/intentionally empty/i)).toBeInTheDocument();
  });
});
