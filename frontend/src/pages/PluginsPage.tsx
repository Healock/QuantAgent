import React, { useEffect, useState } from 'react';
import { Activity, AlertCircle, Power, Save, Settings } from 'lucide-react';
import { EmptyState, FeedbackBanner, FormField, Modal, PageHeader, StatusBadge } from '../components/ui';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { cachedRequest, cacheTtl, invalidateCache, invalidateCachePrefix } from '../services/apiCache';
import { useI18n } from '../i18n';

type PluginItem = {
  id: string;
  name: string;
  version: string;
  description: string;
  enabled: boolean;
  load_failed: boolean;
  has_config: boolean;
};

type FieldDefinition = {
  type: string;
  title?: string;
  description?: string;
  default?: unknown;
};

type ConfigSchema = {
  properties?: Record<string, FieldDefinition>;
};

const PluginsPage = () => {
  const { t } = useI18n();
  const [plugins, setPlugins] = useState<PluginItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [activePlugin, setActivePlugin] = useState<PluginItem | null>(null);
  const [configSchema, setConfigSchema] = useState<ConfigSchema | null>(null);
  const [formData, setFormData] = useState<Record<string, unknown>>({});
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);

  const fetchPlugins = async (options: { forceRefresh?: boolean } = {}) => {
    try {
      const rows = await cachedRequest<PluginItem[]>(
        'plugins:list',
        () => apiGet('/api/plugins/'),
        { ttlMs: cacheTtl.staticList, forceRefresh: options.forceRefresh },
      );
      setPlugins(rows);
    } catch (err: unknown) {
      setMessage({ tone: 'danger', text: t('plugins.loadFailed', { error: apiErrorMessage(err) }) });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchPlugins();
  }, []);

  const togglePlugin = async (pluginId: string, enabled: boolean) => {
    try {
      await apiClient.post(`/api/plugins/${pluginId}/toggle?enable=${!enabled}`);
      invalidateCache('plugins:list');
      await fetchPlugins({ forceRefresh: true });
      setMessage({ tone: 'success', text: enabled ? t('plugins.disabled') : t('plugins.enabled') });
    } catch (err: unknown) {
      setMessage({ tone: 'danger', text: t('plugins.operationFailed', { error: apiErrorMessage(err) }) });
    }
  };

  const openConfig = async (plugin: PluginItem) => {
    try {
      const data = await cachedRequest<{ schema: ConfigSchema; current_values?: Record<string, unknown> }>(
        `plugins:${plugin.id}:config`,
        () => apiGet(`/api/plugins/${plugin.id}/config`),
        { ttlMs: cacheTtl.config },
      );
      setConfigSchema(data.schema);
      setFormData(data.current_values || {});
      setActivePlugin(plugin);
    } catch (err: unknown) {
      setMessage({ tone: 'danger', text: t('plugins.configLoadFailed', { error: apiErrorMessage(err) }) });
    }
  };

  const saveConfig = async () => {
    if (!activePlugin) return;
    setSaving(true);
    try {
      await apiClient.post(`/api/plugins/${activePlugin.id}/config`, { config_data: formData });
      invalidateCachePrefix(`plugins:${activePlugin.id}:`);
      invalidateCache('plugins:list');
      setActivePlugin(null);
      setMessage({ tone: 'success', text: t('plugins.configSaved') });
    } catch (err: unknown) {
      setMessage({ tone: 'danger', text: t('common.saveFailed', { error: apiErrorMessage(err) }) });
    } finally {
      setSaving(false);
    }
  };

  const renderDynamicField = (key: string, field: FieldDefinition) => {
    const value = formData[key] ?? field.default ?? '';
    if (field.type === 'boolean') {
      return (
        <label className="qc-inline-check">
          <input type="checkbox" checked={Boolean(value)} onChange={event => setFormData({ ...formData, [key]: event.target.checked })} />
          {t('plugins.toggle')}
        </label>
      );
    }
    if (field.type === 'integer' || field.type === 'number') {
      return <input type="number" className="neu-input" value={String(value)} onChange={event => setFormData({ ...formData, [key]: Number(event.target.value) })} />;
    }
    if (field.type === 'array') {
      return (
        <textarea
          className="neu-input qc-textarea"
          value={Array.isArray(value) ? value.join(', ') : String(value)}
          placeholder={t('plugins.arrayPlaceholder')}
          onChange={event => setFormData({ ...formData, [key]: event.target.value.split(',').map(item => item.trim()).filter(Boolean) })}
        />
      );
    }
    return <input type="text" className="neu-input" value={String(value)} onChange={event => setFormData({ ...formData, [key]: event.target.value })} />;
  };

  return (
    <div className="qc-page">
      <PageHeader
        icon={<Settings size={24} />}
        title={t('plugins.title')}
        subtitle={t('plugins.subtitle')}
      />
      {message && <FeedbackBanner tone={message.tone}>{message.text}</FeedbackBanner>}

      {loading ? (
        <EmptyState>{t('plugins.loading')}</EmptyState>
      ) : plugins.length === 0 ? (
        <EmptyState>{t('plugins.empty')}</EmptyState>
      ) : (
        <div className="qc-card-grid">
          {plugins.map(plugin => (
            <article key={plugin.id} className="neu-card qc-resource-card">
              <div className="qc-resource-card__head">
                <h3>
                  {plugin.load_failed ? <AlertCircle className="qc-danger" size={20} /> : <Activity className={plugin.enabled ? 'qc-success' : 'qc-muted'} size={20} />}
                  {plugin.name}
                </h3>
                <StatusBadge tone={plugin.load_failed ? 'danger' : plugin.enabled ? 'success' : 'info'}>v{plugin.version}</StatusBadge>
              </div>
              <p className="qc-muted">{plugin.description}</p>
              <div className="qc-resource-card__actions">
                <button className={`neu-btn qc-text-btn ${plugin.enabled ? 'qc-danger' : 'qc-success'}`} onClick={() => togglePlugin(plugin.id, plugin.enabled)} disabled={plugin.load_failed}>
                  <Power size={16} /> {plugin.enabled ? t('plugins.disable') : t('plugins.enable')}
                </button>
                {plugin.has_config && !plugin.load_failed && (
                  <button className="neu-btn qc-text-btn" onClick={() => openConfig(plugin)}>
                    <Settings size={16} /> {t('plugins.configure')}
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>
      )}

      {activePlugin && configSchema && (
        <Modal
          title={t('plugins.configTitle', { name: activePlugin.name })}
          onClose={() => setActivePlugin(null)}
          footer={(
            <button className="neu-btn qc-btn-primary" onClick={saveConfig} disabled={saving}>
              <Save size={18} /> {saving ? t('common.saving') : t('plugins.saveReload')}
            </button>
          )}
        >
          <div className="qc-form">
            {Object.entries(configSchema.properties || {}).map(([key, field]) => (
              <FormField key={key} label={field.title || key} hint={field.description}>
                {renderDynamicField(key, field)}
              </FormField>
            ))}
          </div>
        </Modal>
      )}
    </div>
  );
};

export default PluginsPage;
