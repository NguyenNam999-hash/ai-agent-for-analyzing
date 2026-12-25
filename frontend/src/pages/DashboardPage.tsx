import {
  ArrowRight,
  ArrowUpRight,
  ChartColumn,
  FileText,
  KeyRound,
  Layers,
  LayoutGrid,
  Settings,
  ShieldCheck,
  UserRound,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { useAuth } from '../auth/AuthProvider';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { roleLabel } from '../utils/user';

const UPCOMING = [
  {
    to: '/analytics',
    title: 'Analytics',
    text: 'Run the six-goal AI analysis and inspect evidence-backed findings.',
    icon: ChartColumn,
    placeholder: false,
  },
  {
    to: '/reports',
    title: 'Reports',
    text: 'Review saved analysis reports and export Markdown.',
    icon: FileText,
    placeholder: false,
  },
  {
    to: '/settings',
    title: 'Settings',
    text: 'Workspace preferences, ready for real configuration.',
    icon: Settings,
    placeholder: true,
  },
];

export function DashboardPage() {
  const { user } = useAuth();
  if (!user) return null;

  const today = new Intl.DateTimeFormat(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  }).format(new Date());

  const facts = [
    {
      label: 'Access level',
      value: roleLabel(user.role),
      note: 'Both template roles share the same workspace permissions.',
      icon: ShieldCheck,
      tone: 'forest',
    },
    {
      label: 'Session security',
      value: 'Memory-only',
      note: 'Access tokens stay in memory; refresh tokens live in HttpOnly cookies.',
      icon: KeyRound,
      tone: 'accent',
    },
    {
      label: 'Workspace routes',
      value: '4 pages',
      note: 'Dashboard, live analytics, saved reports, and one placeholder settings page.',
      icon: LayoutGrid,
      tone: 'blue',
    },
    {
      label: 'Layout',
      value: 'Responsive',
      note: 'Header, collapsible sidebar, and mobile drawer are ready for more pages.',
      icon: Layers,
      tone: 'sand',
    },
  ];

  return (
    <div className="page dashboard-page">
      <PageHeader
        eyebrow={`Overview · ${today}`}
        title={`Welcome back, ${user.username}!`}
        description="Your workspace is ready. Here is what the starter template gives you — and where to go next."
        actions={
          <Link to="/account" className="btn btn--secondary btn--md">
            <UserRound size={17} aria-hidden="true" />
            <span>Account settings</span>
          </Link>
        }
      />

      <section aria-labelledby="snapshot-heading">
        <div className="section-heading">
          <div>
            <h2 id="snapshot-heading" className="section-heading__title">
              Workspace snapshot
            </h2>
            <p className="section-heading__subtitle">
              Live facts about this template — not business metrics.
            </p>
          </div>
        </div>

        <div className="snapshot-grid">
          {facts.map((fact) => {
            const Icon = fact.icon;
            return (
              <Card key={fact.label} className="fact-card">
                <div className="fact-card__top">
                  <span className={`icon-tile icon-tile--${fact.tone}`} aria-hidden="true">
                    <Icon size={19} />
                  </span>
                  <span className="fact-card__label">{fact.label}</span>
                </div>
                <p className="fact-card__value">{fact.value}</p>
                <p className="fact-card__note">{fact.note}</p>
              </Card>
            );
          })}
        </div>
      </section>

      <div className="dashboard-lower">
        <Card className="start-panel" padding="lg">
          <div className="panel-heading">
            <div>
              <p className="eyebrow">Getting started</p>
              <h2 className="panel-title">Make this workspace yours</h2>
            </div>
            <span className="pill pill--accent">3 steps</span>
          </div>

          <ol className="start-steps">
            <li>
              <span className="start-steps__number">01</span>
              <div className="start-steps__copy">
                <h3>Check your account</h3>
                <p>Review the profile returned by the API, then rotate your password from Account settings.</p>
                <Link to="/account" className="text-link">
                  Open Account settings <ArrowUpRight size={15} aria-hidden="true" />
                </Link>
              </div>
            </li>
            <li>
              <span className="start-steps__number">02</span>
              <div className="start-steps__copy">
                <h3>Try the shell</h3>
                <p>Collapse the sidebar, switch the theme, open the avatar menu, or resize down to the mobile drawer.</p>
              </div>
            </li>
            <li>
              <span className="start-steps__number">03</span>
              <div className="start-steps__copy">
                <h3>Build your first module</h3>
                <p>Add a protected route, an API endpoint, and a card backed by real data. The placeholder pages show where to start.</p>
              </div>
            </li>
          </ol>
        </Card>

        <Card className="upcoming-panel" padding="lg">
          <div className="panel-heading">
            <div>
              <p className="eyebrow">Workspace modules</p>
              <h2 className="panel-title">Analytics tools</h2>
            </div>
          </div>
          <ul className="upcoming-list">
            {UPCOMING.map((item) => {
              const Icon = item.icon;
              return (
                <li key={item.to}>
                  <Link to={item.to} className="upcoming-row">
                    <span className="icon-tile icon-tile--soft" aria-hidden="true">
                      <Icon size={18} />
                    </span>
                    <span className="upcoming-row__copy">
                      <span className="upcoming-row__title">
                        {item.title}
                        {item.placeholder ? <span className="pill pill--muted">Placeholder</span> : null}
                      </span>
                      <span className="upcoming-row__text">{item.text}</span>
                    </span>
                    <ArrowRight size={17} className="upcoming-row__arrow" aria-hidden="true" />
                  </Link>
                </li>
              );
            })}
          </ul>
          <p className="panel-footnote">
            Analytics and Reports are backed by the retail_vn benchmark. Settings remains a placeholder until needed.
          </p>
        </Card>
      </div>
    </div>
  );
}
