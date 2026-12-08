import { useDisplayTime } from '../system/display-time';
import { EvidenceManifest, type Evidence } from './evidence';
import { ResearchTopic } from './workspace';
import { workLabels, workPath, workspacePath, type Proposal } from './api';
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Button } from '@heroui/button';
import { ModalBody, ModalFooter } from '@heroui/modal';
import DisplayCard from '../napcat/components/display_card/container';
import { ConfigInput, ConfigSelect, ConfigTextarea } from '../napcat/components/network_edit/fields';
import ConfigModal from '../napcat/network_form_modal';
import { loadMarkets, loadSources, marketsKey, sourcesPath } from '../data-sources/api';
import { useResource } from '../useResource';
import { PageHeading, QueryFeedback } from '../workspace';
import { base, groupPath, roleNames, roles, write, type Group, type MeetingConfig } from './api';
import { getData } from '../api';

const apiPath = (id: string) => `${base}/${encodeURIComponent(id)}/research`;
const pagePath = (id: string, research: string) => `${groupPath(id)}/research/${encodeURIComponent(research)}`;
const statusLabels: Record<string, string> = { QUEUED: '已排队', ANALYZING: '研究中', FAILED: '研究失败', COMPLETED: '已完成' };
const verdictLabels: Record<string, string> = { OBSERVED: '已记录观察', REVIEW_REQUESTED: '已发起评审', SUBMIT: '已记录提案', DEFER: '暂不提交', REJECT: '不提交' };
const reasons: Record<string, string> = {
  MARKET_DATA_INSUFFICIENT: '没有足够的连续已收盘 K 线，请检查行情源、标的和周期。',
  MARKET_SNAPSHOT_FAILED: '无法读取本轮行情或新闻，未调用模型。',
  INVALID_EVIDENCE_REFERENCE: '模型引用了无效证据，未记录交易提案。',
  PROPOSAL_NOT_CLEARED: '没有可提交的提案，或独立复核尚未通过。',
  PROPOSAL_EXPIRED: '提案在评审完成前已过期。',
  'Model timeout, transport failure, or invalid structured output.': '模型调用超时、连接失败或返回的结构不符合要求。',
  ROLE_TIMEOUT: '模型调用超时。', WORKER_INTERRUPTED: '研究任务中断。', RESEARCH_FAILED: '本轮研究未能完成。',
};
const verdictFields: Record<string, string> = { CLEAR: '无实质异议', UNRESOLVED: '异议未解决', ...verdictLabels };
const summarize = (value: string) => reasons[value] ?? value;
const actionLabel = (value: string) => value === 'BUY' ? '买入' : '卖出';
type Research = { id: string; status: string; as_of: string; kind?: string; source: { symbol: string; timeframe: string; data_source_name: string }; verdict: string | null };
type ExecutionStep = { status: 'RUNNING' | 'OK' | 'FAILED'; started_at?: string; finished_at?: string; elapsed_ms?: number; reason?: string };
type ResearchDetail = Research & {
  objective: string; reason: string; result: { reason?: string; proposal?: Proposal | null; review_id?: string; supplements?: string; parent_id?: string };
  runtime: 'model_api' | 'dsh'; preparation?: ExecutionStep | null;
  stages: Partial<Record<typeof roles[number], ExecutionStep & { provider: string; model: string; input_tokens?: number; output_tokens?: number;
    output?: { hypothesis?: string; invalidation?: string; methods_used?: string; objection?: string; reason?: string; verdict?: string;
      evidence: string[]; proposal?: { kind?: 'signal'; action: 'BUY' | 'SELL'; rationale: string; valid_minutes: number } | { kind: 'document'; revision_id: number } | null } }>>;
  evidence?: Evidence | null;
  replay_cutoff_at?: string | null;
  market: unknown[];
  news: { id: string; headline: string; source: string; published_at: string | null; summary: string }[];
};
const loadLegacy = (id: string, signal: AbortSignal) => getData<Research[]>(`${apiPath(id)}?runtime=model_api`, signal);
const loadMeetings = (id: string, signal: AbortSignal) => getData<Research[]>(`${apiPath(id)}?runtime=dsh`, signal);
const loadDetail = (url: string, signal: AbortSignal) => getData<ResearchDetail>(url, signal);

