import { Check, RefreshCw } from 'lucide-react';
import { useI18n } from '../i18n';

export type SwitchableStrategy = {
  id: string;
  name: string;
  status: string;
  is_active: boolean;
  current_version_id?: string | null;
  latest_version: { version: string; purpose?: string } | null;
  latest_backtest: {
    status: string;
    total_return?: number;
    trade_count?: number;
    reason?: string | null;
  } | null;
};

type Props = {
  strategies: SwitchableStrategy[];
  busy?: boolean;
  onSelect: (strategyId: string) => void;
  onBacktest?: (strategyId: string) => void;
};

function percent(value?: number) {
  if (value === undefined) return '--';
  return `${value >= 0 ? '+' : ''}${(value * 100).toFixed(2)}%`;
}

export function BotStrategySwitcher({ strategies, busy, onSelect, onBacktest }: Props) {
  const { t } = useI18n();
  if (!strategies.length) {
    return <div className="neu-card-inset qc-log-entry qc-muted">{t('strategySwitcher.empty')}</div>;
  }

  return (
    <div className="qc-strategy-switcher" aria-label={t('strategySwitcher.label')}>
      {strategies.map(strategy => {
        const canSelect = !strategy.is_active && strategy.latest_backtest?.status === 'PASSED';
        return (
          <div key={strategy.id} className="neu-card-inset qc-strategy-entry">
            <div className="qc-log-entry__head">
              <div>
                <span className="qc-log-entry__type">{strategy.name}</span>
                <span className="qc-muted"> / {strategy.latest_version?.version || '--'}</span>
              </div>
              {strategy.is_active ? <span className="neu-tag qc-success">{t('strategySwitcher.current')}</span> : <span className="qc-muted">{strategy.status}</span>}
            </div>
            <div className="qc-strategy-metrics">
              <div><strong>{strategy.latest_backtest?.status || 'NO_BACKTEST'}</strong><span>{t('strategySwitcher.gate')}</span></div>
              <div><strong>{percent(strategy.latest_backtest?.total_return)}</strong><span>{t('strategySwitcher.return')}</span></div>
              <div><strong>{strategy.latest_backtest?.trade_count ?? 0}</strong><span>{t('strategySwitcher.trades')}</span></div>
            </div>
            <div className="qc-action-group qc-small-top">
              {canSelect && (
                <button className="neu-btn qc-text-btn" aria-label={t('strategySwitcher.setCurrentNamed', { name: strategy.name })} onClick={() => onSelect(strategy.id)} disabled={busy}>
                  <Check size={15} /> {t('strategySwitcher.setCurrent')}
                </button>
              )}
              {onBacktest && (
                <button className="neu-btn qc-text-btn" onClick={() => onBacktest(strategy.id)} disabled={busy}>
                  <RefreshCw size={15} /> {t('strategySwitcher.rerunBacktest')}
                </button>
              )}
            </div>
            {strategy.latest_backtest?.reason && <div className="qc-muted qc-small-top">{strategy.latest_backtest.reason}</div>}
          </div>
        );
      })}
    </div>
  );
}
