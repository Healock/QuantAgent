import { useId, useState, type FormEvent, type ReactNode } from 'react';
import { Button } from '@heroui/button';
import InboxOutlined from '@mui/icons-material/InboxOutlined';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { resourceRead, resourceWrite } from '../api';
import DisplayCard from '../napcat/components/display_card/container';
import { ConfigSelect } from '../napcat/components/network_edit/fields';
import { useDisplayTime } from '../system/display-time';
import { useResource } from '../useResource';
import { PageHeading, QueryFeedback } from '../workspace';
import { base, groupPath } from './api';
import { GroupStrategyDrafts } from '../strategies/drafts';

type Account = { id: string; name: string; kind: string };
type Part = { status: string; source: string; updated_at: string | null; data: unknown };
const parts = { balances: '余额', positions: '持仓', open_orders: '挂单', recent_trades: '最近成交', risk: '风险状态', runtime: '运行状态' };
type Snapshot = Account & Record<keyof typeof parts, Part> & { observed_at: string };
type Signal = { id: string; group_id: string; task_id: string; origin: string; symbol: string; direction: string; intent: string;
  status: string; reason: string; block_reason?: string; account_id?: string; account_kind?: string; strategy_version_id?: string; ready_at?: string;
  created_at: string; updated_at: string; valid_until: string; evidence_refs: string[] };
type SignalDetail = Signal & { events: { id: number; kind: string; payload: Record<string, unknown>; created_at: string; delivered_at?: string }[] };
type Platform = { mode: 'observe' | 'paper'; account_id: string | null; account: Snapshot | null; recent_signals: Signal[] };
const accounts = '/api/accounts';
const signals = '/api/signals';
const pathFor = (root: string, id: string) => root + '/' + encodeURIComponent(id);
const executionPath = (id: string) => pathFor(base, id) + '/execution';
const readAccounts = (_: string, signal: AbortSignal) => resourceRead<{ items: Account[] }>(accounts, signal);
const readAccount = (id: string, signal: AbortSignal) => resourceRead<Snapshot>(pathFor(accounts, id), signal);
const readSignals = (path: string, signal: AbortSignal) => resourceRead<{ items: Signal[] }>(path, signal);
const readSignal = (id: string, signal: AbortSignal) => resourceRead<SignalDetail>(pathFor(signals, id), signal);
export const readPlatform = (id: string, signal: AbortSignal) => resourceRead<Platform>(executionPath(id), signal);
const modeNames = { observe: '观察模式', paper: '模拟执行' };
const accountKinds: Record<string, string> = { paper: '模拟账户', live: '实盘账户（只读）', testnet: '测试网账户（只读）' };
const states: Record<string, string> = { PENDING: '待处理', BLOCKED: '已拦截', QUEUED: '已排队', FILLED: '已成交', EXECUTED: '已执行',
  OBSERVED: '已观察', EXPIRED: '已过期', FAILED: '失败', RUNNING: '运行中', STOPPED: '已停止', READ_ONLY: '只读',
  available: '可用', uninitialized: '未初始化', unavailable: '不可用', unsupported: '不支持' };
const fields: Record<string, string> = { symbol: '标的', side: '方向', quantity: '数量', average_price: '均价', available: '可用', total: '总额',
  price: '价格', amount: '数量', time: '时间', status: '状态', reason: '原因', decision: '决定', ready_at: '计划执行时间' };
const eventNames: Record<string, string> = { registered: '平台接收', risk_decision: '风控处理', queued: '进入执行队列',
  fill: '模拟成交', ledger: '模拟账户记账', settlement: '结算', executed: '执行完成' };

const directions: Record<string, string> = { LONG: '多头', SHORT: '空头', UNKNOWN: '未明确' };
const origins: Record<string, string> = { research: '小组研究', strategy: '策略触发' };
const blockReasons: Record<string, string> = {
  REPLAY_RESEARCH_ONLY: '这是历史回放，信号只记录，不执行。',
  ACCOUNT_NOT_CONFIGURED: '小组尚未绑定执行账户。',
  ACCOUNT_ROUTE_MISMATCH: '信号与当前绑定的执行账户不匹配。',
  ACCOUNT_ROUTE_REVOKED: '原执行账户绑定已变更或撤销。',
  EXECUTION_DISABLED: '小组未启用执行，信号只记录，不下单。',
  TESTNET_EXECUTION_DISABLED: '当前未启用测试网执行。',
  LIVE_EXECUTION_DISABLED: '当前未启用实盘执行。',
  EXECUTION_SOURCE_MISMATCH: '信号使用的行情源与执行账户的行情源不一致。',
  SIGNAL_EXPIRED: '信号已过有效期。',
  UNSUPPORTED_EXECUTION_SHAPE: '当前执行链路不支持这个信号的方向、周期或开平动作。',
  BOT_NOT_RUNNING_PAPER: '模拟执行账户的运行配置未启动。',
  MARKET_DATA_STALE_OR_INVALID: '执行所需行情已过时或无效。',
};

