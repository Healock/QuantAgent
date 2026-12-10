import { useDisplayTime } from '../system/display-time';
import { useId, useRef, useState, type FormEvent } from 'react';
import { Button } from '@heroui/button';
import { ModalBody, ModalFooter } from '@heroui/modal';
import { Link, useParams } from 'react-router-dom';
import { PageHeading, QueryFeedback } from '../workspace';
import { groupRuntimePath } from '../groups/api';
import { readPlatform } from '../groups/platform';
import DisplayCard from '../napcat/components/display_card/container';
import { ConfigSelect } from '../napcat/components/network_edit/fields';
import ConfigModal from '../napcat/network_form_modal';
import { useResource } from '../useResource';
import { activateVersion, executionsPath, loadBacktests, loadExecutions, loadSources, loadStrategy, runBacktest, type Backtest, type Strategy } from './api';

const statusLabels: Record<string, string> = { PASSED: '通过', FAILED: '未通过', INSUFFICIENT_DATA: '数据不足', ERROR: '运行失败' };
const percent = (value: number | null | undefined, scale = 100) => value == null ? '—' : `${(value * scale).toFixed(2)}%`;
const versionLabel = (strategy: Strategy, id: string | null) => {
  const version = strategy.versions.find(item => item.id === id);
  if (!version) return '未知版本';
  return `版本 ${version.version}${version.id === strategy.current_version_id ? (strategy.is_active ? ' · 当前启用' : ' · 当前版本') : ' · 非当前版本'}`;
};

