import React, { useEffect, useMemo, useState } from 'react';
import { KeyRound, RefreshCw, Save, TestTube2 } from 'lucide-react';
import { FeedbackBanner, PageHeader } from '../components/ui';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { cachedRequest, cacheTtl, invalidateCachePrefix } from '../services/apiCache';
import { updateFallbackRows } from './modelConfigFallbacks';
import { useI18n } from '../i18n';

type Provider = {
  id: string;
  name: string;
  base_url: string;
  api_key_masked: string;
  has_api_key: boolean;
  description: string | null;
  last_models: string[];
};

type Scene = {
  id: string;
  name: string;
  description: string | null;
  is_builtin: boolean;
};

type Binding = {
  scene_id: string;
  provider_id: string;
  model_name: string;
  scene_name?: string;
  provider_name?: string;
};

type FallbackBinding = Binding & {
  priority: number;
  enabled: boolean;
};

type ModelGroup = {
  id: string;
  name: string;
  description: string | null;
  is_default: boolean;
  bindings: Binding[];
  fallbacks?: FallbackBinding[];
};

type ProviderPreset = {
  id: string;
  labelKey: string;
  name: string;
  base_url: string;
  description: string;
};

const providerPresets: ProviderPreset[] = [
  {
    id: 'google',
    labelKey: 'models.providerPreset.google',
    name: 'google',
    base_url: 'https://generativelanguage.googleapis.com/v1beta',
    description: 'Google Gemini API',
  },
  {
    id: 'openai',
    labelKey: 'models.providerPreset.openai',
    name: 'openai',
    base_url: 'https://api.openai.com/v1',
    description: 'OpenAI compatible API',
  },
  {
    id: 'anthropic',
    labelKey: 'models.providerPreset.anthropic',
    name: 'anthropic',
    base_url: 'https://api.anthropic.com/v1',
    description: 'Anthropic API',
  },
  {
    id: 'deepseek',
    labelKey: 'models.providerPreset.deepseek',
    name: 'deepseek',
    base_url: 'https://api.deepseek.com/v1',
    description: 'DeepSeek compatible API',
  },
  {
    id: 'openrouter',
    labelKey: 'models.providerPreset.openrouter',
    name: 'openrouter',
    base_url: 'https://openrouter.ai/api/v1',
    description: 'OpenRouter compatible API',
  },
  {
    id: 'qwen',
    labelKey: 'models.providerPreset.qwen',
    name: 'alibaba-cloud',
    base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    description: 'Alibaba Cloud DashScope compatible API',
  },
  {
    id: 'custom',
    labelKey: 'models.providerPreset.custom',
    name: 'custom-provider',
    base_url: 'https://example.com/v1',
    description: 'Custom OpenAI-compatible provider',
  },
];

const firstPreset = providerPresets[0];
const providerFromPreset = (preset: ProviderPreset) => ({
  name: preset.name,
  base_url: preset.base_url,
  description: preset.description,
});

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? value : [];
}