function signalTitle(row: Signal) {
  const action = row.intent === 'OPEN' ? '开' : row.intent === 'CLOSE' ? '平' : '';
  const direction = row.direction === 'LONG' ? '多' : row.direction === 'SHORT' ? '空' : '仓';
  return `${row.symbol.replace('_', '/')} · ${action ? action + direction : row.intent === 'UNKNOWN' ? '动作未明确' : row.intent}`;
}

function signalFilters(params: URLSearchParams) {
  const filter = new URLSearchParams();
  for (const key of ['group_id', 'status']) {
    const value = params.get(key);
    if (value) filter.set(key, value);
  }
  return filter;
}

function RecordFacts({ data, risk = false }: { data: Record<string, unknown>; risk?: boolean }) {
  const asDate = useDisplayTime();
  return <dl className="qa-facts">{Object.entries(data).map(([key, value]) => <div key={key}>
    <dt>{fields[key] ?? key}</dt><dd>{value == null ? '—' : typeof value === 'string' ? (risk && key === 'reason' ? (blockReasons[value] ?? value) : states[value] ?? asDate(value))
      : typeof value === 'boolean' ? (value ? '是' : '否') : typeof value === 'number' ? value : JSON.stringify(value)}</dd>
  </div>)}</dl>;
}

function SignalList({ rows, filtered = false, groupScoped = false, search = '' }: { rows: Signal[]; filtered?: boolean; groupScoped?: boolean; search?: string }) {
  const asDate = useDisplayTime();
  if (!rows.length) return <div className="flex flex-col items-center gap-2 px-4 py-8 text-center">
    <InboxOutlined aria-hidden="true" className="!size-9 text-[var(--plum-11)] opacity-70" />
    <h3 className="text-sm font-semibold text-[var(--ink)]">{filtered ? '没有符合筛选条件的信号' : '还没有交易信号'}</h3>
    <p className="qa-muted text-sm">{filtered ? '切换到「全部状态」查看其他信号。' :
      groupScoped ? '这个小组提交的信号会显示在这里。' : '小组提交的信号会显示在这里。'}</p>
  </div>;
  return <ul className="qa-g-list">{rows.map(row => <li key={row.id}>
    <Link className="qa-link" to={{ pathname: pathFor('/signals', row.id), search }}>{signalTitle(row)}</Link>
    <span>{states[row.status] ?? row.status} · {asDate(row.created_at)}</span>
  </li>)}</ul>;
}

export function GroupPlatform({ groupId }: { groupId: string }) {
  const query = useResource(groupId, readPlatform, 30_000);
  const asDate = useDisplayTime();
  const row = query.data;
  const account = row?.account;
  const runtime = (account?.runtime?.data as { status?: string } | null)?.status;
  const amounts = account?.balances?.data as Record<string, { available?: string }> | null;
  return <DisplayCard title="账户与信号">
    <QueryFeedback {...query} />
    {row && <>
      <p className="font-semibold">{modeNames[row.mode]}</p>
      {account ? <>
        <Link className="qa-link" to={pathFor('/accounts', account.id)}>{account.name}</Link>
        <p className="qa-muted">{accountKinds[account.kind] ?? account.kind}{runtime && (' · ' + (states[runtime] ?? runtime))}</p>
        <p className="qa-muted text-xs">观察时间 {asDate(account.observed_at)}</p>
        {amounts && Object.entries(amounts).slice(0, 3).map(([currency, amount]) => <p key={currency}>{currency} · {amount.available ?? '—'}</p>)}
      </> : <p className="qa-muted">{row.account_id ? '账户快照不可用。' : '未绑定账户。'}</p>}
      <p className="font-semibold mt-3">近期信号</p>
      {(!query.error || !!row.recent_signals.length) && <SignalList rows={row.recent_signals.slice(0, 3)} groupScoped search={'?group_id=' + encodeURIComponent(groupId)} />}
      <Link className="qa-link" to={'/signals?group_id=' + encodeURIComponent(groupId)}>全部小组信号</Link>
    </>}
  </DisplayCard>;
}

