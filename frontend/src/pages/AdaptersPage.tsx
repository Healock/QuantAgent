import { useEffect, useState } from 'react';
import { Activity, Key, Link, Plus, ShieldCheck, Trash2 } from 'lucide-react';
import { EmptyState, FeedbackBanner, FormField, Modal, PageHeader, StatusBadge } from '../components/ui';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { cachedRequest, cacheTtl, invalidateCache } from '../services/apiCache';
import { useI18n } from '../i18n';

type Adapter = {
  id: string;
  name: string;
  exchange_code: string;
  api_key: string;
  api_secret: string;
  has_passphrase: boolean;
  is_testnet: boolean;
  supports_perpetual: boolean;
  supports_isolated_margin: boolean;
  supports_protective_orders: boolean;
  tested_at?: string | null;
  testnet_verified_at?: string | null;
  eligible_for_live: boolean;
  verified_by_testnet_adapter_id?: string | null;
};

const emptyForm = { name: '', exchange_code: 'okx', api_key: '', api_secret: '', passphrase: '', is_testnet: true };

export default function AdaptersPage() {
  const { t } = useI18n();
  const [adapters, setAdapters] = useState<Adapter[]>([]);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: 'success' | 'danger' | 'warning'; text: string } | null>(null);
  const [formData, setFormData] = useState(emptyForm);
  const [testnetSelection, setTestnetSelection] = useState<Record<string, string>>({});

  const fetchAdapters = async (forceRefresh = false) => {
    try {
      const rows = await cachedRequest<Adapter[]>('adapters:list', () => apiGet('/api/adapters/'), { ttlMs: cacheTtl.staticList, forceRefresh });
      setAdapters(rows || []);
    } catch (err) {
      setMessage({ tone: 'danger', text: t('adapters.loadFailed', { error: apiErrorMessage(err) }) });
    }
  };

  useEffect(() => {
    fetchAdapters();
  }, []);

  const saveAdapter = async () => {
    try {
      await apiClient.post('/api/adapters/', formData);
      invalidateCache('adapters:list');
      setIsModalOpen(false);
      setFormData(emptyForm);
      await fetchAdapters(true);
      setMessage({ tone: 'success', text: t('adapters.saved') });
    } catch (err) {
      setMessage({ tone: 'danger', text: t('common.saveFailed', { error: apiErrorMessage(err) }) });
    }
  };

  const deleteAdapter = async (id: string) => {
    if (!window.confirm(t('adapters.deleteConfirm'))) return;
    try {
      await apiClient.delete(`/api/adapters/${id}`);
      invalidateCache('adapters:list');
      await fetchAdapters(true);
    } catch (err) {
      setMessage({ tone: 'danger', text: t('common.deleteFailed', { error: apiErrorMessage(err) }) });
    }
  };

  const testConnection = async (id: string) => {
    setBusyId(id);
    try {
      const response = await apiClient.post(`/api/adapters/${id}/test`);
      setMessage({ tone: 'success', text: response.data.message });
      invalidateCache('adapters:list');
      await fetchAdapters(true);
    } catch (err) {
      setMessage({ tone: 'danger', text: t('adapters.testFailed', { error: apiErrorMessage(err) }) });
    } finally {
      setBusyId(null);
    }
  };

  const recordTestnetCycle = async (adapter: Adapter) => {
    const testnetAdapterId = testnetSelection[adapter.id];
    if (adapter.is_testnet || !testnetAdapterId) {
      setMessage({ tone: 'warning', text: t('adapters.selectTestnetWarning') });
      return;
    }
    if (!window.confirm(t('adapters.verifyConfirm'))) return;
    setBusyId(adapter.id);
    try {
      const response = await apiClient.post(`/api/adapters/${adapter.id}/verify-testnet`, { testnet_adapter_id: testnetAdapterId, confirm_order_cycle_completed: true });
      setMessage({ tone: 'success', text: response.data.message });
      invalidateCache('adapters:list');
      await fetchAdapters(true);
    } catch (err) {
      setMessage({ tone: 'danger', text: t('adapters.verifyFailed', { error: apiErrorMessage(err) }) });
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="qc-page">
      <PageHeader
        icon={<Key size={24} />}
        title={t('adapters.title')}
        subtitle={t('adapters.subtitle')}
        actions={<button className="neu-btn qc-btn-primary" onClick={() => setIsModalOpen(true)}><Plus size={18} /> {t('adapters.create')}</button>}
      />
      {message && <FeedbackBanner tone={message.tone}>{message.text}</FeedbackBanner>}
      {adapters.length === 0 ? <EmptyState>{t('adapters.empty')}</EmptyState> : (
        <div className="qc-card-grid">
          {adapters.map(adapter => (
            <article key={adapter.id} className="neu-card qc-resource-card">
              <div className="qc-resource-card__head">
                <h3><ShieldCheck size={20} />{adapter.name}</h3>
                <StatusBadge tone={adapter.eligible_for_live ? 'success' : adapter.is_testnet ? 'warning' : 'info'}>
                  {adapter.eligible_for_live ? 'LIVE ELIGIBLE' : adapter.is_testnet ? 'TESTNET' : 'LOCKED'}
                </StatusBadge>
              </div>
              <div className="qc-resource-card__meta">
                <div>{adapter.exchange_code.toUpperCase()} / Key {adapter.api_key} / Secret {adapter.api_secret}</div>
                <div>{t('adapters.perpetual')} {adapter.supports_perpetual ? t('common.yes') : t('common.no')} / {t('adapters.isolated')} {adapter.supports_isolated_margin ? t('common.yes') : t('common.no')} / {t('adapters.protective')} {adapter.supports_protective_orders ? t('common.yes') : t('common.no')}</div>
                <div>{t('adapters.testnetVerification')}: {adapter.testnet_verified_at || t('adapters.pending')}</div>
              </div>
              <div className="qc-resource-card__actions qc-adapter-actions">
                <button className="neu-btn qc-text-btn" disabled={busyId === adapter.id} onClick={() => testConnection(adapter.id)}>
                  {busyId === adapter.id ? <Activity className="spin" size={16} /> : <Link size={16} />} {t('adapters.capabilityTest')}
                </button>
                {!adapter.is_testnet && (
                  <div className="qc-adapter-actions__testnet">
                    <select className="neu-input" value={testnetSelection[adapter.id] || ''} onChange={event => setTestnetSelection(current => ({ ...current, [adapter.id]: event.target.value }))}>
                      <option value="">{t('adapters.selectTestnet')}</option>
                      {adapters.filter(candidate => candidate.is_testnet && candidate.exchange_code === adapter.exchange_code).map(candidate => (
                        <option key={candidate.id} value={candidate.id}>{candidate.name}</option>
                      ))}
                    </select>
                    <button className="neu-btn qc-text-btn" disabled={busyId === adapter.id} onClick={() => recordTestnetCycle(adapter)}>{t('adapters.recordTestnet')}</button>
                  </div>
                )}
                <button className="neu-btn qc-text-btn qc-danger qc-adapter-actions__danger" aria-label={t('adapters.deleteNamed', { name: adapter.name })} onClick={() => deleteAdapter(adapter.id)}><Trash2 size={16} /> {t('common.delete')}</button>
              </div>
            </article>
          ))}
        </div>
      )}
      {isModalOpen && (
        <Modal title={t('adapters.modalTitle')} subtitle={t('adapters.modalSubtitle')} onClose={() => setIsModalOpen(false)} footer={<button className="neu-btn qc-btn-primary" onClick={saveAdapter}>{t('adapters.saveEncrypted')}</button>}>
          <div className="qc-form">
            <FormField label={t('adapters.alias')}><input className="neu-input" value={formData.name} onChange={event => setFormData({ ...formData, name: event.target.value })} /></FormField>
            <FormField label={t('adapters.exchange')}>
              <select className="neu-input" value={formData.exchange_code} onChange={event => setFormData({ ...formData, exchange_code: event.target.value })}>
                <option value="okx">OKX</option><option value="gateio">Gate.io</option><option value="binance">Binance</option><option value="bybit">Bybit</option>
              </select>
            </FormField>
            <FormField label="API Key"><input type="password" className="neu-input" value={formData.api_key} onChange={event => setFormData({ ...formData, api_key: event.target.value })} /></FormField>
            <FormField label="API Secret"><input type="password" className="neu-input" value={formData.api_secret} onChange={event => setFormData({ ...formData, api_secret: event.target.value })} /></FormField>
            <FormField label={t('adapters.passphraseOptional')}><input type="password" className="neu-input" value={formData.passphrase} onChange={event => setFormData({ ...formData, passphrase: event.target.value })} /></FormField>
            <label className="qc-inline-check qc-warning"><input type="checkbox" checked={formData.is_testnet} onChange={event => setFormData({ ...formData, is_testnet: event.target.checked })} />{t('adapters.isTestnet')}</label>
          </div>
        </Modal>
      )}
    </div>
  );
}
