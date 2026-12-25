import { ChartColumn, Send } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { analyticsApi } from '../api/client';
import { ApiError } from '../api/http';
import type { AnalyticsDataset, GoalKey, RunDetail } from '../api/types';
import { EvidenceDrawer } from '../components/analytics/EvidenceDrawer';
import { ReportView } from '../components/analytics/ReportView';
import { RunStatusPill } from '../components/analytics/StatusPill';
import { Alert } from '../components/ui/Alert';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { Spinner } from '../components/ui/Spinner';
import { formatCount, formatElapsed, formatUsd } from '../utils/format';

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return fallback;
}

function formatVnd(value: number): string {
  return new Intl.NumberFormat('en-US').format(value);
}

function isActive(status: string): boolean {
  return status === 'queued' || status === 'running';
}

const SINGLE_GOAL_RUNS: Array<{ key: GoalKey; label: string; question: string }> = [
  {
    key: 'product_preferences',
    label: 'Product Preferences',
    question:
      'Run only the product_preferences goal for the retail_vn benchmark using the product_preferences tool. Mark unrelated goals as not_requested.',
  },
  {
    key: 'seasonal_behavior',
    label: 'Seasonal Behavior',
    question:
      'Run only the seasonal_behavior goal for the retail_vn benchmark using the seasonal_profile tool. Mark unrelated goals as not_requested.',
  },
  {
    key: 'customer_segmentation',
    label: 'Customer Segmentation',
    question:
      'Run only the customer_segmentation goal for the retail_vn benchmark using the customer_segments tool. Mark unrelated goals as not_requested.',
  },
  {
    key: 'purchase_trends',
    label: 'Purchase Trends',
    question:
      'Run only the purchase_trends goal for the retail_vn benchmark using the purchase_trends tool. Mark unrelated goals as not_requested.',
  },
  {
    key: 'anomaly_detection',
    label: 'Anomaly Detection',
    question:
      'Run only the anomaly_detection goal for the retail_vn benchmark using the detect_anomalies tool. Mark unrelated goals as not_requested.',
  },
  {
    key: 'market_basket',
    label: 'Market Basket Analysis',
    question:
      'Run only the market_basket goal for the retail_vn benchmark using the market_basket tool. Mark unrelated goals as not_requested.',
  },
];

