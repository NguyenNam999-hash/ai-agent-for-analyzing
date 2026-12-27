import { X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { analyticsApi } from '../../api/client';
import type { EvidenceDetail } from '../../api/types';
import { useI18n } from '../../i18n';
import { Alert } from '../ui/Alert';
import { Spinner } from '../ui/Spinner';

interface EvidenceDrawerProps {
  runId: string;
  evidenceId: string;
  onClose: () => void;
}

export function EvidenceDrawer({ runId, evidenceId, onClose }: EvidenceDrawerProps) {
  const { t } = useI18n();
  const [detail, setDetail] = useState<EvidenceDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    analyticsApi
      .getEvidence(runId, evidenceId)
      .then((data) => {
        if (active) setDetail(data);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : t('analytics.evidence.loadError'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [runId, evidenceId, t]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  return (
    <div className="evidence-drawer-layer">
      <button
        type="button"
        className="evidence-drawer-backdrop"
        aria-label={t('analytics.evidence.close')}
        onClick={onClose}
      />
      <aside className="evidence-drawer" role="dialog" aria-modal="true" aria-labelledby="evidence-drawer-title">
        <div className="evidence-drawer__header">
          <div>
            <p className="eyebrow">{t('analytics.evidence.eyebrow')}</p>
            <h2 id="evidence-drawer-title">{detail?.tool_name ?? evidenceId}</h2>
          </div>
          <button
            type="button"
            className="evidence-drawer__close"
            onClick={onClose}
            aria-label={t('analytics.evidence.close')}
          >
            <X size={19} aria-hidden="true" />
          </button>
        </div>
        {loading ? (
          <p className="muted-copy">
            <Spinner size={18} /> {t('analytics.evidence.loading')}
          </p>
        ) : error ? (
          <Alert variant="error" title={t('analytics.evidence.unavailable')}>
            {error}
          </Alert>
        ) : detail ? (
          <div className="evidence-drawer__body">
            <dl className="evidence-meta">
              <div>
                <dt>{t('analytics.evidence.id')}</dt>
                <dd>{detail.evidence_id}</dd>
              </div>
              <div>
                <dt>{t('analytics.evidence.agent')}</dt>
                <dd>{detail.agent_name ?? '—'}</dd>
              </div>
              <div>
                <dt>{t('analytics.evidence.node')}</dt>
                <dd>{detail.node_name ?? '—'}</dd>
              </div>
              <div>
                <dt>{t('analytics.evidence.status')}</dt>
                <dd>{detail.status}</dd>
              </div>
              <div>
                <dt>{t('analytics.evidence.elapsed')}</dt>
                <dd>{detail.elapsed_ms} ms</dd>
              </div>
              <div>
                <dt>{t('analytics.evidence.rows')}</dt>
                <dd>
                  {detail.row_count}
                  {detail.truncated ? ` ${t('analytics.evidence.truncated')}` : ''}
                </dd>
              </div>
              {detail.sql_hash ? (
                <div>
                  <dt>{t('analytics.evidence.sqlHash')}</dt>
                  <dd className="mono-sm">{detail.sql_hash}</dd>
                </div>
              ) : null}
            </dl>
            <h3>{t('analytics.evidence.arguments')}</h3>
            <pre className="code-block">{JSON.stringify(detail.arguments, null, 2)}</pre>
            <h3>{t('analytics.evidence.resultPayload')}</h3>
            <pre className="code-block code-block--payload">{JSON.stringify(detail.payload, null, 2)}</pre>
          </div>
        ) : null}
      </aside>
    </div>
  );
}
