import { ChartColumn, FileText, LayoutDashboard, Settings, type LucideIcon } from 'lucide-react';

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  placeholder?: boolean;
  section: 'workspace' | 'modules';
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard, section: 'workspace' },
  { to: '/analytics', label: 'Analytics', icon: ChartColumn, section: 'modules' },
  { to: '/reports', label: 'Reports', icon: FileText, section: 'modules' },
  { to: '/settings', label: 'Settings', icon: Settings, placeholder: true, section: 'modules' },
];

export interface PlaceholderModule {
  title: string;
  eyebrow: string;
  description: string;
  icon: LucideIcon;
  note: string;
}

export const PLACEHOLDER_MODULES: Record<'analytics' | 'reports' | 'settings', PlaceholderModule> = {
  analytics: {
    title: 'Analytics',
    eyebrow: 'Module placeholder',
    description: 'A reserved space for the charts and trends your product will measure.',
    icon: ChartColumn,
    note: 'This route is intentionally empty. Add real data sources and widgets when the feature is defined — no sample metrics live here.',
  },
  reports: {
    title: 'Reports',
    eyebrow: 'Module placeholder',
    description: 'A reserved space for exports, scheduled summaries, and shareable reports.',
    icon: FileText,
    note: 'This route is intentionally empty. Wire it to your reporting service when that workflow exists.',
  },
  settings: {
    title: 'Settings',
    eyebrow: 'Module placeholder',
    description: 'A reserved space for workspace preferences and configuration.',
    icon: Settings,
    note: 'This route is intentionally empty. Account-level settings already live on the Account page.',
  },
};

const PAGE_LABELS: Record<string, string> = {
  '/dashboard': 'Dashboard',
  '/analytics': 'Analytics',
  '/reports': 'Reports',
  '/settings': 'Settings',
  '/account': 'Account settings',
};

export function pageLabelForPath(pathname: string): string {
  if (pathname.startsWith('/reports/')) return 'Report';
  return PAGE_LABELS[pathname] ?? 'Workspace';
}