function periodLabel(value: string) {
  if (value === '1d') return '日线';
  return `${value.slice(0, -1)} ${value.endsWith('m') ? '分钟' : '小时'}`;
}

function ResearchForm({ groupId, close, settings, onSaved }: { groupId: string; close: () => void;
  settings?: MeetingConfig; onSaved?: () => void }) {
  const navigate = useNavigate();
  const formId = useId();
  const sources = useResource('sources', loadSources);
  const initialPair = settings?.symbol?.replace('_', '/') ?? '';
  const [symbol, setSymbol] = useState(initialPair);
  const [period, setPeriod] = useState(settings?.timeframe ?? '');
  const [search, setSearch] = useState(initialPair);
  const [query, setQuery] = useState(initialPair);
  const [sourceId, setSourceId] = useState(settings?.data_source_id ?? '');
  const [objective, setObjective] = useState(settings?.objective ?? '');
  const [mode, setMode] = useState(settings?.mode ?? 'event');
  const [enabled, setEnabled] = useState(settings?.enabled ?? true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const options = sources.data?.filter(item => item.enabled) ?? [];
  const source = options.find(item => item.id === sourceId);
  const markets = useResource(marketsKey(source?.id ?? '', query), loadMarkets);
  const pairs = markets.data?.symbols ?? [];
  const periods = markets.data?.timeframes ?? [];
  const timeframe = periods.includes(period) ? period : periods.includes('1h') ? '1h' : periods.length === 1 ? periods[0] : '';
  const selectedPair = pairs.includes(symbol) ? symbol : source?.provider === 'mock' ? pairs[0] ?? '' : '';
  const searching = search.trim() !== query || markets.loading;
  const canSend = !sources.error && !!source && !searching && !markets.error && !!selectedPair && !!timeframe;

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(search.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  function changeSource(id: string) {
    setSourceId(id); setSymbol(''); setPeriod(''); setSearch(''); setQuery(''); setError('');
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!canSend || submitting.current) return;
    submitting.current = true;
    setBusy(true); setError('');
    try {
      const config = { symbol: selectedPair, timeframe, data_source_id: sourceId, objective: objective.trim() };
      if (settings) {
        await write(`${base}/${encodeURIComponent(groupId)}/meeting-settings`, 'PUT', { ...config, mode, enabled });
        onSaved?.();
        close();
      } else {
        const row = await write(apiPath(groupId), 'POST', config);
        close();
        navigate(pagePath(groupId, row.id));
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '保存失败。');
    } finally {
      submitting.current = false; setBusy(false);
    }
  }
  return <ConfigModal title={settings ? "配置研究" : "发起研究"} onClose={close} busy={busy}>
    <ModalBody>
      <form id={formId} className="grid gap-4" onSubmit={submit}>
        {settings && <div className="grid gap-3 sm:grid-cols-2">
          <ConfigSelect label="运行状态" value={enabled ? 'on' : 'off'} onValueChange={value => setEnabled(value === 'on')} disallowEmptySelection
            options={[{key:'on',label:'启用自动研究'}, {key:'off',label:'仅手动研究'}]} />
          <ConfigSelect label="自动唤醒方式" value={mode} onValueChange={value => setMode(value === 'scheduled_research' ? value : 'event')} disallowEmptySelection
            options={[{key:'event',label:'按监控条件'}, {key:'scheduled_research',label:'按 K 线收盘'}]} />
        </div>}
        {settings && <p className="qa-muted">自动运行只唤醒研究员；有提案才进入独立评审。</p>}
        <QueryFeedback {...sources} />
        <ConfigSelect label="行情源" value={sourceId} onValueChange={changeSource} disallowEmptySelection isRequired
          isDisabled={busy || !options.length || !!sources.error} options={options.map(item => ({ key: item.id, label: item.name }))} />
        <Link className="qa-link justify-self-start" to={sourcesPath}>管理行情源</Link>
        {sources.data && !options.length && <p className="qa-muted">没有已启用的行情源。</p>}
        {source?.provider === 'ccxt' && <ConfigInput label="搜索交易对" placeholder="例如 BTC、USDT 或 BTC/USDT"
          value={search} onValueChange={value => { setSearch(value); setSymbol(''); setError(''); }} maxLength={40} isDisabled={busy} />}
        {source && markets.error && <div className="flex items-center gap-2" role="alert">
          <span>{markets.error}</span><Button data-nw-ui size="sm" variant="light" onPress={markets.reload}>重试</Button>
        </div>}
        {source && !markets.error && searching && <p className="qa-muted" role="status">正在读取行情目录…</p>}
        {markets.data && !searching && !markets.error && (periods.length === 0
          ? <p className="qa-muted">此行情源没有可用于研究的周期。</p>
          : pairs.length === 0 ? <p className="qa-muted">没有符合条件的交易对。</p> : null)}
        <div className="grid gap-3 sm:grid-cols-2">
          <ConfigSelect label="交易对" value={selectedPair} onValueChange={setSymbol} disallowEmptySelection isRequired
            isDisabled={busy || searching || !!markets.error || !pairs.length} options={pairs.map(key => ({ key, label: key }))}
            description={markets.data?.more && !searching ? '仅显示前 60 项，可搜索缩小范围。' : undefined} />
          <ConfigSelect label="周期" value={timeframe} onValueChange={setPeriod} disallowEmptySelection isRequired
            isDisabled={busy || !periods.length || !!markets.error} options={periods.map(key => ({ key, label: periodLabel(key) }))} />
        </div>
        <ConfigTextarea label="研究目标（选填）" placeholder="例如：判断是否有短线入场机会，重点看趋势、成交量和失效条件。"
          value={objective} onValueChange={setObjective} maxLength={1000} isDisabled={busy} />
        {error && <p className="nw-error" role="alert">{error}</p>}
      </form>
    </ModalBody>
    <ModalFooter>
      <Button data-nw-ui variant="light" isDisabled={busy} onPress={close}>取消</Button>
      <Button data-nw-ui type="submit" form={formId} color="primary" isLoading={busy} isDisabled={!canSend || busy}>{settings ? "保存设置" : "开始研究"}</Button>
    </ModalFooter>
  </ConfigModal>;
}

export function GroupResearch({ groupId }: { groupId: string }) {
  const asDate = useDisplayTime();
  const resource = useResource(groupId, loadLegacy, 5_000);
  const [open, setOpen] = useState(false);
  const active = resource.data?.some(row => row.status === 'QUEUED' || row.status === 'ANALYZING');
  return <DisplayCard title="小组研究" enableSwitch={<Button data-nw-ui size="sm" color="primary" onPress={() => setOpen(true)} isDisabled={!!active}>发起研究</Button>}>
    <QueryFeedback {...resource} />
    {resource.data?.length === 0 && <p className="qa-muted pb-2">还没有研究记录。可以直接选择标的发起一轮研究。</p>}
    <ul className="qa-g-list">{resource.data?.map(row => <li key={row.id}>
      <Link className="qa-link" to={pagePath(groupId, row.id)}>{row.source.symbol} · {row.source.timeframe} · {asDate(row.as_of)}</Link>
      <span>{row.verdict ? verdictLabels[row.verdict] : statusLabels[row.status]}</span>
    </li>)}</ul>
    {open && <ResearchForm groupId={groupId} close={() => setOpen(false)} />}
  </DisplayCard>;
}

function describeRule(rule: Record<string, unknown>) {
  const direction = rule.direction === 'above' ? '向上' : '向下';
  if (rule.kind === 'price_cross') return `收盘价${direction}穿过 ${rule.price}`;
  if (rule.kind === 'range_break') return `${direction}突破前 ${rule.bars} 根 K 线区间`;
  if (rule.kind === 'volume_spike') return `成交量超过前 ${rule.bars} 根均值的 ${rule.multiple} 倍`;
  if (rule.kind === 'news_match') return `新闻包含「${rule.keyword}」`;
  return '未知条件';
}

export function MeetingSettings({ group, available, refresh }: { group: Group; available: boolean; refresh: () => void }) {
  const asDate = useDisplayTime();
  const history = useResource(group.id, loadMeetings, 5_000);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const config = group.meeting_config ?? {};
  async function pause() {
    setBusy(true); setError('');
    try {
      await write(`${base}/${encodeURIComponent(group.id)}/meeting-settings`, 'PUT', null);
      refresh();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '暂停失败。');
    } finally {
      setBusy(false);
    }
  }
  return <DisplayCard title="DSH 研究" enableSwitch={<Button data-nw-ui size="sm" color="primary"
    isDisabled={!available || !!group.bot_ids?.length || busy} onPress={() => setOpen(true)}>{config.data_source_id ? '编辑设置' : '配置研究'}</Button>}>
    <div className="grid w-full gap-3">
      <p className="qa-muted">{!available ? 'Worker 未启用。' : group.bot_ids?.length ? '请先解除旧版 Bot 绑定。' : config.enabled
        ? `${config.symbol?.replace('_', '/')} · ${periodLabel(config.timeframe ?? '1h')} · ${config.mode === 'scheduled_research' ? '收盘唤醒研究员' : '满足条件时唤醒研究员'}` : config.data_source_id ? '自动研究已暂停；仍可手动提交议题。' : '尚未配置研究行情。'}</p>
      {config.enabled && <div><Button data-nw-ui size="sm" variant="flat" isLoading={busy} onPress={pause}>暂停自动研究</Button></div>}
      {config.enabled && config.mode === 'event' && <div className="text-xs qa-muted">
        {group.watch?.bootstrap === 'failed' ? `监控初始化失败：${group.watch.reason ?? '未知错误'}` :
          group.watch?.bootstrap === 'completed' ? `已注册 ${group.watch.rules?.length ?? 0} 条监控条件` : '等待研究员初始化监控条件'}
        {!!group.watch?.rules?.length && <ul className="qa-g-list">{group.watch.rules.map((rule, i) => <li key={i}>{describeRule(rule)}</li>)}</ul>}
      </div>}
      {error && <p className="nw-error" role="alert">{error}</p>}
      <QueryFeedback {...history} />
      {!!history.data?.length && <ul className="qa-g-list">{history.data.map(row => <li key={row.id}>
        <Link className="qa-link" to={pagePath(group.id, row.id)}>{workLabels[row.kind ?? 'meeting']} · {row.source.symbol} · {asDate(row.as_of)}</Link>
        <span>{row.verdict ? verdictLabels[row.verdict] : statusLabels[row.status]}</span>
      </li>)}</ul>}
    </div>
    {open && <ResearchForm groupId={group.id} settings={config} onSaved={refresh} close={() => setOpen(false)} />}
  </DisplayCard>;
}

