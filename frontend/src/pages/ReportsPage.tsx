import { RefreshCw } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { analyticsApi } from '../api/client';
import type { RunSummary } from '../api/types';
import { RunStatusPill } from '../components/analytics/StatusPill';
import { Alert } from '../components/ui/Alert';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { Spinner } from '../components/ui/Spinner';

const PAGE_SIZE = 20;

function formatDate(value: string | null): string {
  if (!value) return '—';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString();
}

export function ReportsPage() {
  const [items, setItems] = useState<RunSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [statusFilter, setStatusFilter] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    analyticsApi
      .listRuns(PAGE_SIZE, 0, statusFilter || undefined)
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
  }, [statusFilter, reloadKey]);

  const refresh = () => {
    setLoading(true);
    setReloadKey((key) => key + 1);
  };

  const loadMore = async () => {
    setLoadingMore(true);
    setError(null);
    try {
      const data = await analyticsApi.listRuns(PAGE_SIZE, items.length, statusFilter || undefined);
      setItems((current) => [...current, ...data.items]);
      setTotal(data.total);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not load reports.');
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <div className="page reports-page">
      <PageHeader
        eyebrow="Analysis history"
        title="Reports"
        description="Saved evidence-backed analyses. Open a report to review findings, charts and evidence, or export Markdown."
        actions={
          <Button variant="secondary" icon={<RefreshCw size={17} aria-hidden="true" />} onClick={refresh} loading={loading}>
            Refresh
          </Button>
        }
      />

      <Card className="reports-toolbar" padding="sm">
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
        <Link to="/analytics" className="btn btn--primary btn--md">
          New analysis
        </Link>
      </Card>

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
          <h2>No reports yet</h2>
          <p>Run a full six-goal analysis or ask a question from the Analytics page.</p>
          <Link to="/analytics" className="btn btn--primary btn--md">
            Open Analytics
          </Link>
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
