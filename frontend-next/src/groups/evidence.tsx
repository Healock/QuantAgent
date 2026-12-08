import { useId } from 'react';
import DisplayCard from '../napcat/components/display_card/container';
import { useDisplayTime } from '../system/display-time';

type EvidenceEntry = {
  key: string; kind: string; scope?: unknown; source?: unknown;
  observed_at?: string | null; data_time?: string | null; data_window?: unknown;
  is_after_cutoff?: boolean | null; summary?: unknown;
};
export type Evidence = { mode?: string | null; cutoff_at?: string | null; entries: EvidenceEntry[]; manifest_hash?: string | null };

const kindNames: Record<string, string> = {
  market: '行情', news: '新闻', macro: '宏观', account: '账户', factor: '因子', strategy: '策略', backtest: '回测',
};
const modes: Record<string, string> = { live: '实时研究', fixed: '固定截点', replay: '历史回放' };
const fieldNames: Record<string, string> = {
  start_at: '开始', end_at: '结束', operation: '工具操作', start: '开始', end: '结束', from: '起点', to: '终点', count: '数量', symbol: '标的', timeframe: '周期',
  provider: '供应商', source: '来源', title: '标题', text: '内容', tool: '工具',
};

function valueText(value: unknown, asDate: ReturnType<typeof useDisplayTime>): string {
  if (value == null || value === '') return '—';
  if (typeof value === 'string') return asDate(value);
  if (Array.isArray(value)) return value.map(item => valueText(item, asDate)).join(' · ') || '—';
  if (typeof value === 'object') return Object.entries(value).map(([key, item]) =>
    `${fieldNames[key] ?? key}：${valueText(item, asDate)}`).join(' · ') || '—';
  return String(value);
}

export function EvidenceManifest({ evidence }: { evidence?: Evidence | null }) {
  const asDate = useDisplayTime();
  const titleId = useId();
  const entries = [...(evidence?.entries ?? [])].sort((a, b) => (a.observed_at ?? '').localeCompare(b.observed_at ?? ''));
  return <section aria-labelledby={titleId}>
    <DisplayCard title={<span id={titleId}>研究证据</span>}>
      {evidence ? <>
        <dl className="qa-facts">
          <div><dt>证据模式</dt><dd>{evidence.mode ? (modes[evidence.mode] ?? evidence.mode) : '—'}</dd></div>
          <div><dt>证据截点</dt><dd>{asDate(evidence.cutoff_at)}</dd></div>
          <div><dt>清单哈希</dt><dd className="font-mono text-xs">{evidence.manifest_hash || '—'}</dd></div>
        </dl>
        {entries.length ? <ol aria-label="证据时间线" className="qa-g-list">
          {entries.map(entry => <li key={entry.key}>
            <div className="w-full min-w-0">
              <div className="flex flex-wrap items-baseline gap-x-3">
                <strong>{kindNames[entry.kind] ?? entry.kind}</strong>
                {entry.is_after_cutoff === true && <span className="font-semibold text-warning-700">截点之后</span>}
              </div>
              <p className="font-mono text-xs qa-muted">{entry.key}</p>
              {entry.summary != null && <p className="mt-1 whitespace-pre-wrap">{valueText(entry.summary, asDate)}</p>}
              <dl className="qa-facts">
                <div><dt>范围</dt><dd>{valueText(entry.scope, asDate)}</dd></div>
                <div><dt>来源</dt><dd>{valueText(entry.source, asDate)}</dd></div>
                <div><dt>观察时间</dt><dd>{asDate(entry.observed_at)}</dd></div>
                <div><dt>数据时间</dt><dd>{asDate(entry.data_time)}</dd></div>
                <div><dt>数据窗口</dt><dd>{valueText(entry.data_window, asDate)}</dd></div>
              </dl>
            </div>
          </li>)}
        </ol> : <p className="qa-muted">证据清单暂无条目。</p>}
      </> : <p className="qa-muted">本轮暂无证据清单。</p>}
    </DisplayCard>
  </section>;
}
