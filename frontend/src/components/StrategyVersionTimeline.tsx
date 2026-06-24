import { History, RotateCcw, Search } from 'lucide-react';
import { useI18n } from '../i18n';

export type TimelineVersion = {
  id?: string;
  version: string;
  change_origin?: string;
  validation_status?: string;
  backtest_status?: string;
  change_note?: string | null;
  purpose?: string;
  created_at?: string | null;
};

type Props = {
  versions: TimelineVersion[];
  currentVersionId?: string | null;
  busy?: boolean;
  onInspect: (versionId: string) => void;
  onRestore: (versionId: string) => void;
};

export function StrategyVersionTimeline({ versions, currentVersionId, busy, onInspect, onRestore }: Props) {
  const { t } = useI18n();
  return (
    <section className="qa-version-list" aria-label={t('timeline.label')}>
      <h4><History size={16} /> {t('timeline.title')}</h4>
      {versions.map(version => {
        const isCurrent = version.id === currentVersionId;
        return (
          <div key={version.id || version.version} className="neu-card-inset qa-version-row">
            <div className="qa-version-row__head">
              <strong>{version.version}</strong>
              {isCurrent && <span className="neu-tag qa-success">{t('timeline.current')}</span>}
            </div>
            <span>{version.change_origin || 'generated'} / {version.validation_status || 'PENDING'} / {version.backtest_status || 'NOT_RUN'}</span>
            <small>{version.change_note || version.purpose}</small>
            {version.id && (
              <div className="qa-action-group">
                <button className="neu-btn qa-text-btn" onClick={() => onInspect(version.id!)} disabled={busy}>
                  <Search size={14} /> {t('timeline.inspect')}
                </button>
                {!isCurrent && (
                  <button
                    className="neu-btn qa-text-btn"
                    aria-label={t('timeline.restoreNamed', { version: version.version })}
                    onClick={() => onRestore(version.id!)}
                    disabled={busy}
                  >
                    <RotateCcw size={14} /> {t('timeline.restore')}
                  </button>
                )}
              </div>
            )}
          </div>
        );
      })}
    </section>
  );
}
