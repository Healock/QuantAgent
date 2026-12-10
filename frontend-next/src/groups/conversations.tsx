import { useDisplayTime } from '../system/display-time';
import { Fragment, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Button } from '@heroui/button';
import { Spinner } from '@heroui/spinner';
import { Tab, Tabs } from '@heroui/tabs';
import CheckCircleOutlineRounded from '@mui/icons-material/CheckCircleOutlineRounded';
import ChevronRightRounded from '@mui/icons-material/ChevronRightRounded';
import ErrorOutlineRounded from '@mui/icons-material/ErrorOutlineRounded';
import TerminalRounded from '@mui/icons-material/TerminalRounded';
import { motion, useReducedMotion } from 'framer-motion';
import ChatInput from '../napcat/components/chat_input';
import { CommandFeedback, CommandMenu, commandError, commands } from './chat-commands';
import { activityPhaseLabel, isActivityRunning, useActivities } from '../system/activities';
import { useResource } from '../useResource';
import { QueryFeedback } from '../workspace';
import { ConversationReply } from './conversation-reply';
import { LineReveal } from './line-reveal';
import { conversationRows, type Execution, type ToolExecution } from './conversation-execution';
import { conversation, describePromptBudget, executeRoleCommand, openRoleReply, roleTimeline, roleNames, roles, sendConversationMessage, sendRoleMessage, workLabels, workPath, workspacePath, type ChatState, type Command, type CommandResult, type ConversationEvent, type LiveReply, type Role, type RoleTimeline, type TimelineEvent, type TurnDiagnostic } from './api';

const meetingStatus: Record<string, string> = { QUEUED: '等待运行', ANALYZING: '运行中', COMPLETED: '已完成', FAILED: '未完成' };
const verdicts: Record<string, string> = { OBSERVED: '已记录观察', REVIEW_REQUESTED: '已发起评审', SUBMIT: '已记录提案', DEFER: '暂不提交', REJECT: '不提交' };
const reasons: Record<string, string> = {
  DSH_REVIEW_HANDOFF_NOT_READ: '尚未读取本轮冻结的评审材料。',
  INSUFFICIENT_EVIDENCE: '不足两份有效独立意见，本轮未进入终审。',
  DSH_REVIEW_INCOMPLETE: '复核员未完成第二轮，本轮不提交提案。',
  DSH_JUDGMENT_INCOMPLETE: '终审员未返回有效结论。',
  DSH_CLOSED_BAR_NOT_AVAILABLE: '行情源尚未提供这根已收盘 K 线。',
  MARKET_DATA_INSUFFICIENT: '没有足够的连续收盘 K 线。',
  DSH_MODEL_ENDPOINT_UNSUPPORTED: '当前角色模型供应商地址未获准用于 DSH。',
  DSH_MODEL_KEY_UNAVAILABLE: '当前角色的模型 Key 不可用。',
  DSH_SANDBOX_UNAVAILABLE: '未能启动或连接角色沙盒。',
  DSH_DOCKER_UNAVAILABLE: 'Worker 无法连接 Docker。',
  DSH_EVIDENCE_NOT_READ: '角色未成功读取本轮证据。',
  DSH_TOOL_CALL_FAILED: '角色未能完成工具调用。',
  DSH_MODEL_REQUEST_REJECTED: '模型供应商拒绝了该请求。请检查模型和供应商配置。',
  DSH_INVALID_REPLY: '角色未返回有效的结构化结论。',
  DSH_INVALID_REVISION: '复核意见与初判不一致，修订格式不成立。',
  DSH_ROLE_TIMEOUT: '角色运行超时。',
  INVALID_EVIDENCE_REFERENCE: '角色提交了无效的证据引用。',
  DSH_TURN_FAILED: '运行时提前结束了本轮。未记录更具体的原因。',
  DSH_SESSION_INTERRUPTED: '与角色运行时的连接中断。',
  DSH_EMPTY_REPLY: '运行时结束后没有返回结论。',
  DSH_SOURCE_DISABLED: '配置的研究行情源已停用。',
  DSH_SOURCE_CHANGED: '研究行情配置已变更，请重新提交。',
  WATCH_BOOTSTRAP_INCOMPLETE: '研究员没有成功注册监控条件；可调整配置后重新初始化。',
  CANDIDATE_REVISION_NOT_FOUND: '提案引用的资料版本不存在或不在本轮范围内。',
  CANDIDATE_BACKTEST_MISMATCH: '回测记录与提案引用的策略版本不匹配。',
  WORKER_INTERRUPTED: '任务因服务中断而未完成。',
  DSH_MODEL_AUTH_REJECTED: '模型供应商拒绝鉴权或访问。请检查 Key 和模型权限。',
  DSH_MODEL_RATE_LIMITED: '模型供应商拒绝请求（HTTP 429）。请检查限流和额度。',
  DSH_MODEL_TIMEOUT: '等待模型供应商响应超时。',
  DSH_MODEL_HTTP_ERROR: '模型供应商返回了 HTTP 错误。',
  DSH_MODEL_CONNECTION_FAILED: '与模型供应商的连接失败或中断。',
  DSH_MODEL_STREAM_INVALID: '模型供应商未返回预期的流式响应。',
  DSH_MODEL_STREAM_LIMIT: '模型输出超过平台的流式响应上限。',
  DSH_MODEL_REQUEST_INVALID: '角色提交的模型请求不符合平台协议。',
  DSH_MODEL_REQUEST_TOO_LARGE: '模型请求体超过 QA 网关上限（HTTP 413）。',
  DSH_OUTPUT_BUDGET_INVALID: 'DSH 输出预算配置无效，请检查服务端配置。',
  DSH_MODEL_REQUEST_LIMIT: '角色已达到 QA 网关的模型请求次数上限。',
  DSH_MODEL_CONTEXT_OVERFLOW: '模型上下文超限，未能恢复。',
  DSH_MODEL_FINAL_EXHAUSTED: '收尾额度已用完，未继续发起请求。',
  DSH_MODEL_FINAL_FAILED: '收尾请求未能交付有效结论，已有记录仍可查看。',
  PROPOSAL_NOT_CLEARED: '没有获得复核支持的提案。',
  PROPOSAL_EXPIRED: '提案在会议结束前已过期。',
};