const roleTasks = { researcher: '分析行情并提出判断', reviewer: '独立复核证据与提案', judge: '决定是否提交提案' };

function stepStatus(row: ResearchDetail, step?: ExecutionStep | null) {
  if (step?.status === 'RUNNING') return row.status === 'FAILED' ? '已中断' : '进行中';
  if (step?.status === 'FAILED') return '失败';
  if (step?.status === 'OK') return '已完成';
  if (row.status === 'COMPLETED') return '未记录';
  return row.status === 'FAILED' ? '未执行' : '待执行';
}

function StepDetails({ step }: { step?: ExecutionStep | null }) {
  const asDate = useDisplayTime();
  if (!step) return null;
  return <>
    {(step.started_at || step.finished_at || step.elapsed_ms != null) && <p className="qa-muted">{[
      step.started_at ? `开始 ${asDate(step.started_at)}` : '',
      step.finished_at ? `结束 ${asDate(step.finished_at)}` : '',
      step.elapsed_ms != null ? `耗时 ${(step.elapsed_ms / 1000).toFixed(1)} 秒` : '',
    ].filter(Boolean).join(' · ')}</p>}
    {step.reason && <p className="break-words">{summarize(step.reason)}</p>}
  </>;
}

function ExecutionWindow({ row, close }: { row: ResearchDetail; close: () => void }) {
  const evidenceName = (ref: string) => ref === 'market' ? `行情快照（${row.market.length} 根 K 线）`
    : row.news.find(item => `news:${item.id}` === ref)?.headline ?? ref;
  return <ConfigModal title="研究执行记录" onClose={close} busy={false} size="2xl">
    <ModalBody>
      <p className="qa-muted">运行方式：{row.runtime === "dsh" ? "独立 DSH 沙盒" : "直接调用模型 API。本轮未启动 Bot 环境"}；这里只记录实际执行和角色返回的判断依据。</p>
      <ol className="qa-g-timeline">
        <li><strong>平台准备数据</strong> · {row.market.length ? '已完成' : stepStatus(row, row.preparation)}
          <StepDetails step={row.preparation} />
          {!!row.market.length && <p className="qa-muted">已读取 {row.market.length} 根收盘 K 线、{row.news.length} 条新闻。</p>}
        </li>
        {roles.map(role => {
          const stage = row.stages[role];
          const output = stage?.output;
          return <li key={role}><strong>{roleNames[role]}</strong> · {stepStatus(row, stage)}
            <p className="qa-muted">{roleTasks[role]}</p>
            {stage && <p className="qa-muted break-words">{stage.provider} / {stage.model}</p>}
            <StepDetails step={stage} />
            {stage?.status === 'RUNNING' && row.status === 'ANALYZING' && <p className="qa-muted">正在等待模型返回。</p>}
            {output?.hypothesis && <p className="break-words">判断：{output.hypothesis}</p>}
            {output?.invalidation && <p className="break-words">失效条件：{output.invalidation}</p>}
            {output?.methods_used && <p className="break-words">方法：{output.methods_used}</p>}
            {output?.proposal && <p className="break-words">候选提案：{output.proposal.kind === 'document' ? `工作区版本 #${output.proposal.revision_id}` :
              `${actionLabel(output.proposal.action)}（有效期 ${output.proposal.valid_minutes} 分钟） · ${output.proposal.rationale}`}</p>}
            {output?.verdict && <p className="font-semibold">{verdictFields[output.verdict] ?? output.verdict}</p>}
            {(output?.objection || output?.reason) && <p className="break-words">依据：{output.objection || output.reason}</p>}
            {!!output?.evidence?.length && <p className="qa-muted break-words">引用证据：{output.evidence.map(evidenceName).join('、')}</p>}
          </li>;
        })}
      </ol>
    </ModalBody>
    <ModalFooter><Button data-nw-ui variant="light" onPress={close}>关闭</Button></ModalFooter>
  </ConfigModal>;
}

