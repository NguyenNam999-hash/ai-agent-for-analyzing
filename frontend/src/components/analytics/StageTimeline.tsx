import type { RunStatus } from '../../api/types';
import { useI18n, type TranslationKey } from '../../i18n';

const STAGE_ORDER = [
  'input_guard',
  'data_analyst',
  'evidence_gate',
  'insight_generator',
  'insight_guard',
  'report_generator',
  'quality_checker',
  'deterministic_validator',
  'renderer',
  'finalize',
] as const;

const STAGE_KEYS: Record<string, TranslationKey> = {
  input_guard: 'analytics.run.stage.input_guard',
  data_analyst: 'analytics.run.stage.data_analyst',
  evidence_gate: 'analytics.run.stage.evidence_gate',
  insight_generator: 'analytics.run.stage.insight_generator',
  insight_guard: 'analytics.run.stage.insight_guard',
  report_generator: 'analytics.run.stage.report_generator',
  quality_checker: 'analytics.run.stage.quality_checker',
  deterministic_validator: 'analytics.run.stage.deterministic_validator',
  renderer: 'analytics.run.stage.renderer',
  finalize: 'analytics.run.stage.finalize',
  policy_refusal: 'analytics.run.stage.policy_refusal',
};

interface RunStageTimelineProps {
  currentAgent?: string | null;
  status: RunStatus;
  evidenceCount: number;
  eventCount: number;
}

export function RunStageTimeline({
  currentAgent,
  status,
  evidenceCount,
  eventCount,
}: RunStageTimelineProps) {
  const { t } = useI18n();
  const knownKey = currentAgent ? STAGE_KEYS[currentAgent] : undefined;
  const currentIndex =
    status === 'running' && currentAgent ? STAGE_ORDER.indexOf(currentAgent as (typeof STAGE_ORDER)[number]) : -1;
  const currentLabel =
    status === 'queued'
      ? t('analytics.run.stage.queued')
      : status === 'completed'
        ? t('analytics.run.stage.finalize')
        : knownKey
          ? t(knownKey)
          : t('analytics.run.stage.running');

  return (
    <section className="stage-timeline" aria-label={t('analytics.run.stage.aria')}>
      <div className="stage-timeline__header">
        <p className="stage-timeline__current" role="status" aria-live="polite" aria-atomic="true">
          {t('analytics.run.stage.current', { stage: currentLabel })}
        </p>
        <p className="stage-timeline__counts">
          {t('analytics.run.stage.counts', { evidence: evidenceCount, events: eventCount })}
        </p>
      </div>
      <ol className="stage-timeline__list">
        {STAGE_ORDER.map((stage, index) => {
          const state =
            status === 'completed' || (currentIndex >= 0 && index < currentIndex)
              ? 'done'
              : index === currentIndex
                ? 'current'
                : 'pending';
          const stateLabel =
            state === 'done'
              ? t('analytics.run.events.done')
              : state === 'current'
                ? t('analytics.run.events.current')
                : t('analytics.run.events.pending');
          return (
            <li
              key={stage}
              className={`stage-timeline__step stage-timeline__step--${state}`}
              aria-current={state === 'current' ? 'step' : undefined}
            >
              <span className="stage-timeline__dot" aria-hidden="true" />
              <span>{t(STAGE_KEYS[stage])}</span>
              <span className="sr-only"> — {stateLabel}</span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