type Failure = { stage: string; code: string; diagnostic?: TurnDiagnostic };

const turnEnds: Record<string, string> = {
  aborted: '回合被取消', blocked: '回合被运行时阻止', error: '运行时报告错误',
  'max-tokens': '达到模型输出上限', interrupted: '运行时标记回合中断', forked: '回合随会话分支结束',
};

const turnErrors: Record<string, string> = {
  AUTH: '鉴权失败', CONTENT_REFUSED: '模型拒绝处理内容', CONTEXT_WINDOW_EXCEEDED: '超出模型上下文窗口',
  EMPTY_RESPONSE: '模型返回空响应', INVALID_REQUEST: '模型请求无效', INVALID_RESPONSE: '模型响应无效',
  MALFORMED_RESPONSE: '模型响应格式异常', MODEL_UNSUPPORTED: '当前模型不受支持', QUOTA: '模型额度不足',
  ACCOUNT_QUOTA: '账户额度不足', RATE_LIMIT: '请求被限流', SERVER: '模型服务异常', STREAM_CLOSED: '响应流提前关闭',
  TIMEOUT: '模型调用超时', TOOL_ACTIVATION_FAILED: '工具启用失败', TRANSPORT: '模型请求传输失败', UNKNOWN: '原因未分类',
};

const cancelReasons: Record<string, string> = {
  user: '会话收到取消请求', parent: '上级任务取消', hook: '运行钩子取消', disposed: '会话被释放', legacy: '未记录取消来源',
};

function describeTurn({ end_kind, error_code, cancel_kind }: TurnDiagnostic) {
  const end = Object.hasOwn(turnEnds, end_kind) ? turnEnds[end_kind] : '结束类型未分类';
  const causes = [error_code && Object.hasOwn(turnErrors, error_code) && turnErrors[error_code],
    cancel_kind && Object.hasOwn(cancelReasons, cancel_kind) && cancelReasons[cancel_kind]].filter(Boolean);
  return [end, ...causes].join(' · ');
}

function roleFailure(role: Role, code: string, reassessment = false, diagnostic?: TurnDiagnostic): Failure {
  return { stage: role === 'reviewer' ? `${roleNames[role]} · ${reassessment ? '复评' : '初判'}` : roleNames[role], code, diagnostic };
}

function describeModelBudget({ requested_max_tokens, output_tokens, reasoning_tokens }: NonNullable<TurnDiagnostic['model_request']>) {
  const tokens = (value: number) => value.toLocaleString('zh-CN');
  return [`请求预算 ${tokens(requested_max_tokens)}`,
    output_tokens !== undefined ? `实际输出 ${tokens(output_tokens)}` : '实际用量未返回',
    reasoning_tokens !== undefined ? `其中推理 ${tokens(reasoning_tokens)}` : null].filter(Boolean).join(' · ') + ' tokens';
}

function FailureNotice({ failures }: { failures: Failure[] }) {
  return <ul className="grid w-full gap-1 p-0" aria-label="运行错误">
    {failures.map(({ stage, code, diagnostic }) => {
      const { end_kind, stage: budgetStage, prompt_chars, limit_chars } = diagnostic ?? {};
      const preflight = end_kind === 'preflight' && budgetStage && prompt_chars !== undefined && limit_chars !== undefined
        ? describePromptBudget({ stage: budgetStage, prompt_chars, limit_chars }) : null;
      return <li key={stage} className="flex items-baseline gap-1.5 [overflow-wrap:anywhere]">
        <ErrorOutlineRounded className="!size-3.5 shrink-0 self-start text-danger" aria-hidden="true" />
        <span>{preflight ?? <><strong>{stage}失败：</strong>{diagnostic && code === 'DSH_TURN_FAILED' ? describeTurn(diagnostic) :
          Object.hasOwn(reasons, code) ? reasons[code] : '运行未完成，未记录更具体的原因。'}</>}
          <code className="qa-muted ml-1.5 text-xs">{code}</code>
          {diagnostic && end_kind !== 'preflight' && code !== 'DSH_TURN_FAILED' && <span className="qa-muted block">DSH：{describeTurn(diagnostic)}</span>}
          {diagnostic?.model_request && <span className="qa-muted block">{describeModelBudget(diagnostic.model_request)}</span>}</span>
      </li>;
    })}
  </ul>;
}

const modelStops: Record<string, string> = { stop: '正常结束', tool_call: '转交工具执行', max_tokens: '达到输出上限',
  filtered: '供应商中止内容', other: '其他停止原因' };
const tokenCount = (value: number) => `${value.toLocaleString('zh-CN')} tokens`;

type Arrival = (id: string) => number | undefined;

function useEntrance(arrivalDelay?: number, offset = 0) {
  const [delay] = useState(arrivalDelay);
  return {
    initial: delay === undefined ? false as const : { opacity: 0.06, y: offset },
    animate: { opacity: 1, y: 0 },
    transition: { duration: offset ? 0.48 : 0.42, delay, ease: 'easeOut' as const },
  };
}

