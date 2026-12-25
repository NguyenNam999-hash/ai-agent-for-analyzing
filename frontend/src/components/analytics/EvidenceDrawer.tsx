import { X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { analyticsApi } from '../../api/client';
import type { EvidenceDetail } from '../../api/types';
import { Alert } from '../ui/Alert';
import { Spinner } from '../ui/Spinner';

interface EvidenceDrawerProps {
  runId: string;
  evidenceId: string;
  onClose: () => void;
}

export function EvidenceDrawer({ runId, evidenceId, onClose }: EvidenceDrawerProps) {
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
        if (active) setError(err instanceof Error ? err.message : 'Could not load evidence.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [runId, evidenceId]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  return (
    <div className="evidence-drawer-layer">
      <button type="button" className="evidence-drawer-backdrop" aria-label="Close evidence details" onClick={onClose} />
      <aside className="evidence-drawer" role="dialog" aria-modal="true" aria-labelledby="evidence-drawer-title">
        <div className="evidence-drawer__header">
          <div>
            <p className="eyebrow">Evidence</p>
            <h2 id="evidence-drawer-title">{detail?.tool_name ?? evidenceId}</h2>
          </div>
          <button type="button" className="evidence-drawer__close" onClick={onClose} aria-label="Close evidence details">
            <X size={19} aria-hidden="true" />
          </button>
        </div>
        {loading ? (
          <p className="muted-copy">
            <Spinner size={18} /> Loading evidence…
          </p>
        ) : error ? (
          <Alert variant="error" title="Could not load evidence">
            {error}
          </Alert>
        ) : detail ? (
          <div className="evidence-drawer__body">
            <dl className="evidence-meta">
              <div>
                <dt>Evidence id</dt>
                <dd>{detail.evidence_id}</dd>
              </div>
              <div>
                <dt>Status</dt>
                <dd>{detail.status}</dd>
              </div>
              <div>
                <dt>Elapsed</dt>
                <dd>{detail.elapsed_ms} ms</dd>
              </div>
              <div>
                <dt>Rows</dt>
                <dd>{detail.row_count}{detail.truncated ? ' (truncated)' : ''}</dd>
              </div>
              {detail.sql_hash ? (
                <div>
                  <dt>SQL hash</dt>
                  <dd className="mono-sm">{detail.sql_hash}</dd>
                </div>
              ) : null}
            </dl>
            <h3>Arguments</h3>
            <pre className="code-block">{JSON.stringify(detail.arguments, null, 2)}</pre>
            <h3>Result payload</h3>
            <pre className="code-block code-block--payload">{JSON.stringify(detail.payload, null, 2)}</pre>
          </div>
        ) : null}
      </aside>
    </div>
  );
}
