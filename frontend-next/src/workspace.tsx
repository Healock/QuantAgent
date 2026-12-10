import type { ReactNode } from 'react';
import { Button } from '@heroui/button';
import ArrowForwardRounded from '@mui/icons-material/ArrowForwardRounded';
import { Link } from 'react-router-dom';
import DisplayCard from './napcat/components/display_card/container';
import { InlineLoading } from './napcat/page_loading';
import { loadRuntime } from './bots/api';
import { useResource } from './useResource';

export function PageHeading({ label, title, children, action }: { label: string; title: string; children?: ReactNode; action?: ReactNode }) {
  return <header className="qa-page-heading">
    <div><p className="qa-eyebrow">{label}</p><h2>{title}</h2>{children && <p className="qa-muted mt-2">{children}</p>}</div>
    {action}
  </header>;
}

export function QueryFeedback({ loading, error, reload }: { loading: boolean; error?: string; reload: () => void }) {
  if (error) return <div className="qa-error" role="alert"><span>{error}</span><Button data-nw-ui size="sm" variant="flat" color="danger" onPress={reload}>重试</Button></div>;
  if (loading) return <InlineLoading />;
  return null;
}

export function Overview() {
  const runtime = useResource('engine', loadRuntime, 15_000, { cache: false });
  return <>
    <PageHeading label="QUANTAGENT / OVERVIEW" title="交易工作台"
      action={<Link className="qa-link qa-link--button" to="/groups">查看交易小组 <ArrowForwardRounded fontSize="small" /></Link>} />
    <DisplayCard title="引擎状态">
      <QueryFeedback {...runtime} />
      {runtime.data && <dl className="qa-facts">
        <div><dt>API</dt><dd>在线</dd></div>
        <div><dt>紧急停止</dt><dd>{runtime.data.emergency_stop ? '已开启' : '未开启'}</dd></div>
      </dl>}
    </DisplayCard>
  </>;
}
