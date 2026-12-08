import { getData } from '../api';

export type Bot = {
  id: string;
  name: string;
  description: string | null;
  mode: 'SIMULATION' | 'LIVE';
  status: 'RUNNING' | 'STOPPED' | 'ERROR';
  allowed_symbols: string[];
  data_source_error?: string | null;
  resolved_market_config?: { provider?: string; symbol?: string; timeframe?: string };
  runtime_config?: { openclaw_enabled?: boolean };
  active_strategy?: { id: string; name: string; status: string; source: string } | null;
};

export const loadBots = (_: string, signal: AbortSignal) => getData<Bot[]>('/api/bots/', signal);
export const loadRuntime = (_: string, signal: AbortSignal) => getData<{ emergency_stop: boolean }>('/api/sys/runtime', signal);

function botPath(id: string) {
  return `/api/bots/${encodeURIComponent(id)}`;
}

export const loadBot = (id: string, signal: AbortSignal) => getData<Bot>(botPath(id), signal);

type Event = { id: string; created_at: string | null; event_type: string; payload: unknown };
type Sandbox = { sandbox: { container_name: string; status: string; logs: string[]; error?: string } };
type TranscriptRecord = { timestamp?: string; type?: string; role?: string; text?: string; usage?: unknown };
type OpenClaw = { openclaw: {
  disabled_reason?: string;
  empty_reason?: string;
  errors?: { error?: string }[];
  transcripts: { file: string; records: TranscriptRecord[] }[];
} };

export type LogLine = { id: string; title: string; timestamp?: string | null; text?: string; payload?: unknown };
export type LogData = { lines: LogLine[]; notes?: string[]; empty?: string };

export async function loadEvents(id: string, signal: AbortSignal): Promise<LogData> {
  const events = await getData<Event[]>(`${botPath(id)}/events`, signal);
  return { lines: events.map(event => ({
    id: event.id,
    title: event.event_type, timestamp: event.created_at,
    payload: event.payload,
  })) };
}

export async function loadSandbox(id: string, signal: AbortSignal): Promise<LogData> {
  const { sandbox } = await getData<Sandbox>(`${botPath(id)}/runtime-logs`, signal);
  return {
    notes: [`${sandbox.container_name} · ${sandbox.status}`, ...(sandbox.error ? [sandbox.error] : [])],
    lines: sandbox.logs.map((line, index) => {
      const match = /^(\d{4}-\d{2}-\d{2}T\S+(?:Z|[+-]\d{2}:\d{2})) (.*)$/.exec(line);
      return { id: String(index), title: match?.[2] ?? line, timestamp: match?.[1] };
    }),
  };
}

export async function loadOpenClaw(id: string, signal: AbortSignal): Promise<LogData> {
  const { openclaw } = await getData<OpenClaw>(`${botPath(id)}/openclaw-transcripts`, signal);
  return {
    empty: openclaw.disabled_reason || openclaw.empty_reason,
    notes: openclaw.errors?.flatMap(item => item.error ? [item.error] : []),
    lines: openclaw.transcripts.flatMap(({ file, records }) => records.map((record, index) => ({
      id: `${file}:${index}`,
      title: [file, record.role, record.type].filter(Boolean).join('  '), timestamp: record.timestamp,
      text: [record.text, record.usage ? JSON.stringify(record.usage) : undefined].filter(Boolean).join('\n'),
    }))),
  };
}
