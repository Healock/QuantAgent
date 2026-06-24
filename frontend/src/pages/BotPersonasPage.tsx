import { useEffect, useMemo, useState } from 'react';
import { Brain, Plus, Save, Trash2 } from 'lucide-react';
import { FeedbackBanner, PageHeader } from '../components/ui';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { useI18n } from '../i18n';

type PersonaPreset = {
  id: string;
  name: string;
  description: string;
  prompt: string;
};

type PersonaManifest = {
  base_persona: string;
  default: {
    preset_id: string;
    custom_text: string;
  };
  presets: PersonaPreset[];
};

const emptyManifest: PersonaManifest = {
  base_persona: '',
  default: { preset_id: 'pragmatic', custom_text: '' },
  presets: [],
};

function createPersonaDraft(name: string): PersonaPreset {
  return {
    id: `custom-${Date.now()}`,
    name,
    description: '',
    prompt: '',
  };
}

export default function BotPersonasPage() {
  const { t } = useI18n();
  const [manifest, setManifest] = useState<PersonaManifest>(emptyManifest);
  const [drafts, setDrafts] = useState<PersonaPreset[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);

  const selected = useMemo(
    () => drafts.find(item => item.id === selectedId) || drafts[0] || null,
    [drafts, selectedId],
  );

  const loadData = async () => {
    const data = await apiGet<PersonaManifest>('/api/bots/personas');
    setManifest(data);
    setDrafts(data.presets || []);
    setSelectedId(current => current || data.default?.preset_id || data.presets?.[0]?.id || '');
  };

  useEffect(() => {
    loadData().catch(error => setNotice({ tone: 'error', text: apiErrorMessage(error) }));
  }, []);

  const updateSelected = (patch: Partial<PersonaPreset>) => {
    if (!selected) return;
    setDrafts(current => current.map(item => (item.id === selected.id ? { ...item, ...patch } : item)));
    if (patch.id) {
      setSelectedId(patch.id);
    }
  };

  const addPersona = () => {
    const next = createPersonaDraft(t('personas.newPersona'));
    setDrafts(current => [...current, next]);
    setSelectedId(next.id);
  };

  const removeSelected = () => {
    if (!selected) return;
    setDrafts(current => current.filter(item => item.id !== selected.id));
    setSelectedId(current => {
      const remaining = drafts.filter(item => item.id !== selected.id);
      return current === selected.id ? remaining[0]?.id || '' : current;
    });
  };

  const saveLibrary = async () => {
    setSaving(true);
    setNotice(null);
    try {
      const response = await apiClient.put('/api/bots/personas', {
        presets: drafts.map(item => ({
          id: item.id.trim(),
          name: item.name.trim(),
          description: item.description.trim(),
          prompt: item.prompt.trim(),
        })).filter(item => item.id && item.name && item.prompt),
      });
      const next = response.data.data as PersonaManifest;
      setManifest(next);
      setDrafts(next.presets || []);
      setSelectedId(current => (next.presets || []).some(item => item.id === current) ? current : next.default?.preset_id || next.presets?.[0]?.id || '');
      setNotice({ tone: 'success', text: t('personas.saved') });
    } catch (error: any) {
      setNotice({ tone: 'error', text: apiErrorMessage(error) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="qc-page qc-persona-page">
      <PageHeader
        icon={<Brain size={24} />}
        title={t('personas.title')}
        subtitle={t('personas.subtitle')}
      />
      {notice && <FeedbackBanner tone={notice.tone}>{notice.text}</FeedbackBanner>}

      <section className="neu-card qc-base-persona-card">
        <div className="qc-section-head">
          <div>
            <h3>{t('personas.basePersona')}</h3>
            <span className="qc-muted">{t('personas.basePersonaHelp')}</span>
          </div>
          <span className="qc-status-pill qc-status-pill--info">{t('personas.boundaryTag')}</span>
        </div>
        <div className="qc-base-persona-text">{manifest.base_persona || t('personas.loadingContract')}</div>
      </section>

      <section className="qc-persona-editor-layout">
        <div className="neu-card qc-persona-list-card">
          <div className="qc-section-head">
            <h3>{t('personas.personaList')}</h3>
            <button type="button" className="neu-btn neu-btn-sm" onClick={addPersona}>
              <Plus size={16} /> {t('personas.add')}
            </button>
          </div>
          <div className="qc-model-list">
            {drafts.map(persona => (
              <button
                key={persona.id}
                type="button"
                className={`qc-persona-list-item ${selected?.id === persona.id ? 'active' : ''}`}
                onClick={() => setSelectedId(persona.id)}
              >
                <span>
                  <strong>{persona.name}</strong>
                  <small>{persona.id}</small>
                </span>
                {persona.description && <em>{persona.description}</em>}
              </button>
            ))}
            {drafts.length === 0 && <div className="qc-muted">{t('personas.empty')}</div>}
          </div>
        </div>

        <div className="neu-card qc-persona-form-card">
          <div className="qc-section-head">
            <div>
              <h3>{t('personas.prompt')}</h3>
              {selected && <span className="qc-muted">{selected.id}</span>}
            </div>
            {selected && (
              <button type="button" className="neu-btn neu-btn-sm qc-danger" onClick={removeSelected}>
                <Trash2 size={16} /> {t('personas.delete')}
              </button>
            )}
          </div>

          {selected ? (
            <div className="qc-form">
              <label>
                <span className="qc-label">{t('personas.personaId')}</span>
                <input
                  className="neu-input qc-field"
                  value={selected.id}
                  onChange={event => updateSelected({ id: event.target.value })}
                />
              </label>
              <label>
                <span className="qc-label">{t('personas.name')}</span>
                <input
                  className="neu-input qc-field"
                  value={selected.name}
                  onChange={event => updateSelected({ name: event.target.value })}
                />
              </label>
              <label>
                <span className="qc-label">{t('personas.description')}</span>
                <input
                  className="neu-input qc-field"
                  value={selected.description}
                  onChange={event => updateSelected({ description: event.target.value })}
                />
              </label>
              <label>
                <span className="qc-label">{t('personas.promptLabel')}</span>
                <textarea
                  className="neu-input qc-textarea"
                  value={selected.prompt}
                  onChange={event => updateSelected({ prompt: event.target.value })}
                />
              </label>
              <button type="button" className="neu-btn qc-btn-primary" onClick={saveLibrary} disabled={saving}>
                <Save size={16} /> {saving ? t('common.saving') : t('personas.saveLibrary')}
              </button>
            </div>
          ) : (
            <div className="qc-muted">{t('personas.selectOrAdd')}</div>
          )}
        </div>
      </section>
    </div>
  );
}
