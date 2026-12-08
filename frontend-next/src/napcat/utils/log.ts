// Adapted from the NapCat template log utilities (MIT, bietiaop).
export const LogLevel = {
  DEBUG: 'DEBUG', INFO: 'INFO', SUCCESS: 'SUCCESS', WARN: 'WARNING', ERROR: 'ERROR', FATAL: 'CRITICAL', OTHER: 'OTHER',
} as const;

export type LogLevel = (typeof LogLevel)[keyof typeof LogLevel];
export type LogEntry = { timestamp: string; level: LogLevel; source: string; message: string };
export type LogSelection = 'all' | Set<string | number>;
export type SubscribeToLogs = (onBatch: (entries: LogEntry[], reset: boolean) => void, onStatus: (status: string) => void) => () => void;
export const allLogLevels = () => new Set<string | number>(Object.values(LogLevel));
export const matchesLevel = (entry: LogEntry, keys: LogSelection) => keys === 'all' || keys.has(entry.level);

// XTerm gets only our own escape sequences. Log messages are displayed as text.
const plain = (value: string) => String(value ?? '').replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f]/g, '')

export function logText(log: LogEntry) {
  return `${plain(log.timestamp)} [${plain(log.level)}] [${plain(log.source)}] ${plain(log.message)}`
}

export function downloadLogs(logs: LogEntry[], filename: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([logs.map(logText).join('\r\n')], { type: 'text/plain;charset=utf-8' }))
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
