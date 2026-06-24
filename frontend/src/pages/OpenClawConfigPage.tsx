import React, { useEffect, useState } from 'react';
import { Cpu, Save, ShieldCheck } from 'lucide-react';
import { Link } from 'react-router-dom';
import { FeedbackBanner, PageHeader } from '../components/ui';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { cacheTtl, invalidateCache } from '../services/apiCache';
import { useCachedQuery } from '../services/useCachedQuery';
import { useI18n } from '../i18n';

type OpenClawRuntime = {
  QUANTAGENT_USE_OPENCLAW: boolean;
  OPENCLAW_COMMAND: string;
  OPENCLAW_AGENT_ID: string;
  GEMINI_API_KEY: string;
  GEMINI_API_KEY_PRESENT?: boolean;
};

const defaultRuntime: OpenClawRuntime = {
  QUANTAGENT_USE_OPENCLAW: false,
  OPENCLAW_COMMAND: 'openclaw',
  OPENCLAW_AGENT_ID: '',
  GEMINI_API_KEY: '',
  GEMINI_API_KEY_PRESENT: false,
};

const OpenClawConfigPage = () => {
  const { t } = useI18n();
  const [runtime, setRuntime] = useState<OpenClawRuntime>(defaultRuntime);
  const [message, setMessage] = useState<string | null>(null);
  const { data: runtimeDefaults } = useCachedQuery<OpenClawRuntime>(
    'config:openclaw-runtime',
    () => apiGet('/api/sys/config/openclaw/runtime'),
    { ttlMs: cacheTtl.config },
  );

  useEffect(() => {
    if (runtimeDefaults) setRuntime(prev => ({ ...prev, ...runtimeDefaults }));
  }, [runtimeDefaults]);

  const saveRuntime = async () => {
    try {
      setMessage(null);
      const res = await apiClient.put('/api/sys/config/openclaw/runtime', {
        ...runtime,
        QUANTAGENT_USE_OPENCLAW: false,
      });
      invalidateCache('config:openclaw-runtime');
      setRuntime(prev => ({ ...prev, ...res.data.data }));
      setMessage(res.data.message || t('openclaw.saved'));
    } catch (err: any) {
      setMessage(apiErrorMessage(err));
    }
  };

  return (
    <div className="qa-page">
      <PageHeader
        icon={<Cpu size={24} />}
        title={t('openclaw.title')}
        subtitle={t('openclaw.subtitle')}
        actions={(
          <button className="neu-btn qa-btn-primary" onClick={saveRuntime}>
            <Save size={16} /> {t('common.saveDefaults')}
          </button>
        )}
      />

      {message && <FeedbackBanner>{message}</FeedbackBanner>}

      <section className="neu-card qa-model-section">
        <div className="qa-section-head">
          <h3>{t('openclaw.runtimeDefaults')}</h3>
          <span className="qa-muted">{t('openclaw.botSettingsPath')}</span>
        </div>

        <div className="qa-config-row qa-config-row--openclaw">
          <div>
            <label className="qa-label">{t('openclaw.cliCommand')}</label>
            <input
              className="neu-input"
              value={runtime.OPENCLAW_COMMAND}
              onChange={event => setRuntime({ ...runtime, OPENCLAW_COMMAND: event.target.value })}
            />
          </div>
          <div>
            <label className="qa-label">{t('openclaw.defaultAgentId')}</label>
            <input
              className="neu-input"
              placeholder={t('common.optional')}
              value={runtime.OPENCLAW_AGENT_ID}
              onChange={event => setRuntime({ ...runtime, OPENCLAW_AGENT_ID: event.target.value })}
            />
          </div>
        </div>

        <div className="neu-card-inset qa-openclaw-key-status">
          <ShieldCheck size={18} />
          <div>
            <strong>{runtime.GEMINI_API_KEY_PRESENT ? t('openclaw.providerKeyConfigured') : t('openclaw.providerKeyMissing')}</strong>
            <div className="qa-muted">
              {t('openclaw.configureKeysPrefix')} <Link to="/config/models">{t('openclaw.modelKeyPage')}</Link> {t('openclaw.configureKeysSuffix')}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};

export default OpenClawConfigPage;
