import type { GoalStatus, RunStatus } from '../../api/types';
import { useI18n, type TranslationKey } from '../../i18n';

const RUN_STATUS_KEYS: Record<RunStatus, TranslationKey> = {
  queued: 'analytics.status.queued',
  running: 'analytics.status.running',
  completed: 'analytics.status.completed',
  failed: 'analytics.status.failed',
  cancelled: 'analytics.status.cancelled',
};

const GOAL_STATUS_KEYS: Record<GoalStatus, TranslationKey> = {
  ok: 'analytics.goalStatus.ok',
  partial: 'analytics.goalStatus.partial',
  insufficient_data: 'analytics.goalStatus.insufficient_data',
  not_supported: 'analytics.goalStatus.not_supported',
  not_requested: 'analytics.goalStatus.not_requested',
};

export function RunStatusPill({ status }: { status: RunStatus }) {
  const { t } = useI18n();
  return <span className={`status-pill status-pill--${status}`}>{t(RUN_STATUS_KEYS[status])}</span>;
}

export function GoalStatusPill({ status }: { status: GoalStatus }) {
  const { t } = useI18n();
  return <span className={`status-pill status-pill--${status}`}>{t(GOAL_STATUS_KEYS[status])}</span>;
}
