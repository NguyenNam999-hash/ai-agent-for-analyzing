import type { RunEvent } from '../../api/types';
import { useI18n } from '../../i18n';

interface RunEventsTimelineProps {
  events: RunEvent[];
  error?: string | null;
}

export function RunEventsTimeline({ events, error }: RunEventsTimelineProps) {
  const { t } = useI18n();
  return (
    <section className="run-events" aria-label={t('analytics.run.events.title')}>
      <h3>{t('analytics.run.events.title')}</h3>
      {error ? (
        <p className="muted-copy" role="status">
          {t('analytics.run.events.unavailable')}
        </p>
      ) : events.length === 0 ? (
        <p className="muted-copy" role="status">
          {t('analytics.run.events.empty')}
        </p>
      ) : (
        <ol className="run-events__list">
          {events.map((event) => (
            <li key={event.seq} className="run-events__item">
              <span className="run-events__seq">#{event.seq}</span>
              <span className="run-events__type">{event.event_type}</span>
              {event.node_name || event.agent_name ? (
                <span>{event.node_name ?? event.agent_name}</span>
              ) : null}
              {event.code ? <code>{event.code}</code> : null}
              {event.decision ? <span>{event.decision}</span> : null}
              {event.severity ? <span>{event.severity}</span> : null}
              {event.elapsed_ms != null ? <span>{event.elapsed_ms} ms</span> : null}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