const ModelConfigPage = () => {
  const { t } = useI18n();
  const [tab, setTab] = useState<'providers' | 'keys' | 'scenes' | 'groups'>('providers');
  const [providers, setProviders] = useState<Provider[]>([]);
  const [scenes, setScenes] = useState<Scene[]>([]);
  const [groups, setGroups] = useState<ModelGroup[]>([]);
  const [providerPresetId, setProviderPresetId] = useState(firstPreset.id);
  const [providerForm, setProviderForm] = useState(providerFromPreset(firstPreset));
  const [keyPresetId, setKeyPresetId] = useState(firstPreset.id);
  const [keyProviderForm, setKeyProviderForm] = useState({ ...providerFromPreset(firstPreset), api_key: '' });
  const [keyDrafts, setKeyDrafts] = useState<Record<string, string>>({});
  const [editingGroupId, setEditingGroupId] = useState<string | null>(null);
  const [groupForm, setGroupForm] = useState({
    name: 'Default Hybrid Group',
    description: t('models.defaultGroupDescription'),
    is_default: true,
  });
  const [bindings, setBindings] = useState<Record<string, Binding>>({});
  const [fallbacks, setFallbacks] = useState<Record<string, FallbackBinding[]>>({});
  const [message, setMessage] = useState<string | null>(null);

  const load = async (options: { forceRefresh?: boolean } = {}) => {
    const [providerRes, sceneRes, groupRes] = await Promise.all([
      cachedRequest<Provider[]>('models:providers', () => apiGet('/api/models/providers'), { ttlMs: cacheTtl.config, forceRefresh: options.forceRefresh }),
      cachedRequest<Scene[]>('models:scenes', () => apiGet('/api/models/scenes'), { ttlMs: cacheTtl.config, forceRefresh: options.forceRefresh }),
      cachedRequest<ModelGroup[]>('models:groups', () => apiGet('/api/models/groups'), { ttlMs: cacheTtl.config, forceRefresh: options.forceRefresh }),
    ]);
    setProviders(asArray<Provider>(providerRes));
    setScenes(asArray<Scene>(sceneRes));
    setGroups(asArray<ModelGroup>(groupRes));
  };

  useEffect(() => {
    load().catch(err => setMessage(apiErrorMessage(err)));
  }, []);

  const modelOptions = useMemo(() => {
    const rows = new Map<string, string[]>();
    providers.forEach(provider => rows.set(provider.id, provider.last_models || []));
    return rows;
  }, [providers]);

  const providerLabel = (provider: Provider) => {
    const preset = providerPresets.find(item => item.name === provider.name);
    return preset ? t(preset.labelKey) : provider.name;
  };

  const applyProviderPreset = (presetId: string) => {
    const preset = providerPresets.find(item => item.id === presetId) || firstPreset;
    setProviderPresetId(preset.id);
    setProviderForm(providerFromPreset(preset));
  };

  const applyKeyPreset = (presetId: string) => {
    const preset = providerPresets.find(item => item.id === presetId) || firstPreset;
    setKeyPresetId(preset.id);
    setKeyProviderForm({ ...providerFromPreset(preset), api_key: '' });
  };

  const saveProvider = async () => {
    setMessage(null);
    await apiClient.post('/api/models/providers', providerForm);
    invalidateCachePrefix('models:');
    setProviderForm(providerFromPreset(providerPresets.find(item => item.id === providerPresetId) || firstPreset));
    await load({ forceRefresh: true });
    setMessage(t('models.providerSaved'));
  };

  const saveNewKeyProvider = async () => {
    if (!keyProviderForm.api_key.trim()) {
      setMessage(t('models.keyRequired'));
      return;
    }
    setMessage(null);
    await apiClient.post('/api/models/providers', keyProviderForm);
    invalidateCachePrefix('models:');
    setKeyProviderForm({ ...providerFromPreset(providerPresets.find(item => item.id === keyPresetId) || firstPreset), api_key: '' });
    await load({ forceRefresh: true });
    setMessage(t('models.providerKeySaved'));
  };

  const saveProviderKey = async (provider: Provider) => {
    const apiKey = (keyDrafts[provider.id] || '').trim();
    if (!apiKey) {
      setMessage(t('models.enterApiKey'));
      return;
    }
    setMessage(null);
    await apiClient.put(`/api/models/providers/${provider.id}/key`, { api_key: apiKey });
    invalidateCachePrefix('models:');
    setKeyDrafts(current => ({ ...current, [provider.id]: '' }));
    await load({ forceRefresh: true });
    setMessage(t('models.keySaved', { name: provider.name }));
  };

  const testProvider = async (provider: Provider) => {
    setMessage(null);
    const res = await apiClient.post(`/api/models/providers/${provider.id}/test`);
    invalidateCachePrefix('models:');
    await load({ forceRefresh: true });
    setMessage(t('models.testComplete', { name: provider.name, count: res.data.data.count }));
  };

  const updateBinding = (scene: Scene, patch: Partial<Binding>) => {
    setBindings(current => {
      const next = {
        scene_id: scene.id,
        provider_id: providers[0]?.id || '',
        model_name: '',
        ...(current[scene.id] || {}),
        ...patch,
      };
      if (patch.provider_id) {
        const models = modelOptions.get(patch.provider_id) || [];
        next.model_name = models.includes(next.model_name) ? next.model_name : '';
      }
      return { ...current, [scene.id]: next };
    });
  };

  const updateFallback = (scene: Scene, priority: number, patch: Partial<FallbackBinding>) => {
    setFallbacks(current => {
      const rows = current[scene.id] || [];
      const nextRows = updateFallbackRows(rows, {
        sceneId: scene.id,
        defaultProviderId: providers[0]?.id || '',
        modelOptions,
        priority,
        patch,
      });
      return { ...current, [scene.id]: nextRows };
    });
  };

  const clearFallback = (scene: Scene, priority: number) => {
    setFallbacks(current => ({
      ...current,
      [scene.id]: (current[scene.id] || []).filter(item => item.priority !== priority),
    }));
  };

  const editGroup = (group: ModelGroup) => {
    setEditingGroupId(group.id);
    setGroupForm({
      name: group.name,
      description: group.description || '',
      is_default: group.is_default,
    });
    const nextBindings: Record<string, Binding> = {};
    group.bindings.forEach(binding => {
      nextBindings[binding.scene_id] = {
        scene_id: binding.scene_id,
        provider_id: binding.provider_id,
        model_name: binding.model_name,
      };
    });
    const nextFallbacks: Record<string, FallbackBinding[]> = {};
    (group.fallbacks || []).forEach(fallback => {
      const row = {
        scene_id: fallback.scene_id,
        provider_id: fallback.provider_id,
        model_name: fallback.model_name,
        priority: fallback.priority,
        enabled: fallback.enabled,
      };
      nextFallbacks[fallback.scene_id] = [...(nextFallbacks[fallback.scene_id] || []), row];
    });
    setBindings(nextBindings);
    setFallbacks(nextFallbacks);
    setMessage(t('models.editingGroup', { name: group.name }));
  };

  const saveGroup = async () => {
    const rows = Object.values(bindings).filter(item => item.scene_id && item.provider_id && item.model_name.trim());
    const fallbackRows = Object.values(fallbacks)
      .flat()
      .filter(item => item.scene_id && item.provider_id && item.model_name.trim())
      .sort((a, b) => a.priority - b.priority);
    const payload = { ...groupForm, bindings: rows, fallbacks: fallbackRows };
    if (editingGroupId) {
      await apiClient.put(`/api/models/groups/${editingGroupId}`, payload);
    } else {
      await apiClient.post('/api/models/groups', payload);
    }
    invalidateCachePrefix('models:');
    setEditingGroupId(null);
    setBindings({});
    setFallbacks({});
    await load({ forceRefresh: true });
    setMessage(t('models.groupSaved'));
  };

  return (
    <div className="qc-page">
      <PageHeader
        icon={<KeyRound size={24} />}
        title={t('models.title')}
        subtitle={t('models.subtitle')}
        actions={<button className="neu-btn" onClick={() => load({ forceRefresh: true })}><RefreshCw size={16} /> {t('common.refresh')}</button>}
      />

      <div className="neu-card qc-tabs">
        <button className={`neu-btn ${tab === 'providers' ? 'active' : ''}`} onClick={() => setTab('providers')}>{t('models.providers')}</button>
        <button className={`neu-btn ${tab === 'keys' ? 'active' : ''}`} onClick={() => setTab('keys')}>{t('models.keys')}</button>
        <button className={`neu-btn ${tab === 'scenes' ? 'active' : ''}`} onClick={() => setTab('scenes')}>{t('models.scenes')}</button>
        <button className={`neu-btn ${tab === 'groups' ? 'active' : ''}`} onClick={() => setTab('groups')}>{t('models.groups')}</button>
      </div>

      {message && <FeedbackBanner>{message}</FeedbackBanner>}

      {tab === 'providers' && (
        <section className="neu-card qc-model-section">
          <div className="qc-section-head">
            <h3>{t('models.providers')}</h3>
            <span className="qc-muted">{t('models.providerHelp')}</span>
          </div>
          <div className="qc-config-row qc-config-row--provider">
            <select className="neu-input" value={providerPresetId} onChange={event => applyProviderPreset(event.target.value)}>
              {providerPresets.map(preset => <option key={preset.id} value={preset.id}>{t(preset.labelKey)}</option>)}
            </select>
            <input className="neu-input" placeholder={t('models.providerName')} value={providerForm.name} onChange={event => setProviderForm({ ...providerForm, name: event.target.value })} />
            <input className="neu-input" placeholder={t('models.baseUrl')} value={providerForm.base_url} onChange={event => setProviderForm({ ...providerForm, base_url: event.target.value })} />
            <button className="neu-btn qc-btn-primary" onClick={saveProvider}><Save size={16} /> {t('models.saveProvider')}</button>
          </div>
          <input className="neu-input qc-field" placeholder={t('models.description')} value={providerForm.description} onChange={event => setProviderForm({ ...providerForm, description: event.target.value })} />

          <div className="qc-model-grid">
            {providers.map(provider => (
              <div key={provider.id} className="neu-card-inset qc-model-card">
                <div>
                  <strong>{providerLabel(provider)}</strong>
                  <div className="qc-muted">{provider.name} · {provider.base_url}</div>
                </div>
                <div className="qc-muted">key: {provider.api_key_masked || (provider.has_api_key ? t('models.configured') : t('models.missing'))}</div>
                <div className="qc-muted">{provider.last_models?.slice(0, 5).join(', ') || t('models.noModels')}</div>
                <button className="neu-btn qc-text-btn" disabled={!provider.has_api_key} onClick={() => testProvider(provider)}>
                  <TestTube2 size={16} /> {t('models.fetchModels')}
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {tab === 'keys' && (
        <section className="neu-card qc-model-section">
          <div className="qc-section-head">
            <h3>{t('models.keys')}</h3>
            <span className="qc-muted">{t('models.keysHelp')}</span>
          </div>

          <div className="neu-card-inset qc-key-create">
            <select className="neu-input" value={keyPresetId} onChange={event => applyKeyPreset(event.target.value)}>
              {providerPresets.map(preset => <option key={preset.id} value={preset.id}>{t(preset.labelKey)}</option>)}
            </select>
            <input className="neu-input" placeholder={t('models.providerName')} value={keyProviderForm.name} onChange={event => setKeyProviderForm({ ...keyProviderForm, name: event.target.value })} />
            <input className="neu-input" placeholder={t('models.baseUrl')} value={keyProviderForm.base_url} onChange={event => setKeyProviderForm({ ...keyProviderForm, base_url: event.target.value })} />
            <input className="neu-input" type="password" placeholder={t('models.apiKey')} value={keyProviderForm.api_key} onChange={event => setKeyProviderForm({ ...keyProviderForm, api_key: event.target.value })} />
            <button className="neu-btn qc-btn-primary" onClick={saveNewKeyProvider}><Save size={16} /> {t('models.addProviderKey')}</button>
          </div>

          <div className="qc-model-grid">
            {providers.map(provider => (
              <div key={provider.id} className="neu-card-inset qc-model-card">
                <div>
                  <strong>{providerLabel(provider)}</strong>
                  <div className="qc-muted">{provider.base_url}</div>
                </div>
                <div className="qc-muted">{t('models.currentKey')}: {provider.api_key_masked || t('models.missing')}</div>
                <input
                  className="neu-input"
                  type="password"
                  placeholder={t('models.newKeyPlaceholder')}
                  value={keyDrafts[provider.id] || ''}
                  onChange={event => setKeyDrafts(current => ({ ...current, [provider.id]: event.target.value }))}
                />
                <div className="qc-action-group">
                  <button className="neu-btn qc-text-btn" onClick={() => saveProviderKey(provider)}><Save size={16} /> {t('models.saveKey')}</button>
                  <button className="neu-btn qc-text-btn" disabled={!provider.has_api_key} onClick={() => testProvider(provider)}>
                    <TestTube2 size={16} /> {t('models.testAndFetch')}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {tab === 'scenes' && (
        <section className="neu-card qc-model-section">
          <div className="qc-section-head">
            <h3>{t('models.scenes')}</h3>
            <span className="qc-muted">{t('models.scenesHelp')}</span>
          </div>
          <div className="qc-model-grid">
            {scenes.map(scene => (
              <div key={scene.id} className="neu-card-inset qc-model-card">
                <strong>{scene.name}</strong>
                <div className="qc-muted">{scene.description}</div>
                <span className="neu-tag">{scene.is_builtin ? t('models.builtin') : t('models.custom')}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {tab === 'groups' && (
        <section className="neu-card qc-model-section">
          <div className="qc-section-head">
            <h3>{t('models.groups')}</h3>
            <span className="qc-muted">{t('models.groupsHelp')}</span>
          </div>
          <div className="qc-config-row">
            <input className="neu-input" value={groupForm.name} onChange={event => setGroupForm({ ...groupForm, name: event.target.value })} />
            <input className="neu-input" value={groupForm.description} onChange={event => setGroupForm({ ...groupForm, description: event.target.value })} />
            <label className="qc-inline-check">
              <input type="checkbox" checked={groupForm.is_default} onChange={event => setGroupForm({ ...groupForm, is_default: event.target.checked })} />
              {t('models.setDefault')}
            </label>
          </div>
          <div className="qc-model-bindings">
            {scenes.map(scene => {
              const binding = bindings[scene.id] || { scene_id: scene.id, provider_id: providers[0]?.id || '', model_name: '' };
              const providerModels = modelOptions.get(binding.provider_id) || [];
              const options = binding.model_name && !providerModels.includes(binding.model_name)
                ? [binding.model_name, ...providerModels]
                : providerModels;
              const sceneFallbacks = fallbacks[scene.id] || [];
              const fallbackSlots = [1, 2];
              return (
                <div key={scene.id} className="neu-card-inset qc-model-binding-row">
                  <div>
                    <strong>{scene.name}</strong>
                    <div className="qc-muted">{scene.description}</div>
                  </div>
                  <select className="neu-input" value={binding.provider_id} onChange={event => updateBinding(scene, { provider_id: event.target.value })}>
                    {providers.map(provider => <option key={provider.id} value={provider.id}>{providerLabel(provider)}</option>)}
                  </select>
                  <select
                    className="neu-input"
                    value={binding.model_name}
                    disabled={!options.length}
                    onChange={event => updateBinding(scene, { model_name: event.target.value })}
                  >
                    <option value="">{options.length ? t('common.selectModel') : t('common.fetchModelsFirst')}</option>
                    {options.map(model => <option key={model} value={model}>{model}</option>)}
                  </select>
                  <div className="qc-model-fallbacks">
                    {fallbackSlots.map(priority => {
                      const fallback = sceneFallbacks.find(item => item.priority === priority) || {
                        scene_id: scene.id,
                        provider_id: providers[0]?.id || '',
                        model_name: '',
                        priority,
                        enabled: true,
                      };
                      const fallbackModels = modelOptions.get(fallback.provider_id) || [];
                      const fallbackOptions = fallback.model_name && !fallbackModels.includes(fallback.model_name)
                        ? [fallback.model_name, ...fallbackModels]
                        : fallbackModels;
                      const datalistId = `fallback-models-${scene.id}-${priority}`;
                      return (
                        <div key={`${scene.id}:${priority}`} className="qc-model-fallback-row">
                          <span className="qc-muted">Fallback {priority}</span>
                          <select className="neu-input" value={fallback.provider_id} onChange={event => updateFallback(scene, priority, { provider_id: event.target.value })}>
                            {providers.map(provider => <option key={provider.id} value={provider.id}>{providerLabel(provider)}</option>)}
                          </select>
                          <input
                            className="neu-input"
                            list={datalistId}
                            placeholder={t('models.fallbackPlaceholder')}
                            value={fallback.model_name}
                            onChange={event => updateFallback(scene, priority, { model_name: event.target.value })}
                          />
                          <datalist id={datalistId}>
                            {fallbackOptions.map(model => <option key={model} value={model} />)}
                          </datalist>
                          <button
                            className="neu-btn qc-text-btn"
                            type="button"
                            disabled={!binding.model_name}
                            onClick={() => updateFallback(scene, priority, { model_name: binding.model_name })}
                          >
                            {t('models.sameAsPrimary')}
                          </button>
                          <button className="neu-btn qc-text-btn" type="button" onClick={() => clearFallback(scene, priority)}>{t('models.clear')}</button>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
          <button className="neu-btn qc-btn-primary" onClick={saveGroup}><Save size={16} /> {t('models.saveGroup')}</button>
          <div className="qc-model-grid">
            {groups.map(group => (
              <div key={group.id} className="neu-card-inset qc-model-card">
                <strong>{group.name} {group.is_default ? `· ${t('common.default')}` : ''}</strong>
                <div className="qc-muted">{group.description}</div>
                <div className="qc-muted">{t('models.fallback')}: {(group.fallbacks || []).map(item => `${item.scene_name} #${item.priority}: ${item.provider_name}/${item.model_name}`).join(` ${t('models.route')} `) || t('common.none')}</div>
                <button className="neu-btn qc-text-btn" type="button" onClick={() => editGroup(group)}>{t('models.loadEdit')}</button>
                <div className="qc-muted">{group.bindings.map(item => `${item.scene_name}: ${item.provider_name}/${item.model_name}`).join(' · ') || t('models.noBindings')}</div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};

export default ModelConfigPage;
