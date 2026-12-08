import { lazy, Suspense, useState } from 'react';
import { HeroUIProvider } from '@heroui/system';
import InsightsRounded from '@mui/icons-material/InsightsRounded';
import SpaceDashboardRounded from '@mui/icons-material/SpaceDashboardRounded';
import AccountBalanceWalletOutlined from '@mui/icons-material/AccountBalanceWalletOutlined';
import ShowChartOutlined from '@mui/icons-material/ShowChartOutlined';
import SettingsOutlined from '@mui/icons-material/SettingsOutlined';
import CandlestickChartOutlined from '@mui/icons-material/CandlestickChartOutlined';
import TuneRounded from '@mui/icons-material/TuneRounded';
import AccountTreeOutlined from '@mui/icons-material/AccountTreeOutlined';
import GroupsOutlined from '@mui/icons-material/GroupsOutlined';
import TerminalOutlined from '@mui/icons-material/TerminalOutlined';
import { Spinner } from '@heroui/spinner';
import { Link, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import Layout, { navBreakpoint } from './napcat/layout.jsx';
import { useTheme } from './napcat/hooks/use_theme.js';
import { Overview } from './workspace';
import { GroupResearchDetail } from './groups/research';
import { GroupRuntime, GroupRuntimeScope, OldBotLink } from './groups/runtime';
import { GroupDetail, GroupRun, GroupSettings, Groups } from './groups/pages';
import { AccountsPage, SignalsPage } from './groups/platform';
import { sourcesPath } from './data-sources/api';
import { AuthGate, SystemAccess } from './Auth';
import { GroupWorkspace } from './groups/workspace';
import { ActivityCapsule } from './system/ActivityCapsule';
import { ActivityProvider } from './system/activities';
import { SystemVersion, useSystemVersion } from './system/SystemVersion';
import { DisplayTimeProvider } from './system/display-time';
import TimezoneSettings from './system/TimezoneSettings';
import AgentRuntimeSettings from './system/AgentRuntimeSettings';

const AgentArchitectures = lazy(() => import('./agent-architectures/page'));
const DataSourcesPage = lazy(() => import('./data-sources/page'));
const StrategyPage = lazy(() => import('./strategies/page'));
const FactorPage = lazy(() => import('./factors/page'));
const ModelSettings = lazy(() => import('./models/page'));
const MacroPage = lazy(() => import('./macro/page'));
const MacroSources = lazy(() => import('./macro/page').then(module => ({ default: module.MacroSources })));
const SystemLogs = lazy(() => import('./system/Logs'));

const items = [
  { key: 'overview', label: '工作台概览', href: '/', Icon: SpaceDashboardRounded },
  { key: 'groups', label: '交易小组', href: '/groups', Icon: GroupsOutlined },
  { key: 'accounts', label: '账户状态', href: '/accounts', Icon: AccountBalanceWalletOutlined },
  { key: 'signals', label: '交易信号', href: '/signals', Icon: ShowChartOutlined },
  { key: 'agent-architectures', label: 'Agent 架构', href: '/agent-architectures', Icon: AccountTreeOutlined },
  { key: 'data-sources', label: '行情源', href: sourcesPath, Icon: CandlestickChartOutlined },
  { key: 'factors', label: '因子中心', href: '/factors', Icon: AccountTreeOutlined },
  { key: 'macro', label: '宏观日历', href: '/macro', Icon: CandlestickChartOutlined },
  { key: 'models', label: 'AI 模型管理', href: '/models', Icon: TuneRounded },
  { key: 'logs', label: '系统日志', href: '/logs', Icon: TerminalOutlined },
  { key: 'system', label: '系统管理', href: '/system', Icon: SettingsOutlined },
];

function Console({ dark, toggleTheme }: { dark: boolean; toggleTheme: () => void }) {
  const { pathname } = useLocation();
  const active = items.slice(1).find(({ href }) => pathname === href || pathname.startsWith(`${href}/`))?.key ?? 'overview';
  const [open, setOpen] = useState(() => !window.matchMedia(navBreakpoint).matches);
  const release = useSystemVersion();

  return (
    <div className="qa-console h-dvh">
      <Layout items={items} active={active} name="QuantAgent" homeHref="/"
        open={open} setOpen={setOpen} isDark={dark} toggleTheme={toggleTheme}
        brand={<Link className="nw-brand qa-brand" to="/" onClick={() => { if (window.matchMedia(navBreakpoint).matches) setOpen(false); }}>
          <span className="nw-mark"><InsightsRounded /></span>
          <span>QuantAgent <small>交易工作台</small></span>
        </Link>}
        status={<div className="ms-auto flex shrink-0 items-center gap-1 sm:gap-2">
          {release.data && <span aria-label="QuantAgent 版本" className="qa-muted whitespace-nowrap font-mono text-xs">{release.data.version}</span>}
          <a className="nw-status" href="/legacy/">旧控制台</a>
        </div>}>
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/bots" element={<Navigate to="/groups" replace />} />
          <Route path="/bots/:botId" element={<OldBotLink />} />
          <Route path="/bots/:botId/strategies/:strategyId" element={<OldBotLink />} />
          <Route path="/groups" element={<Groups />} />
          <Route path="/groups/:groupId" element={<GroupDetail />} />
          <Route path="/groups/:groupId/workspace" element={<GroupWorkspace />} />
          <Route path="/groups/:groupId/settings" element={<GroupSettings />} />
          <Route path="/groups/:groupId/settings/strategies/:strategyId" element={<Suspense fallback={<Spinner label="正在加载策略页…" />}><StrategyPage /></Suspense>} />
          <Route path="/groups/:groupId/runtime/:botId" element={<GroupRuntimeScope />}>
            <Route index element={<GroupRuntime />} />
            <Route path="strategies/:strategyId" element={<Suspense fallback={<Spinner className="py-8" label="正在加载策略页…" />}><StrategyPage /></Suspense>} />
          </Route>
          <Route path="/groups/:groupId/research/:researchId" element={<GroupResearchDetail />} />
          <Route path="/groups/:groupId/runs/:runId" element={<GroupRun />} />
          <Route path="/agent-architectures" element={<Suspense fallback={<Spinner className="py-8" label="正在加载 Agent 架构…" />}><AgentArchitectures /></Suspense>} />
          <Route path={sourcesPath} element={<Suspense fallback={<Spinner className="py-8" label="正在加载行情源…" />}><DataSourcesPage /></Suspense>} />
          <Route path="/accounts/:accountId?" element={<AccountsPage />} />
          <Route path="/signals/:signalId?" element={<SignalsPage />} />
          <Route path="/factors/:factorId?" element={<Suspense fallback={<Spinner label="正在加载因子中心…" />}><FactorPage /></Suspense>} />
          <Route path="/macro" element={<Suspense fallback={<Spinner label="正在加载宏观日历…" />}><MacroPage /></Suspense>} />
          <Route path="/models" element={<Suspense fallback={<Spinner className="py-8" label="正在加载模型管理…" />}><ModelSettings /></Suspense>} />
          <Route path="/logs" element={<Suspense fallback={<Spinner className="py-8" label="正在加载日志页…" />}><SystemLogs /></Suspense>} />
          <Route path="/system" element={<div className="space-y-4"><TimezoneSettings /><SystemAccess /><AgentRuntimeSettings /><Suspense fallback={<Spinner label="正在加载宏观数据设置…" />}><MacroSources /></Suspense><SystemVersion release={release} /></div>} />
          <Route path="*" element={<div className="qa-empty">找不到该页面。 <Link className="qa-link" to="/">返回工作台</Link></div>} />
        </Routes>
      </Layout>
      <ActivityCapsule />
    </div>
  );
}

export default function App() {
  const navigate = useNavigate();
  const { dark, toggleTheme } = useTheme('quantagent.workspace.theme');

  return (
    <HeroUIProvider navigate={navigate}>
      <AuthGate dark={dark} toggleTheme={toggleTheme}>
        <DisplayTimeProvider>
          <ActivityProvider>
            <Console dark={dark} toggleTheme={toggleTheme} />
          </ActivityProvider>
        </DisplayTimeProvider>
      </AuthGate>
    </HeroUIProvider>
  );
}
