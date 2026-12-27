import { PanelLeftClose, PanelLeftOpen, X } from 'lucide-react';
import { NavLink } from 'react-router-dom';
import { useI18n } from '../../i18n';
import { NAV_ITEMS, type NavItem } from '../../routes/navigation';
import { Logo } from '../ui/Logo';

interface AppSidebarProps {
  collapsed: boolean;
  onToggleCollapsed: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

function SidebarLink({
  item,
  collapsed,
  onNavigate,
}: {
  item: NavItem;
  collapsed: boolean;
  onNavigate: () => void;
}) {
  const { t } = useI18n();
  const Icon = item.icon;
  const label = t(item.labelKey);
  return (
    <NavLink
      to={item.to}
      end
      title={collapsed ? label : undefined}
      aria-label={collapsed ? label : undefined}
      onClick={onNavigate}
      className={({ isActive }) => `sidebar__link ${isActive ? 'is-active' : ''}`}
    >
      <Icon size={19} strokeWidth={1.9} aria-hidden="true" className="sidebar__icon" />
      <span className="sidebar__link-label">{label}</span>
      {item.placeholder && !collapsed ? <span className="sidebar__badge">{t('menu.soon')}</span> : null}
    </NavLink>
  );
}

export function AppSidebar({ collapsed, onToggleCollapsed, mobileOpen, onCloseMobile }: AppSidebarProps) {
  const { t } = useI18n();
  const workspaceItems = NAV_ITEMS.filter((item) => item.section === 'workspace');
  const moduleItems = NAV_ITEMS.filter((item) => item.section === 'modules');

  return (
    <aside
      id="app-sidebar"
      className={`sidebar ${collapsed ? 'is-collapsed' : ''} ${mobileOpen ? 'is-open' : ''}`.trim()}
      aria-label="Primary navigation"
    >
      <div className="sidebar__top">
        <NavLink
          to="/dashboard"
          className="sidebar__brand"
          aria-label="Lattice — dashboard"
          onClick={onCloseMobile}
        >
          <Logo tone="on-dark" compact={collapsed} showTagline={false} />
        </NavLink>
        <button
          type="button"
          className="sidebar__icon-button sidebar__collapse"
          onClick={onToggleCollapsed}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-expanded={!collapsed}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          {collapsed ? (
            <PanelLeftOpen size={19} aria-hidden="true" />
          ) : (
            <PanelLeftClose size={19} aria-hidden="true" />
          )}
        </button>
        <button
          type="button"
          className="sidebar__icon-button sidebar__mobile-close"
          onClick={onCloseMobile}
          aria-label="Close navigation"
        >
          <X size={20} aria-hidden="true" />
        </button>
      </div>

      <nav className="sidebar__nav" aria-label="Main navigation">
        <p className="sidebar__label">
          {collapsed ? <span className="sr-only">{t('menu.workspace')}</span> : t('menu.workspace')}
        </p>
        <ul className="sidebar__list">
          {workspaceItems.map((item) => (
            <li key={item.to}>
              <SidebarLink item={item} collapsed={collapsed} onNavigate={onCloseMobile} />
            </li>
          ))}
        </ul>

        <p className="sidebar__label sidebar__label--spaced">
          {collapsed ? <span className="sr-only">{t('menu.modules')}</span> : t('menu.modules')}
        </p>
        <ul className="sidebar__list">
          {moduleItems.map((item) => (
            <li key={item.to}>
              <SidebarLink item={item} collapsed={collapsed} onNavigate={onCloseMobile} />
            </li>
          ))}
        </ul>
      </nav>

      <div className="sidebar__footer">
        <div className="sidebar__note" title={collapsed ? 'Starter template · v1.0.0' : undefined}>
          <span className="sidebar__note-mark" aria-hidden="true" />
          {!collapsed ? (
            <span className="sidebar__note-text">
              <strong>Starter template</strong>
              <span>v1.0.0 · Ready to extend</span>
            </span>
          ) : null}
        </div>
      </div>
    </aside>
  );
}