function ExecutionForm({ groupId, row, options, reload, children }: { groupId: string; row: Platform; options: Account[]; reload: () => void; children: ReactNode }) {
  const formId = useId();
  const [mode, setMode] = useState(row.mode);
  const [accountId, setAccountId] = useState(row.account_id ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  const eligible = options.filter(account => mode === 'observe' || account.kind === 'paper');
  const changeMode = (next: Platform['mode']) => {
    setSaved(false);
    setMode(next);
    if (next === 'paper' && !options.some(account => account.id === accountId && account.kind === 'paper')) setAccountId('');
  };
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || (mode === 'paper' && !eligible.some(account => account.id === accountId))) return;
    setError(''); setBusy(true); setSaved(false);
    try { await resourceWrite(executionPath(groupId), 'PUT', { mode, account_id: accountId || null }); setSaved(true); reload(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : '保存失败。'); }
    finally { setBusy(false); }
  }
  return <DisplayCard title="小组执行设置" action={
    <Button data-nw-ui type="submit" form={formId} color="primary" isLoading={busy} isDisabled={mode === 'paper' && !accountId}>保存执行设置</Button>
  }>
    {children}
    <form id={formId} onSubmit={submit} className="space-y-3">
      <ConfigSelect label="执行模式" value={mode} onValueChange={value => changeMode(value as Platform['mode'])} disallowEmptySelection
        options={Object.entries(modeNames).map(([key, label]) => ({ key, label }))} isDisabled={busy} />
      <ConfigSelect label="账户" value={accountId || 'none'} onValueChange={value => { setSaved(false); setAccountId(value === 'none' ? '' : value); }}
        disallowEmptySelection isDisabled={busy} options={[
          ...(mode === 'observe' ? [{ key: 'none', label: '不绑定账户' }] : []),
          ...eligible.map(account => ({ key: account.id, label: account.name + ' · ' + (accountKinds[account.kind] ?? account.kind) })),
        ]} />
      <p className="qa-muted">{mode === 'paper' ? '保存后，符合风控条件的信号可自动进行模拟交易。' : '观察模式记录信号与处理状态。'}</p>
      {error && <p role="alert" className="nw-error">{error}</p>}{saved && <p role="status">已保存。</p>}
    </form>
  </DisplayCard>;
}

export function GroupExecutionSettings({ groupId }: { groupId: string }) {
  const platform = useResource(groupId, readPlatform, undefined, { cache: false });
  const accountList = useResource('accounts', readAccounts);
  const feedback = <><QueryFeedback {...platform} /><QueryFeedback {...accountList} /></>;
  return <>
    {platform.data && accountList.data ? <ExecutionForm key={groupId} groupId={groupId} row={platform.data} options={accountList.data.items} reload={platform.reload}>
      {feedback}
    </ExecutionForm> : <DisplayCard title="小组执行设置">{feedback}</DisplayCard>}
    <GroupStrategyDrafts groupId={groupId} accountId={platform.data?.mode === 'paper' ? platform.data.account_id : null} />
  </>;
}

function AccountDetails({ id }: { id: string }) {
  const query = useResource(id, readAccount, undefined, { cache: false });
  const asDate = useDisplayTime();
  const row = query.data;
  return <>
    <Link className="qa-link qa-back" to="/accounts">← 返回账户</Link>
    <PageHeading label="PLATFORM / ACCOUNT" title={row?.name ?? '账户快照'} action={<Button data-nw-ui variant="flat" onPress={query.reload}>刷新快照</Button>}>
      {row && (accountKinds[row.kind] ?? row.kind) + ' · 观察时间 ' + asDate(row.observed_at)}
    </PageHeading><QueryFeedback {...query} />
    {row && Object.entries(parts).map(([key, name]) => {
      const part = row[key as keyof typeof parts];
      if (!part) return null;
      const data = part.data as Record<string, unknown> | Record<string, unknown>[] | null;
      return <DisplayCard key={key} title={name}>
        <p className="qa-muted">{states[part.status] ?? part.status} · 来源 {part.source} · 数据时间 {asDate(part.updated_at)}</p>
        {key === 'balances' && data && !Array.isArray(data) ? <ul className="qa-g-list">{Object.entries(data).map(([currency, balance]) => <li key={currency}>
          <div className="w-full"><strong>{currency}</strong><RecordFacts data={balance as Record<string, unknown>} /></div>
        </li>)}</ul> : Array.isArray(data) ? (data.length ? <ul className="qa-g-list">{data.map((item, index) => <li key={index}><div className="w-full"><RecordFacts data={item} /></div></li>)}</ul>
          : <p className="qa-muted">暂无记录。</p>) : data && <RecordFacts data={data} />}
      </DisplayCard>;
    })}
  </>;
}

function AccountList() {
  const query = useResource('accounts', readAccounts);
  return <><PageHeading label="PLATFORM / ACCOUNTS" title="账户与平台状态" />
    <DisplayCard title="账户"><QueryFeedback {...query} />
      {query.data?.items.length === 0 && <p className="qa-muted">暂无账户。</p>}
      <ul className="qa-g-list">{query.data?.items.map(row => <li key={row.id}>
        <Link className="qa-link" to={pathFor('/accounts', row.id)}>{row.name}</Link><span>{accountKinds[row.kind] ?? row.kind}</span>
      </li>)}</ul>
    </DisplayCard>
  </>;
}

