import { RefreshCw } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { analyticsApi } from '../api/client';
import type { RunSummary } from '../api/types';
import { RunStatusPill } from '../components/analytics/StatusPill';
import { Alert } from '../components/ui/Alert';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { Spinner } from '../components/ui/Spinner';
import { useI18n } from '../i18n';
import { formatCount, formatElapsed, formatUsd } from '../utils/format';

const PAGE_SIZE = 20;
const METRIC_VALUE_RE = /^\d+(?:\.\d+)?$/;

const METRIC_OPERATORS = ['>', '>=', '<', '<=', '='] as const;
type MetricOperator = (typeof METRIC_OPERATORS)[number];
interface MetricDraft {
  operator: MetricOperator;
  value: string;
}

const EMPTY_FILTERS = { createdDate: '', duration: '', tokens: '', cost: '' };

function emptyMetricDraft(): MetricDraft {
  return { operator: '=', value: '' };
}

function buildMetricFilter(draft: MetricDraft): string {
  const value = draft.value.trim();
  return value ? `${draft.operator}${value}` : '';
}

function formatDate(value: string | null): string {
  if (!value) return '—';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString();
}

function formatOptionalElapsed(value: number | null | undefined): string {
  return value == null ? '—' : formatElapsed(value);
}

function formatOptionalCount(value: number | null | undefined): string {
  return value == null ? '—' : formatCount(value);
}

function formatOptionalUsd(value: number | null | undefined): string {
  return value == null ? '—' : formatUsd(value);
}

