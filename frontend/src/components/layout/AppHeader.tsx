import { ChevronDown, Languages, LogOut, Menu, Moon, Sun, UserRound } from 'lucide-react';
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../../auth/AuthProvider';
import { useI18n, type Language } from '../../i18n';
import { pageLabelKeyForPath } from '../../routes/navigation';
import { useTheme } from '../../theme/ThemeProvider';
import { Avatar } from '../ui/Avatar';

const LANGUAGE_OPTIONS: Array<{
  code: Language;
  labelKey: 'menu.language.en' | 'menu.language.vn';
}> = [
  { code: 'en', labelKey: 'menu.language.en' },
  { code: 'vn', labelKey: 'menu.language.vn' },
];

interface AppHeaderProps {
  onOpenSidebar: () => void;
  sidebarOpen: boolean;
}

export function AppHeader({ onOpenSidebar, sidebarOpen }: AppHeaderProps) {
  const { user, logout } = useAuth();
  const { language, setLanguage, t } = useI18n();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const firstItemRef = useRef<HTMLButtonElement>(null);

  const closeMenu = useCallback((restoreFocus = false) => {
    setMenuOpen(false);
    if (restoreFocus) {
      triggerRef.current?.focus();
    }
  }, []);

  // Close the dropdown on outside pointer press or Escape.
  useEffect(() => {
    if (!menuOpen) return;
    const handlePointerDown = (event: globalThis.PointerEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    };
    const handleKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        closeMenu(true);
      }
    };
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [menuOpen, closeMenu]);

  // Move focus into the menu when it opens.
  useEffect(() => {
    if (menuOpen) {
      firstItemRef.current?.focus();
    }
  }, [menuOpen]);

  if (!user) {
    return null;
  }

  const nextTheme = theme === 'dark' ? 'light' : 'dark';
  const themeLabel = `Switch to ${nextTheme} theme`;

  const handleMenuKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(
      menuRef.current?.querySelectorAll<HTMLButtonElement>('[role^="menuitem"]:not(:disabled)') ?? [],
    );
    if (items.length === 0) return;
    const currentIndex = items.indexOf(document.activeElement as HTMLButtonElement);
    let nextIndex: number | null = null;

    if (event.key === 'ArrowDown') nextIndex = (currentIndex + 1) % items.length;
    if (event.key === 'ArrowUp') nextIndex = (currentIndex - 1 + items.length) % items.length;
    if (event.key === 'Home') nextIndex = 0;
    if (event.key === 'End') nextIndex = items.length - 1;
    if (event.key === 'Tab') {
      setMenuOpen(false);
      return;
    }
    if (nextIndex !== null) {
      event.preventDefault();
      items[nextIndex]?.focus();
    }
  };

  const handleTriggerKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setMenuOpen(true);
    }
  };

  const goToAccount = () => {
    setMenuOpen(false);
    navigate('/account');
  };

  const handleLogout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    setMenuOpen(false);
    await logout();
    navigate('/login?notice=signed-out', { replace: true });
  };

  return (
    <header className="app-header">
      <div className="app-header__left">
        <button
          type="button"
          className="icon-button app-header__menu"
          onClick={onOpenSidebar}
          aria-label="Open navigation"
          aria-controls="app-sidebar"
          aria-expanded={sidebarOpen}
        >
          <Menu size={21} aria-hidden="true" />
        </button>
        <div className="app-header__crumb" aria-label="Breadcrumb">
          <span className="app-header__crumb-root">Workspace</span>
          <span className="app-header__crumb-separator" aria-hidden="true">
            /
          </span>
          <span className="app-header__crumb-current">{t(pageLabelKeyForPath(location.pathname))}</span>
        </div>
      </div>

      <div className="app-header__controls">
        <div className="account-menu-anchor" ref={menuRef}>
          <div className="app-header__identity">
            <button
              ref={triggerRef}
              type="button"
              className="avatar-button"
              onClick={() => setMenuOpen((current) => !current)}
              onKeyDown={handleTriggerKeyDown}
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              aria-controls="account-menu"
              aria-label={t('menu.forUser', { username: user.username })}
            >
              <Avatar username={user.username} size="md" />
              <span className="avatar-button__chevron" aria-hidden="true">
                <ChevronDown size={13} strokeWidth={2.4} />
              </span>
            </button>
            <div className="app-header__identity-text">
              <span className="app-header__username">{user.username}</span>
              <span className="app-header__email">{user.email}</span>
            </div>
          </div>

          {menuOpen ? (
            <div
              id="account-menu"
              className="account-menu"
              role="menu"
              aria-label={t('menu.label')}
              onKeyDown={handleMenuKeyDown}
            >
              <div className="account-menu__identity">
                <Avatar username={user.username} size="md" />
                <div className="account-menu__identity-text">
                  <span className="account-menu__username">{user.username}</span>
                  <span className="account-menu__email">{user.email}</span>
                </div>
              </div>
              <div className="account-menu__divider" role="separator" />
              <button
                ref={firstItemRef}
                type="button"
                role="menuitem"
                className="account-menu__item"
                onClick={goToAccount}
              >
                <UserRound size={18} aria-hidden="true" />
                <span>{t('menu.account')}</span>
              </button>
              <div className="account-menu__divider" role="separator" />
              <div
                className="account-menu__languages"
                role="group"
                aria-labelledby="account-menu-languages-label"
              >
                <span id="account-menu-languages-label" className="account-menu__languages-label">
                  <Languages size={18} aria-hidden="true" />
                  <span>{t('menu.languages')}</span>
                </span>
                <div className="account-menu__language-options">
                  {LANGUAGE_OPTIONS.map((option) => (
                    <button
                      key={option.code}
                      type="button"
                      role="menuitemradio"
                      aria-checked={language === option.code}
                      className={`account-menu__language ${language === option.code ? 'is-active' : ''}`.trim()}
                      onClick={() => setLanguage(option.code)}
                    >
                      {t(option.labelKey)}
                    </button>
                  ))}
                </div>
              </div>
              <div className="account-menu__divider" role="separator" />
              <button
                type="button"
                role="menuitem"
                className="account-menu__item account-menu__item--danger"
                onClick={() => void handleLogout()}
                disabled={loggingOut}
              >
                <LogOut size={18} aria-hidden="true" />
                <span>{loggingOut ? t('menu.loggingOut') : t('menu.logout')}</span>
              </button>
            </div>
          ) : null}
        </div>

        <button
          type="button"
          className="icon-button theme-toggle"
          onClick={toggleTheme}
          aria-label={themeLabel}
          title={themeLabel}
        >
          {theme === 'dark' ? <Sun size={19} aria-hidden="true" /> : <Moon size={19} aria-hidden="true" />}
        </button>
      </div>
    </header>
  );
}
