import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { authStore } from '../auth/authStore';
import { vn } from '../i18n';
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
    const enOption = within(menu).getByRole('menuitemradio', { name: 'EN' });
    const vnOption = within(menu).getByRole('menuitemradio', { name: 'VN' });
    expect(accountItem).toBeInTheDocument();
    expect(logoutItem).toBeInTheDocument();
    expect(enOption).toBeInTheDocument();
    expect(vnOption).toBeInTheDocument();
    await waitFor(() => expect(accountItem).toHaveFocus());

    // Arrow keys cycle between all menu items, including the language options.
    await user.keyboard('{ArrowDown}');
    expect(enOption).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    expect(vnOption).toHaveFocus();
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

  it('switches between English and Vietnamese from the account menu and remembers the choice', async () => {
    const originalMenuDashboard = vn['menu.dashboard'];
    const originalPageDashboard = vn['page.dashboard'];
    vn['menu.dashboard'] = '';
    vn['page.dashboard'] = '';
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    try {
      renderApp(backend, '/dashboard');
      await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });

      await user.click(screen.getByRole('button', { name: `Account menu for ${USERNAME}` }));
      const menu = screen.getByRole('menu', { name: 'Account menu' });
      expect(within(menu).getByText('Languages')).toBeInTheDocument();
      const enOption = within(menu).getByRole('menuitemradio', { name: 'EN' });
      const vnOption = within(menu).getByRole('menuitemradio', { name: 'VN' });
      expect(enOption).toHaveAttribute('aria-checked', 'true');
      expect(vnOption).toHaveAttribute('aria-checked', 'false');

      await user.click(vnOption);
      expect(vnOption).toHaveAttribute('aria-checked', 'true');
      expect(enOption).toHaveAttribute('aria-checked', 'false');
      expect(window.localStorage.getItem('lattice-language')).toBe('vn');
      expect(document.documentElement.lang).toBe('vi');

      // Empty Vietnamese entries fall back to English until translations are filled in.
      const sidebar = screen.getByRole('complementary', { name: 'Primary navigation' });
      expect(within(sidebar).getByRole('link', { name: 'Dashboard' })).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: `Welcome back, ${USERNAME}!` })).toBeInTheDocument();

      await user.click(enOption);
      expect(enOption).toHaveAttribute('aria-checked', 'true');
      expect(vnOption).toHaveAttribute('aria-checked', 'false');
      expect(window.localStorage.getItem('lattice-language')).toBe('en');
      expect(document.documentElement.lang).toBe('en');
    } finally {
      vn['menu.dashboard'] = originalMenuDashboard;
      vn['page.dashboard'] = originalPageDashboard;
    }
  });

  it('uses Vietnamese strings for sidebar, dashboard quick links, and page h1s once filled', async () => {
    const original = { ...vn };
    vn['menu.dashboard'] = 'Bảng điều khiển';
    vn['menu.analytics'] = 'Phân tích';
    vn['menu.reports'] = 'Báo cáo';
    vn['menu.settings'] = 'Cài đặt';
    vn['page.dashboard'] = 'Chào mừng trở lại, {username}!';
    vn['page.analytics'] = 'Nhà phân tích hành vi mua hàng';
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    try {
      renderApp(backend, '/dashboard');
      await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });

      await user.click(screen.getByRole('button', { name: `Account menu for ${USERNAME}` }));
      await user.click(within(screen.getByRole('menu')).getByRole('menuitemradio', { name: 'VN' }));

      const sidebar = screen.getByRole('complementary', { name: 'Primary navigation' });
      expect(within(sidebar).getByRole('link', { name: 'Bảng điều khiển' })).toHaveClass('is-active');
      expect(within(sidebar).getByRole('link', { name: /^Phân tích/ })).toBeInTheDocument();
      expect(within(sidebar).getByRole('link', { name: /^Báo cáo/ })).toBeInTheDocument();
      expect(within(sidebar).getByRole('link', { name: /^Cài đặt/ })).toBeInTheDocument();
      expect(screen.getByRole('heading', { level: 1, name: `Chào mừng trở lại, ${USERNAME}!` })).toBeInTheDocument();
      expect(screen.getAllByText('Phân tích').length).toBeGreaterThan(0);
      expect(screen.getAllByText('Báo cáo').length).toBeGreaterThan(0);
      expect(screen.getAllByText('Cài đặt').length).toBeGreaterThan(0);

      await user.click(within(sidebar).getByRole('link', { name: /^Phân tích/ }));
      expect(
        await screen.findByRole('heading', { level: 1, name: 'Nhà phân tích hành vi mua hàng' }),
      ).toBeInTheDocument();

      await user.click(within(sidebar).getByRole('link', { name: /^Báo cáo/ }));
      expect(await screen.findByRole('heading', { level: 1, name: 'Báo cáo' })).toBeInTheDocument();

      await user.click(within(sidebar).getByRole('link', { name: /^Cài đặt/ }));
      expect(await screen.findByRole('heading', { level: 1, name: 'Cài đặt' })).toBeInTheDocument();
    } finally {
      Object.assign(vn, original);
    }
  });

  it('uses Vietnamese dashboard snapshot strings once filled', async () => {
    const original = { ...vn };
    const vnDraft = vn as Record<string, string>;
    const draft: Record<string, string> = {
      'dashboard.overview': 'Tổng quan · {date}',
      'dashboard.description': 'Không gian làm việc của bạn đã sẵn sàng.',
      'dashboard.snapshot.title': 'Ảnh chụp nhanh không gian làm việc',
      'dashboard.snapshot.subtitle': 'Thông tin thực tế về mẫu này — không phải chỉ số kinh doanh.',
      'dashboard.accessLevel.label': 'Cấp độ truy cập',
      'dashboard.accessLevel.note': 'Cả hai vai trò của mẫu đều có cùng quyền trong không gian làm việc.',
      'dashboard.sessionSecurity.label': 'Bảo mật phiên',
      'dashboard.sessionSecurity.value': 'Chỉ lưu trong bộ nhớ',
      'dashboard.sessionSecurity.note': 'Mã truy cập nằm trong bộ nhớ; mã làm mới nằm trong cookie HttpOnly.',
      'dashboard.workspaceRoutes.label': 'Các trang trong không gian làm việc',
      'dashboard.workspaceRoutes.value': '4 trang',
      'dashboard.workspaceRoutes.note': 'Bảng điều khiển, phân tích trực tiếp, báo cáo đã lưu và một trang cài đặt tạm thời.',
      'dashboard.layout.label': 'Bố cục',
      'dashboard.layout.value': 'Tự thích ứng',
      'dashboard.layout.note': 'Thanh tiêu đề, thanh bên thu gọn và ngăn kéo di động đã sẵn sàng cho nhiều trang hơn.',
      'role.manager': 'Quản lý',
    };
    Object.assign(vn, draft);
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    try {
      renderApp(backend, '/dashboard');
      await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });

      await user.click(screen.getByRole('button', { name: `Account menu for ${USERNAME}` }));
      await user.click(within(screen.getByRole('menu')).getByRole('menuitemradio', { name: 'VN' }));

      expect(screen.getByText(/^Tổng quan · /)).toBeInTheDocument();
      expect(screen.getByText('Không gian làm việc của bạn đã sẵn sàng.')).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Ảnh chụp nhanh không gian làm việc' })).toBeInTheDocument();
      expect(
        screen.getByText('Thông tin thực tế về mẫu này — không phải chỉ số kinh doanh.'),
      ).toBeInTheDocument();
      expect(screen.getByText('Cấp độ truy cập')).toBeInTheDocument();
      expect(screen.getByText('Quản lý')).toBeInTheDocument();
      expect(screen.getByText('Bảo mật phiên')).toBeInTheDocument();
      expect(screen.getByText('Chỉ lưu trong bộ nhớ')).toBeInTheDocument();
      expect(screen.getByText('Các trang trong không gian làm việc')).toBeInTheDocument();
      expect(screen.getByText('4 trang')).toBeInTheDocument();
      expect(screen.getByText('Bố cục')).toBeInTheDocument();
      expect(screen.getByText('Tự thích ứng')).toBeInTheDocument();
    } finally {
      Object.keys(draft).forEach((key) => {
        delete vnDraft[key];
      });
      Object.assign(vn, original);
    }
  });

  it('uses Vietnamese dashboard lower section strings once filled', async () => {
    const original = { ...vn };
    const vnDraft = vn as Record<string, string>;
    const draft: Record<string, string> = {
      'dashboard.gettingStarted.eyebrow': 'Bắt đầu',
      'dashboard.gettingStarted.title': 'Biến không gian làm việc này thành của bạn',
      'dashboard.gettingStarted.steps': '3 bước',
      'dashboard.gettingStarted.step1.title': 'Kiểm tra tài khoản của bạn',
      'dashboard.gettingStarted.step1.description':
        'Xem hồ sơ do API trả về, sau đó đổi mật khẩu từ Cài đặt tài khoản.',
      'dashboard.gettingStarted.step1.link': 'Mở {account}',
      'dashboard.gettingStarted.step2.title': 'Thử giao diện',
      'dashboard.gettingStarted.step2.description':
        'Thu gọn thanh bên, chuyển giao diện, mở menu tài khoản hoặc thu nhỏ xuống ngăn kéo di động.',
      'dashboard.gettingStarted.step3.title': 'Xây dựng mô-đun đầu tiên của bạn',
      'dashboard.gettingStarted.step3.description':
        'Thêm tuyến được bảo vệ, điểm cuối API và thẻ dùng dữ liệu thật. Các trang tạm thời cho biết nơi bắt đầu.',
      'dashboard.modules.eyebrow': 'Mô-đun không gian làm việc',
      'dashboard.modules.title': 'Công cụ phân tích',
      'dashboard.modules.analytics.description':
        'Chạy phân tích AI sáu mục tiêu và xem các phát hiện có bằng chứng.',
      'dashboard.modules.reports.description': 'Xem lại báo cáo phân tích đã lưu và xuất Markdown.',
      'dashboard.modules.settings.description':
        'Tùy chọn không gian làm việc, sẵn sàng cho cấu hình thực tế.',
      'dashboard.modules.placeholder': 'Tạm thời',
      'dashboard.modules.footnote':
        'Phân tích và Báo cáo dựa trên bộ dữ liệu retail_vn. Cài đặt vẫn là trang tạm thời cho đến khi cần.',
    };
    Object.assign(vn, draft);
    const backend = setupAuthenticated();
    const user = userEvent.setup();
    try {
      renderApp(backend, '/dashboard');
      await screen.findByRole('heading', { name: `Welcome back, ${USERNAME}!` });

      await user.click(screen.getByRole('button', { name: `Account menu for ${USERNAME}` }));
      await user.click(within(screen.getByRole('menu')).getByRole('menuitemradio', { name: 'VN' }));

      expect(screen.getByText('Bắt đầu')).toBeInTheDocument();
      expect(
        screen.getByRole('heading', { name: 'Biến không gian làm việc này thành của bạn' }),
      ).toBeInTheDocument();
      expect(screen.getByText('3 bước')).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Kiểm tra tài khoản của bạn' })).toBeInTheDocument();
      expect(
        screen.getByText('Xem hồ sơ do API trả về, sau đó đổi mật khẩu từ Cài đặt tài khoản.'),
      ).toBeInTheDocument();
      expect(screen.getByRole('link', { name: 'Mở Cài đặt tài khoản' })).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Thử giao diện' })).toBeInTheDocument();
      expect(
        screen.getByText(
          'Thu gọn thanh bên, chuyển giao diện, mở menu tài khoản hoặc thu nhỏ xuống ngăn kéo di động.',
        ),
      ).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Xây dựng mô-đun đầu tiên của bạn' })).toBeInTheDocument();
      expect(
        screen.getByText(
          'Thêm tuyến được bảo vệ, điểm cuối API và thẻ dùng dữ liệu thật. Các trang tạm thời cho biết nơi bắt đầu.',
        ),
      ).toBeInTheDocument();

      expect(screen.getByText('Mô-đun không gian làm việc')).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Công cụ phân tích' })).toBeInTheDocument();
      expect(
        screen.getByText('Chạy phân tích AI sáu mục tiêu và xem các phát hiện có bằng chứng.'),
      ).toBeInTheDocument();
      expect(screen.getByText('Xem lại báo cáo phân tích đã lưu và xuất Markdown.')).toBeInTheDocument();
      expect(
        screen.getByText('Tùy chọn không gian làm việc, sẵn sàng cho cấu hình thực tế.'),
      ).toBeInTheDocument();
      expect(screen.getByText('Tạm thời')).toBeInTheDocument();
      expect(
        screen.getByText(
          'Phân tích và Báo cáo dựa trên bộ dữ liệu retail_vn. Cài đặt vẫn là trang tạm thời cho đến khi cần.',
        ),
      ).toBeInTheDocument();
    } finally {
      Object.keys(draft).forEach((key) => {
        delete vnDraft[key];
      });
      Object.assign(vn, original);
    }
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
