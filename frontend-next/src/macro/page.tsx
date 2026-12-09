import { useId, useState, type FormEvent } from 'react';
import { Button } from '@heroui/button';
import { Link } from 'react-router-dom';
import { resourceRead, resourceWrite } from '../api';
import DisplayCard from '../napcat/components/display_card/container';
import { ConfigInput, ConfigSelect } from '../napcat/components/network_edit/fields';
import { useDisplayTime } from '../system/display-time';
import { useResource } from '../useResource';
import { PageHeading, QueryFeedback } from '../workspace';

const root = '/api/macro';
type Sources = { sources: Record<string, { publisher: string; kind: string; coverage: string; enabled: boolean; event_type?: string }> };
type Version = { source: string; observed_at: string; provider_updated_at?: string; revision: string; scheduled_at?: string;
  actual_release_at?: string; values?: Record<string, unknown>; missing_reasons?: unknown; missing?: unknown };
type MacroEvent = { event_id: string; title: string; type: string; event_day: string; report_period?: string; scheduled_at?: string;
  actual_release_at?: string; sources: { versions: Version[]; older_versions_omitted: boolean }[]; conflicts: string[] };
type Results = { cutoff_at: string; status: string; truncated: boolean; sources: Record<string, string>; limitations?: string; events: MacroEvent[] };
const readSources = (_: string, signal: AbortSignal) => resourceRead<Sources>(root + '/sources', signal);
const states: Record<string, string> = { ok: '正常', partial: '部分可用', unavailable: '不可用', archive_only: '仅归档',
  disabled: '未启用', not_applicable: '不适用', no_observations: '暂无观测' };
const values = { previous: '前值', forecast: '预期', actual: '实际值', revised: '修订值', surprise: '超预期幅度' };
const kinds: Record<string, string> = { calendar: '经济日历', original_release: '官方公布', vendor_calendar: '供应商日历', calendar_and_original_release: '日历与官方公布' };
const optional: Record<string, string> = {
  okx_calendar: '引擎环境变量 QUANTAGENT_MACRO_OKX_KEY、QUANTAGENT_MACRO_OKX_SECRET、QUANTAGENT_MACRO_OKX_PASSPHRASE',
  trading_economics: '引擎环境变量 QUANTAGENT_MACRO_TE_KEY',
};
const valueText = (value: unknown): string => {
  if (value == null || value === '') return '—';
  if (Array.isArray(value)) return value.map(valueText).join(' · ') || '—';
  if (typeof value === 'object') return Object.entries(value).map(([key, item]) => key + ' · ' + valueText(item)).join(' / ') || '—';
  return String(value);
};

export function MacroSources() {
  const query = useResource('macro-sources', readSources);
  return <DisplayCard title="宏观数据设置"
    enableSwitch={<Button as={Link} to="/macro" role="link" data-nw-ui size="sm" variant="light">宏观日历</Button>}>
    <QueryFeedback {...query} />
    <ul className="qa-g-list">{Object.entries(query.data?.sources ?? {}).map(([key, source]) => <li key={key}>
      <div className="min-w-0"><strong>{source.publisher}{source.event_type && ' · ' + source.event_type}</strong>
        <p className="qa-muted">{kinds[source.kind] ?? source.kind} · {source.coverage}</p>
        {optional[key] && <p className="qa-muted text-xs">{optional[key]}</p>}
      </div><span>{source.enabled ? '已启用' : '未启用'}</span>
    </li>)}</ul>
  </DisplayCard>;
}

function SourceVersion({ row }: { row: Version }) {
  const asDate = useDisplayTime();
  return <div className="border-t border-[var(--line-soft)] py-2">
    <dl className="qa-facts">
      <div><dt>采集时间</dt><dd>{asDate(row.observed_at)}</dd></div>
      <div><dt>来源更新时间</dt><dd>{asDate(row.provider_updated_at)}</dd></div>
      <div><dt>发布时间</dt><dd>{asDate(row.actual_release_at ?? row.scheduled_at)}</dd></div>
      {Object.entries(values).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{valueText(row.values?.[key])}</dd></div>)}
      <div><dt>修订标识</dt><dd className="font-mono text-xs">{row.revision ?? '—'}</dd></div>
    </dl>
    {(row.missing_reasons ?? row.missing) != null ? <p className="qa-muted">缺失原因 · {valueText(row.missing_reasons ?? row.missing)}</p>
      : Object.keys(values).some(key => row.values?.[key] == null) && <p className="qa-muted">缺失字段暂无来源说明。</p>}
  </div>;
}

