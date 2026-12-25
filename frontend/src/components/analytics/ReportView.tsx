import type { GoalKey, GoalStatus, RenderedReport } from '../../api/types';
import { ReportBlockView } from './ReportBlocks';

const GOAL_ORDER: Array<{ key: GoalKey; label: string }> = [
  { key: 'product_preferences', label: 'Product Preferences' },
  { key: 'seasonal_behavior', label: 'Seasonal Behavior' },
  { key: 'customer_segmentation', label: 'Customer Segmentation' },
  { key: 'purchase_trends', label: 'Purchase Trends' },
  { key: 'anomaly_detection', label: 'Anomaly Detection' },
  { key: 'market_basket', label: 'Market Basket Analysis' },
];

const STATUS_LABEL: Record<GoalStatus, string> = {
  ok: 'OK',
  partial: 'Partial',
  insufficient_data: 'Insufficient data',
  not_supported: 'Not supported',
  not_requested: 'Not requested',
};

interface ReportViewProps {
  rendered: RenderedReport;
  onEvidence?: (evidenceId: string) => void;
}

export function ReportView({ rendered, onEvidence }: ReportViewProps) {
  return (
    <div className="report-view">
      <section className="report-section" aria-labelledby="exec-summary-heading">
        <h2 id="exec-summary-heading">Executive summary</h2>
        <ul className="finding-list">
          {rendered.executive_summary.map((item, index) => (
            <li key={index}>
              <p>{item.text}</p>
              {item.citations.length ? (
                <div className="citation-row" aria-label="Evidence citations">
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
        {GOAL_ORDER.map(({ key, label }) => {
          const goal = rendered.goals[key];
          if (!goal) return null;
          return (
            <section key={key} className={`report-goal report-goal--${goal.status}`} aria-labelledby={`goal-${key}`}>
              <div className="report-goal__header">
                <h2 id={`goal-${key}`}>{label}</h2>
                <span className={`status-pill status-pill--${goal.status}`}>{STATUS_LABEL[goal.status]}</span>
              </div>
              {goal.summary ? <p className="report-goal__summary">{goal.summary}</p> : null}
              {goal.status === 'not_requested' ? (
                <p className="muted-copy">Not requested for this question.</p>
              ) : (
                <>
                  {goal.findings.length ? (
                    <ul className="finding-list">
                      {goal.findings.map((finding, index) => (
                        <li key={index}>
                          <p>{finding.text}</p>
                          {finding.citations.length ? (
                            <div className="citation-row" aria-label="Evidence citations">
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
                      <strong>Limitations</strong>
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
        <section className="report-section report-footnotes" aria-label="Methodology and limitations">
          {rendered.methodology_notes.length ? (
            <>
              <h2>Methodology notes</h2>
              <ul>
                {rendered.methodology_notes.map((note, index) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            </>
          ) : null}
          {rendered.limitations.length ? (
            <>
              <h2>Limitations</h2>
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
