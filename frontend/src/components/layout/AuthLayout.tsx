import { LayoutGrid, Moon, ShieldCheck, Sun } from 'lucide-react';
import type { ReactNode } from 'react';
import { useTheme } from '../../theme/ThemeProvider';
import { Logo } from '../ui/Logo';

export function AuthLayout({ children }: { children: ReactNode }) {
  const { theme, toggleTheme } = useTheme();
  const nextTheme = theme === 'dark' ? 'light' : 'dark';
  const themeLabel = `Switch to ${nextTheme} theme`;

  return (
    <div className="auth-shell">
      <aside className="auth-showcase" aria-label="About Lattice">
        <div className="auth-showcase__grid" aria-hidden="true" />
        <div className="auth-showcase__top">
          <Logo tone="on-dark" />
        </div>

        <div className="auth-showcase__body">
          <p className="eyebrow eyebrow--light">Operations workspace</p>
          <h1 className="auth-showcase__headline">
            Run the work.
            <span>Not the noise.</span>
          </h1>
          <p className="auth-showcase__lede">
            A calm, secure home for the dashboards your team builds next.
          </p>

          <ul className="auth-showcase__points">
            <li>
              <span className="showcase-icon" aria-hidden="true">
                <ShieldCheck size={18} />
              </span>
              <div>
                <strong>Secure by default</strong>
                <span>Short-lived access tokens. Refresh tokens stay in HttpOnly cookies.</span>
              </div>
            </li>
            <li>
              <span className="showcase-icon" aria-hidden="true">
                <LayoutGrid size={18} />
              </span>
              <div>
                <strong>Ready to extend</strong>
                <span>A responsive shell with guarded routes and components built to reuse.</span>
              </div>
            </li>
            <li>
              <span className="showcase-icon" aria-hidden="true">
                <Moon size={18} />
              </span>
              <div>
                <strong>Made for long days</strong>
                <span>Considered light and dark themes with accessible contrast throughout.</span>
              </div>
            </li>
          </ul>
        </div>

        <div className="auth-showcase__footer">
          <span>FastAPI</span>
          <span>PostgreSQL</span>
          <span>React</span>
          <span>TypeScript</span>
        </div>
      </aside>

      <main className="auth-main">
        <button
          type="button"
          className="icon-button theme-toggle auth-theme-toggle"
          onClick={toggleTheme}
          aria-label={themeLabel}
          title={themeLabel}
        >
          {theme === 'dark' ? <Sun size={19} aria-hidden="true" /> : <Moon size={19} aria-hidden="true" />}
        </button>
        <div className="auth-mobile-brand">
          <Logo tone="on-light" />
        </div>
        <div className="auth-panel">{children}</div>
        <p className="auth-main__footer">Starter template · v1.0.0</p>
      </main>
    </div>
  );
}