function Event({ event, arrivalDelay, revealedHeight }: {
  event: ConversationEvent; arrivalDelay?: number; revealedHeight?: number;
}) {
  const [progressive] = useState(event.kind === 'message' && arrivalDelay !== undefined);
  const [initialHeight] = useState(revealedHeight);
  const entrance = useEntrance(initialHeight ? undefined : arrivalDelay);
  const displayTime = useDisplayTime();
  const time = <time className="qa-muted text-xs tabular-nums" dateTime={event.at}>{displayTime(event.at, 'clock')}</time>;
  if (event.kind === 'message' || event.kind === 'user_message') {
    const own = event.kind === 'user_message';
    const reply = <ConversationReply text={event.data.text} role={own ? undefined : event.role} own={own} />;
    return <motion.li {...entrance} className={`nw-message flex max-w-full flex-col items-start gap-1 sm:max-w-[86%] ${own ? 'self-end' : 'self-start'} ${progressive ? 'w-full' : ''}`}>
      <div data-nw-ui className={`nw-message-content w-full rounded-lg ${own ? 'is-self' : ''}`}>
        <div className="flex flex-wrap items-center gap-x-3 px-3 pt-2 text-xs">
          <span className="font-bold text-[var(--ink)]">{own ? '你' : roleNames[event.role]}</span>
          {own && event.data.status !== 'answered' && <span className={event.data.status === 'failed' ? 'text-danger' : 'qa-muted'}>
            {event.data.status === 'queued' ? '等待角色回复' : event.data.status === 'accepted' ? '已提交' : '未收到回复'}
          </span>}
          <span className="ml-auto">{time}</span>
        </div>
        {progressive ? <LineReveal initialHeight={initialHeight}>{reply}</LineReveal> : reply}
      </div>
    </motion.li>;
  }
  const toolStyle = 'inline-flex max-w-full flex-wrap items-center gap-x-1.5 rounded-md border border-[var(--line-soft)] bg-[var(--mauve-3)] px-2 py-1 text-xs';
  if (event.kind === 'status' && event.data.status === 'failed' && event.data.reason) return <motion.li {...entrance}>
    <FailureNotice failures={[roleFailure(event.role, event.data.reason, event.data.initial_complete, event.data.diagnostic)]} />
  </motion.li>;
  if (event.kind === 'status' && event.data.status === 'finalizing') return <motion.li {...entrance}><div className={toolStyle}>
    {time}<span>已达{({calls: '调用', time: '运行时间', tokens: 'token'})[event.data.budget_reason]}预算，正在基于现有证据总结</span>
  </div></motion.li>;
  if (event.kind === 'status' && event.data.status === 'retrying') return <motion.li {...entrance}><div className={toolStyle}>
    <span>第 {event.data.attempt}/{event.data.max_attempts} 次尝试 · {Object.hasOwn(reasons, event.data.reason)
      ? reasons[event.data.reason] : '上一次未完成，正在重试。'}</span>{time}
  </div></motion.li>;
  return null;
}

function ExecutionTime({ at }: { at: string }) {
  const displayTime = useDisplayTime();
  return <time className="qa-muted ml-auto text-xs tabular-nums" dateTime={at}>{displayTime(at, 'clock')}</time>;
}

function ModelDetails({ event, arrivalDelay }: { event: NonNullable<Execution['model']>; arrivalDelay?: number }) {
  const entrance = useEntrance(arrivalDelay);
  const { index, elapsed_ms, requested_max_tokens, input_tokens, output_tokens, reasoning_tokens, stop_reason, outcome,
    request_bytes, request_limit_bytes, request_bytes_incomplete } = event.data;
  const stop = outcome === 'forwarded' ? modelStops[stop_reason ?? ''] ?? '未返回停止原因' : reasons[outcome] ?? '请求中断';
  return <details className="group">
    <motion.summary {...entrance} className="flex cursor-pointer list-none flex-wrap items-center gap-x-2 px-3 py-2 [&::-webkit-details-marker]:hidden">
      <span className="font-semibold">模型请求 #{index} · {stop} · {(elapsed_ms / 1000).toFixed(2)} 秒</span>
      <ExecutionTime at={event.at} />
      <ChevronRightRounded className="!size-4 group-open:rotate-90" aria-hidden="true" />
    </motion.summary>
    <div className="qa-muted grid gap-1 border-t border-[var(--line-soft)] px-3 py-2 text-xs [overflow-wrap:anywhere]">
      {event.data.regular_limit !== undefined && <div>常规调用 {event.data.regular_calls}/{event.data.regular_limit}
        {event.data.request_kind === 'final' ? ' · 收尾调用' : event.data.request_kind === 'compaction' ? ' · 上下文压缩' : ''}
        {event.data.compaction_calls ? ` · 压缩请求 ${event.data.compaction_calls} 次` : ''}</div>}
      {event.data.accounted_tokens !== undefined && event.data.token_budget !== undefined &&
        <div>累计用量（含估算）：{tokenCount(event.data.accounted_tokens)} / {tokenCount(event.data.token_budget)}</div>}
      {request_bytes !== undefined && <div>请求体：{request_bytes_incomplete ? '至少 ' : ''}{request_bytes.toLocaleString()} 字节
        {request_limit_bytes !== undefined && ` · 上限 ${request_limit_bytes.toLocaleString()} 字节`}</div>}
      {requested_max_tokens !== undefined && <>
        <div>请求输出预算：{tokenCount(requested_max_tokens)}</div>
        <div>输入：{input_tokens === undefined ? '未返回' : tokenCount(input_tokens)}</div>
        <div>实际输出：{output_tokens === undefined ? '未返回' : tokenCount(output_tokens)}</div>
        <div>推理用量：{reasoning_tokens === undefined ? '未返回' : tokenCount(reasoning_tokens)}</div>
      </>}
      {event.data.reasoning && <ReasoningText text={event.data.reasoning} />}
    </div>
  </details>;
}