export function ReportsPage() {
  const { t } = useI18n();
  const [items, setItems] = useState<RunSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [statusFilter, setStatusFilter] = useState('');
  const [createdDate, setCreatedDate] = useState('');
  const [metricDrafts, setMetricDrafts] = useState<Record<'duration' | 'tokens' | 'cost', MetricDraft>>({
    duration: emptyMetricDraft(),
    tokens: emptyMetricDraft(),
    cost: emptyMetricDraft(),
  });
  const [appliedFilters, setAppliedFilters] = useState(EMPTY_FILTERS);
  const [filterError, setFilterError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    analyticsApi
      .listRuns(PAGE_SIZE, 0, statusFilter || undefined, appliedFilters)
      .then((data) => {
        if (!active) return;
        setItems(data.items);
        setTotal(data.total);
        setError(null);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : 'Could not load reports.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [statusFilter, appliedFilters, reloadKey]);

  const refresh = () => {
    setLoading(true);
    setReloadKey((key) => key + 1);
  };

  const loadMore = async () => {
    setLoadingMore(true);
    setError(null);
    try {
      const data = await analyticsApi.listRuns(
        PAGE_SIZE,
        items.length,
        statusFilter || undefined,
        appliedFilters,
      );
      setItems((current) => [...current, ...data.items]);
      setTotal(data.total);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not load reports.');
    } finally {
      setLoadingMore(false);
    }
  };

  const updateMetric = (key: 'duration' | 'tokens' | 'cost', patch: Partial<MetricDraft>) => {
    setMetricDrafts((current) => ({ ...current, [key]: { ...current[key], ...patch } }));
  };

  const handleSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const checks: Array<[string, MetricDraft]> = [
      ['Run time', metricDrafts.duration],
      ['Tokens', metricDrafts.tokens],
      ['Cost', metricDrafts.cost],
    ];
    for (const [label, draft] of checks) {
      if (draft.value.trim() && !METRIC_VALUE_RE.test(draft.value.trim())) {
        setFilterError(`Enter a non-negative number for ${label}.`);
        return;
      }
    }
    setFilterError(null);
    setLoading(true);
    setAppliedFilters({
      createdDate,
      duration: buildMetricFilter(metricDrafts.duration),
      tokens: buildMetricFilter(metricDrafts.tokens),
      cost: buildMetricFilter(metricDrafts.cost),
    });
    setReloadKey((key) => key + 1);
  };

  const handleClear = () => {
    setStatusFilter('');
    setCreatedDate('');
    setMetricDrafts({
      duration: emptyMetricDraft(),
      tokens: emptyMetricDraft(),
      cost: emptyMetricDraft(),
    });
    setFilterError(null);
    setLoading(true);
    setAppliedFilters({ ...EMPTY_FILTERS });
    setReloadKey((key) => key + 1);
  };

  const hasFilters = Boolean(
    statusFilter ||
      appliedFilters.createdDate ||
      appliedFilters.duration ||
      appliedFilters.tokens ||
      appliedFilters.cost,
  );

  return (
    <div className="page reports-page">
      <PageHeader
        eyebrow="Analysis history"
        title={t('menu.reports')}
        description="Saved evidence-backed analyses. Open a report to review findings, charts and evidence, or export Markdown."
        actions={
          <Button variant="secondary" icon={<RefreshCw size={17} aria-hidden="true" />} onClick={refresh} loading={loading}>
            Refresh
          </Button>
        }
      />

      <Card className="reports-toolbar" padding="sm">
        <form className="reports-filters" onSubmit={handleSearch}>
          <label className="reports-filter" htmlFor="reports-status">
            Status
            <select
              id="reports-status"
              value={statusFilter}
              onChange={(event) => {
                setLoading(true);
                setStatusFilter(event.target.value);
              }}
            >
              <option value="">All</option>
              <option value="queued">Queued</option>
              <option value="running">Running</option>
              <option value="completed">Completed</option>
              <option value="failed">Failed</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </label>
          <label className="reports-filter" htmlFor="reports-created-date">
            Created date
            <input
              id="reports-created-date"
              type="date"
              value={createdDate}
              onChange={(event) => setCreatedDate(event.target.value)}
            />
          </label>
          <div className="reports-filter">
            <label htmlFor="reports-duration">Run time (s)</label>
            <div className="reports-filter__expr">
              <select
                aria-label="Run time operator"
                value={metricDrafts.duration.operator}
                onChange={(event) =>
                  updateMetric('duration', { operator: event.target.value as MetricOperator })
                }
              >
                {METRIC_OPERATORS.map((operator) => (
                  <option key={operator} value={operator}>
                    {operator}
                  </option>
                ))}
              </select>
              <input
                id="reports-duration"
                type="number"
                min="0"
                step="any"
                inputMode="decimal"
                placeholder="30"
                value={metricDrafts.duration.value}
                onChange={(event) => updateMetric('duration', { value: event.target.value })}
              />
            </div>
          </div>
          <div className="reports-filter">
            <label htmlFor="reports-tokens">Tokens</label>
            <div className="reports-filter__expr">
              <select
                aria-label="Tokens operator"
                value={metricDrafts.tokens.operator}
                onChange={(event) => updateMetric('tokens', { operator: event.target.value as MetricOperator })}
              >
                {METRIC_OPERATORS.map((operator) => (
                  <option key={operator} value={operator}>
                    {operator}
                  </option>
                ))}
              </select>
              <input
                id="reports-tokens"
                type="number"
                min="0"
                step="any"
                inputMode="decimal"
                placeholder="1000"
                value={metricDrafts.tokens.value}
                onChange={(event) => updateMetric('tokens', { value: event.target.value })}
              />
            </div>
          </div>
          <div className="reports-filter">
            <label htmlFor="reports-cost">Cost ($)</label>
            <div className="reports-filter__expr">
              <select
                aria-label="Cost operator"
                value={metricDrafts.cost.operator}
                onChange={(event) => updateMetric('cost', { operator: event.target.value as MetricOperator })}
              >
                {METRIC_OPERATORS.map((operator) => (
                  <option key={operator} value={operator}>
                    {operator}
                  </option>
                ))}
              </select>
              <input
                id="reports-cost"
                type="number"
                min="0"
                step="any"
                inputMode="decimal"
                placeholder="0.01"
                value={metricDrafts.cost.value}
                onChange={(event) => updateMetric('cost', { value: event.target.value })}
              />
            </div>
          </div>
          <div className="reports-filters__actions">
            <Button type="submit" size="sm" loading={loading}>
              Search
            </Button>
            <Button type="button" variant="secondary" size="sm" onClick={handleClear}>
              Clear
            </Button>
          </div>
        </form>
      </Card>

      {filterError ? (
        <Alert variant="error" title="Invalid filter">
          {filterError}
        </Alert>
      ) : null}
      {error ? (
        <Alert variant="error" title="Could not load reports">
          {error}
        </Alert>
      ) : null}

      {loading && items.length === 0 ? (
        <p className="muted-copy">
          <Spinner size={18} /> Loading reports…
        </p>
      ) : items.length === 0 ? (
        <Card className="empty-state" padding="lg">
          <h2>{hasFilters ? 'No matching reports' : 'No reports yet'}</h2>
          <p>
            {hasFilters
              ? 'Try a different status, date, or metric filter.'
              : 'Run a full six-goal analysis or ask a question from the Analytics page.'}
          </p>
          {!hasFilters ? (
            <Link to="/analytics" className="btn btn--primary btn--md">
              Open Analytics
            </Link>
          ) : null}
        </Card>
      ) : (
        <Card className="reports-table-card" padding="none">
          <div className="report-table__scroll">
            <table className="reports-table">
              <thead>
                <tr>
                  <th scope="col">Created</th>
                  <th scope="col">Request</th>
                  <th scope="col">Mode</th>
                  <th scope="col">Status</th>
                  <th scope="col">Run time</th>
                  <th scope="col">Tokens</th>
                  <th scope="col">Cost</th>
                  <th scope="col">Finished</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.run_id}>
                    <td>{formatDate(item.created_at)}</td>
                    <td>
                      <Link to={`/reports/${item.run_id}`} className="text-link">
                        {item.question.length > 110 ? `${item.question.slice(0, 110)}…` : item.question}
                      </Link>
                    </td>
                    <td>{item.mode}</td>
                    <td>
                      <RunStatusPill status={item.status} />
                    </td>
                    <td className="reports-metric">{formatOptionalElapsed(item.duration_seconds)}</td>
                    <td className="reports-metric">{formatOptionalCount(item.total_tokens)}</td>
                    <td className="reports-metric">{formatOptionalUsd(item.cost_usd)}</td>
                    <td>{formatDate(item.finished_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {items.length < total ? (
            <div className="reports-table-card__more">
              <Button variant="secondary" size="sm" loading={loadingMore} onClick={() => void loadMore()}>
                Load more ({items.length} of {total})
              </Button>
            </div>
          ) : null}
        </Card>
      )}
    </div>
  );
}
