import { useDisplayTime } from '../system/display-time';
import { GroupExecutionSettings, GroupPlatform } from './platform';
import { ResearchTopic } from './workspace';
import { useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Button } from '@heroui/button';
import { ModalBody, ModalFooter } from '@heroui/modal';
import ArrowBackRounded from '@mui/icons-material/ArrowBackRounded';
import ChevronRightRounded from '@mui/icons-material/ChevronRightRounded';
import DisplayCard from '../napcat/components/display_card/container';
import { ConfigInput, ConfigSelect, ConfigTextarea } from '../napcat/components/network_edit/fields';
import ConfigModal from '../napcat/network_form_modal';
import { loadBots } from '../bots/api';
import { QueryFeedback } from '../workspace';
import { useResource } from '../useResource';
import { GroupResearch, MeetingSettings } from './research';
import GroupConversations from './conversations';
import { architectureOptions, base, groupPath, groupRuntimePath, groupRuns, groups, models, roleNames, roles, runDetail, write, type Config, type Group, type Lesson, type Manifest, type ModelGroup, type Role, type RunDetail } from './api';

const emptyRoute = () => ({ model_group_id: '', scene_id: '', instructions: '' });
const emptyConfig = (): Config => ({ name: '', roles: { researcher: emptyRoute(), reviewer: emptyRoute(), judge: emptyRoute() },
  manifest: { research_method: '', evidence_order: '', validation_steps: '' } });
const fields: [keyof Manifest, string][] = [['research_method', '研究方法'], ['evidence_order', '取证顺序'], ['validation_steps', '验证步骤']];
const labels: Record<string, string> = { QUEUED: '已排队', ANALYZING: '评审中', BLOCKED: '已拦截', DECLINED: '未通过', READY: '等待入场', OPEN: '持仓中', CLOSED: '已平仓',
  PENDING: '待复盘', COMPLETE: '复盘完成', FACTS_ONLY: '仅保留事实', SCREENING: '历史初筛', WAITING_WINDOW: '等待冻结窗口',
  RUNNING: '进行中', FAILED: '失败', EVALUATING: '最终评估', VERIFIED: '已验证', REJECTED: '未通过', INSUFFICIENT: '证据不足' };
