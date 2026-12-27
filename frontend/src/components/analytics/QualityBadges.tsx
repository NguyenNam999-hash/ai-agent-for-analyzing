import type { RunQuality } from '../../api/types';
import { useI18n } from '../../i18n';

export function RunQualityBadges({ quality }: { quality?: RunQuality | null }) {
  const { t } = useI18n();
  const passed = quality?.verdict === 'pass';
  return (
    <div className="quality-badges" aria-label={t('analytics.run.quality.aria')}>
      {passed ? (
        <span
          className="quality-badge quality-badge--checked"
          title={
            quality?.score != null
              ? t('analytics.run.quality.score', { score: quality.score })
              : undefined
          }
        >
          {t('analytics.run.quality.checked')}
        </span>
      ) : null}
      <span className="quality-badge quality-badge--validated">
        {t('analytics.run.quality.validated')}
      </span>
    </div>
  );
}