function EventCard({ event }: { event: MacroEvent }) {
  const asDate = useDisplayTime();
  return <DisplayCard title={event.title}>
    <p className="qa-muted">{event.type} · {event.event_day}{event.report_period && ' · 数据期 ' + event.report_period}
      {(event.actual_release_at || event.scheduled_at) && ' · ' + asDate(event.actual_release_at ?? event.scheduled_at)}</p>
    {!!event.conflicts?.length && <p className="font-semibold">各来源存在差异 · {event.conflicts.join(' · ')}</p>}
    <ul className="qa-g-list">{event.sources.map(({ versions, older_versions_omitted }) => {
      const latest = versions.at(-1);
      return latest && <li key={latest.source + latest.revision}>
        <div className="w-full min-w-0"><strong>{latest.source}</strong>
          <SourceVersion row={latest} />
          {(versions.length > 1 || older_versions_omitted) && <details><summary>查看历史版本</summary>
            {versions.slice(0, -1).reverse().map(item => <SourceVersion key={item.revision} row={item} />)}
            {older_versions_omitted && <p className="qa-muted">服务端省略了更早的版本。</p>}
          </details>}
        </div>
      </li>;
    })}</ul>
  </DisplayCard>;
}

export default function MacroPage() {
  const formId = useId();
  const asDate = useDisplayTime();
  const today = new Date().toISOString().slice(0, 10);
  const [start, setStart] = useState(today);
  const [end, setEnd] = useState(today);
  const [mode, setMode] = useState('research');
  const [cutoff, setCutoff] = useState('');
  const [type, setType] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<Results>();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError(''); setResult(undefined);
    if (cutoff && mode === 'as_of' && (!/T.*(?:Z|[+-]\d{2}:\d{2})$/i.test(cutoff) || Number.isNaN(Date.parse(cutoff)))) {
      setError('请输入含时区偏移的 ISO 8601 截点。'); return;
    }
    setBusy(true);
    try {
      setResult(await resourceWrite<Results>(root + '/query', 'POST', { start_date: start, end_date: end, mode, region: 'US',
        ...(type ? { event_type: type } : {}), ...(mode === 'as_of' && cutoff ? { cutoff_at: new Date(cutoff).toISOString() } : {}) }));
    } catch (cause) { setError(cause instanceof Error ? cause.message : '宏观查询失败。'); }
    finally { setBusy(false); }
  }
  return <><PageHeading label="RESEARCH / MACRO" title="宏观日历" action={<Link className="qa-link" to="/system">数据源设置</Link>} />
    <DisplayCard title="美国经济事件" action={
      <Button data-nw-ui type="submit" form={formId} color="primary" isLoading={busy}>查询日历</Button>
    }>
      <form id={formId} className="space-y-3" onSubmit={submit}>
        <div className="grid gap-3 sm:grid-cols-2">
          <ConfigInput label="开始日期（UTC）" type="date" value={start} onValueChange={setStart} isRequired isDisabled={busy} />
          <ConfigInput label="结束日期（UTC）" type="date" min={start} value={end} onValueChange={setEnd} isRequired isDisabled={busy} />
          <ConfigSelect label="查询模式" value={mode} onValueChange={setMode} isDisabled={busy} disallowEmptySelection
            options={[{ key: 'research', label: '当前视图' }, { key: 'as_of', label: '截至某时的归档' }]} />
          <ConfigSelect label="事件类型" value={type || 'all'} onValueChange={value => setType(value === 'all' ? '' : value)} isDisabled={busy} disallowEmptySelection
            options={[{ key: 'all', label: '全部事件' }, ...['CPI', 'PPI', 'EMPLOYMENT', 'PCE', 'FOMC'].map(key => ({ key, label: key }))]} />
        </div>
        {mode === 'as_of' && <ConfigInput label="观察截点" placeholder="2026-12-01T12:00:00Z" value={cutoff} onValueChange={setCutoff} isDisabled={busy} />}
        {error && <p className="nw-error" role="alert">{error}</p>}
      </form>
    </DisplayCard>
    {result && <>
      <DisplayCard title="查询覆盖范围"><p role="status">{states[result.status] ?? result.status} · 观察截点 {asDate(result.cutoff_at)}</p>
        <p className="qa-muted break-words">{Object.entries(result.sources).map(([key, status]) => key + ' · ' + (states[status] ?? status)).join(' / ')}</p>
        {result.limitations && <p className="qa-muted mt-1">{result.limitations}</p>}
        {result.truncated && <p>结果已截断。可缩小日期范围后重试。</p>}
        {!result.events.length && <p className="qa-muted">没有符合条件的观测。</p>}
      </DisplayCard>
      {result.events.map(event => <EventCard key={event.event_id} event={event} />)}
    </>}
  </>;
}