function ToolStatus({ tool, arrivalDelay }: { tool: ToolExecution; arrivalDelay?: number }) {
  const entrance = useEntrance(arrivalDelay, 4);
  const { result } = tool;
  const suppliedFile = result && !result.data.failed &&
    /^<path>(?:[^<>\r\n]*\/)?(evidence|review)\.json<\/path>/.exec(result.data.text)?.[1];
  const title = !result ? '暂未返回结果' : result.data.failed ? '工具执行失败' :
    suppliedFile === 'review' ? '已读取评审材料' : suppliedFile === 'evidence' ? '已读取本轮证据' : '工具结果';
  const label = <>
    {result && (result.data.failed ? <ErrorOutlineRounded className="!size-4 text-danger" aria-hidden="true" /> :
      <CheckCircleOutlineRounded className="!size-4 text-[var(--jade-11)]" aria-hidden="true" />)}
    <span>{title}</span>
    {result && <ExecutionTime at={result.at} />}
  </>;
  return <motion.div {...entrance} className="min-w-0 flex-1">
    {result?.data.text && !suppliedFile ? <details className="group">
      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-1.5 [&::-webkit-details-marker]:hidden">
        {label}<ChevronRightRounded className="!size-4 group-open:rotate-90" aria-hidden="true" />
      </summary>
      <pre className="nw-scrollbar mt-1 max-h-48 overflow-auto rounded-md bg-[var(--mauve-3)] p-2 whitespace-pre-wrap [overflow-wrap:anywhere]">{result.data.text}</pre>
    </details> : <div className="qa-muted flex flex-wrap items-center gap-x-1.5">{label}</div>}
  </motion.div>;
}

function ExecutionTool({ tool, arrival }: { tool: ToolExecution; arrival: Arrival }) {
  const { call, result } = tool;
  const entrance = useEntrance(call ? arrival(call.id) : undefined, 5);
  return <motion.li {...entrance} className="flex min-w-0 flex-wrap items-start gap-x-3 gap-y-0.5 py-1">
    {call && <div className="flex min-w-0 flex-wrap items-center gap-x-1.5">
      <TerminalRounded className="!size-4 text-[var(--plum-11)]" aria-hidden="true" />
      <span className="font-mono [overflow-wrap:anywhere]">调用工具 · {call.data.name}</span>
      <ExecutionTime at={call.at} />
    </div>}
    <ToolStatus key={result?.id ?? 'pending'} tool={tool}
      arrivalDelay={result ? arrival(result.id) : undefined} />
  </motion.li>;
}

function ExecutionRow({ execution, arrival }: { execution: Execution; arrival: Arrival }) {
  return <li className="nw-message min-w-0 max-w-full self-start sm:max-w-[86%]">
    <div data-nw-ui className="nw-message-content min-w-0 rounded-lg text-xs">
      {execution.model && <ModelDetails event={execution.model} arrivalDelay={arrival(execution.model.id)} />}
      {execution.tools.length > 0 && <ul aria-label="工具执行" className={`divide-y divide-[var(--line-soft)] px-3 py-0.5 ${execution.model ? 'border-t border-[var(--line-soft)]' : ''}`}>
        {execution.tools.map(tool => <ExecutionTool key={(tool.call ?? tool.result).id} tool={tool}
          arrival={arrival} />)}
      </ul>}
    </div>
  </li>;
}

const REASONING_PREVIEW_LINES = 6;

