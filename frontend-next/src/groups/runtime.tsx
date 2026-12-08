import ArrowForwardRounded from '@mui/icons-material/ArrowForwardRounded';
import { Link, Navigate, Outlet, useLocation, useParams, useSearchParams } from 'react-router-dom';
import DisplayCard from '../napcat/components/display_card/container';
import { loadBot, type Bot } from '../bots/api';
import { BotLogs, logSources } from '../bots/logs';
import { useResource } from '../useResource';
import { PageHeading, QueryFeedback } from '../workspace';
import { groupPath, groupRuntimePath, groups } from './api';

export function GroupRuntimeScope() {
  const { groupId = '', botId = '' } = useParams();
  const query = useResource('groups', groups);
  if (query.loading || query.error) return <QueryFeedback {...query} />;
  const group = query.data?.find(row => row.id === groupId);
  if (!group) return <Navigate to="/groups" replace />;
  return group.bot_ids.includes(botId) ? <Outlet /> : <Navigate to={groupPath(groupId)} replace />;
}

export function OldBotLink() {
  const { botId = '', strategyId } = useParams();
  const { search, hash } = useLocation();
  const query = useResource('groups', groups);
  if (query.loading || query.error) return <QueryFeedback {...query} />;
  const group = query.data?.find(row => row.bot_ids.includes(botId));
  if (!group) return <Navigate to="/groups" replace />;
  const path = groupRuntimePath(group.id, botId);
  return <Navigate replace to={{ pathname: strategyId ? `${path}/strategies/${encodeURIComponent(strategyId)}` : path, search, hash }} />;
}

function RuntimeSummary({ bot, path }: { bot: Bot; path: string }) {
  return <div className="qa-summary-grid">
    <DisplayCard title="运行配置">
      <dl className="qa-facts">
        <div><dt>行情来源</dt><dd>{bot.resolved_market_config?.provider ?? '—'}</dd></div>
        <div><dt>周期</dt><dd>{bot.resolved_market_config?.timeframe ?? '—'}</dd></div>
        <div><dt>交易对</dt><dd>{bot.allowed_symbols.join('、') || bot.resolved_market_config?.symbol || '—'}</dd></div>
        <div><dt>OpenClaw</dt><dd>{bot.runtime_config?.openclaw_enabled ? '已启用' : '未启用'}</dd></div>
      </dl>
      {bot.data_source_error && <p className="nw-error mt-2">{bot.data_source_error}</p>}
    </DisplayCard>
    <DisplayCard title="当前启用策略" action={bot.active_strategy?.id &&
      <Link className="qa-link" to={`${path}/strategies/${encodeURIComponent(bot.active_strategy.id)}`}>策略与回测 <ArrowForwardRounded fontSize="inherit" /></Link>}>
      {bot.active_strategy ? <dl className="qa-facts">
        <div><dt>名称</dt><dd>{bot.active_strategy.name}</dd></div>
        <div><dt>状态</dt><dd>{bot.active_strategy.status}</dd></div>
        <div><dt>来源</dt><dd>{bot.active_strategy.source}</dd></div>
      </dl> : <p className="qa-muted py-2">尚未启用策略。</p>}
    </DisplayCard>
  </div>;
}

export function GroupRuntime() {
  const { groupId = '', botId = '' } = useParams();
  const [params] = useSearchParams();
  const source = logSources.find(item => item.key === params.get('log'))?.key;
  const query = useResource(botId, loadBot, 15_000);

  return <>
    <Link className="qa-link qa-back" to={groupPath(groupId)}>← 返回小组</Link>
    <QueryFeedback {...query} />
    {query.data && <>
      <PageHeading label="WORKSPACE / GROUP RUNTIME" title={query.data.name}>
        {query.data.description || '查看配置摘要与运行日志。'}
      </PageHeading>
      <nav className="qa-tabbar" aria-label="运行详情">
        <Link to="?" aria-current={!source ? 'page' : undefined}>概览</Link>
        {logSources.map(item => <Link key={item.key} to={`?log=${item.key}`} aria-current={item.key === source ? 'page' : undefined}>{item.label}</Link>)}
      </nav>
      {source ? <BotLogs botId={botId} source={source} /> : <RuntimeSummary bot={query.data} path={groupRuntimePath(groupId, botId)} />}
    </>}
  </>;
}
