import React, { useEffect, useState } from 'react';
import { Eye, EyeOff, HelpCircle, RotateCcw, Save, Search, Settings } from 'lucide-react';
import { FeedbackBanner, PageHeader } from '../components/ui';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { cacheTtl, invalidateCache } from '../services/apiCache';
import { useCachedQuery } from '../services/useCachedQuery';
import { useI18n } from '../i18n';

type ConfigItem = {
  key: string;
  title: string;
  desc: string;
  type: 'bool' | 'str' | 'int' | 'list';
  value: boolean | string | number | string[];
  isSecret: boolean;
  options?: string[];
};

const BasicConfigPage = () => {
  const { t } = useI18n();
  const [configs, setConfigs] = useState<ConfigItem[]>([]);
  const [searchKw, setSearchKw] = useState('');
  const [showSecrets, setShowSecrets] = useState<Record<string, boolean>>({});
  const [message, setMessage] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);
  const { data: configRows, loading, reload } = useCachedQuery<ConfigItem[]>(
    'config:basic',
    () => apiGet('/api/sys/config/basic'),
    { ttlMs: cacheTtl.config },
  );

  useEffect(() => {
    if (configRows) setConfigs(configRows);
  }, [configRows]);

  const saveConfig = async () => {
    try {
      const payload: Record<string, ConfigItem['value']> = {};
      configs.forEach(item => {
        payload[item.key] = item.value;
      });
      const response = await apiClient.put('/api/sys/config/basic', payload);
      invalidateCache('config:basic');
      setMessage({ tone: 'success', text: response.data.message || t('basicConfig.saved') });
    } catch (err: unknown) {
      setMessage({ tone: 'danger', text: t('common.saveFailed', { error: apiErrorMessage(err) }) });
    }
  };

  const handleValueChange = (key: string, value: ConfigItem['value']) => {
    setConfigs(current => current.map(item => item.key === key ? { ...item, value } : item));
  };

  const filteredConfigs = configs.filter(item => item.title.includes(searchKw) || item.key.toLowerCase().includes(searchKw.toLowerCase()));

  const renderInput = (item: ConfigItem) => {
    if (item.type === 'bool') {
      return (
        <label className="qc-inline-check">
          <span className="neu-switch">
            <input type="checkbox" checked={Boolean(item.value)} onChange={event => handleValueChange(item.key, event.target.checked)} />
            <span className="neu-slider" />
          </span>
          {item.value ? t('common.yes') : t('common.no')}
        </label>
      );
    }
    if (item.type === 'list') {
      return (
        <textarea
          className="neu-input qc-textarea"
          value={(item.value as string[] || []).join(', ')}
          onChange={event => handleValueChange(item.key, event.target.value.split(',').map(value => value.trim()).filter(Boolean))}
          placeholder={t('basicConfig.listPlaceholder')}
        />
      );
    }
    if (item.type === 'int') {
      return <input type="number" className="neu-input qc-numeric-input" value={Number(item.value)} onChange={event => handleValueChange(item.key, Number.parseInt(event.target.value, 10))} />;
    }
    if (item.options?.length) {
      return (
        <select className="neu-input" value={String(item.value)} onChange={event => handleValueChange(item.key, event.target.value)}>
          {item.options.map(option => <option key={option} value={option}>{option}</option>)}
        </select>
      );
    }
    const hidden = item.isSecret && !showSecrets[item.key];
    return (
      <div className="qc-secret-input">
        <input type={hidden ? 'password' : 'text'} className="neu-input" value={String(item.value)} onChange={event => handleValueChange(item.key, event.target.value)} />
        {item.isSecret && (
          <button type="button" aria-label={hidden ? t('common.showSecret') : t('common.hideSecret')} onClick={() => setShowSecrets(current => ({ ...current, [item.key]: !current[item.key] }))}>
            {hidden ? <Eye size={18} /> : <EyeOff size={18} />}
          </button>
        )}
      </div>
    );
  };

  return (
    <div className="qc-page">
      <PageHeader
        icon={<Settings size={24} />}
        title={t('basicConfig.title')}
        subtitle={t('basicConfig.subtitle')}
      />
      {message && <FeedbackBanner tone={message.tone}>{message.text}</FeedbackBanner>}
      <div className="neu-card qc-toolbar">
        <label className="qc-search">
          <Search size={18} />
          <input className="neu-input" placeholder={t('basicConfig.searchPlaceholder')} value={searchKw} onChange={event => setSearchKw(event.target.value)} />
        </label>
        <div className="qc-inline-actions">
          <button className="neu-btn qc-danger" onClick={() => reload(true)}>
            <RotateCcw size={16} /> {t('basicConfig.discardReset')}
          </button>
          <button className="neu-btn qc-btn-primary" onClick={saveConfig}>
            <Save size={16} /> {t('common.saveAndApply')}
          </button>
        </div>
      </div>

      <section className="neu-card qc-config-table-wrap">
        <table className="qc-config-table">
          <thead>
            <tr>
              <th>{t('basicConfig.item')}</th>
              <th>{t('common.type')}</th>
              <th>{t('common.value')}</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={3} className="qc-empty">{t('basicConfig.parsing')}</td></tr>
            ) : filteredConfigs.map(item => (
              <tr key={item.key}>
                <td>
                  <div className="qc-field-title">
                    {item.title}
                    <span title={item.desc} className="qc-help-icon"><HelpCircle size={14} /></span>
                  </div>
                  <div className="qc-muted qc-mono">{item.key}</div>
                </td>
                <td><span className={`qc-type-badge qc-type-badge--${item.type}`}>{item.type}</span></td>
                <td>{renderInput(item)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
};

export default BasicConfigPage;