function ReasoningText({ text, progressive }: { text: string; progressive?: boolean }) {
  const id = useId();
  const content = useRef<HTMLDivElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [canExpand, setCanExpand] = useState(false);

  useLayoutEffect(() => {
    const body = content.current;
    if (!body) return;
    const measure = () => {
      const lineHeight = parseFloat(getComputedStyle(body).lineHeight);
      setCanExpand(body.offsetHeight > Math.ceil(REASONING_PREVIEW_LINES * lineHeight));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(body);
    return () => observer.disconnect();
  }, []);

  return <section className="qa-muted border-s-2 border-[var(--line-soft)] ps-2 text-xs [overflow-wrap:anywhere]" aria-label="思考过程">
    {canExpand ? <button type="button" data-nw-ui aria-controls={id} aria-expanded={expanded}
      onClick={() => setExpanded(value => !value)}
      className="mb-1 flex w-full cursor-pointer items-center gap-1 bg-transparent text-left font-semibold hover:text-[var(--accent)]">
      <ChevronRightRounded className={`!size-4 ${expanded ? 'rotate-90' : ''}`} aria-hidden="true" />思考过程
    </button> : <div className="mb-1 font-semibold">思考过程</div>}
    <div id={id} className="flex flex-col justify-end overflow-clip whitespace-pre-wrap"
      style={expanded ? undefined : { maxHeight: `${REASONING_PREVIEW_LINES}lh` }}>
      <div ref={content} className="shrink-0">{progressive ? <LineReveal liveText={text}>{text}</LineReveal> : text}</div>
    </div>
  </section>;
}

function ReplyPreview({ preview, role, onBodyReveal, progressive }: {
  preview: LiveReply; role: Role; onBodyReveal: (height: number) => void; progressive: boolean;
}) {
  return <li className="nw-message w-full min-w-0 max-w-full self-start sm:max-w-[86%]">
    <div data-nw-ui className="nw-message-content rounded-lg" aria-label="实时回复">
      <div className="flex flex-wrap items-center gap-x-2 px-3 pt-2 text-xs">
        <span className="font-bold text-[var(--ink)]">{roleNames[role]}</span>
        <span className="qa-muted inline-flex items-center gap-1.5" role="status">
          <RoleActivityIcon />{preview.thinking ? '思考中' : '生成回复中'}
        </span>
        <ExecutionTime at={preview.at} />
      </div>
      {preview.reasoning && <div className="px-3 py-2"><ReasoningText text={preview.reasoning} progressive={progressive} /></div>}
      {preview.text ? (progressive ? <LineReveal liveText={preview.text} onReveal={onBodyReveal}><ConversationReply text={preview.text} /></LineReveal> :
        <ConversationReply text={preview.text} />) : !preview.reasoning && <div className="h-2" />}
    </div>
  </li>;
}

type SeenReply = { preview: LiveReply; height: number };

function matchesReply(event: TimelineEvent, preview?: LiveReply | null) {
  return !!preview?.text && event.kind === 'message' && event.work_id === preview.work_id &&
    Date.parse(event.at) >= Date.parse(preview.at) && event.data.text.trimStart().startsWith(preview.text.trim());
}

const chatLabels: Record<ChatState, string> = { waiting: '正式判断中 · 可留言', ready: '在线', busy: '等待回复', closed: '会话已关闭' };

function loadRoleTimeline(key: string, signal: AbortSignal) {
  const [group, role, work] = key.split('/');
  return roleTimeline(group, role as Role, work || null, signal);
}

function compareEventIds(a: string, b: string) {
  return a.length - b.length || a.localeCompare(b);
}

function mergeEvents(...pages: TimelineEvent[][]) {
  return [...new Map(pages.flat().map(event => [event.id, event])).values()]
    .sort((a, b) => compareEventIds(a.id, b.id));
}

function RoleActivityIcon() {
  return <Spinner size="sm" aria-hidden="true" className="shrink-0" classNames={{ wrapper: '!size-3' }} />;
}

function RoleWindow({ groupId, work, role, upcoming, active, direct, onDirect, stageFailure, working }: {
  groupId: string; work: string | null; role: Role; upcoming: boolean; active: boolean;
  direct: boolean; onDirect: () => void; stageFailure?: Failure; working?: string;
}) {
  const displayTime = useDisplayTime();
  const live = useResource(`${groupId}/${role}/${work ?? ''}`, loadRoleTimeline, active ? (working ? 750 : 1_500) : undefined, { cache: false });
  const [older, setOlder] = useState<RoleTimeline>();
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const [draft, setDraft] = useState('');
  const [commandChoice, setCommandChoice] = useState(0);
  const [commandMenuDismissed, setCommandMenuDismissed] = useState(false);
  const [commandResult, setCommandResult] = useState<CommandResult>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const timeline = useRef<HTMLDivElement>(null);
  const logContent = useRef<HTMLDivElement>(null);
  const historyRequest = useRef<AbortController>();
  const prependPosition = useRef<{ height: number; top: number }>();
  const followNewest = useRef(true);
  const readingPosition = useRef(0);
  const scrollFrame = useRef(0);
  const writtenTop = useRef<number>();
  const seenReply = useRef<SeenReply>();
  const reducedMotion = useReducedMotion();
  const newest = live.data;
  const [streamPreview, setStreamPreview] = useState<LiveReply | null>();
  const refreshTimeline = useRef(live.reload);
  useLayoutEffect(() => { refreshTimeline.current = live.reload; }, [live.reload]);
  useEffect(() => {
    if (!active) return;
    const stream = openRoleReply(groupId, role, work);
    let previous: LiveReply | null = null;
    let finishTimer: number | undefined;
    stream.onmessage = event => {
      const next: LiveReply | null = JSON.parse(event.data);
      window.clearTimeout(finishTimer);
      // Keep the visible body in place while loading its saved replacement.
      if (next || !previous?.text) setStreamPreview(next);
      else finishTimer = window.setTimeout(() => setStreamPreview(null), 750);
      if (previous && previous.id !== next?.id) refreshTimeline.current();
      previous = next;
    };
    stream.onerror = () => {
      window.clearTimeout(finishTimer);
      setStreamPreview(undefined);
    };
    return () => { window.clearTimeout(finishTimer); stream.close(); setStreamPreview(undefined); };
  }, [active, groupId, role, work]);
  const candidatePreview = streamPreview === undefined ? newest?.preview : streamPreview;
  const tail = newest?.events ?? [];
  const preview = candidatePreview && !tail.some(event => matchesReply(event, candidatePreview)) ? candidatePreview : undefined;
  useLayoutEffect(() => {
    if (preview?.text && seenReply.current?.preview.id !== preview.id) seenReply.current = { preview, height: 0 };
    else if (preview?.text && seenReply.current) seenReply.current.preview = preview;
  }, [preview]);

  const stopFollowing = useCallback(() => {
    followNewest.current = false;
    writtenTop.current = undefined;
    cancelAnimationFrame(scrollFrame.current);
    scrollFrame.current = 0;
  }, []);

  const scrollToLatest = useCallback(() => {
    const log = timeline.current;
    if (!active || !log || !followNewest.current || scrollFrame.current) return;
    if (reducedMotion) {
      log.scrollTop = log.scrollHeight;
      writtenTop.current = log.scrollTop;
      return;
    }
    let previousTime = performance.now();
    let position = log.scrollTop;
    function step(now: number) {
      scrollFrame.current = 0;
      if (!log || !followNewest.current) return;
      const target = log.scrollHeight - log.clientHeight;
      const distance = target - position;
      const finished = Math.abs(distance) < 1;
      position = finished ? target : position + distance * (1 - Math.exp(-(now - previousTime) / 95));
      previousTime = now;
      log.scrollTop = position;
      writtenTop.current = log.scrollTop;
      if (!finished) scrollFrame.current = requestAnimationFrame(step);
    }
    scrollFrame.current = requestAnimationFrame(step);
  }, [active, reducedMotion]);
  const previousTimeline = useRef<{ active: boolean; snapshot?: RoleTimeline; catchingUp: boolean }>({ active, catchingUp: false });
  const previous = previousTimeline.current;
  const animateArrivals = active && previous.active && !previous.catchingUp && previous.snapshot !== undefined && !reducedMotion;
  const previousTail = previous.snapshot?.events.at(-1)?.id;
  const arrivals = new Map<string, number>();
  if (animateArrivals) for (const event of newest?.events ?? []) {
    if (event.kind === 'status' && event.data.status !== 'retrying' && event.data.status !== 'finalizing' && !(event.data.status === 'failed' && event.data.reason)) continue;
    if (!previousTail || compareEventIds(event.id, previousTail) > 0) arrivals.set(event.id, Math.min(arrivals.size * 0.12, 0.72));
  }
  const arrival: Arrival = id => arrivals.get(id);
  const events = older ? mergeEvents(older.events, newest?.events ?? []) : newest?.events ?? [];
  const works = { ...older?.works, ...newest?.works };
  const last = tail.at(-1);
  const statusEvent = tail.filter(event => event.work_id === last?.work_id && event.kind === 'status').at(-1);
  const messages = conversationRows(events);
  const latestId = events.at(-1)?.id;
  const firstId = messages[0]?.event.id;
  const liveChat = newest?.live;
  const canSendLive = liveChat && (liveChat.state === 'waiting' || liveChat.state === 'ready');
  const available = canSendLive || direct && liveChat?.state !== 'busy';
  const cursor = older ? older.older_before : newest?.older_before;

  useLayoutEffect(() => {
    const previous = previousTimeline.current;
    // The first refresh after switching tabs can contain events from when the tab was hidden.
    const catchingUp = active && (!previous.active || (previous.catchingUp && previous.snapshot === newest));
    previousTimeline.current = { active, snapshot: newest, catchingUp };
  }, [active, newest]);

  useEffect(() => () => historyRequest.current?.abort(), []);
  // Keep events that roll off the latest page while the user is browsing older history.
  useEffect(() => {
    if (newest) setOlder(previous => previous && { ...previous, events: mergeEvents(previous.events, newest.events),
      works: { ...previous.works, ...newest.works } });
  }, [newest]);

  useLayoutEffect(() => {
    const log = timeline.current;
    const content = logContent.current;
    if (!active || !log || !content) return;
    log.scrollTop = followNewest.current ? log.scrollHeight : readingPosition.current;
    writtenTop.current = log.scrollTop;
    const observer = new ResizeObserver(scrollToLatest);
    observer.observe(content);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(scrollFrame.current);
      scrollFrame.current = 0;
    };
  }, [active, scrollToLatest]);

  useLayoutEffect(() => {
    const log = timeline.current;
    if (!active || !log) return;
    if (prependPosition.current) {
      const { height, top } = prependPosition.current;
      readingPosition.current = top + log.scrollHeight - height;
      prependPosition.current = undefined;
      log.scrollTop = readingPosition.current;
      writtenTop.current = log.scrollTop;
    } else if (previous.snapshot === undefined) {
      log.scrollTop = log.scrollHeight;
      writtenTop.current = log.scrollTop;
    } else scrollToLatest();
  }, [active, firstId, latestId, older?.older_before, preview?.id, previous.snapshot, scrollToLatest]);

  async function loadOlder() {
    if (!cursor || loadingOlder) return;
    const controller = new AbortController();
    historyRequest.current = controller;
    setLoadingOlder(true);
    setHistoryError('');
    try {
      const page = await roleTimeline(groupId, role, work, controller.signal, cursor);
      if (controller.signal.aborted) return;
      if (timeline.current) prependPosition.current = { height: timeline.current.scrollHeight, top: timeline.current.scrollTop };
      stopFollowing();
      setOlder(previous => ({ ...page, events: mergeEvents(page.events, previous?.events ?? [], newest?.events ?? []),
        works: { ...page.works, ...previous?.works, ...newest?.works } }));
    } catch (cause) {
      if (!controller.signal.aborted) setHistoryError(cause instanceof Error ? cause.message : '历史消息加载失败');
    } finally {
      if (!controller.signal.aborted) setLoadingOlder(false);
    }
  }

  const slash = /^\/(?:[a-z][a-z0-9_-]*)?$/i.test(draft.trim());
  const commandPrefix = draft.trim().slice(1).toLowerCase();
  const choices = slash ? commands.filter(({ name }) => name.startsWith(commandPrefix)) : [];
  const menuOpen = !busy && !commandMenuDismissed && choices.length > 0;

  function changeDraft(value: string) {
    setDraft(value);
    setCommandChoice(0);
    setCommandMenuDismissed(false);
  }

  async function runCommand(name: Command) {
    if (busy) return;
    setBusy(true);
    setError('');
    setCommandResult(undefined);
    try {
      setCommandResult(await executeRoleCommand(groupId, role, name, work));
      changeDraft('');
    } catch (cause) {
      setCommandMenuDismissed(true);
      setError(cause instanceof Error ? commandError(cause.message) : '命令执行失败');
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    if (busy || !draft.trim()) return;
    if (slash) {
      const choice = menuOpen ? choices[commandChoice] : commands.find(({ name }) => name === commandPrefix);
      if (choice) await runCommand(choice.name);
      else setError('找不到这个对话命令。输入 / 查看可用命令。');
      return;
    }
    if (!available) return;
    setCommandResult(undefined);
    setBusy(true);
    setError('');
    try {
      if (canSendLive) await sendConversationMessage(groupId, liveChat.work_id, role, draft.trim());
      else {
        await sendRoleMessage(groupId, role, draft.trim(), work ?? undefined);
        onDirect();
      }
      setDraft('');
      followNewest.current = true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '发送失败');
    } finally {
      setBusy(false);
      live.reload();
    }
  }

  const lastStatus = statusEvent?.kind === 'status' ? statusEvent.data.status : null;
  const lastWork = last && works[last.work_id];
  const status = working ? `${working}${canSendLive ? ' · 可留言' : ''}` : liveChat ? chatLabels[liveChat.state] :
    (stageFailure || lastStatus === 'failed') ? '运行失败' :
    (['running', 'retrying'].includes(lastStatus ?? '') && (!lastWork || lastWork.status === 'ANALYZING')) ?
      (lastStatus === 'retrying' ? '重试中' : '沙盒运行中') : lastWork?.status === 'QUEUED' ? '等待运行' :
      direct ? '离线 · 可留言' : upcoming ? '等待研究事件' : '沙盒未启动';
  return <section className="napcat-surface flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-lg" aria-label={`${roleNames[role]}对话`}>
    <div className="flex min-h-9 shrink-0 flex-wrap items-center justify-between gap-x-2 border-b border-[var(--line-soft)] px-3 py-1.5 text-xs">
      <span className="font-semibold">{roleNames[role]}</span>
      <div className="qa-muted inline-flex items-center gap-1.5" role="status">
        {working && <RoleActivityIcon />}{status}
      </div>
    </div>
    <motion.div ref={timeline} className="nw-scrollbar min-h-0 flex-1 overflow-y-auto overscroll-contain px-3 py-3 [overflow-anchor:none] sm:px-4" tabIndex={0}
      initial={false} animate={{ opacity: active || reducedMotion ? 1 : 0.7 }}
      transition={{ duration: active && !reducedMotion ? 0.12 : 0, ease: 'easeOut' }}
      aria-label={`${roleNames[role]}消息记录`}
      onWheel={event => { if (event.deltaY < 0) stopFollowing(); }}
      onTouchMove={() => { if (scrollFrame.current) stopFollowing(); }}
      onScroll={event => {
        if (!active) return;
        const log = event.currentTarget;
        readingPosition.current = log.scrollTop;
        const programmatic = Math.abs(log.scrollTop - (writtenTop.current ?? -100)) < 1;
        if (programmatic || log.clientHeight === 0) return;
        stopFollowing();
        followNewest.current = log.scrollHeight - log.scrollTop - log.clientHeight < 28;
      }}>
      <div ref={logContent}>
        <QueryFeedback {...live} />
        {cursor && <div className="mb-2 text-center"><Button data-nw-ui size="sm" variant="light" isLoading={loadingOlder} onPress={() => void loadOlder()}>
          加载更早消息
        </Button></div>}
        {historyError && <p className="text-danger text-xs" role="alert">{historyError}</p>}
        {messages.length || preview ? <ol className="flex min-w-0 flex-col gap-2 p-0">
          {messages.map(({ event, execution }, index) => {
            return <Fragment key={event.id}>
              {!work && messages[index - 1]?.event.work_id !== event.work_id && <li className="qa-muted flex flex-wrap items-baseline gap-x-2 border-b border-[var(--line-soft)] py-1 text-xs">
                <Link className="qa-link" to={workPath(groupId, event.work_id, role)}>{workLabels[works[event.work_id]?.kind ?? 'meeting'] ?? '会话'}</Link>
                <time dateTime={works[event.work_id]?.as_of ?? event.at}>{displayTime(works[event.work_id]?.as_of ?? event.at)}</time>
              </li>}
              {execution ? <ExecutionRow execution={execution} arrival={arrival} /> :
                <Event event={event} arrivalDelay={arrival(event.id)} revealedHeight={seenReply.current &&
                  matchesReply(event, seenReply.current.preview) ? seenReply.current.height : undefined} />}
            </Fragment>;
          })}
          {preview && <ReplyPreview key={`preview/${preview.id}`} preview={preview} role={role} progressive={!reducedMotion}
            onBodyReveal={height => { if (seenReply.current?.preview.id === preview.id) seenReply.current.height = height; }} />}
        </ol> : newest && <div className="grid h-full min-h-16 place-items-center"><p className="qa-muted text-sm">{work ? '该角色在本任务没有过程记录' : '暂无消息'}</p></div>}
      </div>
    </motion.div>
    <div className="grid shrink-0 gap-1 border-t border-[var(--line-soft)] px-2 py-2 sm:px-3">
      {error && <p className="text-danger" role="alert">{error}</p>}
      {commandResult && <CommandFeedback result={commandResult} reasonText={code => reasons[code] ?? '任务已记录停止原因。'} />}
      {menuOpen && <CommandMenu choices={choices} selected={commandChoice} onSelect={name => void runCommand(name)} />}
      <ChatInput label={`发给${roleNames[role]}`} text={draft} onTextChange={changeDraft} onSend={() => void send()} disabled={false} busy={busy}
        canSubmit={!!draft.trim() && (available || slash)} placeholder={available ? '输入消息，/ 查看命令' : '沙盒暂不可发送，/ 查看命令'}
        onShortcut={event => {
          if (!menuOpen) return;
          if (event.key === 'Escape') {
            event.preventDefault();
            setCommandMenuDismissed(true);
          } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            const offset = event.key === 'ArrowDown' ? 1 : -1;
            setCommandChoice(previous => (previous + choices.length + offset) % choices.length);
          }
        }} />
    </div>
  </section>;
}

