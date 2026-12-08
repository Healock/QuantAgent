// Adapted from NapCat WebUI pages/dashboard/logs.tsx (MIT, bietiaop).
import { Tab, Tabs } from '@heroui/tabs';
import HistoryLogs from '../../components/log_com/history';
import RealTimeLogs from '../../components/log_com/realtime';
import type { LogEntry, SubscribeToLogs } from '../../utils/log';
import { useReducedMotion } from 'framer-motion';

export default function LogsPage({ loadHistory, subscribe, filename = 'application.log', pageSize = 100 }: {
  loadHistory: (signal: AbortSignal) => Promise<LogEntry[]>; subscribe: SubscribeToLogs; filename?: string; pageSize?: number;
}) {
  const reducedMotion = useReducedMotion();
  return (
    <div className='h-[calc(100dvh_-_8rem)] min-h-96 flex flex-col gap-4 items-center pt-4 px-2'>
      <Tabs
        aria-label='系统日志视图'
        disableAnimation={!!reducedMotion}
        classNames={{
          panel: 'w-full flex-1 min-h-0 py-0 flex flex-col gap-4',
          base: 'flex-shrink-0 !h-fit',
          tabList: 'bg-[var(--plum-3)]',
          cursor: 'bg-[var(--plum-5)]',
        }}
      >
        <Tab key='live' title='实时日志'>
          <RealTimeLogs subscribe={subscribe} filename={filename} />
        </Tab>
        <Tab key='history' title='历史日志'>
          <HistoryLogs loadHistory={loadHistory} filename={filename} pageSize={pageSize} />
        </Tab>
      </Tabs>
    </div>
  );
}