export function GroupResearchDetail() {
  const asDate = useDisplayTime();
  const { groupId = '', researchId = '' } = useParams();
  const query = useResource(`${apiPath(groupId)}/${encodeURIComponent(researchId)}`, loadDetail, 3_000);
  const row = query.data;
  const [executionOpen, setExecutionOpen] = useState(false);
  const currentRole = roles.find(role => row?.stages[role]?.status === 'RUNNING');
  const running = row?.status === 'ANALYZING';
  const proposal = row?.result.proposal;
  const cutoff = row?.replay_cutoff_at;
  return <>
    <Link className="qa-link qa-back" to={groupPath(groupId)}>← 返回小组</Link>
    <PageHeading label="WORKSPACE / GROUP RESEARCH" title={row ? `${row.source.symbol} · 小组研究` : '小组研究'}>
      {row && `${row.source.data_source_name} · ${row.source.timeframe} · 截至 ${asDate(row.as_of)}`}
    </PageHeading>
    <QueryFeedback {...query} />
    {row && <>
      <DisplayCard title="研究结果">
        <p role="status" className="font-semibold">{row.verdict ? verdictLabels[row.verdict] : statusLabels[row.status]}</p>
        {row.objective && <p className="qa-muted mt-1 break-words">研究目标：{row.objective}</p>}
        {(row.reason || row.result.reason) && <p className="mt-1 break-words">{summarize(row.reason || row.result.reason || '')}</p>}
        {proposal?.kind === 'document' && <p className="py-2"><Link className="qa-link" to={workspacePath(groupId, proposal.artifact)}>{proposal.artifact.title}</Link>
          {proposal.backtest && <> · <Link className="qa-link" to={workspacePath(groupId, proposal.backtest)}>关联回测</Link></>}</p>}
        {proposal && proposal.kind !== 'document' && <div className="py-2">
          <dl className="qa-facts"><div><dt>交易提案</dt><dd>{actionLabel(proposal.action)} {proposal.symbol}</dd></div>
            <div><dt>有效至</dt><dd>{asDate(proposal.valid_until)}</dd></div></dl>
          <p className="break-words">{proposal.rationale}</p><p className="qa-muted mt-1">{row.runtime === 'model_api' ? '本轮只记录提案，不会下单。' : <Link className="qa-link" to={'/signals?group_id=' + encodeURIComponent(groupId)}>查看小组信号与平台处理结果</Link>}</p>
        </div>}
        <div className="flex flex-wrap items-center gap-3 pt-2">
          {row.runtime === 'dsh' && <Link className="qa-link" to={workPath(groupId, row.id, row.kind === 'review' ? 'reviewer' : undefined)}>查看运行过程</Link>}
          {row.result.review_id && <Link className="qa-link" to={pagePath(groupId, row.result.review_id)}>关联评审</Link>}
          {row.result.supplements && <Link className="qa-link" to={pagePath(groupId, row.result.supplements)}>原评审</Link>}
          {row.kind === 'review' && row.status === 'COMPLETED' && <ResearchTopic groupId={groupId} reviewId={row.id} />}
          {cutoff && <ResearchTopic groupId={groupId} replay={{ id: row.id, cutoff }} />}
        </div>
      </DisplayCard>
      <DisplayCard title="执行进度" enableSwitch={<Button data-nw-ui size="sm" color="primary" variant="flat" onPress={() => setExecutionOpen(true)}>查看执行记录</Button>}>
        <p className="qa-muted">{row.runtime === "dsh" ? `DSH 沙盒 · ${workLabels[row.kind ?? 'meeting']}` : "模型 API 直连 · 未启动 Bot 环境"}</p>
        {running && <p role="status" className="mt-1">{currentRole ? `${roleNames[currentRole]}正在等待模型返回` : row.market.length ? '正在处理角色结果' : '正在准备行情与新闻证据'}</p>}
        <ul className="qa-g-list">{roles.map(role => <li key={role}>
          <span>{roleNames[role]}</span><span>{stepStatus(row, row.stages[role])}</span>
        </li>)}</ul>
      </DisplayCard>
      {executionOpen && <ExecutionWindow row={row} close={() => setExecutionOpen(false)} />}
      <EvidenceManifest evidence={row.evidence} />
      {!!(row.market.length || row.news.length) && <DisplayCard title="行情与新闻快照">
        {!!row.market.length && <details><summary>查看 {row.market.length} 根已收盘 K 线</summary><pre className="qa-g-json">{JSON.stringify(row.market.map(candle => Array.isArray(candle) && typeof candle[0] === 'string'
          ? [asDate(candle[0]), ...candle.slice(1)] : candle))}</pre></details>}
        {row.news.length ? <ul className="qa-g-list">{row.news.map(item => <li key={item.id}>
          <div className="break-words"><strong>{item.headline}</strong><p className="qa-muted">{item.source}{item.published_at && ` · ${asDate(item.published_at)}`}</p></div>
        </li>)}</ul> : <p className="qa-muted mt-2">该截点没有可用新闻。</p>}
      </DisplayCard>}
    </>}
  </>;
}
