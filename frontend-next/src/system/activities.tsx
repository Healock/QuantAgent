import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { getData } from '../api';
import type { PromptBudget, Role } from '../groups/api';

const phases: Record<string, string> = { preparing: '准备中', generating: '生成中', tool_running: '调用工具', waiting_for_model: '等待模型',
  finalizing: '正在基于现有证据总结', validating: '校验策略', backtesting: '运行回测', retrying: '重试中', completed: '已完成', failed: '失败', interrupted: '已中断',
  cancelled: '已取消', unknown: '结果未知' };
const terminal = new Set(['completed', 'failed', 'interrupted', 'cancelled', 'unknown']);
type Activity = { run_id: string; revision: number; group_id: string; group_name: string; target_id: string; role?: Role;
  kind: 'conversation' | 'backtest'; phase: string; error?: string; tool?: string; prompt_budget?: PromptBudget };

export const activityPhaseLabel = (phase: string) => phases[phase] ?? phases.unknown;
export const isActivityRunning = (phase: string) => !terminal.has(phase);

const Activities = createContext<{ items: Activity[]; offline: boolean }>({ items: [], offline: false });
export const useActivities = () => useContext(Activities);

export function ActivityProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Activity[]>([]);
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    let timer: number | undefined;
    let active: AbortController | undefined;
    let failures = 0;
    async function refresh() {
      if (document.hidden || !navigator.onLine || active) return;
      const controller = new AbortController();
      active = controller;
      try {
        const data = await getData<{ items: Activity[] }>('/api/sys/activities', controller.signal);
        if (controller.signal.aborted) return;
        setItems(previous => {
          const revisions = new Map(previous.map(item => [item.run_id, item]));
          return data.items.map(item => {
            const old = revisions.get(item.run_id);
            return old && (old.revision > item.revision || (!isActivityRunning(old.phase) && isActivityRunning(item.phase))) ? old : item;
          });
        });
        failures = 0; setOffline(false);
      } catch {
        if (!controller.signal.aborted) { failures++; setOffline(true); }
      } finally {
        if (active === controller) active = undefined;
        if (!controller.signal.aborted) timer = window.setTimeout(refresh, Math.min(2000 * 2 ** failures, 30000));
      }
    }
    const restart = () => {
      window.clearTimeout(timer);
      active?.abort(); active = undefined;
      if (!navigator.onLine) setOffline(true);
      void refresh();
    };
    document.addEventListener('visibilitychange', restart);
    window.addEventListener('online', restart); window.addEventListener('offline', restart);
    void refresh();
    return () => {
      active?.abort(); window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', restart);
      window.removeEventListener('online', restart); window.removeEventListener('offline', restart);
    };
  }, []);
  return <Activities.Provider value={{ items, offline }}>{children}</Activities.Provider>;
}
