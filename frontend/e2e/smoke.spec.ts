import { expect, test } from '@playwright/test';

const PASSWORD = 'StrongPassword123!';
const NEW_PASSWORD = 'BrandNewPassword456!';

function initialsFor(username: string): string {
  const parts = username.trim().split(/[\s_.-]+/).filter(Boolean);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
}

test('signup → login → dashboard → account → change password → login → logout', async ({ page, context }) => {
  const suffix = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const email = `e2e_${suffix}@example.com`;
  const username = `e2e_${suffix}`;
  const newPassword = NEW_PASSWORD;

  // 1. Register a new account (signup redirects to login; it does not auto-login).
  await page.goto('/signup');
  await expect(page.getByRole('heading', { name: 'Start with a clean slate' })).toBeVisible();
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel('Username', { exact: true }).fill(username);
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByLabel('Confirm password', { exact: true }).fill(PASSWORD);
  await page.getByRole('button', { name: 'Create account' }).click();

  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByText('Account created')).toBeVisible();
  await expect(page.getByLabel('Email', { exact: true })).toHaveValue(email);

  // 2. Log in with the new credentials.
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();

  // 3. Dashboard welcome message appears.
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole('heading', { name: `Welcome back, ${username}!` })).toBeVisible();

  // 4. Header shows avatar initials, username, and email.
  const header = page.getByRole('banner');
  await expect(header.locator('.avatar')).toHaveText(initialsFor(username));
  await expect(header).toContainText(username);
  await expect(header).toContainText(email);

  // The refresh cookie is HttpOnly and path-scoped; auth tokens never reach JS-visible storage.
  const cookies = await context.cookies();
  const refreshCookie = cookies.find((cookie) => cookie.name === 'refresh_token');
  expect(refreshCookie).toBeTruthy();
  expect(refreshCookie?.httpOnly).toBe(true);
  expect(refreshCookie?.path).toBe('/api/auth');
  expect(refreshCookie?.sameSite).toBe('Lax');
  const browserVisible = await page.evaluate(() => ({
    local: { ...window.localStorage },
    session: { ...window.sessionStorage },
    cookie: document.cookie,
  }));
  const serializedVisible = JSON.stringify(browserVisible);
  expect(serializedVisible).not.toContain(refreshCookie?.value ?? '__missing__');
  expect(browserVisible.cookie).not.toContain('refresh_token');
  expect(serializedVisible).not.toMatch(/access[_-]?token|refresh[_-]?token/i);

  // Reload restores the session from the HttpOnly refresh cookie via one refresh call.
  await page.reload();
  await expect(page.getByRole('heading', { name: `Welcome back, ${username}!` })).toBeVisible();

  // 5. Open the avatar dropdown.
  await page.getByRole('button', { name: `Account menu for ${username}` }).click();
  const menu = page.getByRole('menu', { name: 'Account menu' });
  await expect(menu).toBeVisible();
  await expect(menu.getByRole('menuitem', { name: 'Account settings' })).toBeVisible();
  await expect(menu.getByRole('menuitem', { name: 'Logout' })).toBeVisible();

  // 6. Navigate to Account settings (not listed in the sidebar).
  const sidebar = page.getByRole('complementary', { name: 'Primary navigation' });
  await expect(sidebar.getByRole('link', { name: /account/i })).toHaveCount(0);
  await menu.getByRole('menuitem', { name: 'Account settings' }).click();
  await expect(page).toHaveURL(/\/account$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Account settings' })).toBeVisible();

  // 7. Account information comes from GET /api/account/me.
  const profileCard = page.locator('.account-card').filter({ hasText: 'Account information' });
  await expect(profileCard.getByText(email, { exact: true }).first()).toBeVisible();
  await expect(profileCard.getByText(username, { exact: true }).first()).toBeVisible();
  await expect(profileCard.locator('.role-chip')).toHaveText('Manager');
  await expect(profileCard.getByText(/Loaded from/i)).toBeVisible();

  // 8. Change the password.
  const securityCard = page.locator('.account-card').filter({ hasText: 'Change password' });
  await securityCard.getByLabel('Current password', { exact: true }).fill(PASSWORD);
  await securityCard.getByLabel('New password', { exact: true }).fill(newPassword);
  await securityCard.getByLabel('Confirm new password', { exact: true }).fill(newPassword);
  await securityCard.getByRole('button', { name: 'Change password' }).click();

  // 9. All sessions were revoked, so the user is signed out with clear feedback.
  await expect(page).toHaveURL(/\/login\?/);
  await expect(page.getByText('Password changed')).toBeVisible();
  await expect(page.getByText(/Every session was signed out/i)).toBeVisible();

  // The old session cookie is gone, and protected routes are inaccessible.
  expect((await context.cookies()).find((cookie) => cookie.name === 'refresh_token')).toBeFalsy();
  await page.goto('/dashboard');
  await expect(page).toHaveURL(/\/login\?next=%2Fdashboard$/);
  await expect(page.getByRole('heading', { name: 'Sign in to Lattice' })).toBeVisible();

  // 10. Log in with the new password (old password no longer works).
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByText('Invalid email or password.')).toBeVisible();

  await page.getByLabel('Password', { exact: true }).fill(newPassword);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole('heading', { name: `Welcome back, ${username}!` })).toBeVisible();

  // 11. Log out from the avatar dropdown.
  await page.getByRole('button', { name: `Account menu for ${username}` }).click();
  await page.getByRole('menuitem', { name: 'Logout' }).click();
  await expect(page).toHaveURL(/\/login\?notice=signed-out$/);
  await expect(page.getByText('Signed out')).toBeVisible();

  // 12. Protected routes are no longer accessible.
  await page.goto('/account');
  await expect(page).toHaveURL(/\/login\?next=%2Faccount$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Account settings' })).toHaveCount(0);
});