export function AnalyticsPage() {
  const [dataset, setDataset] = useState<AnalyticsDataset | null>(null);
  const [datasetError, setDatasetError] = useState<string | null>(null);
  const [loadingDataset, setLoadingDataset] = useState(true);
  const [question, setQuestion] = useState('');
  const [run, setRun] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [startingGoal, setStartingGoal] = useState<GoalKey | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [evidenceId, setEvidenceId] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const timerRef = useRef<number | null>(null);
  const mountedRef = useRef(true);

  const stopPolling = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    analyticsApi
      .getDataset()
      .then((data) => setDataset(data))
      .catch((err: unknown) => setDatasetError(errorMessage(err, 'Could not load dataset information.')))
      .finally(() => setLoadingDataset(false));
    return () => {
      mountedRef.current = false;
      stopPolling();
    };
  }, [stopPolling]);

  useEffect(() => {
    if (run?.status !== 'running') return;
    const interval = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(interval);
  }, [run?.run_id, run?.status]);

  const pollRun = useCallback(
    (runId: string) => {
      stopPolling();
      const tick = () => {
        analyticsApi
          .getRun(runId)
          .then((detail) => {
            if (!mountedRef.current) return;
            setRun(detail);
            if (detail.status === 'running') setNowMs(Date.now());
            if (isActive(detail.status)) {
              timerRef.current = window.setTimeout(tick, 1500);
            }
          })
          .catch((err: unknown) => {
            if (!mountedRef.current) return;
            setError(errorMessage(err, 'Could not load the analytics run.'));
          });
      };
      tick();
    },
    [stopPolling],
  );

  const startRun = useCallback(
    async (payload: { mode: 'full' | 'question'; question?: string }) => {
      setError(null);
      setEvidenceId(null);
      setStarting(true);
      setNowMs(Date.now());
      stopPolling();
      try {
        const created = await analyticsApi.createRun({ ...payload, language: 'auto' });
        if (!mountedRef.current) return;
        pollRun(created.run_id);
      } catch (err: unknown) {
        if (!mountedRef.current) return;
        setError(errorMessage(err, 'Could not start the analysis.'));
      } finally {
        if (mountedRef.current) setStarting(false);
      }
    },
    [pollRun, stopPolling],
  );

  const active = Boolean(run && isActive(run.status));
  const runGoal =
    run?.mode === 'question'
      ? (SINGLE_GOAL_RUNS.find((goal) => goal.question === run.question) ?? null)
      : null;
  const runningGoalKey = active ? (runGoal?.key ?? null) : null;
  const runningElapsedSeconds =
    run?.status === 'running' ? (nowMs - Date.parse(run.started_at ?? run.created_at)) / 1000 : 0;
  const runningTokens = run ? run.usage.input_tokens + run.usage.output_tokens : 0;

  const handleFull = () => {
    setStartingGoal(null);
    void startRun({ mode: 'full' });
  };

  const handleAsk = () => {
    const trimmed = question.trim();
    if (!trimmed) return;
    setStartingGoal(null);
    void startRun({ mode: 'question', question: trimmed });
  };

  const handleGoal = (goal: (typeof SINGLE_GOAL_RUNS)[number]) => {
    setStartingGoal(goal.key);
    void startRun({ mode: 'question', question: goal.question }).finally(() => {
      if (mountedRef.current) setStartingGoal(null);
    });
  };

  const handleCancel = async () => {
    if (!run) return;
    setCancelling(true);
    setError(null);
    try {
      await analyticsApi.cancelRun(run.run_id);
      if (mountedRef.current) pollRun(run.run_id);
    } catch (err: unknown) {
      if (mountedRef.current) setError(errorMessage(err, 'Could not cancel the run.'));
    } finally {
      if (mountedRef.current) setCancelling(false);
    }
  };

  const handleExport = async () => {
    if (!run) return;
    setExporting(true);
    setError(null);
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
      if (mountedRef.current) setError(errorMessage(err, 'Could not export the report.'));
    } finally {
      if (mountedRef.current) setExporting(false);
    }
  };

  return (
    <div className="page analytics-page">
      <PageHeader
        eyebrow="AI analyst · six purchasing goals"
        title="Purchasing Behavior Analyst"
        description="Ask a question or run the full six-goal benchmark analysis. Every number is traced to evidence from retail_vn."
      />

      <Card className="dataset-banner" padding="md">
        {loadingDataset ? (
          <p className="muted-copy">
            <Spinner size={18} /> Loading dataset scope…
          </p>
        ) : datasetError ? (
          <Alert variant="error" title="Analytics unavailable">
            {datasetError}
          </Alert>
        ) : dataset ? (
          <>
            <div className="dataset-banner__top">
              <div>
                <span className="eyebrow">Loaded benchmark</span>
                <h2>{dataset.dataset_version}</h2>
              </div>
              <span className="pill pill--accent">{dataset.model.display_name}</span>
            </div>
            <div className="dataset-banner__facts">
              <span>
                <strong>Period</strong> {dataset.date_from} → {dataset.date_to}
              </span>
              <span>
                <strong>Clean sales</strong> {formatVnd(dataset.clean_sales_rows)} lines
              </span>
              <span>
                <strong>Invoices</strong> {formatVnd(dataset.clean_invoice_count)}
              </span>
              <span>
                <strong>Revenue</strong> {formatVnd(dataset.clean_revenue_vnd)} VND
              </span>
              <span>
                <strong>Model</strong> {dataset.model.id} · {dataset.model.variant}
              </span>
            </div>
            <Alert variant="info" className="dataset-banner__caveat">
              Synthetic benchmark derived from Online Retail II — not real Vietnamese consumer data. Holiday, Tet,
              province and seasonality patterns are benchmark artifacts.
            </Alert>
          </>
        ) : null}
      </Card>

      <Card className="run-console" padding="lg">
        <div className="run-console__primary">
          <div>
            <p className="eyebrow">Six-goal analysis</p>
            <h2>Product preferences, seasonality, segments, trends, anomalies, basket</h2>
            <p className="muted-copy">
              Runs all six curated analyses and returns a structured, evidence-linked report. Typically 1–3 minutes.
            </p>
          </div>
          <Button
            variant="primary"
            size="lg"
            icon={<ChartColumn size={18} aria-hidden="true" />}
            loading={starting}
            disabled={active || loadingDataset || Boolean(datasetError) || !dataset}
            onClick={handleFull}
          >
            Run full 6-goal analysis
          </Button>
        </div>
        <div className="run-console__goals">
          <span id="single-goal-label" className="field__label">
            Or run a single goal
          </span>
          <div className="goal-run-grid" role="group" aria-labelledby="single-goal-label">
            {SINGLE_GOAL_RUNS.map((goal) => (
              <Button
                key={goal.key}
                variant="secondary"
                size="sm"
                fullWidth
                loading={startingGoal === goal.key || runningGoalKey === goal.key}
                disabled={active || starting || loadingDataset || Boolean(datasetError) || !dataset}
                onClick={() => handleGoal(goal)}
              >
                {goal.label}
              </Button>
            ))}
          </div>
        </div>
        <div className="run-console__ask">
          <label htmlFor="analytics-question" className="field__label">
            Or ask a focused question
          </label>
          <textarea
            id="analytics-question"
            className="question-input"
            rows={2}
            maxLength={2000}
            value={question}
            placeholder="Example: Compare Jan–Nov 2022 with 2021, or which products are bought together?"
            onChange={(event) => setQuestion(event.target.value)}
            disabled={starting || active}
          />
          <div className="run-console__actions">
            <span className="muted-copy">Free-form questions may use guarded read-only SQL.</span>
            <Button
              variant="secondary"
              icon={<Send size={17} aria-hidden="true" />}
              loading={starting}
              disabled={!question.trim() || active || starting || !dataset || Boolean(datasetError)}
              onClick={handleAsk}
            >
              Ask question
            </Button>
          </div>
        </div>
      </Card>

      {error ? (
        <Alert variant="error" title="Analysis request failed">
          {error}
        </Alert>
      ) : null}

      {run ? (
        <Card className="run-panel" padding="lg">
          <div className="run-panel__header">
            <div>
              <p className="eyebrow">
                {run.mode === 'full'
                  ? 'Full six-goal run'
                  : runGoal
                    ? `Goal run · ${runGoal.label}`
                    : 'Question run'}
              </p>
              <h2>{run.question}</h2>
            </div>
            <div className="run-panel__status" aria-live="polite">
              <RunStatusPill status={run.status} />
              {run.status === 'running' ? (
                <>
                  <span className="run-panel__stat" title="Running time">
                    {formatElapsed(runningElapsedSeconds)}
                  </span>
                  <span className="run-panel__stat" title="Tokens used">
                    {formatCount(runningTokens)} tokens
                  </span>
                  <span className="run-panel__stat" title="Estimated cost">
                    {formatUsd(run.usage.cost_usd)}
                  </span>
                </>
              ) : null}
              {isActive(run.status) ? <Spinner size={18} /> : null}
            </div>
          </div>
          <p className="muted-copy run-panel__meta">
            {run.model.id} · variant {run.model.variant} · evidence items {run.evidence_count}
            {run.usage.steps ? ` · steps ${run.usage.steps}` : ''}
            {run.usage.tool_calls ? ` · tool calls ${run.usage.tool_calls}` : ''}
            {run.status === 'completed' && run.usage.cost_usd
              ? ` · estimated cost $${run.usage.cost_usd.toFixed(4)}`
              : ''}
          </p>

          {isActive(run.status) ? (
            <div className="run-panel__active">
              <p>
                {run.status === 'queued' ? (
                  'Waiting for an analysis slot…'
                ) : (
                  <>
                    <strong>Running step {Math.max(1, run.usage.steps)}</strong> · The agent is inspecting the
                    dataset, running tools and validating its report. You can leave and reopen this run from
                    Reports.
                  </>
                )}
              </p>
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
