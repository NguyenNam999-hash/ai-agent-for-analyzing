import type { GoalKey, RenderedReport } from '../../api/types';
import { useI18n, type TranslationKey } from '../../i18n';
import { ReportBlockView } from './ReportBlocks';
import { GoalStatusPill } from './StatusPill';

const GOAL_ORDER: Array<{ key: GoalKey; labelKey: TranslationKey }> = [
  { key: 'product_preferences', labelKey: 'analytics.goal.product_preferences.label' },
  { key: 'seasonal_behavior', labelKey: 'analytics.goal.seasonal_behavior.label' },
  { key: 'customer_segmentation', labelKey: 'analytics.goal.customer_segmentation.label' },
  { key: 'purchase_trends', labelKey: 'analytics.goal.purchase_trends.label' },
  { key: 'anomaly_detection', labelKey: 'analytics.goal.anomaly_detection.label' },
  { key: 'market_basket', labelKey: 'analytics.goal.market_basket.label' },
];

interface ReportViewProps {
  rendered: RenderedReport;
  onEvidence?: (evidenceId: string) => void;
}

export function ReportView({ rendered, onEvidence }: ReportViewProps) {
  const { t } = useI18n();
  return (
    <div className="report-view">
      <section className="report-section" aria-labelledby="exec-summary-heading">
        <h2 id="exec-summary-heading">{t('analytics.report.executiveSummary')}</h2>
        <ul className="finding-list">
          {rendered.executive_summary.map((item, index) => (
            <li key={index}>
              <p>{item.text}</p>
              {item.citations.length ? (
                <div className="citation-row" aria-label={t('analytics.report.citationsAria')}>
                  {item.citations.map((citation) => (
                    <button
                      key={`${citation.evidence_id}-${citation.path ?? ''}`}
                      type="button"
                      className="evidence-chip"
                      onClick={() => onEvidence?.(citation.evidence_id)}
                      title={citation.label}
                    >
                      {citation.evidence_id}
                    </button>
                  ))}
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      </section>

      <div className="report-goals">
        {GOAL_ORDER.map(({ key, labelKey }) => {
          const goal = rendered.goals[key];
          if (!goal) return null;
          return (
            <section key={key} className={`report-goal report-goal--${goal.status}`} aria-labelledby={`goal-${key}`}>
              <div className="report-goal__header">
                <h2 id={`goal-${key}`}>{t(labelKey)}</h2>
                <GoalStatusPill status={goal.status} />
              </div>
              {goal.summary ? <p className="report-goal__summary">{goal.summary}</p> : null}
              {goal.status === 'not_requested' ? (
                <p className="muted-copy">{t('analytics.report.notRequested')}</p>
              ) : (
                <>
                  {goal.findings.length ? (
                    <ul className="finding-list">
                      {goal.findings.map((finding, index) => (
                        <li key={index}>
                          <p>{finding.text}</p>
                          {finding.citations.length ? (
                            <div className="citation-row" aria-label={t('analytics.report.citationsAria')}>
                              {finding.citations.map((citation) => (
                                <button
                                  key={`${citation.evidence_id}-${citation.path ?? ''}`}
                                  type="button"
                                  className="evidence-chip"
                                  onClick={() => onEvidence?.(citation.evidence_id)}
                                  title={citation.label}
                                >
                                  {citation.evidence_id}
                                </button>
                              ))}
                            </div>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  {goal.blocks.length ? (
                    <div className="report-blocks">
                      {goal.blocks.map((block, index) => (
                        <ReportBlockView key={`${block.kind}-${index}`} block={block} />
                      ))}
                    </div>
                  ) : null}
                  {goal.limitations.length ? (
                    <div className="report-limitations">
                      <strong>{t('analytics.report.limitations')}</strong>
                      <ul>
                        {goal.limitations.map((limitation, index) => (
                          <li key={index}>{limitation}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                </>
              )}
            </section>
          );
        })}
      </div>

      {rendered.limitations.length || rendered.methodology_notes.length ? (
        <section
          className="report-section report-footnotes"
          aria-label={t('analytics.report.methodologyAria')}
        >
          {rendered.methodology_notes.length ? (
            <>
              <h2>{t('analytics.report.methodologyNotes')}</h2>
              <ul>
                {rendered.methodology_notes.map((note, index) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            </>
          ) : null}
          {rendered.limitations.length ? (
            <>
              <h2>{t('analytics.report.limitations')}</h2>
              <ul>
                {rendered.limitations.map((note, index) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            </>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
