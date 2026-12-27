import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { authStore } from '../auth/authStore';
import { vn } from '../i18n';
import { FakeBackend } from './fakeBackend';
import { renderApp } from './renderApp';

const EMAIL = 'hai.nam@example.com';
const USERNAME = 'hai_nam';
const CURRENT = 'StrongPassword123!';
const NEW = 'BrandNewPassword456!';

function setupAccount(options: { role?: 'admin' | 'manager' } = {}) {
  const backend = new FakeBackend();
  backend.addUser({ email: EMAIL, username: USERNAME, password: CURRENT, role: options.role ?? 'manager' });
  backend.seedSession(EMAIL);
  return backend;
}

async function openAccount(backend: FakeBackend) {
  renderApp(backend, '/account');
  await screen.findByRole('heading', { level: 1, name: 'Account settings' });
}

describe('Account page', () => {
  it('loads username, email, and role from GET /api/account/me instead of cached login values', async () => {
    const backend = setupAccount();
    // The startup refresh returns the original username; only /me returns this fresh value.
    backend.meTransform = (account) => ({ ...account, username: 'fresh_from_api' });
    await openAccount(backend);

    const header = screen.getByRole('banner');
    expect(within(header).getByText(USERNAME)).toBeInTheDocument();

    const profileCard = (await screen.findByText('Account information')).closest('.card') as HTMLElement;
    expect(await within(profileCard).findByText('fresh_from_api', { selector: 'dd' })).toBeInTheDocument();
    expect(within(profileCard).getByText(EMAIL, { selector: 'dd' })).toBeInTheDocument();
    expect(within(profileCard).getByText('Manager', { selector: '.role-chip' })).toBeInTheDocument();
    expect(within(profileCard).getByText('January 1, 2026')).toBeInTheDocument();
    expect(within(profileCard).getByText(/GET \/api\/account\/me/)).toBeInTheDocument();

    const meCalls = backend.requestsTo('/api/account/me', 'GET');
    expect(meCalls).toHaveLength(1);
    expect(meCalls[0].authorization).toMatch(/^Bearer access-/);
    // The profile never exposes password material.
    expect(profileCard.textContent ?? '').not.toMatch(/password_hash|password/i);
  });

  it('shows the Admin role for an admin user', async () => {
    const backend = setupAccount({ role: 'admin' });
    await openAccount(backend);
    const profileCard = (await screen.findByText('Account information')).closest('.card') as HTMLElement;
    expect(await within(profileCard).findByText('Admin', { selector: '.role-chip' })).toBeInTheDocument();
  });

  it('shows validation errors for an empty or mismatched password form', async () => {
    const backend = setupAccount();
    const user = userEvent.setup();
    await openAccount(backend);
    await screen.findByText('Account information');

    await user.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByText('Current password is required.')).toBeInTheDocument();
    expect(screen.getByText('Password is required.')).toBeInTheDocument();
    expect(screen.getByText('Please confirm your new password.')).toBeInTheDocument();
    expect(backend.requestsTo('/api/auth/change-password')).toHaveLength(0);

    await user.type(screen.getByLabelText('Current password'), CURRENT);
    await user.type(screen.getByLabelText('New password'), NEW);
    await user.type(screen.getByLabelText('Confirm new password'), 'DifferentPassword789!');
    await user.click(screen.getByRole('button', { name: 'Change password' }));

    expect(await screen.findByText('New passwords do not match.')).toBeInTheDocument();
    expect(backend.requestsTo('/api/auth/change-password')).toHaveLength(0);
  });

  it('shows a field-level error when the current password is incorrect', async () => {
    const backend = setupAccount();
    const user = userEvent.setup();
    await openAccount(backend);
    await screen.findByText('Account information');

    await user.type(screen.getByLabelText('Current password'), 'WrongCurrent123!');
    await user.type(screen.getByLabelText('New password'), NEW);
    await user.type(screen.getByLabelText('Confirm new password'), NEW);
    await user.click(screen.getByRole('button', { name: 'Change password' }));

    expect(await screen.findByText('Current password is incorrect.')).toBeInTheDocument();
    expect(screen.getByLabelText('Current password')).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByTestId('location')).toHaveTextContent('/account');
    // Still signed in after a failed attempt.
    expect(authStore.getState().status).toBe('authenticated');
  });

  it('uses Vietnamese account page strings once filled', async () => {
    const original = { ...vn };
    const vnDraft = vn as Record<string, string>;
    const draft: Record<string, string> = {
      'account.page.eyebrow': 'Hồ sơ của bạn',
      'account.page.description': 'Xem lại danh tính của phiên và giữ mật khẩu luôn mới.',
      'account.profile.eyebrow': 'Thông tin tài khoản',
      'account.profile.title': 'Hồ sơ',
      'account.profile.username': 'Tên đăng nhập',
      'account.profile.email': 'Email',
      'account.profile.role': 'Vai trò',
      'account.profile.memberSince': 'Thành viên từ',
      'account.profile.source': 'Được tải từ',
      'account.security.eyebrow': 'Bảo mật',
      'account.security.changePassword': 'Đổi mật khẩu',
      'account.security.note':
        'Đổi mật khẩu sẽ đăng xuất mọi phiên, kể cả phiên này. Bạn sẽ đăng nhập lại bằng mật khẩu mới.',
      'account.security.updating': 'Đang cập nhật mật khẩu…',
      'account.security.signingOut': 'Đang đăng xuất các phiên khác…',
      'account.security.fieldsHint': 'Kiểm tra các trường được đánh dấu và thử lại.',
      'account.form.currentPassword.label': 'Mật khẩu hiện tại',
      'account.form.currentPassword.placeholder': 'Nhập mật khẩu hiện tại',
      'account.form.newPassword.label': 'Mật khẩu mới',
      'account.form.newPassword.placeholder': 'Ít nhất 12 ký tự',
      'account.form.newPassword.reuse': 'Mật khẩu mới phải khác mật khẩu hiện tại.',
      'account.form.confirmPassword.label': 'Xác nhận mật khẩu mới',
      'account.form.confirmPassword.placeholder': 'Nhập lại mật khẩu mới',
      'account.form.confirmPassword.required': 'Vui lòng xác nhận mật khẩu mới.',
      'account.form.confirmPassword.mismatch': 'Mật khẩu mới không khớp.',
      'validation.required': '{label} là bắt buộc.',
      'validation.password.required': 'Mật khẩu là bắt buộc.',
      'passwordChecklist.aria': 'Yêu cầu mật khẩu',
      'passwordChecklist.uppercase': 'Chữ hoa',
      'passwordChecklist.met': ' — đạt',
      'passwordChecklist.notMet': ' — chưa đạt',
      'form.showField': 'Hiện {label}',
      'form.hideField': 'Ẩn {label}',
      'role.manager': 'Quản lý',
    };
    Object.assign(vn, draft);
    const backend = setupAccount();
    const user = userEvent.setup();
    try {
      renderApp(backend, '/account');
      await screen.findByRole('heading', { level: 1, name: 'Account settings' });
      await screen.findByText('Account information');

      await user.click(screen.getByRole('button', { name: `Account menu for ${USERNAME}` }));
      await user.click(within(screen.getByRole('menu')).getByRole('menuitemradio', { name: 'VN' }));

      expect(screen.getByText('Hồ sơ của bạn')).toBeInTheDocument();
      expect(screen.getByText('Xem lại danh tính của phiên và giữ mật khẩu luôn mới.')).toBeInTheDocument();
      expect(screen.getByText('Thông tin tài khoản')).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Hồ sơ' })).toBeInTheDocument();
      expect(screen.getByText('Tên đăng nhập')).toBeInTheDocument();
      expect(screen.getByText('Vai trò')).toBeInTheDocument();
      expect(screen.getByText('Thành viên từ')).toBeInTheDocument();
      expect(screen.getByText('Được tải từ')).toBeInTheDocument();
      expect(screen.getAllByText('Quản lý').length).toBeGreaterThan(0);
      expect(screen.getByText('Bảo mật')).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Đổi mật khẩu' })).toBeInTheDocument();
      expect(
        screen.getByText(
          'Đổi mật khẩu sẽ đăng xuất mọi phiên, kể cả phiên này. Bạn sẽ đăng nhập lại bằng mật khẩu mới.',
        ),
      ).toBeInTheDocument();
      expect(screen.getByLabelText('Mật khẩu hiện tại')).toHaveAttribute(
        'placeholder',
        'Nhập mật khẩu hiện tại',
      );
      expect(screen.getByLabelText('Mật khẩu mới')).toHaveAttribute('placeholder', 'Ít nhất 12 ký tự');
      expect(screen.getByLabelText('Xác nhận mật khẩu mới')).toHaveAttribute(
        'placeholder',
        'Nhập lại mật khẩu mới',
      );
      expect(screen.getByRole('button', { name: 'Hiện mật khẩu hiện tại' })).toBeInTheDocument();
      expect(screen.getByRole('list', { name: 'Yêu cầu mật khẩu' })).toBeInTheDocument();
      expect(screen.getByText('Chữ hoa')).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Đổi mật khẩu' }));
      expect(await screen.findByText('Mật khẩu hiện tại là bắt buộc.')).toBeInTheDocument();
      expect(screen.getByText('Mật khẩu là bắt buộc.')).toBeInTheDocument();
      expect(screen.getByText('Vui lòng xác nhận mật khẩu mới.')).toBeInTheDocument();
      expect(screen.getByText('Kiểm tra các trường được đánh dấu và thử lại.')).toBeInTheDocument();
    } finally {
      Object.keys(draft).forEach((key) => {
        delete vnDraft[key];
      });
      Object.assign(vn, original);
    }
  });

  it('changes the password, clears auth state, and redirects to login with success feedback', async () => {
    const backend = setupAccount();
    const user = userEvent.setup();
    await openAccount(backend);
    await screen.findByText('Account information');
    expect(authStore.getState().accessToken).toBeTruthy();

    await user.type(screen.getByLabelText('Current password'), CURRENT);
    await user.type(screen.getByLabelText('New password'), NEW);
    await user.type(screen.getByLabelText('Confirm new password'), NEW);
    await user.click(screen.getByRole('button', { name: 'Change password' }));

    expect(await screen.findByRole('heading', { name: 'Sign in to Lattice' })).toBeInTheDocument();
    expect(await screen.findByText('Password changed')).toBeInTheDocument();
    expect(screen.getByText(/Every session was signed out/i)).toBeInTheDocument();
    const locationAfterChange = screen.getByTestId('location').textContent ?? '';
    expect(locationAfterChange).toMatch(/^\/login\?/);
    expect(locationAfterChange).toContain('notice=password-changed');

    // Auth state is cleared and the old refresh cookie/session is gone.
    const state = authStore.getState();
    expect(state.status).toBe('unauthenticated');
    expect(state.accessToken).toBeNull();
    expect(state.user).toBeNull();
    expect(backend.refreshCookie).toBeNull();

    // The form is unmounted with no password values left in the DOM.
    expect(screen.queryByLabelText('Current password')).not.toBeInTheDocument();
    expect(document.body.textContent ?? '').not.toContain(NEW);

    const changeCalls = backend.requestsTo('/api/auth/change-password', 'POST');
    expect(changeCalls).toHaveLength(1);
    expect(changeCalls[0].body).toEqual({
      current_password: CURRENT,
      new_password: NEW,
      confirm_new_password: NEW,
    });
    await waitFor(() => expect(backend.user(EMAIL).password).toBe(NEW));
  });
});
