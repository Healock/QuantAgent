import { memo } from 'react';
import TailwindMarkdown from '../napcat/components/tailwind_markdown';
import type { Role } from './api';

const directions: Record<string, string> = { BUY: '买入', SELL: '卖出', HOLD: '观望' };
const revisions: Record<string, string> = { MAINTAIN: '维持原判', REVISE: '修正原判', ABSTAIN: '弃权' };
const decisions: Record<string, string> = { SUBMIT: '提交提案', DEFER: '暂缓', REJECT: '不提交' };

const object = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === 'object' && !Array.isArray(value);
const hasText = (value: unknown): value is string => typeof value === 'string' && !!value.trim();
const label = (labels: Record<string, string>, key: unknown) =>
  typeof key === 'string' && Object.hasOwn(labels, key) ? labels[key] : undefined;

type Reply = { title: string; rows: [string, string][]; evidence: string[] };

function readReply(value: unknown, role: Role): Reply | null {
  if (!object(value) || !Array.isArray(value.evidence) || !value.evidence.length || !value.evidence.every(hasText)) return null;
  const evidence: string[] = value.evidence;
  if (role === 'researcher' && hasText(value.hypothesis) && hasText(value.invalidation) && hasText(value.methods_used)) {
    const rows: Reply['rows'] = [['主要判断', value.hypothesis], ['判断失效条件', value.invalidation], ['分析方法', value.methods_used]];
    if (value.proposal === null || value.proposal === undefined) rows.push(['提案', '未提出']);
    else if (object(value.proposal) && value.proposal.kind === 'document' && typeof value.proposal.revision_id === 'number') {
      rows.push(['资料提案', `工作区版本 #${value.proposal.revision_id}`]);
    }
    else if (object(value.proposal)) {
      const action = label(directions, value.proposal.action);
      const minutes = value.proposal.valid_minutes;
      if (!action || action === directions.HOLD || !hasText(value.proposal.rationale) || typeof minutes !== 'number') return null;
      rows.push(['交易提案', `${action} · 有效期 ${minutes} 分钟\n${value.proposal.rationale}`]);
    } else return null;
    return { title: '研究结论', rows, evidence };
  }
  if (role === 'reviewer' && hasText(value.reason)) {
    const action = label(directions, value.action);
    const revision = label(revisions, value.disposition);
    if (!action || ('disposition' in value && !revision)) return null;
    return { title: revision ? `复评 · ${revision}` : '独立初判', rows: [['方向', action], ['判断理由', value.reason]], evidence };
  }
  if (role === 'judge' && hasText(value.reason)) {
    const decision = label(decisions, value.verdict);
    if (decision) return { title: `终审 · ${decision}`, rows: [['决策理由', value.reason]], evidence };
  }
  return null;
}

export const ConversationReply = memo(function ConversationReply({ text, role, own }: { text: string; role?: Role; own?: boolean }) {
  const normalized = text.replace(/\r\n/g, '\n').trim();
  const jsonFence = /^ {0,3}```json[ \t]*\n([\s\S]*?)(^ {0,3}```[ \t]*(?:\n|$)|(?![\s\S]))/gim;
  const blocks = role ? [...normalized.matchAll(jsonFence)] : [];
  const bareObject = !!role && normalized.startsWith('{');
  const structured = bareObject || blocks.length > 0;
  let value: unknown;
  try {
    if (bareObject && !blocks.length) value = JSON.parse(normalized);
    else if (blocks.length === 1 && blocks[0][2]) value = JSON.parse(blocks[0][1]);
  } catch { value = null; }
  const reply = role && readReply(value, role);
  const prose = blocks.length ? normalized.replace(jsonFence, '\n').trim() : bareObject ? '' : text;
  return <div className="space-y-2 px-3 pb-3 pt-1 text-sm [overflow-wrap:anywhere]">
    {prose && (own ? <p className="whitespace-pre-wrap leading-relaxed">{prose}</p> : <TailwindMarkdown content={prose} />)}
    {structured && !reply && <p className="qa-muted">这条结构化回复无法显示为结论。</p>}
    {reply && <>
      <p className="font-semibold text-[var(--plum-11)]">{reply.title}</p>
      <dl className="space-y-2">
        {reply.rows.map(([name, value]) => <div key={name}>
          <dt className="qa-muted text-xs font-medium">{name}</dt>
          <dd><TailwindMarkdown content={value} /></dd>
        </div>)}
        <div><dt className="qa-muted text-xs font-medium">引用证据</dt>
          <dd className="leading-relaxed">{reply.evidence.map(ref => ref === 'market' ? '行情 K 线' : ref.startsWith('news:') ? `新闻 #${ref.slice(5)}` : ref).join('、')}</dd>
        </div>
      </dl>
    </>}
  </div>;
});
