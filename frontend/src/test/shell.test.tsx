import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { authStore } from '../auth/authStore';
import { FakeBackend } from './fakeBackend';
import { renderApp } from './renderApp';

const EMAIL = 'hai.nam@example.com';
const USERNAME = 'hai_nam';

function setupAuthenticated() {
  const backend = new FakeBackend();
  backend.addUser({ email: EMAIL, username: USERNAME });
  backend.seedSession(EMAIL);
  return backend;
}

describe('Authenticated shell', () => {
  it('opens the avatar dropdown, moves focus into it, closes on Escape, and restores focus', async () => {
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    renderApp(backend, '/dashboard');
    await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });

    const trigger = screen.getByRole('button', { name: `Account menu for ${USERNAME}` });
    expect(trigger).toHaveAttribute('aria-haspopup', 'menu');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    await user.click(trigger);
    const menu = screen.getByRole('menu', { name: 'Account menu' });
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    const accountItem = within(menu).getByRole('menuitem', { name: 'Account settings' });
    const logoutItem = within(menu).getByRole('menuitem', { name: 'Logout' });
    expect(accountItem).toBeInTheDocument();
    expect(logoutItem).toBeInTheDocument();
    await waitFor(() => expect(accountItem).toHaveFocus());

    // Arrow keys cycle between menu items.
    await user.keyboard('{ArrowDown}');
    expect(logoutItem).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    expect(accountItem).toHaveFocus();
    await user.keyboard('{ArrowUp}');
    expect(logoutItem).toHaveFocus();

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(trigger).toHaveFocus();
  });

  it('closes the avatar dropdown when clicking outside', async () => {
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    renderApp(backend, '/dashboard');
    const heading = await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });

    const trigger = screen.getByRole('button', { name: `Account menu for ${USERNAME}` });
    await user.click(trigger);
    expect(screen.getByRole('menu')).toBeInTheDocument();

    await user.click(heading);
    await waitFor(() => expect(screen.queryByRole('menu')).not.toBeInTheDocument());
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
  });

  it('navigates to Account settings from the avatar dropdown', async () => {
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    renderApp(backend, '/dashboard');
    await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });

    await user.click(screen.getByRole('button', { name: `Account menu for ${USERNAME}` }));
    await user.click(screen.getByRole('menuitem', { name: 'Account settings' }));

    expect(await screen.findByRole('heading', { level: 1, name: 'Account settings' })).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/account');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(backend.requestsTo('/api/account/me', 'GET')).toHaveLength(1);
  });

  it('logs out via the API, clears in-memory auth state, and redirects to login', async () => {
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    renderApp(backend, '/dashboard');
    await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });
    const tokenBefore = authStore.getState().accessToken;
    expect(tokenBefore).toBeTruthy();

    await user.click(screen.getByRole('button', { name: `Account menu for ${USERNAME}` }));
    await user.click(screen.getByRole('menuitem', { name: 'Logout' }));

    expect(await screen.findByRole('heading', { name: 'Sign in to Lattice' })).toBeInTheDocument();
    expect(screen.getByText('Signed out')).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/login?notice=signed-out');

    const state = authStore.getState();
    expect(state.status).toBe('unauthenticated');
    expect(state.accessToken).toBeNull();
    expect(state.user).toBeNull();

    const logoutCalls = backend.requestsTo('/api/auth/logout', 'POST');
    expect(logoutCalls).toHaveLength(1);
    expect(logoutCalls[0].credentials).toBe('include');
    expect(logoutCalls[0].authorization).toBe(`Bearer ${tokenBefore}`);
    expect(backend.refreshCookie).toBeNull();

    // Protected routes are no longer reachable.
    expect(screen.queryByRole('heading', { name: `Welcome back, ${USERNAME}!` })).not.toBeInTheDocument();
  });

  it('lists Dashboard and placeholder modules in the sidebar, but never Account', async () => {
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    renderApp(backend, '/dashboard');
    await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });

    const sidebar = screen.getByRole('complementary', { name: 'Primary navigation' });
    expect(within(sidebar).getByRole('link', { name: 'Dashboard' })).toHaveClass('is-active');
    expect(within(sidebar).getByRole('link', { name: 'Dashboard' })).toHaveAttribute('aria-current', 'page');
    for (const label of ['Analytics', 'Reports', 'Settings']) {
      expect(within(sidebar).getByRole('link', { name: new RegExp(`^${label}`) })).toBeInTheDocument();
    }
    expect(within(sidebar).queryByRole('link', { name: /account/i })).not.toBeInTheDocument();
    expect(within(sidebar).getAllByText('Soon')).toHaveLength(1);

    // Active state follows the current route.
    await user.click(within(sidebar).getByRole('link', { name: /^Analytics/ }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Purchasing Behavior Analyst' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('link', { name: /^Analytics/ })).toHaveClass('is-active');
    expect(within(sidebar).getByRole('link', { name: 'Dashboard' })).not.toHaveClass('is-active');
    expect(within(sidebar).getByRole('link', { name: 'Dashboard' })).not.toHaveAttribute('aria-current');
  });

  it('opens and closes the mobile sidebar drawer and closes it after navigation', async () => {
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    renderApp(backend, '/dashboard');
    await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });

    const sidebar = screen.getByRole('complementary', { name: 'Primary navigation' });
    const openButton = screen.getByRole('button', { name: 'Open navigation' });
    expect(openButton).toHaveAttribute('aria-expanded', 'false');
    expect(sidebar).not.toHaveClass('is-open');

    await user.click(openButton);
    expect(openButton).toHaveAttribute('aria-expanded', 'true');
    expect(sidebar).toHaveClass('is-open');
    expect(screen.getByRole('button', { name: 'Close navigation overlay' })).toBeInTheDocument();

    await user.click(within(sidebar).getByRole('button', { name: 'Close navigation' }));
    expect(openButton).toHaveAttribute('aria-expanded', 'false');
    expect(sidebar).not.toHaveClass('is-open');

    await user.click(openButton);
    expect(sidebar).toHaveClass('is-open');
    await user.keyboard('{Escape}');
    expect(sidebar).not.toHaveClass('is-open');
    expect(openButton).toHaveAttribute('aria-expanded', 'false');

    await user.click(openButton);
    await user.click(within(sidebar).getByRole('link', { name: /^Reports/ }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Reports' })).toBeInTheDocument();
    expect(sidebar).not.toHaveClass('is-open');
    expect(openButton).toHaveAttribute('aria-expanded', 'false');
  });

  it('collapses and expands the desktop sidebar and remembers the preference', async () => {
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    renderApp(backend, '/dashboard');
    await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });

    await user.click(screen.getByRole('button', { name: 'Collapse sidebar' }));
    expect(document.querySelector('.app-shell')).toHaveClass('is-sidebar-collapsed');
    expect(window.localStorage.getItem('lattice-sidebar-collapsed')).toBe('true');
    expect(screen.getByRole('button', { name: 'Expand sidebar' })).toHaveAttribute('aria-expanded', 'false');

    await user.click(screen.getByRole('button', { name: 'Expand sidebar' }));
    expect(document.querySelector('.app-shell')).not.toHaveClass('is-sidebar-collapsed');
    expect(window.localStorage.getItem('lattice-sidebar-collapsed')).toBe('false');
  });

  it('offers the theme toggle on public pages too', async () => {
    const backend = new FakeBackend();
    const user = userEvent.setup();
    renderApp(backend, '/login');
    await screen.findByRole('heading', { name: 'Sign in to Lattice' });

    await user.click(screen.getByRole('button', { name: 'Switch to dark theme' }));
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(screen.getByRole('button', { name: 'Switch to light theme' })).toBeInTheDocument();
  });
});
