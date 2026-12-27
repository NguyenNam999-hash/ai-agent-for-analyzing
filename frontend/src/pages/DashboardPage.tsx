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
import { useI18n, type TranslationKey } from '../i18n';
import { roleLabel } from '../utils/user';

const UPCOMING: Array<{
  to: string;
  titleKey: TranslationKey;
  descriptionKey: TranslationKey;
  icon: typeof ChartColumn;
  placeholder: boolean;
}> = [
  {
    to: '/analytics',
    titleKey: 'menu.analytics',
    descriptionKey: 'dashboard.modules.analytics.description',
    icon: ChartColumn,
    placeholder: false,
  },
  {
    to: '/reports',
    titleKey: 'menu.reports',
    descriptionKey: 'dashboard.modules.reports.description',
    icon: FileText,
    placeholder: false,
  },
  {
    to: '/settings',
    titleKey: 'menu.settings',
    descriptionKey: 'dashboard.modules.settings.description',
    icon: Settings,
    placeholder: true,
  },
];

export function DashboardPage() {
  const { user } = useAuth();
  const { t } = useI18n();
  if (!user) return null;

  const today = new Intl.DateTimeFormat(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  }).format(new Date());

  const roleKeyByRole: Record<string, TranslationKey> = {
    admin: 'role.admin',
    manager: 'role.manager',
  };
  const roleKey = roleKeyByRole[user.role];

  const facts = [
    {
      labelKey: 'dashboard.accessLevel.label' as const,
      value: roleKey ? t(roleKey) : roleLabel(user.role),
      noteKey: 'dashboard.accessLevel.note' as const,
      icon: ShieldCheck,
      tone: 'forest',
    },
    {
      labelKey: 'dashboard.sessionSecurity.label' as const,
      value: t('dashboard.sessionSecurity.value'),
      noteKey: 'dashboard.sessionSecurity.note' as const,
      icon: KeyRound,
      tone: 'accent',
    },
    {
      labelKey: 'dashboard.workspaceRoutes.label' as const,
      value: t('dashboard.workspaceRoutes.value'),
      noteKey: 'dashboard.workspaceRoutes.note' as const,
      icon: LayoutGrid,
      tone: 'blue',
    },
    {
      labelKey: 'dashboard.layout.label' as const,
      value: t('dashboard.layout.value'),
      noteKey: 'dashboard.layout.note' as const,
      icon: Layers,
      tone: 'sand',
    },
  ];

  return (
    <div className="page dashboard-page">
      <PageHeader
        eyebrow={t('dashboard.overview', { date: today })}
        title={t('page.dashboard', { username: user.username })}
        description={t('dashboard.description')}
        actions={
          <Link to="/account" className="btn btn--secondary btn--md">
            <UserRound size={17} aria-hidden="true" />
            <span>{t('menu.account')}</span>
          </Link>
        }
      />

      <section aria-labelledby="snapshot-heading">
        <div className="section-heading">
          <div>
            <h2 id="snapshot-heading" className="section-heading__title">
              {t('dashboard.snapshot.title')}
            </h2>
            <p className="section-heading__subtitle">{t('dashboard.snapshot.subtitle')}</p>
          </div>
        </div>

        <div className="snapshot-grid">
          {facts.map((fact) => {
            const Icon = fact.icon;
            return (
              <Card key={fact.labelKey} className="fact-card">
                <div className="fact-card__top">
                  <span className={`icon-tile icon-tile--${fact.tone}`} aria-hidden="true">
                    <Icon size={19} />
                  </span>
                  <span className="fact-card__label">{t(fact.labelKey)}</span>
                </div>
                <p className="fact-card__value">{fact.value}</p>
                <p className="fact-card__note">{t(fact.noteKey)}</p>
              </Card>
            );
          })}
        </div>
      </section>

      <div className="dashboard-lower">
        <Card className="start-panel" padding="lg">
          <div className="panel-heading">
            <div>
              <p className="eyebrow">{t('dashboard.gettingStarted.eyebrow')}</p>
              <h2 className="panel-title">{t('dashboard.gettingStarted.title')}</h2>
            </div>
            <span className="pill pill--accent">{t('dashboard.gettingStarted.steps')}</span>
          </div>

          <ol className="start-steps">
            <li>
              <span className="start-steps__number">01</span>
              <div className="start-steps__copy">
                <h3>{t('dashboard.gettingStarted.step1.title')}</h3>
                <p>{t('dashboard.gettingStarted.step1.description')}</p>
                <Link to="/account" className="text-link">
                  {t('dashboard.gettingStarted.step1.link', { account: t('menu.account') })}{' '}
                  <ArrowUpRight size={15} aria-hidden="true" />
                </Link>
              </div>
            </li>
            <li>
              <span className="start-steps__number">02</span>
              <div className="start-steps__copy">
                <h3>{t('dashboard.gettingStarted.step2.title')}</h3>
                <p>{t('dashboard.gettingStarted.step2.description')}</p>
              </div>
            </li>
            <li>
              <span className="start-steps__number">03</span>
              <div className="start-steps__copy">
                <h3>{t('dashboard.gettingStarted.step3.title')}</h3>
                <p>{t('dashboard.gettingStarted.step3.description')}</p>
              </div>
            </li>
          </ol>
        </Card>

        <Card className="upcoming-panel" padding="lg">
          <div className="panel-heading">
            <div>
              <p className="eyebrow">{t('dashboard.modules.eyebrow')}</p>
              <h2 className="panel-title">{t('dashboard.modules.title')}</h2>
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
                        {t(item.titleKey)}
                        {item.placeholder ? (
                          <span className="pill pill--muted">{t('dashboard.modules.placeholder')}</span>
                        ) : null}
                      </span>
                      <span className="upcoming-row__text">{t(item.descriptionKey)}</span>
                    </span>
                    <ArrowRight size={17} className="upcoming-row__arrow" aria-hidden="true" />
                  </Link>
                </li>
              );
            })}
          </ul>
          <p className="panel-footnote">{t('dashboard.modules.footnote')}</p>
        </Card>
      </div>
    </div>
  );
}
