import { getData, redirectToLogin } from '../api';
import { clearResourceCache } from '../resource-cache';

export const roles = ['researcher', 'reviewer', 'judge'] as const;
export type Role = typeof roles[number];
export const roleNames: Record<Role, string> = { researcher: '研究员', reviewer: '独立复核员', judge: '终审员' };
export type Route = { model_group_id: string; scene_id: string; instructions: string };
export type Manifest = { research_method: string; evidence_order: string; validation_steps: string };
export type Config = { architecture_id?: string | null; name: string; roles: Record<Role, Route>; manifest: Manifest };
export type MeetingConfig = { enabled?: boolean; mode?: "event" | "scheduled_research"; data_source_id?: string; symbol?: string; timeframe?: string; objective?: string; starts_at?: string };
export type Group = Config & { id: string; bot_ids: string[]; meeting_config?: MeetingConfig; watch?: { bootstrap?: string; reason?: string; rules?: Record<string, unknown>[] }; updated_at?: string };
export type ModelGroup = { id: string; name: string; bindings: { scene_id: string; scene_name: string; provider_name: string; model_name: string }[] };
export type Run = { id: string; bot_id: string; status: string; reason: string; source: { symbol: string; provider: string }; bar_time: string; trade_id: string | null; recap_status: string };
export type Stats = { net_return: number; max_drawdown: number; trade_count: number; risk_violations: number };
export type Lesson = { id: string; status: string; hypothesis: string; candidate_version_id: string; freeze_at: string | null; window_end: string | null;
  metrics: { reason?: string; screen?: { baseline: Stats; candidate: Stats }; final?: { baseline: Stats; candidate: Stats } } };
export type RunDetail = Run & {
  stages: Partial<Record<Role, { status: string; provider: string; model: string; elapsed_ms: number; input_tokens?: number; output_tokens?: number; reason?: string; output?: Record<string, string | string[]> }>>;
  settlement: Record<string, string>; evidence: unknown; news: unknown[]; market: unknown[]; lessons_used: Record<string, unknown>;
  action_runs: { role: Role; status: string; result: unknown }[];
  recap: { facts?: Record<string, string>; hypotheses?: string[]; actions?: Partial<Record<Role, string>> }; lessons: Lesson[];
};
export const base = '/api/agent-groups';
export const groupPath = (id: string) => `/groups/${encodeURIComponent(id)}`;
export const groupRuntimePath = (id: string, botId: string) => `${groupPath(id)}/runtime/${encodeURIComponent(botId)}`;
export const groups = (_: string, signal: AbortSignal) => getData<Group[]>(base, signal);
export const models = (_: string, signal: AbortSignal) => getData<ModelGroup[]>('/api/models/groups', signal);
export type ArchitectureOption = { id: string; name: string; status: 'pending_worker' | 'available' };
export type ConversationEvent = { id: string; role: Role; at: string } & (
  | { kind: 'message'; data: { text: string } }
  | { kind: 'user_message'; data: { text: string; status: 'queued' | 'accepted' | 'answered' | 'failed' } }
  | { kind: 'tool_call'; data: { name: string; call_id?: string } }
  | { kind: 'tool_result'; data: { text: string; failed: boolean; call_id?: string } }
  | { kind: 'model_request'; data: ModelRequest }
  | { kind: 'status'; data: { status: 'running' | 'idle' | 'failed'; reason?: string; diagnostic?: TurnDiagnostic; initial_complete?: boolean } }
  | { kind: 'status'; data: { status: 'finalizing'; budget_reason: 'calls' | 'time' | 'tokens' } }
  | { kind: 'status'; data: { status: 'retrying'; reason: string; attempt: number; max_attempts: number } }
);
export type ModelRequest = { index: number; requested_max_tokens?: number; input_tokens?: number; output_tokens?: number;
  reasoning_tokens?: number; stop_reason?: string; outcome: string; elapsed_ms: number; request_bytes?: number;
  request_limit_bytes?: number; request_bytes_incomplete?: boolean; reasoning?: string; request_kind?: 'regular' | 'compaction' | 'final';
  regular_calls?: number; regular_limit?: number; accounted_tokens?: number; token_budget?: number; compaction_calls?: number };
export type TimelineEvent = ConversationEvent & { work_id: string };
export type LiveReply = { id: string; work_id: string; at: string; text: string; thinking: boolean; reasoning?: string };
export type RoleTimeline = { events: TimelineEvent[]; older_before: string | null; preview?: LiveReply;
  live: { work_id: string; state: ChatState } | null;
  works: Record<string, { kind: string; status: string; as_of: string }> };
