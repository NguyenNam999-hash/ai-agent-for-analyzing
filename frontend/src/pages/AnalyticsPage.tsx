import { ChartColumn, Send, X } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { analyticsApi } from '../api/client';
import { ApiError } from '../api/http';
import type { AnalyticsDataset, GoalKey, RunDetail, RunEvent } from '../api/types';
import { EvidenceDrawer } from '../components/analytics/EvidenceDrawer';
import { RunQualityBadges } from '../components/analytics/QualityBadges';
import { ReportView } from '../components/analytics/ReportView';
import { RunEventsTimeline } from '../components/analytics/RunEventsTimeline';
import { RunStageTimeline } from '../components/analytics/StageTimeline';
import { RunStatusPill } from '../components/analytics/StatusPill';
import { Alert } from '../components/ui/Alert';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { Spinner } from '../components/ui/Spinner';
import { useI18n, type TranslationKey } from '../i18n';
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

const SINGLE_GOAL_RUNS: Array<{
  key: GoalKey;
  labelKey: TranslationKey;
  definitionKey: TranslationKey;
  question: string;
}> = [
  {
    key: 'product_preferences',
    labelKey: 'analytics.goal.product_preferences.label',
    definitionKey: 'analytics.goal.product_preferences.definition',
    question:
      'Run only the product_preferences goal for the retail_vn benchmark using the product_preferences tool. Mark unrelated goals as not_requested.',
  },
  {
    key: 'seasonal_behavior',
    labelKey: 'analytics.goal.seasonal_behavior.label',
    definitionKey: 'analytics.goal.seasonal_behavior.definition',
    question:
      'Run only the seasonal_behavior goal for the retail_vn benchmark using the seasonal_profile tool. Mark unrelated goals as not_requested.',
  },
  {
    key: 'customer_segmentation',
    labelKey: 'analytics.goal.customer_segmentation.label',
    definitionKey: 'analytics.goal.customer_segmentation.definition',
    question:
      'Run only the customer_segmentation goal for the retail_vn benchmark using the customer_segments tool. Mark unrelated goals as not_requested.',
  },
  {
    key: 'purchase_trends',
    labelKey: 'analytics.goal.purchase_trends.label',
    definitionKey: 'analytics.goal.purchase_trends.definition',
    question:
      'Run only the purchase_trends goal for the retail_vn benchmark using the purchase_trends tool. Mark unrelated goals as not_requested.',
  },
  {
    key: 'anomaly_detection',
    labelKey: 'analytics.goal.anomaly_detection.label',
    definitionKey: 'analytics.goal.anomaly_detection.definition',
    question:
      'Run only the anomaly_detection goal for the retail_vn benchmark using the detect_anomalies tool. Mark unrelated goals as not_requested.',
  },
  {
    key: 'market_basket',
    labelKey: 'analytics.goal.market_basket.label',
    definitionKey: 'analytics.goal.market_basket.definition',
    question:
      'Run only the market_basket goal for the retail_vn benchmark using the market_basket tool. Mark unrelated goals as not_requested.',
  },
];