export function AccountsPage() {
  const { accountId } = useParams();
  return accountId ? <AccountDetails key={accountId} id={accountId} /> : <AccountList />;
}

function SignalDetails({ id }: { id: string }) {
  const [params] = useSearchParams();
  const filter = signalFilters(params);
  const query = useResource(id, readSignal);
  const asDate = useDisplayTime();
  const row = query.data;
  return <><Link className="qa-link qa-back" to={{ pathname: "/signals", search: filter.toString() }}>← 返回信号</Link>
    <PageHeading label="PLATFORM / SIGNAL" title={row ? signalTitle(row) : '信号详情'} />
    <QueryFeedback {...query} />
    {row && <>
      <DisplayCard title="信号与风控">
        <dl className="qa-facts"><div><dt>状态</dt><dd>{states[row.status] ?? row.status}</dd></div>
          <div><dt>来源</dt><dd>{origins[row.origin] ?? row.origin}</dd></div><div><dt>方向</dt><dd>{directions[row.direction] ?? row.direction}</dd></div>
          <div><dt>小组</dt><dd><Link className="qa-link" to={groupPath(row.group_id)}>查看小组</Link></dd></div>
          <div><dt>账户</dt><dd>{row.account_id ? <Link className="qa-link" to={pathFor('/accounts', row.account_id)}>{accountKinds[row.account_kind ?? ''] ?? '查看账户'}</Link> : '—'}</dd></div>
          <div><dt>策略版本</dt><dd>{row.strategy_version_id ?? '—'}</dd></div>
          <div><dt>发出时间</dt><dd>{asDate(row.created_at)}</dd></div><div><dt>更新时间</dt><dd>{asDate(row.updated_at)}</dd></div>
          <div><dt>有效至</dt><dd>{asDate(row.valid_until)}</dd></div>
          {row.ready_at && <div><dt>计划执行时间</dt><dd>{asDate(row.ready_at)}</dd></div>}
        </dl>
        <p className="break-words">{row.reason}</p>{row.block_reason && <div className="mt-3 grid gap-1">
          <p className="font-semibold text-[var(--ink)]">拦截原因 · {blockReasons[row.block_reason] ?? '未能执行，请查看状态码。'}</p>
          <code className="qa-muted text-xs">{row.block_reason}</code>
        </div>}
        {!!row.evidence_refs.length && <ul aria-label="引用证据" className="qa-g-list">{row.evidence_refs.map((key, index) => <li key={index}>{key}</li>)}</ul>}
      </DisplayCard>
      <DisplayCard title="平台执行与反馈">
        {!row.events.length && <p className="qa-muted">暂无执行记录。</p>}
        <ol className="qa-g-list">{row.events.map(event => <li key={event.id}>
          <div className="w-full min-w-0"><strong>{eventNames[event.kind] ?? event.kind}</strong>
            <p className="qa-muted">{asDate(event.created_at)}{event.delivered_at && (' · 已反馈 ' + asDate(event.delivered_at))}</p>
            <RecordFacts data={event.payload} risk={event.kind === 'risk_decision'} />
          </div>
        </li>)}</ol>
      </DisplayCard>
    </>}
  </>;
}

function SignalsList() {
  const [params, setParams] = useSearchParams();
  const filter = signalFilters(params);
  const query = useResource(signals + (filter.size ? '?' + filter : ''), readSignals, 15_000);
  return <><PageHeading label="PLATFORM / SIGNALS" title="交易信号">
    {filter.has('group_id') && <Link className="qa-link" to={groupPath(filter.get('group_id')!)}>返回小组</Link>}
  </PageHeading>
    <DisplayCard title="信号记录"><ConfigSelect label="信号状态" value={filter.get('status') ?? 'all'} disallowEmptySelection
      onValueChange={value => { if (value === 'all') filter.delete('status'); else filter.set('status', value); setParams(filter); }}
      options={[{ key: 'all', label: '全部状态' }, ...Object.entries(states).filter(([key]) => !['RUNNING', 'STOPPED', 'READ_ONLY'].includes(key) && key === key.toUpperCase()).map(([key, label]) => ({ key, label }))]} />
      <QueryFeedback {...query} />
      <div aria-busy={query.loading}>
        {query.data && (!query.error || query.data.items.length > 0) &&
          <SignalList rows={query.data.items} filtered={filter.has('status')} groupScoped={filter.has('group_id')} search={filter.toString()} />}
      </div>
    </DisplayCard>
  </>;
}

export function SignalsPage() {
  const { signalId } = useParams();
  return signalId ? <SignalDetails key={signalId} id={signalId} /> : <SignalsList />;
}