export function roleTimeline(group: string, role: Role, work: string | null, signal: AbortSignal, before?: string) {
  const query = new URLSearchParams();
  if (work) query.set('work', work);
  if (before) query.set('before', before);
  return getData<RoleTimeline>(`${base}/${encodeURIComponent(group)}/timeline/${role}${query.size ? '?' + query : ''}`, signal);
}
export function openRoleReply(group: string, role: Role, work: string | null) {
  const query = work ? `?work=${encodeURIComponent(work)}` : '';
  return new EventSource(`${base}/${encodeURIComponent(group)}/timeline/${role}/live${query}`);
}
export type PromptBudget = { stage: string; prompt_chars: number; limit_chars: number };
export function describePromptBudget({ stage, prompt_chars, limit_chars }: PromptBudget) {
  const stages: Record<string, string> = { blind_review: '盲评初判', reassessment: '揭盲复评', judge: '终审', researcher: '研究', reviewer: '复核' };
  return `${stages[stage] ?? '角色回复'} · QA 发送前拦截 · ${prompt_chars.toLocaleString('zh-CN')} / ${limit_chars.toLocaleString('zh-CN')} 字符`;
}
export type TurnDiagnostic = {
  end_kind: string; turn?: number; error_code?: string; cancel_kind?: string;
  stage?: string; prompt_chars?: number; limit_chars?: number;
  model_request?: { requested_max_tokens: number; output_tokens?: number; reasoning_tokens?: number };
};
export type ChatState = 'waiting' | 'ready' | 'busy' | 'closed';
export type WorkspaceRevision = { id: number; document_id: string; revision: number; kind: string; author: string; title: string;
  work_id: string; created_at: string; body?: string; provenance: Record<string, unknown> };
export type Proposal = { kind?: 'signal'; action: 'BUY' | 'SELL'; symbol: string; rationale: string; valid_until: string }
  | { kind: 'document'; artifact: WorkspaceRevision; backtest?: WorkspaceRevision };
export const workPath = (id: string, work?: string, role?: Role) => {
  const query = new URLSearchParams();
  if (work) query.set('work', work);
  if (role) query.set('role', role);
  return `${groupPath(id)}${query.size ? '?' + query : ''}`;
};
export const workspacePath = (id: string, item?: Pick<WorkspaceRevision, 'document_id' | 'revision'>, documentId?: string) => {
  const query = new URLSearchParams();
  if (item || documentId) query.set('document', item?.document_id ?? documentId ?? '');
  if (item) query.set('revision', String(item.revision));
  return `${groupPath(id)}/workspace${query.size ? '?' + query : ''}`;
};
export const workLabels: Record<string, string> = { chat: '人工留言', bootstrap: '初始化监控', study: '研究', review: '正式评审', meeting: '历史会议' };
export type Conversation = { meeting_id: string | null; events: ConversationEvent[]; truncated: boolean;
  chat_states?: Partial<Record<Role, ChatState>>;
  meeting?: { status: string; reason: string; as_of: string; kind?: string; parent_id?: string;
    stages?: Partial<Record<Role, { status: string; reason?: string | null; initial_complete?: boolean; diagnostic?: TurnDiagnostic }>>;
    result: { verdict?: string; reason?: string;
    proposal?: Proposal | null; review_id?: string } } };
export const architectureOptions = (_: string, signal: AbortSignal) => getData<ArchitectureOption[]>(`${base}/architecture-options`, signal);
export const conversation = (key: string, signal: AbortSignal) => {
  const [id, query] = key.split('?');
  return getData<Conversation>(`${base}/${encodeURIComponent(id)}/conversation${query ? '?' + query : ''}`, signal);
};
export const sendRoleMessage = (group: string, role: Role, text: string, replyTo?: string) =>
  write(`${base}/${encodeURIComponent(group)}/roles/${role}/messages`, 'POST', { text, reply_to: replyTo });
export const sendConversationMessage = (group: string, meeting: string, role: Role, text: string) =>
  write(`${base}/${encodeURIComponent(group)}/conversation/${encodeURIComponent(meeting)}/${role}/messages`, 'POST', { text });
export type Command = 'context' | 'reset' | 'compact' | 'status' | 'evidence';
export type CommandResult =
  | { command: 'context'; data: { summary: string | null; recent: { speaker: 'user' | 'agent'; text: string }[];
      reset: boolean; messages: number; message_limit: number;
      estimated_tokens: number; token_limit: number; metrics: { input_tokens: number | null; output_tokens: number | null; window: number | null;
        remaining: number | null; final_used: boolean; at: string } | null } }
  | { command: 'reset'; data: { changed: boolean } }
  | { command: 'compact'; data: { changed: boolean; before: number; after: number } }
  | { command: 'status'; data: { status: string | null; stage?: string | null; reason?: string;
      phase?: string | null; last?: string | null; tool?: string | null } }
  | { command: 'evidence'; data: { file_read: boolean; keys: string[]; read_keys: string[];
      references: string[]; has_manifest: boolean } | null };
export function executeRoleCommand(group: string, role: Role, command: Command, work: string | null): Promise<CommandResult> {
  return write(`${base}/${encodeURIComponent(group)}/roles/${role}/commands`, 'POST', { command, work_id: work });
}
export const groupRuns = (id: string, signal: AbortSignal) => getData<Run[]>(`${base}/${encodeURIComponent(id)}/runs`, signal);
export const runDetail = (key: string, signal: AbortSignal) => {
  const [group, run] = key.split('/').map(encodeURIComponent);
  return getData<RunDetail>(`${base}/${group}/runs/${run}`, signal);
};

export async function write(url: string, method: string, data?: unknown) {
  const response = await fetch(url, { method, headers: data === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data) });
  const body = await response.json().catch(() => null);
  if (!response.ok) redirectToLogin(body);
  if (!response.ok || body?.status !== 'success') {
    const message = typeof body?.detail === 'string' ? body.detail : Array.isArray(body?.detail)
      ? body.detail.map((item: { msg?: string }) => item.msg).filter(Boolean).join('；') : '';
    throw new Error(message || `请求失败（HTTP ${response.status}）`);
  }
  clearResourceCache();
  return body.data;
}