export default function GroupConversations({ groupId, upcoming, direct }: { groupId: string; upcoming: boolean; direct: boolean }) {
  const displayTime = useDisplayTime();
  const [params, setParams] = useSearchParams();
  const role = roles.find(item => item === params.get('role')) ?? 'researcher';
  const work = params.get('work');
  const { items, offline } = useActivities();
  const room = useResource(`${groupId}?summary_only=true${work ? `&work=${encodeURIComponent(work)}` : ''}`, conversation, 2_000, { cache: false });
  const setView = (nextRole: Role, id = work) => {
    const next = new URLSearchParams({ role: nextRole });
    if (id) next.set('work', id);
    setParams(next);
  };
  const meeting = room.data?.meeting;
  const roleActivity = new Map<Role, (typeof items)[number]>();
  if (!offline) for (const item of items) {
    if (item.kind === 'conversation' && item.role && item.group_id === groupId && (!work || item.target_id === work)) {
      roleActivity.set(item.role, item);
    }
  }
  const working = (member: Role) => {
    const item = roleActivity.get(member);
    if (item) return isActivityRunning(item.phase) ? activityPhaseLabel(item.phase) : undefined;
    return !room.error && meeting?.status === 'ANALYZING' && meeting.stages?.[member]?.status === 'RUNNING' ? '运行中' : undefined;
  };
  const explanation = meeting?.reason || meeting?.result.reason;
  const proposal = meeting?.result.proposal;
  const failures = roles.flatMap(member => {
    const stage = meeting?.stages?.[member];
    const fallback = room.data?.events.filter(event => event.role === member && event.kind === 'status').at(-1);
    const code = stage?.status === 'FAILED' ? stage.reason ?? 'DSH_TURN_FAILED' :
      fallback?.kind === 'status' && fallback.data.status === 'failed' ? fallback.data.reason ?? 'DSH_TURN_FAILED' : null;
    return code ? [{ member, ...roleFailure(member, code, stage?.initial_complete, stage?.diagnostic) }] : [];
  });
  const meetingFailure = meeting?.status === 'FAILED' && meeting.reason;
  const interrupted = meeting?.status === 'FAILED' || meeting?.status === 'COMPLETED' && failures.length > 0;
  return <div className="flex h-[calc(100cqh-8rem)] min-h-[24rem] min-w-0 flex-col gap-2">
    {work && <div className="flex shrink-0 items-center gap-2">
      <Button data-nw-ui size="sm" variant="light" onPress={() => setView(role, null)}>返回完整时间线</Button>
    </div>}
    <QueryFeedback {...room} />
    {room.data && <section aria-label="会议摘要" aria-live="polite" className="napcat-surface grid shrink-0 gap-2 rounded-xl px-3 py-2.5 text-xs sm:px-4">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          {!work && meeting && <span className="qa-muted">最近任务</span>}
          <p className={`rounded-lg px-2.5 py-1 font-semibold ${interrupted
            ? 'bg-[var(--red-3)] text-[var(--red-11)]' : 'bg-[var(--plum-3)] text-[var(--plum-12)]'}`}>
            {meeting ? `${workLabels[meeting.kind ?? 'meeting'] ?? '会话'} · ${interrupted ? '未完成' : meetingStatus[meeting.status] ?? meeting.status}` :
              room.data.meeting_id ? '最近一场沙盒会话' : upcoming ? '等待研究事件' : '还没有研究记录。'}
          </p>
          {meeting?.result.verdict && !interrupted && <p className="font-medium">{verdicts[meeting.result.verdict] ?? meeting.result.verdict}</p>}
          {meeting && <div className="qa-muted inline-flex flex-wrap items-baseline gap-x-1.5">
            <span>时间</span><time className="tabular-nums" dateTime={meeting.as_of}>{displayTime(meeting.as_of)}</time>
          </div>}
        </div>
        {meetingFailure && !failures.some(item => item.code === meetingFailure) && <FailureNotice failures={[{ stage: '会议运行', code: meetingFailure }]} />}
        {failures.length > 0 && <FailureNotice failures={failures} />}
        {meeting?.kind === 'bootstrap' && interrupted && <p className="qa-muted">本轮监控条件未生效。</p>}
        {!interrupted && explanation && <p className="qa-muted max-h-24 w-full overflow-auto [overflow-wrap:anywhere]">{reasons[explanation] ?? explanation}</p>}
        {proposal && (proposal.kind === 'document' ? <Link className="qa-link" to={workspacePath(groupId, proposal.artifact)}>{proposal.artifact.title}</Link> :
          <p className="qa-muted w-full [overflow-wrap:anywhere]">{proposal.action === 'BUY' ? '买入' : '卖出'} {proposal.symbol} · {proposal.rationale}（只留档，未下单）</p>)}
        {meeting?.result.review_id && <Link className="qa-link" to={workPath(groupId, meeting.result.review_id, 'reviewer')}>查看关联评审</Link>}
        {meeting?.parent_id && <Link className="qa-link" to={workPath(groupId, meeting.parent_id)}>查看关联研究</Link>}
      </section>}
      <Tabs aria-label="角色会话" selectedKey={role} onSelectionChange={key => setView(key as Role)}
        disableAnimation destroyInactiveTabPanel={false} fullWidth
        classNames={{ base: 'shrink-0', tabList: 'bg-[var(--plum-3)]',
          tab: 'min-w-0 px-1 data-[selected=true]:bg-[var(--plum-5)] sm:px-3',
          tabContent: 'text-xs !text-[var(--mauve-11)] group-data-[selected=true]:!text-[var(--plum-12)] sm:text-sm',
          panel: 'flex min-h-0 min-w-0 flex-1 flex-col p-0 pt-0 data-[inert=true]:hidden' }}>
        {roles.map(member => {
          const phase = working(member);
          return <Tab key={member} title={<div className="relative inline-flex items-center whitespace-nowrap px-3.5" title={phase}>
            {phase && <div className="absolute start-0 inline-flex"><RoleActivityIcon /></div>}
            {roleNames[member]}
          </div>}>
            <RoleWindow key={`${member}/${work ?? ''}`} role={member} groupId={groupId} work={work}
              active={member === role} upcoming={upcoming} direct={direct} working={phase}
              stageFailure={work ? failures.find(item => item.member === member) : undefined}
              onDirect={() => { if (work) setView(member, null); }} />
          </Tab>;
        })}
      </Tabs>
  </div>;
}
