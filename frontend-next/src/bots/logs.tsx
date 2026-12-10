import { useDisplayTime } from '../system/display-time';
import DisplayCard from '../napcat/components/display_card/container';
import { useResource } from '../useResource';
import { loadEvents, loadOpenClaw, loadSandbox } from './api';

export const logSources = [
  { key: 'events', label: 'QuantAgent 事件', load: loadEvents },
  { key: 'sandbox', label: 'Sandbox 日志', load: loadSandbox },
  { key: 'openclaw', label: 'OpenClaw 会话', load: loadOpenClaw },
] as const;
export type LogSource = typeof logSources[number]['key'];

const bySource = { events: logSources[0], sandbox: logSources[1], openclaw: logSources[2] };

export function BotLogs({ botId, source }: { botId: string; source: LogSource }) {
  const { label, load } = bySource[source];
  return <LogPanel key={`${botId}:${source}`} label={label} botId={botId} load={load} />;
}

function LogPanel({ label, botId, load }: { label: string; botId: string; load: typeof loadEvents }) {
  const displayTime = useDisplayTime();
  const { data, error, loading, reload } = useResource(botId, load, 3000, { cache: false });
  return <DisplayCard title={label} enableSwitch={<button onClick={reload}>刷新日志</button>}>
    {error && <p role="alert" className="nw-error mb-2">{error}</p>}
    {loading && <p role="status" className="qa-muted py-2">正在读取日志…</p>}
    {data?.notes?.map((note, index) => <p className="qa-muted mb-2" key={index}>{note}</p>)}
    {data && (data.lines.length ? <div className="qa-terminal" tabIndex={0} role="region" aria-label={label}>
      {data.lines.map(line => <div key={line.id} className="qa-terminal-line">
        <strong>{line.timestamp ? `${displayTime(line.timestamp)}  ` : ''}{line.title}</strong>{line.text && <pre>{line.text}</pre>}
        {line.payload !== undefined && <pre>{JSON.stringify(line.payload,
          (_key, item) => typeof item === 'string' && item ? displayTime(item) : item, 2)}</pre>}
      </div>)}
    </div> : <p className="qa-muted py-2">{data.empty || '暂无日志。'}</p>)}
  </DisplayCard>;
}
