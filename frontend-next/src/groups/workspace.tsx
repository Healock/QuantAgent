import { useId, useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Button } from '@heroui/button';
import { ModalBody, ModalFooter } from '@heroui/modal';
import DisplayCard from '../napcat/components/display_card/container';
import { ConfigTextarea } from '../napcat/components/network_edit/fields';
import ConfigModal from '../napcat/network_form_modal';
import { getData } from '../api';
import { useResource } from '../useResource';
import { useDisplayTime } from '../system/display-time';
import { PageHeading, QueryFeedback } from '../workspace';
import { base, groupPath, workPath, workspacePath, write, type WorkspaceRevision } from './api';

export function ResearchTopic({ groupId, reviewId, replay, disabled }: {
  groupId: string; reviewId?: string; replay?: { id: string; cutoff: string }; disabled?: boolean;
}) {
  const navigate = useNavigate();
  const form = useId();
  const format = useDisplayTime();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const label = replay ? '按存档回放' : reviewId ? '补充证据' : '提交研究议题';
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !text.trim()) return;
    setBusy(true); setError('');
    try {
      const path = reviewId ? `research/${encodeURIComponent(reviewId)}/supplements` : 'topics';
      const result = await write(`${base}/${encodeURIComponent(groupId)}/${path}`, 'POST', { text: text.trim(),
        ...(replay ? { replay_from_work_id: replay.id, cutoff_at: replay.cutoff } : {}) });
      setOpen(false); setText('');
      navigate(workPath(groupId, result.id, reviewId ? 'reviewer' : 'researcher'));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '提交失败。');
    } finally { setBusy(false); }
  }
  return <>
    <Button data-nw-ui variant="light" color="primary" size="sm" isDisabled={disabled} onPress={() => setOpen(true)}>{label}</Button>
    {open && <ConfigModal title={label} busy={busy} onClose={() => setOpen(false)}>
      <ModalBody><form id={form} className="grid gap-3" onSubmit={submit}>
        <p className="qa-muted">{replay ? `仅使用 ${format(replay.cutoff)} 前平台已观测的存档，只生成研究结论。` :
          reviewId ? '补充证据会开启一轮独立评审，不覆盖原结论。' : '由研究员先处理；有明确提案才会进入评审。'}</p>
        <ConfigTextarea label={reviewId ? '新增证据' : '议题'} placeholder={reviewId ? '说明新事实及其来源' : '例如：检查近期突破是否有量能支撑，并记录失效条件。'}
          value={text} onValueChange={setText} maxLength={2000} isDisabled={busy} />
        {error && <p className="nw-error" role="alert">{error}</p>}
      </form></ModalBody>
      <ModalFooter><Button data-nw-ui variant="light" onPress={() => setOpen(false)} isDisabled={busy}>取消</Button>
        <Button data-nw-ui type="submit" form={form} color="primary" isLoading={busy} isDisabled={!text.trim()}>提交</Button></ModalFooter>
    </ConfigModal>}
  </>;
}

const load = (url: string, signal: AbortSignal) => getData<{ items: WorkspaceRevision[]; document?: WorkspaceRevision }>(url, signal);
const kinds: Record<string, string> = { note: '研究笔记', strategy: '策略代码', backtest: '回测记录' };
const backtestStatus: Record<string, string> = { RUNNING: '运行中', COMPLETED: '已完成', REJECTED: '未通过校验',
  INSUFFICIENT_DATA: '样本不足', INTERRUPTED: '已中断', ERROR: '失败', FAILED: '失败' };
function WorkspaceBody({ document }: { document: WorkspaceRevision }) {
  const format = useDisplayTime();
  if (document.kind !== 'backtest') return <pre className={`whitespace-pre-wrap [overflow-wrap:anywhere] ${document.kind === 'note' ? 'font-sans' : 'font-mono'}`}>{document.body}</pre>;
  try {
    const result = JSON.parse(document.body ?? '{}');
    const percent = (number: unknown) => typeof number === 'number' ? `${(number * 100).toFixed(2)}%` : '—';
    return <div className="grid gap-3"><strong>{backtestStatus[result.status] ?? '结果未知'}</strong>
      {result.metrics && <dl className="qa-facts">
        <div><dt>净收益</dt><dd>{percent(result.metrics.net_return)}</dd></div>
        <div><dt>最大回撤</dt><dd>{percent(result.metrics.max_drawdown)}</dd></div>
        <div><dt>成交数</dt><dd>{result.metrics.trade_count ?? '—'}</dd></div>
      </dl>}
      {Boolean(document.provenance.start && document.provenance.end) && <p className="qa-muted">数据区间：
        {format(String(document.provenance.start))} → {format(String(document.provenance.end))}</p>}
      {Array.isArray(result.validation_errors) && result.validation_errors.map((line: string, index: number) => <p key={index}>{line}</p>)}
    </div>;
  } catch { return <p>无法读取回测结果。</p>; }
}
export function GroupWorkspace() {
  const { groupId = '' } = useParams();
  const [params] = useSearchParams();
  const date = useDisplayTime();
  const query = useResource(`${base}/${encodeURIComponent(groupId)}/workspace?${params}`, load, 3000);
  const selected = query.data?.document;
  const offset = Math.max(0, Number(params.get('offset')) || 0);
  const shift = (value: number) => {
    const next = new URLSearchParams(params);
    next.set('offset', String(value));
    return `${workspacePath(groupId)}?${next}`;
  };
  return <div className="grid gap-4">
    <Link className="qa-link" to={groupPath(groupId)}>← 返回小组</Link>
    <PageHeading label="WORKSPACE" title="共享工作区">小组成员可读取资料并发布新版本，历史版本保留不变。</PageHeading>
    <QueryFeedback {...query} />
    {selected && <DisplayCard title={selected.title}>
      <p className="qa-muted mb-3">{kinds[selected.kind]} · 第 {selected.revision} 版 · {date(selected.created_at)}</p>
      <WorkspaceBody document={selected} />
      <p className="mt-3"><Link className="qa-link" to={workPath(groupId, selected.work_id)}>查看关联会话</Link></p>
    </DisplayCard>}
    <DisplayCard title={selected ? '版本记录' : '最近修改'}>
      {selected && <Link className="qa-link" to={workspacePath(groupId)}>全部资料</Link>}
      {query.data?.items.length === 0 && <p className="qa-muted">暂无资料。</p>}
      <ul className="qa-g-list">{query.data?.items.map(row => <li key={row.id}>
        <Link className="qa-link" to={workspacePath(groupId, row)}>{selected ? `第 ${row.revision} 版` : row.title}</Link>
        <span>{kinds[row.kind]} · {date(row.created_at)}</span>
      </li>)}</ul>
      {(offset > 0 || (query.data?.items.length ?? 0) >= 50) && <div className="flex gap-3 py-2">
        {offset > 0 && <Link className="qa-link" to={shift(offset - 50)}>上一页</Link>}
        {(query.data?.items.length ?? 0) >= 50 && <Link className="qa-link" to={shift(offset + 50)}>下一页</Link>}
      </div>}
    </DisplayCard>
  </div>;
}
