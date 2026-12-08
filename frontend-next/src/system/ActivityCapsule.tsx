import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Button } from '@heroui/button';
import { Spinner } from '@heroui/spinner';
import CheckCircleOutlineRounded from '@mui/icons-material/CheckCircleOutlineRounded';
import ErrorOutlineRounded from '@mui/icons-material/ErrorOutlineRounded';
import { describePromptBudget, roleNames, workPath, workspacePath } from '../groups/api';
import { activityPhaseLabel, isActivityRunning, useActivities } from './activities';

export function ActivityCapsule() {
  const { items, offline } = useActivities();
  const [expanded, setExpanded] = useState(false);
  if (!items.length) return null;
  const visible = [...items].reverse().slice(0, expanded ? items.length : 3);
  return <aside aria-label="Agent 活动" className="z-30 row-start-2 grid max-h-[40dvh] w-max max-w-[min(20rem,calc(100vw-2rem))] justify-self-end gap-1 overflow-auto rounded-xl p-1.5 napcat-surface shadow-lg [margin-inline-end:max(1rem,env(safe-area-inset-right))] mb-[max(1rem,env(safe-area-inset-bottom))]">
    {offline && <p className="px-2 text-xs qa-muted" role="status">状态更新中断</p>}
    {visible.map(item => {
      const label = item.kind === 'backtest' ? '策略回测' : item.role ? roleNames[item.role] : 'Agent';
      const path = item.kind === 'backtest' ? workspacePath(item.group_id, undefined, item.target_id) : workPath(item.group_id, item.target_id, item.role);
      const phase = activityPhaseLabel(item.phase);
      const budget = item.prompt_budget && describePromptBudget(item.prompt_budget);
      return <Link key={item.run_id} className="flex min-w-0 items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-[var(--plum-3)] focus-visible:outline focus-visible:outline-2" to={path}
        title={[item.group_name, label, phase, item.tool, budget ?? item.error].filter(Boolean).join(' · ')}>
        {item.phase === 'completed' ? <CheckCircleOutlineRounded className="!size-4 shrink-0 text-[var(--jade-11)]" aria-hidden="true" /> :
          !isActivityRunning(item.phase) ? <ErrorOutlineRounded className="!size-4 shrink-0 text-danger" aria-hidden="true" /> :
            <Spinner size="sm" aria-hidden="true" className="shrink-0 motion-reduce:hidden" />}
        <span className="min-w-0 flex-1"><span className="block truncate">{item.group_name} · {label}</span>
          {budget && <span className="block whitespace-normal qa-muted text-xs">{budget}</span>}</span>
        <span className="shrink-0 qa-muted text-xs" aria-live="polite">{phase}</span>
      </Link>;
    })}
    {items.length > 3 && <Button data-nw-ui size="sm" variant="light" aria-expanded={expanded} onPress={() => setExpanded(value => !value)}>
      {expanded ? '收起' : `还有 ${items.length - 3} 项`}
    </Button>}
  </aside>;
}
