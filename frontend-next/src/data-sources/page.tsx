import { useId, useRef, useState, type FormEvent } from 'react';
import { Button } from '@heroui/button';
import { ModalBody, ModalFooter } from '@heroui/modal';
import { Switch } from '@heroui/switch';
import DisplayCard from '../napcat/components/display_card/container';
import { ConfigInput, ConfigSelect } from '../napcat/components/network_edit/fields';
import ConfigModal from '../napcat/network_form_modal';
import { useResource } from '../useResource';
import { PageHeading, QueryFeedback } from '../workspace';
import { loadOptions, loadSources, saveSource, type DataSource } from './api';

const pairPattern = /^[A-Za-z0-9]{1,12}[_/][A-Za-z0-9]{1,12}$/;
const mainExchanges = ['okx', 'gate', 'bybit', 'kucoin', 'binance', 'kraken', 'coinbase'];

function SourceForm({ source, close, saved }: { source?: DataSource; close: () => void; saved: () => void }) {
  const formId = useId();
  const options = useResource('source-options', loadOptions);
  const [name, setName] = useState(source?.name ?? '');
  const [provider, setProvider] = useState(source?.provider ?? 'ccxt');
  const [exchange, setExchange] = useState(source?.exchange ?? '');
  const [scenario, setScenario] = useState(source?.mock_scenario ?? 'clean_macd_long');
  const [symbol, setSymbol] = useState(source?.config?.symbol?.replace('_', '/') ?? '');
  const [seed, setSeed] = useState(String(source?.seed ?? ''));
  const [enabled, setEnabled] = useState(source?.enabled ?? true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submitting = useRef(false);
  const locked = !!source?.is_default;
  const scenarios = options.data?.mock_scenarios ?? [];
  const exchanges = options.data?.exchanges ?? [];
  const ready = locked || (!options.error && (provider === 'ccxt'
    ? exchanges.includes(exchange) : scenarios.some(item => item.id === scenario)));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim() || !ready || submitting.current) return;
    if (!locked && provider === 'mock') {
      if (symbol.trim() && !pairPattern.test(symbol.trim())) { setError('请填写有效的交易对，例如 ETH/USDT。'); return; }
      if (seed.trim() && (!/^-?\d+$/.test(seed.trim()) || Number(seed) < -2147483648 || Number(seed) > 2147483647)) {
        setError('种子必须是 32 位整数。'); return;
      }
    }
    submitting.current = true;
    setBusy(true); setError('');
    try {
      const config = { ...source?.config };
      if (!locked && provider === 'mock') {
        if (symbol.trim()) config.symbol = symbol.trim().toUpperCase().replace('/', '_');
        else delete config.symbol;
      }
      await saveSource(source?.id, { name: name.trim(), provider, enabled,
        exchange: provider === 'ccxt' ? exchange : null, mock_scenario: provider === 'mock' ? scenario : null,
        seed: locked ? source?.seed ?? null : provider === 'mock' && seed.trim() ? Number(seed) : null, config });
      saved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '保存失败。');
    } finally {
      submitting.current = false; setBusy(false);
    }
  }

  return <ConfigModal title={source ? '编辑行情源' : '添加行情源'} onClose={close} busy={busy}>
    <ModalBody><form id={formId} className="grid gap-4" onSubmit={submit}>
      <ConfigInput label="名称" value={name} onValueChange={setName} isRequired isDisabled={busy} maxLength={120} />
      {locked ? <p className="qa-muted">默认行情源在此页只允许修改名称。</p> : <>
        <ConfigSelect label="类型" value={provider} onValueChange={key => setProvider(key === 'mock' ? 'mock' : 'ccxt')}
          isDisabled={busy} disallowEmptySelection options={[{ key: 'ccxt', label: 'CCXT' }, { key: 'mock', label: 'Mock' }]} />
        <QueryFeedback {...options} />
        {provider === 'ccxt' ? <ConfigSelect label="交易所" value={exchange} onValueChange={setExchange} isRequired
          isDisabled={busy || !exchanges.length} options={[...mainExchanges.filter(key => exchanges.includes(key)), ...exchanges.filter(key => !mainExchanges.includes(key))]
            .map(key => ({ key, label: key.toUpperCase() }))} /> : <>
          <ConfigSelect label="Mock 场景" value={scenario} onValueChange={setScenario} isRequired isDisabled={busy || !scenarios.length}
            options={scenarios.map(item => ({ key: item.id, label: item.label }))} />
          <ConfigInput label="交易对（选填）" placeholder="例如 ETH/USDT" value={symbol} onValueChange={setSymbol} maxLength={25} isDisabled={busy} />
          <ConfigInput label="种子（选填）" placeholder="默认 42" value={seed} onValueChange={setSeed} maxLength={11} isDisabled={busy} />
        </>}
        <Switch isSelected={enabled} onValueChange={setEnabled} isDisabled={busy}>启用</Switch>
      </>}
      {error && <p className="nw-error" role="alert">{error}</p>}
    </form></ModalBody>
    <ModalFooter>
      <Button data-nw-ui variant="light" isDisabled={busy} onPress={close}>取消</Button>
      <Button data-nw-ui type="submit" color="primary" form={formId} isLoading={busy} isDisabled={busy || !ready || !name.trim()}>保存</Button>
    </ModalFooter>
  </ConfigModal>;
}

export default function DataSourcesPage() {
  const query = useResource('sources', loadSources);
  const [editing, setEditing] = useState<DataSource | 'new' | null>(null);
  const [message, setMessage] = useState('');
  return <>
    <PageHeading label="WORKSPACE / MARKET DATA" title="行情源">配置研究和回测可选的行情数据，无需交易所密钥。</PageHeading>
    <DisplayCard title="行情源列表" enableSwitch={<Button data-nw-ui color="primary" size="sm" onPress={() => setEditing('new')}>添加行情源</Button>}>
      <QueryFeedback {...query} />
      {message && <p role="status" className="qa-muted">{message}</p>}
      {query.data?.length === 0 && <p className="qa-muted">暂无行情源。</p>}
      <ul className="qa-g-list">{query.data?.map(source => <li key={source.id}>
        <div className="break-words"><strong>{source.name}</strong><p className="qa-muted">
          {source.provider === 'mock' ? `Mock · ${source.mock_scenario ?? '默认场景'}` : `CCXT · ${source.exchange?.toUpperCase()}`}
          {source.is_default && ' · 默认'} · {source.enabled ? '已启用' : '已停用'}</p></div>
        <Button data-nw-ui size="sm" variant="light" aria-label={`编辑 ${source.name}`} onPress={() => setEditing(source)}>编辑</Button>
      </li>)}</ul>
    </DisplayCard>
    {editing && <SourceForm source={editing === 'new' ? undefined : editing} close={() => setEditing(null)}
      saved={() => { setEditing(null); setMessage('行情源已保存。'); query.reload(); }} />}
  </>;
}