const runtimeLabels = { RUNNING: '运行中', STOPPED: '已停止', ERROR: '异常' };
const useWrite = () => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  async function submit(task: () => Promise<unknown>, message: string, done: () => void) {
    setBusy(true); setError(''); setNotice('');
    try { await task(); setNotice(message); done(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : '写入失败'); }
    finally { setBusy(false); }
  }
  return { busy, error, notice, submit };
};
function WriteFeedback({ state }: { state: ReturnType<typeof useWrite> }) {
  return <>
    {state.error && <p role="alert" className="nw-error">{state.error}</p>}
    {state.notice && <p role="status" className="nw-success">{state.notice}</p>}</>;
}
function Heading({ title, children }: { title: string; children?: ReactNode }) {
  return <header className="qa-page-heading"><div><p className="qa-eyebrow">WORKSPACE / AGENT GROUPS</p><h2>{title}</h2>
    {children && <p className="qa-muted mt-2">{children}</p>}</div></header>;
}
function Editor({ group, modelGroups, onSaved }: { group?: Group; modelGroups: ModelGroup[]; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  const title = group ? '编辑小组' : '创建小组';
  return <div><Button data-nw-ui color="primary" size={group ? 'sm' : 'md'} variant={group ? 'flat' : 'solid'}
    className={group ? 'w-full' : undefined} onPress={() => setOpen(true)}>{title}</Button>
    {open && <GroupForm title={title} group={group} modelGroups={modelGroups} onClose={() => setOpen(false)} onSaved={onSaved} />}
  </div>;
}
function GroupForm({ title, group, modelGroups, onClose, onSaved }: {
  title: string; group?: Group; modelGroups: ModelGroup[]; onClose: () => void; onSaved: () => void;
}) {
  const formId = useId();
  const [config, setConfig] = useState<Config>(() => group ? { name: group.name, roles: group.roles, manifest: group.manifest, ...(group.architecture_id && { architecture_id: group.architecture_id }) } : emptyConfig());
  const architectures = useResource('group-architectures', architectureOptions);
  const state = useWrite();
  const navigate = useNavigate();
  const modelOptions = modelGroups.filter(row => row.bindings.length).map(row => ({ key: row.id, label: row.name }));
  const ready = !!config.name.trim() && roles.every(role => modelGroups.some(row => row.id === config.roles[role].model_group_id &&
    row.bindings.some(binding => binding.scene_id === config.roles[role].scene_id)));
  const setRole = (role: Role, key: keyof Config['roles'][Role], value: string) => setConfig(current => ({ ...current, roles: { ...current.roles,
    [role]: { ...current.roles[role], [key]: value, ...(key === 'model_group_id' ? { scene_id: '' } : {}) } } }));
  function save(event: FormEvent) {
    event.preventDefault();
    if (!ready || state.busy) return;
    let id = group?.id;
    void state.submit(async () => { id = (await write(id ? `${base}/${id}` : base, id ? 'PUT' : 'POST', config)).id; }, '已保存小组',
      () => { onClose(); onSaved(); if (!group && id) navigate(`/groups/${id}`); });
  }
  return <ConfigModal title={title} onClose={onClose} busy={state.busy} size="2xl">
    <ModalBody>
      <form id={formId} className="grid gap-4 w-full" onSubmit={save}>
        <ConfigInput label="小组名称" isRequired isDisabled={state.busy} maxLength={100} value={config.name}
          onValueChange={name => setConfig(current => ({ ...current, name }))} />
        <p className="text-default-600">每个角色都必须绑定现有模型组中的具体场景。没有默认模型，允许三个角色选择同一个模型。</p>
        <ConfigSelect label="小组 Agent 架构" value={config.architecture_id ?? 'none'} disallowEmptySelection
          isDisabled={state.busy || !architectures.data} onValueChange={id => setConfig(current => ({ ...current, architecture_id: id === 'none' ? null : id }))}
          description="三个角色共用同一架构，各自独立运行。自动会议在运行设置中配置。"
          options={[{ key: 'none', label: '未设置' }, ...(architectures.data ?? []).map(item => ({ key: item.id, label: item.status === "available" ? item.name : `${item.name} · 待接通` }))]} />
        <QueryFeedback {...architectures} />
        {roles.map(role => {
          const assigned = config.roles[role];
          const choices = modelGroups.find(row => row.id === assigned.model_group_id)?.bindings ?? [];
          return <fieldset key={role} className="grid grid-cols-1 sm:grid-cols-2 gap-y-4 gap-x-2 min-w-0">
            <legend className="font-semibold mb-2">{roleNames[role]}</legend>
            <ConfigSelect label="模型组" placeholder="选择模型组" isRequired isDisabled={state.busy}
              value={assigned.model_group_id} onValueChange={value => setRole(role, 'model_group_id', value)} options={modelOptions} />
            <ConfigSelect label="场景与模型" placeholder="选择场景" isRequired isDisabled={state.busy || !choices.length}
              value={assigned.scene_id} onValueChange={value => setRole(role, 'scene_id', value)} options={choices.map(row => ({
                key: row.scene_id, label: `${row.scene_name} · ${row.provider_name}/${row.model_name}`,
              }))} />
            <details className="sm:col-span-2"><summary>角色指令</summary>
              <ConfigTextarea className="mt-2" label={`${roleNames[role]}指令`} minRows={2} maxLength={2500} isDisabled={state.busy}
                value={assigned.instructions} onValueChange={value => setRole(role, 'instructions', value)} />
            </details>
          </fieldset>;
        })}
        <details><summary>研究偏好（留空由 Agent 决定）</summary><div className="grid gap-4 mt-2">
          {fields.map(([key, label]) => <ConfigTextarea key={key} label={label} minRows={2} maxLength={1500} isDisabled={state.busy}
            value={config.manifest[key] || ''} onValueChange={value => setConfig(current => ({ ...current, manifest: { ...current.manifest, [key]: value } }))} />)}
        </div></details>
        <WriteFeedback state={state} />
      </form>
    </ModalBody>
    <ModalFooter>
      <Button data-nw-ui color="primary" variant="light" isDisabled={state.busy} onPress={onClose}>关闭</Button>
      <Button data-nw-ui type="submit" form={formId} color="primary" isLoading={state.busy} isDisabled={!ready || state.busy}>保存小组</Button>
    </ModalFooter>
  </ConfigModal>;
}
export function Groups() {
  const query = useResource('groups', groups);
  const modelQuery = useResource('models', models);
  const architectures = useResource('group-architectures', architectureOptions);
  return <><Heading title="交易小组">小组负责研究和提案，平台负责交易执行。</Heading>
    <div><Link className="qa-link" to="/models">配置供应商、Key 与模型组</Link></div>
    <QueryFeedback {...query} /><QueryFeedback {...modelQuery} />
    {query.data?.length === 0 && <p className="qa-empty">还没有交易小组。</p>}
    <section className="qa-bot-grid" aria-label="小组列表">
      {query.data?.map(row => {
        const architecture = architectures.data?.find(option => option.id === row.architecture_id);
        const memberCount = roles.filter(role => row.roles[role]).length;
        return <DisplayCard key={row.id} title={row.name}
          action={<Link className="qa-link" to={groupPath(row.id)}>进入 {row.name}</Link>}>
          <dl className="qa-facts">
            <div><dt>Agent 架构</dt><dd>{architecture?.name ?? row.architecture_id ?? '未设置'}</dd></div>
            <div><dt>组员人数</dt><dd>{memberCount} 名</dd></div>
          </dl>
        </DisplayCard>;
      })}
    </section>
    {modelQuery.data && <Editor modelGroups={modelQuery.data} onSaved={query.reload} />}
  </>;
}
function Bindings({ group, all, refresh }: { group: Group; all: Group[]; refresh: () => void }) {
  const bots = useResource('bots', loadBots);
  const state = useWrite();
  const [selected, setSelected] = useState('');
  const bound = group.bot_ids.includes(selected);
  const options = bots.data?.filter(row => row.mode === 'SIMULATION' && (group.bot_ids.includes(row.id) ||
    (row.status === 'STOPPED' && !all.some(item => item.bot_ids.includes(row.id)))));
  const bot = options?.find(row => row.id === selected);
  const linked = bots.data?.filter(row => group.bot_ids.includes(row.id));
  function apply(action: 'bind' | 'unbind' | 'start' | 'stop') {
    const link = action === 'bind' || action === 'unbind';
    void state.submit(() => write(link ? `${base}/bots/${selected}/binding` : `/api/bots/${selected}/${action}`, link ? 'PUT' : 'POST',
      link ? { group_id: action === 'bind' ? group.id : null } : undefined), '操作已提交', () => { bots.reload(); refresh(); });
  }
  return <DisplayCard title="运行配置" action={
    bot && <div className="nw-actions">
      {!bound ? <Button data-nw-ui color="primary" isDisabled={state.busy} onPress={() => apply('bind')}>绑定</Button> : <>
        {bot.status === 'RUNNING' ? <Button data-nw-ui color="warning" isDisabled={state.busy} onPress={() => apply('stop')}>停止</Button> :
          <Button data-nw-ui color="primary" isDisabled={state.busy} onPress={() => apply('start')}>启动</Button>}
        <Button data-nw-ui variant="light" isDisabled={state.busy || bot.status !== 'STOPPED'} onPress={() => apply('unbind')}>解绑</Button>
      </>}
    </div>
  }>
    <QueryFeedback {...bots} /><div className="grid gap-4 py-2">
    <p className="text-default-600">当前仅支持模拟执行。绑定或解绑需先停止且无持仓；启动需启用单标的 1h Python 策略。</p>
    {linked?.length === 0 && <p className="qa-muted">尚未绑定运行配置。</p>}
    {!!linked?.length && <ul className="qa-g-list" aria-label="已绑定运行配置">{linked.map(row => <li key={row.id}>
      <Link className="qa-link" to={groupRuntimePath(group.id, row.id)}>查看 {row.name}</Link>
      <span>{runtimeLabels[row.status] ?? row.status}</span>
    </li>)}</ul>}
    <ConfigSelect label="选择运行配置" placeholder="选择配置" value={selected} onValueChange={setSelected} isDisabled={state.busy || !options?.length}
      options={(options ?? []).map(row => ({ key: row.id, label: group.bot_ids.includes(row.id) ? `${row.name} · ${runtimeLabels[row.status] ?? row.status}` : row.name }))} />
    <WriteFeedback state={state} />
  </div></DisplayCard>;
}
export function GroupDetail() {
  const { groupId = '' } = useParams();
  const management = useRef<HTMLElement>(null);
  const query = useResource('groups', groups);
  const modelQuery = useResource('models', models);
  const architectures = useResource('group-architectures', architectureOptions);
  const group = query.data?.find(row => row.id === groupId);
  const planned = architectures.data?.find(row => row.id === group?.architecture_id);
  const direct = planned?.id === 'dsh' && planned.status === 'available' && !group?.bot_ids?.length;
  return <><header className="flex min-h-9 min-w-0 items-center gap-2">
    <Link className="qa-link grid size-8 shrink-0 place-items-center" to="/groups" aria-label="返回小组" title="返回小组">
      <ArrowBackRounded fontSize="small" aria-hidden="true" />
    </Link>
    <h2 className="min-w-0 !text-lg font-semibold [overflow-wrap:anywhere]">{group?.name ?? '小组详情'}</h2>
    {group && <Button data-nw-ui size="sm" variant="flat" color="primary" aria-controls="group-management"
      className="ms-auto shrink-0 lg:hidden" onPress={() => {
        management.current?.focus({ preventScroll: true });
        management.current?.scrollIntoView({ block: 'start' });
      }}>小组管理</Button>}
  </header>
    <QueryFeedback {...query} />
    {query.data && !group && <p className="qa-empty">找不到这个小组。</p>}
    {group && <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_16rem]">
      <section aria-label="成员对话" className="min-w-0"><GroupConversations key={group.id} groupId={group.id} upcoming={!!group.meeting_config?.enabled} direct={direct} /></section>
      <aside id="group-management" ref={management} tabIndex={-1} aria-label="小组管理" className="min-w-0 scroll-mt-16 space-y-3 rounded-[var(--nw-panel-radius)] outline-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--plum-8)]">
        <DisplayCard title="小组概况" action={<div className="grid w-full gap-2 border-t border-[var(--line-soft)] pt-3">
          {group.architecture_id === 'dsh' && <>
            <ResearchTopic groupId={group.id} disabled={!direct || !group.meeting_config?.data_source_id} />
            <Button as={Link} to={`${groupPath(group.id)}/workspace`} role="link" data-nw-ui size="sm" variant="light" color="primary">共享工作区</Button>
          </>}
          {modelQuery.data && <Editor key={`${group.id}/${group.updated_at ?? group.name}`} group={group} modelGroups={modelQuery.data} onSaved={query.reload} />}
          <Button as={Link} to={`${groupPath(group.id)}/settings`} role="link" data-nw-ui size="sm" variant="light" color="primary"
            className="w-full justify-between" endContent={<ChevronRightRounded className="!size-4" aria-hidden="true" />}>运行设置与历史</Button>
        </div>}>
          <dl className="grid gap-3 [overflow-wrap:anywhere]">
            <div><dt className="qa-muted text-xs">Agent 架构</dt>
              <dd className="mt-1 font-medium text-[var(--ink)]">{group.architecture_id ? (planned?.name ?? group.architecture_id) : '未设置'}</dd></div>
            {group.architecture_id === 'dsh' && <div className="flex flex-wrap items-center justify-between gap-2">
              <dt className="qa-muted text-xs">自动研究</dt>
              <dd className={`rounded-md px-2 py-0.5 text-xs ${group.meeting_config?.enabled && planned?.status === 'available'
                ? 'bg-[var(--jade-3)] text-[var(--jade-11)]' : 'bg-[var(--mauve-3)] text-[var(--mauve-11)]'}`}>
                {planned?.status === 'pending_worker' ? '运行时未就绪' : group.meeting_config?.enabled ? '已启用' : '未启用'}</dd>
            </div>}
            {group.architecture_id === 'dsh' && group.meeting_config?.symbol && <div><dt className="qa-muted text-xs">研究行情</dt>
              <dd className="mt-1 font-medium text-[var(--ink)]">{group.meeting_config.symbol.replace('_', '/')}{group.meeting_config.timeframe && ` · ${group.meeting_config.timeframe}`}</dd></div>}
          </dl>
          <QueryFeedback {...architectures} />
          <QueryFeedback {...modelQuery} />
        </DisplayCard>
        <GroupPlatform key={group.id} groupId={group.id} />
      </aside>
    </div>}
  </>;
}

