import { Link } from 'react-router-dom';
import type { MarketOverlayPreferences } from '../services/userPreferences';
import { useI18n } from '../i18n';

type OverlayCounts = {
  signals: number;
  trades: number;
  protectiveOrders: number;
};

export type MarketOverlayBotOption = {
  id: string;
  name: string;
};

type MarketOverlayControlsProps = {
  visibility: MarketOverlayPreferences;
  counts: OverlayCounts;
  botOptions: MarketOverlayBotOption[];
  selectedBotId: string;
  onBotChange: (botId: string) => void;
  onChange: (next: MarketOverlayPreferences) => void;
};

export function MarketOverlayControls({ visibility, counts, botOptions, selectedBotId, onBotChange, onChange }: MarketOverlayControlsProps) {
  const { t } = useI18n();
  const setLayer = (key: keyof MarketOverlayPreferences, checked: boolean) => {
    onChange({ ...visibility, [key]: checked });
  };

  return (
    <section className="qc-market-layer-controls" aria-label={t('marketOverlay.layers')}>
      <div className="qc-layer-controls__head">
        <strong>{t('marketOverlay.layerTitle')}</strong>
        <Link className="qc-text-link" to="/profile/preferences">{t('marketOverlay.defaultDisplay')}</Link>
      </div>
      <div className="qc-layer-controls__checks">
        <label className="qc-inline-check">
          <span>{t('marketOverlay.filterBot')}</span>
          <select
            aria-label={t('marketOverlay.filterBot')}
            className="neu-input qc-bot-filter-select"
            value={selectedBotId}
            onChange={event => onBotChange(event.target.value)}
          >
            <option value="">{t('marketOverlay.allBots')}</option>
            {botOptions.map(bot => (
              <option key={bot.id} value={bot.id}>{bot.name}</option>
            ))}
          </select>
        </label>
        <label className="qc-inline-check">
          <input type="checkbox" checked={visibility.signals} onChange={event => setLayer('signals', event.target.checked)} />
          <span>{t('marketOverlay.signals')}</span>
          <small className="qc-layer-count">{counts.signals}</small>
        </label>
        <label className="qc-inline-check">
          <input type="checkbox" checked={visibility.trades} onChange={event => setLayer('trades', event.target.checked)} />
          <span>{t('marketOverlay.trades')}</span>
          <small className="qc-layer-count">{counts.trades}</small>
        </label>
        <label className="qc-inline-check">
          <input type="checkbox" checked={visibility.protectiveOrders} onChange={event => setLayer('protectiveOrders', event.target.checked)} />
          <span>{t('marketOverlay.protectiveOrders')}</span>
          <small className="qc-layer-count">{counts.protectiveOrders}</small>
        </label>
      </div>
    </section>
  );
}
