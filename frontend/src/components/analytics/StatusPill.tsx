import type { GoalStatus, RunStatus } from '../../api/types';

const RUN_STATUS_LABELS: Record<RunStatus, string> = {
  queued: 'Queued',
  running: 'Running',
  completed: 'Completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
};

export function RunStatusPill({ status }: { status: RunStatus }) {
  return <span className={`status-pill status-pill--${status}`}>{RUN_STATUS_LABELS[status]}</span>;
}

export function GoalStatusPill({ status }: { status: GoalStatus }) {
  const labels: Record<GoalStatus, string> = {
    ok: 'OK',
    partial: 'Partial',
    insufficient_data: 'Insufficient data',
    not_supported: 'Not supported',
    not_requested: 'Not requested',
  };
  return <span className={`status-pill status-pill--${status}`}>{labels[status]}</span>;
}
