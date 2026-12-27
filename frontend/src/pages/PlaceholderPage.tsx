import { ArrowLeft } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { useI18n } from '../i18n';
import { PLACEHOLDER_MODULES } from '../routes/navigation';

export function PlaceholderPage({ moduleKey }: { moduleKey: keyof typeof PLACEHOLDER_MODULES }) {
  const module = PLACEHOLDER_MODULES[moduleKey];
  const { t } = useI18n();
  const Icon = module.icon;

  return (
    <div className="page">
      <PageHeader eyebrow={module.eyebrow} title={t(module.titleKey)} description={module.description} />

      <Card className="placeholder-card" padding="lg">
        <div className="placeholder-card__art" aria-hidden="true">
          <span className="placeholder-card__ring placeholder-card__ring--one" />
          <span className="placeholder-card__ring placeholder-card__ring--two" />
          <span className="placeholder-card__icon">
            <Icon size={30} strokeWidth={1.7} />
          </span>
        </div>
        <div className="placeholder-card__copy">
          <span className="pill pill--accent">Placeholder module</span>
          <h2>Nothing here yet — on purpose.</h2>
          <p>{module.note}</p>
          <Link to="/dashboard" className="btn btn--secondary btn--md">
            <ArrowLeft size={17} aria-hidden="true" />
            <span>Back to dashboard</span>
          </Link>
        </div>
      </Card>
    </div>
  );
}