function TradeDetails({ strategyId, runId, onClose }: { strategyId: string; runId: string; onClose: () => void }) {
  const timestamp = useDisplayTime();
  const query = useResource(executionsPath(strategyId, runId), loadExecutions);
  const exits = query.data?.signals.filter(signal => signal.phase === 'EXIT');
  const entries = new Map(query.data?.signals.filter(signal => signal.phase === 'ENTRY').map(signal => [signal.trade_id, signal]));
  return <ConfigModal title="回测成交明细" onClose={onClose} busy={false} size="xl">
    <ModalBody>
      <QueryFeedback {...query} />
      {exits?.length === 0 && <p className="qa-muted">没有已平仓的回测成交。</p>}
      {!!exits?.length && <div className="overflow-x-auto pb-2"><table className="w-full whitespace-nowrap text-left text-sm">
        <thead><tr>{['方向', '开仓时间', '开仓价', '平仓时间', '平仓价', '净收益率'].map(label => <th className="p-2" key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{exits.map(exit => <tr className="border-t border-[var(--mauve-6)]" key={exit.trade_id}>
          <td className="p-2">{exit.direction === 'LONG' ? '多' : exit.direction === 'SHORT' ? '空' : exit.direction}</td>
          <td className="p-2">{timestamp(entries.get(exit.trade_id)?.time ?? null)}</td><td className="p-2">{entries.get(exit.trade_id)?.price ?? '—'}</td>
          <td className="p-2">{timestamp(exit.time)}</td><td className="p-2">{exit.price}</td><td className="p-2">{percent(exit.pnl_percent, 1)}</td>
        </tr>)}</tbody>
      </table></div>}
    </ModalBody>
    <ModalFooter><Button variant="light" onPress={onClose}>关闭</Button></ModalFooter>
  </ConfigModal>;
}

function StrategyBacktests({ strategyId, strategy, activation, reload }: {
  strategyId: string; strategy: Strategy; activation: boolean; reload: () => void;
}) {
  const timestamp = useDisplayTime();
  const sources = useResource('sources', loadSources);
  const history = useResource(strategyId, loadBacktests);
  const formId = useId();
  const [versionId, setVersionId] = useState('');
  const [sourceId, setSourceId] = useState('');
  const [result, setResult] = useState<Backtest>();
  const [details, setDetails] = useState<string>();
  const [pendingActivation, setPendingActivation] = useState<Backtest>();
  const [activating, setActivating] = useState(false);
  const [activationError, setActivationError] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const activeSources = sources.data?.filter(source => source.enabled)
    .sort((a, b) => Number(b.provider === 'mock') - Number(a.provider === 'mock')) ?? [];
  const source = activeSources.find(item => item.id === sourceId);
  const version = strategy.versions.find(item => item.id === versionId);
  const invalidVersion = !!version?.validation_errors.length;
  const runs = result ? [result, ...(history.data?.filter(run => run.id !== result.id) ?? [])].slice(0, 10) : history.data;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!source || !version || invalidVersion || sources.error || submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError('');
    try {
      setResult(await runBacktest(strategyId, version.id, source));
      history.reload();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '回测请求失败');
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  async function confirmActivation() {
    if (!pendingActivation?.strategy_version_id || !activation || activating) return;
    setActivating(true);
    setActivationError('');
    try {
      await activateVersion(strategyId, pendingActivation.strategy_version_id, pendingActivation.id);
      setPendingActivation(undefined);
      reload();
    } catch (failure) {
      setActivationError(failure instanceof Error ? failure.message : '启用失败。');
    } finally {
      setActivating(false);
    }
  }

  return <div className="space-y-4">
    <DisplayCard title="运行回测" action={
      <Button type="submit" form={formId} color="primary" isLoading={busy} isDisabled={busy || !version || !source || invalidVersion || !!sources.error}>运行回测</Button>
    }>
      <QueryFeedback {...sources} />
      {sources.data && !activeSources.length && <p className="qa-muted">没有可用的行情数据源。</p>}
      {!strategy.versions.length && <p className="qa-muted">还没有可回测的策略版本。</p>}
      <form id={formId} className="space-y-3" onSubmit={submit}>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <ConfigSelect label="策略版本" value={versionId} onValueChange={setVersionId} disallowEmptySelection
            isDisabled={busy || !strategy.versions.length}
            options={strategy.versions.map(item => ({ key: item.id, label: versionLabel(strategy, item.id) }))} />
          <ConfigSelect label="行情数据源" value={sourceId} onValueChange={setSourceId} disallowEmptySelection
            isDisabled={busy || !activeSources.length || !!sources.error}
            options={activeSources.map(item => ({ key: item.id, label: item.provider === 'mock' ? `模拟 · ${item.name}` : item.name }))} />
        </div>
        {!!version && !!Object.keys(version.factor_dependencies ?? {}).length && <ul className="qa-g-list" aria-label="策略因子依赖">
          {Object.entries(version.factor_dependencies ?? {}).map(([alias, dependency]) => <li key={alias}>
            <Link className="qa-link" to={'/factors/' + encodeURIComponent(dependency.factor_id)}>{alias} · 版本 {dependency.version}</Link>
            {dependency.parameters && <span>{Object.entries(dependency.parameters).map(([name, value]) => name + ' = ' + String(value)).join(' · ')}</span>}
          </li>)}
        </ul>}
        {invalidVersion && <p className="nw-error" role="alert">此版本未通过策略校验，不能回测。</p>}
        {error && <p className="nw-error" role="alert">{error}</p>}
        {busy && <p role="status">正在回测…</p>}
      </form>
    </DisplayCard>
    <DisplayCard title="最近回测" enableSwitch={<Button size="sm" variant="light" onPress={history.reload}>刷新记录</Button>}>
      <QueryFeedback {...history} />
      {runs?.length === 0 && <p className="qa-muted py-2">暂无回测记录。</p>}
      {runs?.map(run => <div key={run.id} className="border-b border-[var(--mauve-6)] py-3 last:border-b-0">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="font-semibold">{versionLabel(strategy, run.strategy_version_id)} · {statusLabels[run.status] ?? run.status}</p>
          <p className="qa-muted text-xs">{timestamp(run.created_at)}</p>
        </div>
        <p className="qa-muted mt-1">{[run.dataset.provider === 'mock' ? '模拟行情' : null, run.dataset.data_source_name, run.dataset.symbol, run.dataset.timeframe].filter(Boolean).join(' · ')}</p>
        {(run.status === 'PASSED' || run.status === 'FAILED') && <dl className="qa-facts">
          <div><dt>扣费后收益率</dt><dd>{percent(run.metrics.net_return ?? run.total_return)}</dd></div>
          <div><dt>最大回撤</dt><dd>{percent(run.max_drawdown == null ? null : Math.abs(run.max_drawdown))}</dd></div>
          <div><dt>成交数</dt><dd>{run.trade_count ?? '—'}</dd></div>
        </dl>}
        {run.status !== 'PASSED' && run.reason && <p className="qa-muted pb-1">{run.reason}</p>}
        {run.metrics.provenance != null && <details><summary>回测数据与因子来源</summary><pre className="qa-g-json">{JSON.stringify(run.metrics.provenance, null, 2)}</pre></details>}
        {activation && run.status === 'PASSED' && run.strategy_version_id &&
          !(strategy.is_active && strategy.current_version_id === run.strategy_version_id) &&
          <Button data-nw-ui size="sm" variant="flat" onPress={() => { setActivationError(''); setPendingActivation(run); }}>
            启用此版本
          </Button>}
        {!!run.trade_count && <Button size="sm" variant="flat" onPress={() => setDetails(run.id)}>成交明细</Button>}
      </div>)}
    </DisplayCard>
    {pendingActivation && <ConfigModal busy={activating} title="启用策略版本" onClose={() => { if (!activating) setPendingActivation(undefined); }}>
      <ModalBody>
        <p>启用后，此版本将替换该账户现有的启用策略，产生的信号由平台处理。</p>
        {activationError && <p className="nw-error" role="alert">{activationError}</p>}
      </ModalBody>
      <ModalFooter>
        <Button data-nw-ui variant="light" isDisabled={activating} onPress={() => setPendingActivation(undefined)}>取消</Button>
        <Button data-nw-ui color="primary" isLoading={activating} isDisabled={!activation} onPress={confirmActivation}>确认启用</Button>
      </ModalFooter>
    </ConfigModal>}
    {details && <TradeDetails strategyId={strategyId} runId={details} onClose={() => setDetails(undefined)} />}
  </div>;
}

const asyncGroupExecution = (groupId: string, signal: AbortSignal) => groupId ? readPlatform(groupId, signal) : Promise.resolve(null);

export default function StrategyPage() {
  const { groupId = '', botId = '', strategyId = '' } = useParams();
  const managed = !botId;
  const query = useResource(strategyId, loadStrategy);
  const execution = useResource(managed ? groupId : '', asyncGroupExecution);
  const strategy = query.data;
  const promotion = strategy?.latest_version?.strategy_json?.promotion;
  const belongs = managed ? promotion?.group_id === groupId && strategy?.bot?.id === promotion.account_id
    : strategy?.bot?.id === botId;
  const activation = managed && !execution.error && execution.data?.mode === 'paper' && execution.data.account_id === promotion?.account_id;
  return <>
    <Link className="qa-link qa-back" to={managed ? `/groups/${encodeURIComponent(groupId)}/settings` : groupRuntimePath(groupId, botId)}>
      {managed ? '← 返回小组设置' : '← 返回运行详情'}
    </Link>
    <QueryFeedback {...query} />
    {managed && <QueryFeedback {...execution} />}
    {strategy && !belongs && <p className="qa-empty">此策略不属于当前小组或运行配置。</p>}
    {strategy && belongs && <>
      <PageHeading label="WORKSPACE / BACKTEST" title={strategy.name}>回测不会更改当前策略，也不会下单。</PageHeading>
      <StrategyBacktests key={strategyId} strategyId={strategyId} strategy={strategy} activation={activation} reload={query.reload} />
    </>}
  </>;
}
