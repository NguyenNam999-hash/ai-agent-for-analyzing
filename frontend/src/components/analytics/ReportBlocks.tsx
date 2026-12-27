import type { ChartBlock, ReportBlock, TableBlock } from '../../api/types';
import { useI18n } from '../../i18n';

const numberFormatter = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });
const compactFormatter = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 });

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'number') return numberFormatter.format(value);
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  return String(value);
}

function TableBlockView({ block }: { block: TableBlock }) {
  const { t } = useI18n();
  return (
    <figure className="report-block report-table">
      <figcaption>{block.title}</figcaption>
      <div className="report-table__scroll">
        <table>
          <thead>
            <tr>
              {block.columns.map((column) => (
                <th key={column} scope="col">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {block.rows.slice(0, 50).map((row, rowIndex) => (
              <tr key={rowIndex}>
                {row.map((value, columnIndex) => (
                  <td key={columnIndex}>{formatValue(value)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {block.rows.length > 50 ? (
        <p className="report-block__note">{t('analytics.report.showingFirstRows')}</p>
      ) : null}
    </figure>
  );
}

function HorizontalBars({ block }: { block: ChartBlock }) {
  const { t } = useI18n();
  const series = block.series[0];
  const labels = block.labels;
  const values = series?.values ?? [];
  const numeric = values.filter((value): value is number => typeof value === 'number');
  const maxValue = Math.max(...numeric.map((value) => Math.abs(value)), 0);
  return (
    <div
      className="hbar-list"
      role="img"
      aria-label={t('analytics.report.horizontalBarAria', { title: block.title })}
    >
      {labels.slice(0, 20).map((label, index) => {
        const value = values[index];
        const width = typeof value === 'number' && maxValue > 0 ? Math.max(2, (Math.abs(value) / maxValue) * 100) : 0;
        return (
          <div className="hbar-row" key={`${label}-${index}`} title={`${label}: ${formatValue(value)}`}>
            <span className="hbar-label">{label}</span>
            <span className="hbar-track" aria-hidden="true">
              <span className="hbar-fill" style={{ width: `${width}%` }} />
            </span>
            <span className="hbar-value">{typeof value === 'number' ? compactFormatter.format(value) : '—'}</span>
          </div>
        );
      })}
    </div>
  );
}

function LineChart({ block }: { block: ChartBlock }) {
  const { t } = useI18n();
  const labels = block.labels.slice(0, 60);
  const series = block.series.slice(0, 3).map((item) => ({
    name: item.name,
    values: item.values.slice(0, labels.length),
  }));
  const allValues = series.flatMap((item) => item.values.filter((value): value is number => typeof value === 'number'));
  const minValue = Math.min(...allValues, 0);
  const maxValue = Math.max(...allValues, 1);
  const width = 720;
  const height = 240;
  const padding = { left: 12, right: 12, top: 16, bottom: 36 };
  const innerW = width - padding.left - padding.right;
  const innerH = height - padding.top - padding.bottom;
  const xFor = (index: number) =>
    padding.left + (labels.length <= 1 ? innerW / 2 : (index / (labels.length - 1)) * innerW);
  const yFor = (value: number) =>
    padding.top + (1 - (value - minValue) / (maxValue - minValue || 1)) * innerH;
  const colors = ['var(--accent)', 'var(--forest)', 'var(--info)'];
  return (
    <div
      className="line-chart"
      role="img"
      aria-label={t('analytics.report.lineChartAria', { title: block.title })}
    >
      <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="xMidYMid meet" aria-hidden="true">
        <line x1={padding.left} y1={padding.top + innerH} x2={width - padding.right} y2={padding.top + innerH} className="line-chart__axis" />
        <line x1={padding.left} y1={padding.top} x2={padding.left} y2={padding.top + innerH} className="line-chart__axis" />
        {series.map((item, seriesIndex) => {
          const points = item.values
            .map((value, index) => (typeof value === 'number' ? `${xFor(index)},${yFor(value)}` : null))
            .filter((point): point is string => point !== null);
          if (!points.length) return null;
          return (
            <polyline
              key={item.name}
              points={points.join(' ')}
              fill="none"
              stroke={colors[seriesIndex % colors.length]}
              strokeWidth="2.5"
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          );
        })}
        <text x={padding.left} y={height - 12} className="line-chart__label">
          {labels[0]}
        </text>
        <text x={width - padding.right} y={height - 12} textAnchor="end" className="line-chart__label">
          {labels[labels.length - 1]}
        </text>
        <text x={padding.left + 4} y={padding.top + 10} className="line-chart__label">
          {compactFormatter.format(maxValue)}
        </text>
        <text x={padding.left + 4} y={padding.top + innerH - 4} className="line-chart__label">
          {compactFormatter.format(minValue)}
        </text>
      </svg>
      {series.length > 1 ? (
        <ul className="chart-legend">
          {series.map((item, index) => (
            <li key={item.name}>
              <span className="chart-legend__swatch" style={{ background: colors[index % colors.length] }} aria-hidden="true" />
              {item.name}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function ChartBlockView({ block }: { block: ChartBlock }) {
  const { t } = useI18n();
  const fallbackRows = block.labels.slice(0, 20).map((label, index) => ({
    label,
    values: block.series.map((item) => formatValue(item.values[index])),
  }));
  return (
    <figure className="report-block report-chart">
      <figcaption>{block.title}</figcaption>
      {block.chart_type === 'line' ? <LineChart block={block} /> : <HorizontalBars block={block} />}
      <details className="chart-table-fallback">
        <summary>{t('analytics.report.viewChartData')}</summary>
        <div className="report-table__scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">{t('analytics.report.chartColumnLabel')}</th>
                {block.series.map((item) => (
                  <th key={item.name} scope="col">
                    {item.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {fallbackRows.map((row, index) => (
                <tr key={index}>
                  <td>{row.label}</td>
                  {row.values.map((value, valueIndex) => (
                    <td key={valueIndex}>{value}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}

export function ReportBlockView({ block }: { block: ReportBlock }) {
  return block.kind === 'table' ? <TableBlockView block={block} /> : <ChartBlockView block={block} />;
}