export function AnalyticsPage() {
  const { t } = useI18n();
  const [dataset, setDataset] = useState<AnalyticsDataset | null>(null);
  const [datasetError, setDatasetError] = useState<string | null>(null);
  const [loadingDataset, setLoadingDataset] = useState(true);
  const [question, setQuestion] = useState('');
  const [run, setRun] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [eventTotal, setEventTotal] = useState(0);
  const [eventsError, setEventsError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [startingGoal, setStartingGoal] = useState<GoalKey | null>(null);
  const [selectedGoal, setSelectedGoal] = useState<(typeof SINGLE_GOAL_RUNS)[number] | null>(null);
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
      .catch((err: unknown) =>
        setDatasetError(errorMessage(err, t('analytics.dataset.loadError'))),
      )
      .finally(() => setLoadingDataset(false));
    return () => {
      mountedRef.current = false;
      stopPolling();
    };
  }, [stopPolling, t]);

  useEffect(() => {
    if (run?.status !== 'running') return;
    const interval = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(interval);
  }, [run?.run_id, run?.status]);

  useEffect(() => {
    if (!selectedGoal) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSelectedGoal(null);
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [selectedGoal]);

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
            analyticsApi
              .listEvents(runId, 50, 0)
              .then((data) => {
                if (!mountedRef.current) return;
                setEvents(data.items);
                setEventTotal(data.total);
                setEventsError(null);
              })
              .catch(() => {
                if (!mountedRef.current) return;
                setEventsError('unavailable');
              });
            if (isActive(detail.status)) {
              timerRef.current = window.setTimeout(tick, 1500);
            }
          })
          .catch((err: unknown) => {
            if (!mountedRef.current) return;
            setError(errorMessage(err, t('analytics.error.loadRun')));
          });
      };
      tick();
    },
    [stopPolling, t],
  );

  const startRun = useCallback(
    async (payload: { mode: 'full' | 'question'; question?: string }) => {
      setError(null);
      setEvidenceId(null);
      setEvents([]);
      setEventTotal(0);
      setEventsError(null);
      setStarting(true);
      setNowMs(Date.now());
      stopPolling();
      try {
        const created = await analyticsApi.createRun({ ...payload, language: 'auto' });
        if (!mountedRef.current) return;
        pollRun(created.run_id);
      } catch (err: unknown) {
        if (!mountedRef.current) return;
        setError(errorMessage(err, t('analytics.error.start')));
      } finally {
        if (mountedRef.current) setStarting(false);
      }
    },
    [pollRun, stopPolling, t],
  );

  const active = Boolean(run && isActive(run.status));
  const isV2Run = Boolean(run && (run.current_agent || run.versions?.graph));
  const shouldShowEvents = Boolean(run && (isV2Run || events.length > 0 || eventsError));
  const runGoal =
    run?.mode === 'question'
      ? (SINGLE_GOAL_RUNS.find((goal) => goal.question === run.question) ?? null)
      : null;
  const runningGoalKey = active ? (runGoal?.key ?? null) : null;
  const runningElapsedSeconds =
    run?.status === 'running' ? (nowMs - Date.parse(run.started_at ?? run.created_at)) / 1000 : 0;
  const runningTokens = run ? run.usage.input_tokens + run.usage.output_tokens : 0;
  const runMetaParts = run
    ? [
        run.model.id,
        t('analytics.run.meta.variant', { variant: run.model.variant }),
        t('analytics.run.meta.evidenceItems', { count: run.evidence_count }),
        ...(run.usage.steps
          ? [t('analytics.run.meta.steps', { count: run.usage.steps })]
          : []),
        ...(run.usage.tool_calls
          ? [t('analytics.run.meta.toolCalls', { count: run.usage.tool_calls })]
          : []),
        ...(run.status === 'completed' && run.usage.cost_usd
          ? [t('analytics.run.meta.cost', { cost: run.usage.cost_usd.toFixed(4) })]
          : []),
      ]
    : [];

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
      if (mountedRef.current) setError(errorMessage(err, t('analytics.error.cancel')));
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
      if (mountedRef.current) setError(errorMessage(err, t('analytics.error.export')));
    } finally {
      if (mountedRef.current) setExporting(false);
    }
  };

  return (
    <div className="page analytics-page">
      <PageHeader
        eyebrow={t('analytics.page.eyebrow')}
        title={t('page.analytics')}
        description={t('analytics.page.description')}
      />

      <Card className="dataset-banner" padding="md">
        {loadingDataset ? (
          <p className="muted-copy">
            <Spinner size={18} /> {t('analytics.dataset.loading')}
          </p>
        ) : datasetError ? (
          <Alert variant="error" title={t('analytics.dataset.unavailable')}>
            {datasetError}
          </Alert>
        ) : dataset ? (
          <>
            <div className="dataset-banner__top">
              <div>
                <span className="eyebrow">{t('analytics.dataset.loaded')}</span>
                <h2>{dataset.dataset_version}</h2>
              </div>
              <div className="dataset-banner__badges">
                <span className="pill pill--accent">{dataset.model.display_name}</span>
                {dataset.architecture ? (
                  <span className="pill">{t('analytics.dataset.architecture')}</span>
                ) : null}
              </div>
            </div>
            <div className="dataset-banner__facts">
              <span>
                <strong>{t('analytics.dataset.period')}</strong> {dataset.date_from} → {dataset.date_to}
              </span>
              <span>
                <strong>{t('analytics.dataset.cleanSales')}</strong>{' '}
                {t('analytics.dataset.lines', { count: formatVnd(dataset.clean_sales_rows) })}
              </span>
              <span>
                <strong>{t('analytics.dataset.invoices')}</strong>{' '}
                {formatVnd(dataset.clean_invoice_count)}
              </span>
              <span>
                <strong>{t('analytics.dataset.revenue')}</strong>{' '}
                {formatVnd(dataset.clean_revenue_vnd)} VND
              </span>
              <span>
                <strong>{t('analytics.dataset.model')}</strong> {dataset.model.id} · {dataset.model.variant}
              </span>
            </div>
            <Alert variant="info" className="dataset-banner__caveat">
              {t('analytics.dataset.caveat')}
            </Alert>
          </>
        ) : null}
      </Card>

      <Card className="run-console" padding="lg">
        <div className="run-console__primary">
          <div>
            <p className="eyebrow">{t('analytics.console.eyebrow')}</p>
            <h2>{t('analytics.console.title')}</h2>
            <p className="muted-copy">{t('analytics.console.description')}</p>
          </div>
          <Button
            variant="primary"
            size="lg"
            icon={<ChartColumn size={18} aria-hidden="true" />}
            loading={starting}
            disabled={active || loadingDataset || Boolean(datasetError) || !dataset}
            onClick={handleFull}
          >
            {t('analytics.console.runFull')}
          </Button>
        </div>
        <div className="run-console__goals">
          <span id="single-goal-label" className="field__label">
            {t('analytics.console.singleGoalLabel')}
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
                onClick={() => setSelectedGoal(goal)}
              >
                {t(goal.labelKey)}
              </Button>
            ))}
          </div>
        </div>
        <div className="run-console__ask">
          <label htmlFor="analytics-question" className="field__label">
            {t('analytics.console.questionLabel')}
          </label>
          <textarea
            id="analytics-question"
            className="question-input"
            rows={2}
            maxLength={2000}
            value={question}
            placeholder={t('analytics.console.questionPlaceholder')}
            onChange={(event) => setQuestion(event.target.value)}
            disabled={starting || active}
          />
          <div className="run-console__actions">
            <span className="muted-copy">{t('analytics.console.sqlNote')}</span>
            <Button
              variant="secondary"
              icon={<Send size={17} aria-hidden="true" />}
              loading={starting}
              disabled={!question.trim() || active || starting || !dataset || Boolean(datasetError)}
              onClick={handleAsk}
            >
              {t('analytics.console.ask')}
            </Button>
          </div>
        </div>
      </Card>

      {error ? (
        <Alert variant="error" title={t('analytics.error.requestFailed')}>
          {error}
        </Alert>
      ) : null}

      {run ? (
        <Card className="run-panel" padding="lg">
          <div className="run-panel__header">
            <div>
              <p className="eyebrow">
                {run.mode === 'full'
                  ? t('analytics.run.fullTitle')
                  : runGoal
                    ? t('analytics.run.goalTitle', { goal: t(runGoal.labelKey) })
                    : t('analytics.run.questionTitle')}
              </p>
              <h2>{run.question}</h2>
            </div>
            <div className="run-panel__status" aria-live="polite">
              <RunStatusPill status={run.status} />
              {run.status === 'completed' ? <RunQualityBadges quality={run.quality} /> : null}
              {run.status === 'running' ? (
                <>
                  <span className="run-panel__stat" title={t('analytics.run.runningTime')}>
                    {formatElapsed(runningElapsedSeconds)}
                  </span>
                  <span className="run-panel__stat" title={t('analytics.run.tokensUsed')}>
                    {t('analytics.run.tokensCount', { count: formatCount(runningTokens) })}
                  </span>
                  <span className="run-panel__stat" title={t('analytics.run.estimatedCost')}>
                    {formatUsd(run.usage.cost_usd)}
                  </span>
                </>
              ) : null}
              {isActive(run.status) ? <Spinner size={18} /> : null}
            </div>
          </div>
          <p className="muted-copy run-panel__meta">{runMetaParts.join(' · ')}</p>

          {isActive(run.status) ? (
            <div className="run-panel__active">
              <p>
                {run.status === 'queued' ? (
                  t('analytics.run.queued')
                ) : (
                  <>
                    <strong>
                      {t('analytics.run.runningStep', { step: Math.max(1, run.usage.steps) })}
                    </strong>{' '}
                    · {t('analytics.run.runningDescription')}
                  </>
                )}
              </p>
              <Button variant="secondary" size="sm" loading={cancelling} onClick={() => void handleCancel()}>
                {t('analytics.run.cancel')}
              </Button>
            </div>
          ) : null}

          {isActive(run.status) && isV2Run ? (
            <RunStageTimeline
              currentAgent={run.current_agent}
              status={run.status}
              evidenceCount={run.evidence_count}
              eventCount={eventTotal}
            />
          ) : null}

          {run.status === 'failed' ? (
            <Alert variant="error" title={run.error?.code ?? t('analytics.run.failedTitle')}>
              {run.error?.message ?? t('analytics.run.failedMessage')}
            </Alert>
          ) : null}
          {run.status === 'cancelled' ? (
            <Alert variant="info" title={t('analytics.run.cancelledTitle')}>
              {t('analytics.run.cancelledMessage')}
            </Alert>
          ) : null}

          {shouldShowEvents ? <RunEventsTimeline events={events} error={eventsError} /> : null}

          {run.status === 'completed' && run.rendered ? (
            <>
              <div className="run-panel__toolbar">
                <Button variant="secondary" size="sm" loading={exporting} onClick={() => void handleExport()}>
                  {t('analytics.run.exportMarkdown')}
                </Button>
              </div>
              <ReportView rendered={run.rendered} onEvidence={setEvidenceId} />
            </>
          ) : null}
        </Card>
      ) : null}

      {selectedGoal ? (
        <div className="goal-modal-layer">
          <button
            type="button"
            className="goal-modal-backdrop"
            aria-label={t('analytics.goalModal.close')}
            onClick={() => setSelectedGoal(null)}
          />
          <div className="goal-modal" role="dialog" aria-modal="true" aria-labelledby="goal-modal-title">
            <div className="goal-modal__header">
              <div>
                <p className="eyebrow">{t('analytics.goalModal.eyebrow')}</p>
                <h2 id="goal-modal-title">{t(selectedGoal.labelKey)}</h2>
              </div>
              <button
                type="button"
                className="goal-modal__close"
                onClick={() => setSelectedGoal(null)}
                aria-label={t('analytics.goalModal.close')}
              >
                <X size={19} aria-hidden="true" />
              </button>
            </div>
            <div className="goal-modal__body">
              <h3>{t('analytics.goalModal.definitionHeading')}</h3>
              <p>{t(selectedGoal.definitionKey)}</p>
            </div>
            <div className="goal-modal__actions">
              <Button variant="secondary" onClick={() => setSelectedGoal(null)}>
                {t('analytics.goalModal.cancel')}
              </Button>
              <Button
                variant="primary"
                loading={startingGoal === selectedGoal.key}
                onClick={() => {
                  const goal = selectedGoal;
                  setSelectedGoal(null);
                  handleGoal(goal);
                }}
              >
                {t('analytics.goalModal.run')}
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      {run && evidenceId ? (
        <EvidenceDrawer runId={run.run_id} evidenceId={evidenceId} onClose={() => setEvidenceId(null)} />
      ) : null}
    </div>
  );
}