export function GroupSettings() {
  const asDate = useDisplayTime();
  const { groupId = '' } = useParams();
  const query = useResource('groups', groups, 5_000);
  const runs = useResource(groupId, groupRuns, 5_000);
  const architectures = useResource("group-architectures", architectureOptions);
  const group = query.data?.find(row => row.id === groupId);
  return <><Link className="qa-link" to={groupPath(groupId)}>返回小组</Link><Heading title="运行设置与历史" />
    <QueryFeedback {...query} />
    {query.data && !group && <p className="qa-empty">找不到这个小组。</p>}
    {group && <>
      <GroupExecutionSettings key={group.id} groupId={group.id} />
      {!group.meeting_config?.enabled && <Bindings key={group.id} group={group} all={query.data ?? []} refresh={query.reload} />}
      {group.architecture_id === 'dsh' && <MeetingSettings key={group.id} group={group} refresh={query.reload}
        available={!!architectures.data?.some(item => item.id === 'dsh' && item.status === 'available')} />}
      {!group.meeting_config?.enabled && <details><summary className="mb-3">诊断 · 旧版研究</summary><GroupResearch key={group.id} groupId={group.id} /></details>}
      <DisplayCard title="三角色运行记录"><QueryFeedback {...runs} />
        {runs.data?.length === 0 && <p className="qa-muted">还没有策略触发的评审。</p>}
        <ul className="qa-g-list">{runs.data?.map(run => <li key={run.id}><Link className="qa-link" to={`/groups/${groupId}/runs/${run.id}`}>
          {run.source.symbol} · {asDate(run.bar_time)}</Link><span>{run.source.provider === 'mock' ? 'Mock' : 'CCXT'} · {labels[run.status] ?? run.status}
          {run.recap_status !== 'NONE' && ` · ${labels[run.recap_status] ?? run.recap_status}`}</span></li>)}</ul>
      </DisplayCard>
    </>}
  </>;
}
function Json({ value }: { value: unknown }) {
  const asDate = useDisplayTime();
  return <pre className="qa-g-json">{JSON.stringify(value, (_key, item) => typeof item === 'string' && item ? asDate(item) : item, 2)}</pre>;
}
function Comparison({ lesson }: { lesson: Lesson }) {
  const asDate = useDisplayTime();
  const percent = (rate: number) => `${(rate * 100).toFixed(3)}%`;
  return <section className="qa-g-lesson"><h4>{lesson.hypothesis}</h4><p>{labels[lesson.status] ?? lesson.status}</p>
    <p className="qa-muted">冻结窗口：{asDate(lesson.freeze_at)} → {asDate(lesson.window_end)}</p>
    {lesson.metrics.reason && <p>{lesson.metrics.reason}</p>}
    {([['screen', '历史初筛'], ['final', '冻结 A/B']] as const).map(([key, name]) => {
      const pair = lesson.metrics[key];
      if (!pair) return null;
      return <table key={key} className="qa-g-table"><caption>{name}</caption>
        <thead><tr><th>样本</th><th>扣费净收益</th><th>最大回撤</th><th>成交数</th><th>违规数</th></tr></thead>
        <tbody>{(['baseline', 'candidate'] as const).map((side, i) => <tr key={side}><th>{i ? '候选 B' : '基线 A'}</th><td>{percent(pair[side].net_return)}</td>
          <td>{percent(pair[side].max_drawdown)}</td><td>{pair[side].trade_count}</td><td>{pair[side].risk_violations}</td></tr>)}</tbody></table>;
    })}
  </section>;
}
function RecapActions({ groupId, run, refresh }: { groupId: string; run: RunDetail; refresh: () => void }) {
  const state = useWrite();
  const assigned = roles.filter(role => run.recap.actions?.[role]);
  if (!assigned.length) return null;
  return <section className="grid gap-4 py-2" aria-label="角色待办">
    <p className="qa-muted">待办只会发给指定角色；回复仍是待验证结论，不会自动进入决策记忆。</p>
    <WriteFeedback state={state} />
    {assigned.map(role => {
      const action = run.action_runs.find(row => row.role === role);
      return <div key={role} className="qa-g-lesson"><strong>{roleNames[role]}</strong><p>{run.recap.actions?.[role]}</p>
        {action ? <><p>{labels[action.status] ?? action.status}</p><Json value={action.result} /></> : <Button data-nw-ui color="primary"
          isDisabled={state.busy} onPress={() => void state.submit(() => write(`${base}/${groupId}/runs/${run.id}/recap/actions/${role}`, 'POST'),
            '已安排该角色跟进', refresh)}>安排{roleNames[role]}跟进</Button>}</div>;
    })}
  </section>;
}
function LessonForm({ groupId, runId, refresh }: { groupId: string; runId: string; refresh: () => void }) {
  const [hypothesis, setHypothesis] = useState('');
  const [code, setCode] = useState('');
  const [version, setVersion] = useState('');
  const state = useWrite();
  function submit(event: FormEvent) {
    event.preventDefault();
    void state.submit(() => write(`${base}/${groupId}/runs/${runId}/lessons`, 'POST',
      { hypothesis, ...(version.trim() ? { candidate_version_id: version.trim() } : { candidate_source: code }) }), '已加入验证队列',
    () => { setHypothesis(''); setCode(''); setVersion(''); refresh(); });
  }
  return <details><summary>发起候选经验验证</summary><form className="grid gap-4 py-2" onSubmit={submit}>
    <p className="text-default-600">只提交一项可回测改动。QA 根据冻结后的同一批数据比较 A/B，没有人工放行按钮。</p>
    <ConfigTextarea label="待验证经验" isRequired isDisabled={state.busy} maxLength={1000} minRows={2} value={hypothesis} onValueChange={setHypothesis} />
    <ConfigInput label="可选：已有候选版本 ID" isDisabled={state.busy} value={version} onValueChange={setVersion} />
    {!version.trim() && <ConfigTextarea label="候选 Python 策略" isRequired isDisabled={state.busy} minRows={6} maxLength={20_000}
      value={code} onValueChange={setCode} />}
    <WriteFeedback state={state} /><div><Button data-nw-ui type="submit" color="primary" isLoading={state.busy}>开始验证</Button></div>
  </form></details>;
}
export function GroupRun() {
  const asDate = useDisplayTime();
  const { groupId = '', runId = '' } = useParams();
  const query = useResource(`${groupId}/${runId}`, runDetail, 5_000);
  const run = query.data;
  return <><Link className="qa-link" to={`/groups/${groupId}`}>返回小组</Link><Heading title={run ? `${run.source.symbol} · 小组评审` : '小组评审'}>
    {run && `${asDate(run.bar_time)} · ${run.source.provider === 'mock' ? 'Mock 行情' : 'CCXT 行情'} · ${labels[run.status] ?? run.status}`}
  </Heading><QueryFeedback {...query} />
    {run && <><DisplayCard title="三角色时间线">{run.reason && <p className="qa-muted">结果原因：{run.reason}</p>}
      <ol className="qa-g-timeline">{roles.map(role => { const stage = run.stages[role]; return <li key={role}><strong>{roleNames[role]}</strong>
        {!stage ? <p className="qa-muted">尚未执行</p> : <><p className="qa-muted">{stage.provider}/{stage.model} · {stage.elapsed_ms} ms · Tokens {stage.input_tokens ?? '—'}/{stage.output_tokens ?? '—'}</p>
          {stage.reason && <p>{stage.reason}</p>}{stage.output && <Json value={stage.output} />}</>}</li>; })}</ol>
      <details><summary>查看本轮证据</summary><Json value={{ backtest: run.evidence, news: run.news, market: run.market, lessons_used: run.lessons_used }} /></details>
    </DisplayCard>
    <DisplayCard title="模拟成交与共享复盘">{run.trade_id && <p>模拟交易 ID：{run.trade_id}</p>}
      {Object.keys(run.settlement).length > 0 && <Json value={run.settlement} />}
      {run.recap.facts ? <><p><strong>已证实事实</strong> · {labels[run.recap_status] ?? run.recap_status}</p><Json value={run.recap.facts} />
        <p><strong>待验证假设 / 建议行动</strong></p><Json value={{ 假设: run.recap.hypotheses ?? [], 角色行动: run.recap.actions ?? {} }} />
        <RecapActions groupId={groupId} run={run} refresh={query.reload} />
        <LessonForm groupId={groupId} runId={runId} refresh={query.reload} /></> : <p className="qa-muted">暂无亏损复盘。</p>}
      {run.lessons.map(lesson => <Comparison key={lesson.id} lesson={lesson} />)}
    </DisplayCard></>}
  </>;
}
