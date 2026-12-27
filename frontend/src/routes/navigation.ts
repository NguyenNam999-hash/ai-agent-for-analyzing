import { ChartColumn, FileText, LayoutDashboard, Settings, type LucideIcon } from 'lucide-react';
import type { TranslationKey } from '../i18n';

export interface NavItem {
  to: string;
  labelKey: TranslationKey;
  icon: LucideIcon;
  placeholder?: boolean;
  section: 'workspace' | 'modules';
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/dashboard', labelKey: 'menu.dashboard', icon: LayoutDashboard, section: 'workspace' },
  { to: '/analytics', labelKey: 'menu.analytics', icon: ChartColumn, section: 'modules' },
  { to: '/reports', labelKey: 'menu.reports', icon: FileText, section: 'modules' },
  { to: '/settings', labelKey: 'menu.settings', icon: Settings, placeholder: true, section: 'modules' },
];

export interface PlaceholderModule {
  titleKey: TranslationKey;
  eyebrow: string;
  description: string;
  icon: LucideIcon;
  note: string;
}

export const PLACEHOLDER_MODULES: Record<'analytics' | 'reports' | 'settings', PlaceholderModule> = {
  analytics: {
    titleKey: 'menu.analytics',
    eyebrow: 'Module placeholder',
    description: 'A reserved space for the charts and trends your product will measure.',
    icon: ChartColumn,
    note: 'This route is intentionally empty. Add real data sources and widgets when the feature is defined — no sample metrics live here.',
  },
  reports: {
    titleKey: 'menu.reports',
    eyebrow: 'Module placeholder',
    description: 'A reserved space for exports, scheduled summaries, and shareable reports.',
    icon: FileText,
    note: 'This route is intentionally empty. Wire it to your reporting service when that workflow exists.',
  },
  settings: {
    titleKey: 'menu.settings',
    eyebrow: 'Module placeholder',
    description: 'A reserved space for workspace preferences and configuration.',
    icon: Settings,
    note: 'This route is intentionally empty. Account-level settings already live on the Account page.',
  },
};

const PAGE_LABEL_KEYS: Record<string, TranslationKey> = {
  '/dashboard': 'menu.dashboard',
  '/analytics': 'menu.analytics',
  '/reports': 'menu.reports',
  '/settings': 'menu.settings',
  '/account': 'menu.account',
};

export function pageLabelKeyForPath(pathname: string): TranslationKey {
  if (pathname.startsWith('/reports/')) return 'breadcrumb.report';
  return PAGE_LABEL_KEYS[pathname] ?? 'breadcrumb.workspace';
}
