import React, { useEffect, useState } from 'react';
import { Eye, EyeOff, RefreshCw, Save, Settings } from 'lucide-react';
import { FeedbackBanner, PageHeader } from '../components/ui';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { cacheTtl, invalidateCache } from '../services/apiCache';
import { useCachedQuery } from '../services/useCachedQuery';
import { useI18n } from '../i18n';

type ConfigItem = {
  key: string;
  title: string;
  desc: string;
  type: 'str' | 'int' | 'bool';
  value: string | number | boolean;
  isSecret: boolean;
  options?: string[];
};

const MarketConfigPage = () => {
  const { t } = useI18n();
  const [configs, setConfigs] = useState<ConfigItem[]>([]);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [showSecrets, setShowSecrets] = useState<Record<string, boolean>>({});
  const { data: configRows, loading, reload } = useCachedQuery<ConfigItem[]>(
    'config:market',
    () => apiGet('/api/sys/config/market'),
    { ttlMs: cacheTtl.config },
  );

  const saveConfigs = async () => {
    setSaving(true);
    setMessage(null);
    try {
      const payload: Record<string, string | number | boolean> = {};
      configs.forEach(item => {
        if (item.type === 'int') {
          payload[item.key] = Number(item.value);
        } else {
          payload[item.key] = item.value;
        }
      });
      const res = await apiClient.put('/api/sys/config/market', payload);
      invalidateCache('config:market');
      setMessage(res.data.message || t('marketConfig.saved'));
      reload(true);
    } catch (err: any) {
      setMessage(t('common.saveFailed', { error: apiErrorMessage(err) }));
    } finally {
      setSaving(false);
    }
  };

  useEffect(() => {
    if (configRows) setConfigs(configRows);
  }, [configRows]);

  const updateValue = (key: string, value: string | boolean) => {
    setConfigs(prev => prev.map(item => item.key === key ? { ...item, value } : item));
  };

  const renderInput = (item: ConfigItem, hidden: boolean) => {
    if (item.options?.length) {
      return (
        <select
          className="neu-input"
          value={String(item.value)}
          onChange={event => updateValue(item.key, event.target.value)}
        >
          {item.options.map(option => (
            <option key={option} value={option}>{option}</option>
          ))}
        </select>
      );
    }
    return (
      <input
        className="neu-input"
        type={hidden ? 'password' : item.type === 'int' ? 'number' : 'text'}
        value={String(item.value)}
        onChange={event => updateValue(item.key, event.target.value)}
      />
    );
  };

  return (
    <div className="qc-page">
      <PageHeader
        icon={<Settings size={24} />}
        title={t('marketConfig.title')}
        subtitle={t('marketConfig.subtitle')}
        actions={(
          <>
          <button className="neu-btn" onClick={() => reload(true)} disabled={loading}>
            <RefreshCw size={16} /> {t('common.reload')}
          </button>
          <button className="neu-btn qc-primary-btn" onClick={saveConfigs} disabled={saving}>
            <Save size={16} /> {t('common.save')}
          </button>
          </>
        )}
      />

      {message && <FeedbackBanner>{message}</FeedbackBanner>}

      <div className="neu-card qc-config-panel">
        {loading ? (
          <div className="qc-empty">{t('marketConfig.loading')}</div>
        ) : (
          configs.map(item => {
            const hidden = item.isSecret && !showSecrets[item.key];
            return (
              <label key={item.key} className="qc-config-row">
                <div>
                  <strong>{item.title}</strong>
                  <span>{item.key}</span>
                  <small>{item.desc}</small>
                </div>
                <div className="qc-config-input-wrap">
                  {renderInput(item, hidden)}
                  {item.isSecret && (
                    <button
                      className="qc-icon-btn"
                      type="button"
                      onClick={() => setShowSecrets(prev => ({ ...prev, [item.key]: !prev[item.key] }))}
                    >
                      {showSecrets[item.key] ? <EyeOff size={16} /> : <Eye size={16} />}
                    </button>
                  )}
                </div>
              </label>
            );
          })
        )}
      </div>
    </div>
  );
};

export default MarketConfigPage;
