import { ArrowLeft } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { analyticsApi } from '../api/client';
import type { RunDetail } from '../api/types';
import { EvidenceDrawer } from '../components/analytics/EvidenceDrawer';
import { RunQualityBadges } from '../components/analytics/QualityBadges';
import { ReportView } from '../components/analytics/ReportView';
import { RunStatusPill } from '../components/analytics/StatusPill';
import { Alert } from '../components/ui/Alert';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { Spinner } from '../components/ui/Spinner';

function isActive(status: string): boolean {
  return status === 'queued' || status === 'running';
}

export function ReportDetailPage() {
  const { runId } = useParams<{ runId: string }>();
  const [run, setRun] = useState<RunDetail | null>(null);
  const [loading, setLoading] = useState(Boolean(runId));
  const [error, setError] = useState<string | null>(runId ? null : 'Missing run id.');
  const [evidenceId, setEvidenceId] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (!runId) return;
    let active = true;
    let timer: number | null = null;
    const tick = () => {
      analyticsApi
        .getRun(runId)
        .then((detail) => {
          if (!active) return;
          setRun(detail);
          setError(null);
          setLoading(false);
          if (isActive(detail.status)) {
            timer = window.setTimeout(tick, 1500);
          }
        })
        .catch((err: unknown) => {
          if (!active) return;
          setError(err instanceof Error ? err.message : 'Could not load the report.');
          setLoading(false);
        });
    };
    tick();
    return () => {
      active = false;
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [runId, reloadKey]);

  const handleExport = async () => {
    if (!run) return;
    setExporting(true);
    try {
      const markdown = await analyticsApi.exportMarkdown(run.run_id);
      const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `retail-vn-analysis-${run.run_id}.md`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not export the report.');
    } finally {
      setExporting(false);
    }
  };

  const handleCancel = async () => {
    if (!run) return;
    setCancelling(true);
    try {
      await analyticsApi.cancelRun(run.run_id);
      setReloadKey((key) => key + 1);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not cancel the run.');
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="page analytics-page">
      <PageHeader
        eyebrow="Saved analysis"
        title={run?.mode === 'full' ? 'Six-goal analysis report' : 'Analytics report'}
        description={run?.question}
        actions={
          <Link to="/reports" className="btn btn--secondary btn--md">
            <ArrowLeft size={17} aria-hidden="true" />
            Back to reports
          </Link>
        }
      />

      {loading ? (
        <p className="muted-copy">
          <Spinner size={18} /> Loading report…
        </p>
      ) : null}
      {error ? (
        <Alert variant="error" title="Report unavailable">
          {error}
        </Alert>
      ) : null}

      {run ? (
        <Card className="run-panel" padding="lg">
          <div className="run-panel__header">
            <div>
              <p className="eyebrow">{run.dataset_version}</p>
              <h2>{run.question}</h2>
            </div>
            <div className="run-panel__status" aria-live="polite">
              <RunStatusPill status={run.status} />
              {run.status === 'completed' ? <RunQualityBadges quality={run.quality} /> : null}
            </div>
          </div>
          <p className="muted-copy run-panel__meta">
            {run.model.id} · variant {run.model.variant} · evidence items {run.evidence_count}
            {run.usage.steps ? ` · steps ${run.usage.steps}` : ''}
            {run.status === 'completed' && run.usage.cost_usd ? ` · estimated cost $${run.usage.cost_usd.toFixed(4)}` : ''}
          </p>
          {isActive(run.status) ? (
            <div className="run-panel__active">
              <p>This run is still {run.status}. The page refreshes automatically.</p>
              <Button variant="secondary" size="sm" loading={cancelling} onClick={() => void handleCancel()}>
                Cancel run
              </Button>
            </div>
          ) : null}
          {run.status === 'failed' ? (
            <Alert variant="error" title={run.error?.code ?? 'Analysis failed'}>
              {run.error?.message ?? 'The analysis run failed.'}
            </Alert>
          ) : null}
          {run.status === 'cancelled' ? (
            <Alert variant="info" title="Run cancelled">
              This run was cancelled before a final report was produced.
            </Alert>
          ) : null}
          {run.status === 'completed' && run.rendered ? (
            <>
              <div className="run-panel__toolbar">
                <Button variant="secondary" size="sm" loading={exporting} onClick={() => void handleExport()}>
                  Export Markdown
                </Button>
                <Button variant="secondary" size="sm" onClick={() => window.print()}>
                  Export PDF
                </Button>
              </div>
              <ReportView rendered={run.rendered} onEvidence={setEvidenceId} />
            </>
          ) : null}
        </Card>
      ) : null}

      {run && evidenceId ? (
        <EvidenceDrawer runId={run.run_id} evidenceId={evidenceId} onClose={() => setEvidenceId(null)} />
      ) : null}
    </div>
  );
}
