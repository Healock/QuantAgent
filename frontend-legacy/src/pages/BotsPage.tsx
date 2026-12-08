import { formatApiTime, formatLogLine, localInputToUtc } from '../services/chartTime';
import { useDisplayTimezone } from '../services/displayTimezone';
import React, { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  Cpu,
  Play,
  Plus,
  RefreshCw,
  Save,
  Settings,
  Square,
  Trash2,
  X,
} from 'lucide-react';
import { PageHeader } from '../components/ui';
import { BotStrategySwitcher } from '../components/BotStrategySwitcher';
import { apiClient, apiGet } from '../services/apiClient';
import { cachedRequest, cacheTtl, invalidateCache, invalidateCachePrefix } from '../services/apiCache';
import { BotModalFrame } from './bots/BotModalFrame';
import { MiniEquityChart } from './bots/MiniEquityChart';
import { useI18n } from '../i18n';

type BotMode = 'SIMULATION' | 'LIVE';
type BotStatus = 'RUNNING' | 'STOPPED' | 'ERROR';

type Bot = {
  id: string;
  name: string;
  description?: string;
  mode: BotMode;
  status: BotStatus;
  system_prompt: string;
  persona_config?: PersonaConfig;
  allowed_symbols: string[];
  risk_config?: Record<string, unknown>;
  market_config?: MarketConfig;
  resolved_market_config?: MarketConfig;
  news_config?: NewsConfig;
  runtime_config?: RuntimeConfig;
  model_group_id?: string | null;
  exchange_adapter_id?: string | null;
  live_gate_status?: string;
  armed_at?: string | null;
  active_strategy?: StrategySummary | null;
  data_source_id?: string | null;
  data_source?: MarketDataSource | null;
  data_source_error?: string | null;
  paper_config?: PaperConfig;
  workspace_status?: WorkspaceStatus;
};

type PersonaConfig = {
  preset_id: string;
  custom_text: string;
};

type MarketConfig = {
  inherit_global?: boolean;
  provider?: 'ccxt' | 'mock';
  exchange?: string;
  scenario?: string;
  symbol?: string;
  timeframe?: string;
  seed?: number | string;
};

type RuntimeConfig = {
  openclaw_enabled?: boolean;
  openclaw_command?: string;
  openclaw_agent_id?: string;
};

type PaperConfig = {
  initial_cash?: number;
  currency?: string;
  fee_rate?: number;
};

type NewsConfig = {
  inherit_global?: boolean;
  profile_id?: string | null;
};

type MockReplayNotice = {
  tone: 'success' | 'warning' | 'error';
  text: string;
};

type BotEvent = {
  id: string;
  event_type: string;
  payload: Record<string, any>;
  created_at: string;
};

type SandboxLogs = {
  bot_id?: string;
  fetch_failed?: boolean;
  sandbox: {
    container_name: string;
    exists: boolean | null;
    status: string;
    logs: string[];
    error?: string | null;
  };
};

type OpenClawRecord = {
  line: number;
  timestamp?: string | null;
  type?: string | null;
  role?: string | null;
  model?: string | null;
  text?: string;
  usage?: Record<string, any> | null;
};

type OpenClawLogs = {
  bot_id?: string;
  fetch_failed?: boolean;
  runtime_config?: RuntimeConfig;
  openclaw: {
    state_dir: string;
    exists: boolean;
    sessions_dir_exists: boolean;
    transcripts: Array<{
      file: string;
      updated_at: string | null;
      records: OpenClawRecord[];
    }>;
    errors: Array<Record<string, any>>;
    disabled_reason?: string;
    empty_reason?: string;
  };
};

type TradeRow = {
  id: string;
  symbol: string;
  direction: string;
  entry_price: number | null;
  exit_price: number | null;
  pnl_percent: number | null;
  estimated_pnl_percent: number | null;
  result: string;
  reasoning: string;
  created_at: string | null;
  closed_at: string | null;
  market_context: Record<string, any>;
};

type PerformanceData = {
  summary: {
    total_trades: number;
    open_trades: number;
    closed_trades: number;
    realized_pnl_percent: number;
    estimated_total_pnl_percent: number;
    win_rate: number | null;
    latest_prices: Record<string, number>;
  };
  equity_curve: Array<{ time: string | null; value: number; label: string }>;
  trades: TradeRow[];
};

type TokenUsageData = {
  summary: {
    total_tokens: number;
    input_tokens: number;
    output_tokens: number;
    cache_read_tokens: number;
    cache_write_tokens: number;
    cost_usd: number | null;
    last_response_tokens: number;
    last_updated_at: string | null;
    last_model: string | null;
    openclaw_active: boolean;
  };
  recent: Array<{
    id: string;
    session_key: string | null;
    session_id: string | null;
    model: string | null;
    input_tokens: number;
    output_tokens: number;
    cache_read_tokens: number;
    cache_write_tokens: number;
    total_tokens: number;
    cost_usd: number | null;
    source: string;
    created_at: string | null;
  }>;
  by_model: Array<Record<string, any>>;
};

type StrategySummary = {
  id: string;
  name: string;
  status: string;
  is_active: boolean;
  source: string;
  created_at: string | null;
  updated_at: string | null;
  latest_version: {
    id: string;
    version: string;
    purpose: string;
    timeframe: string;
    symbols: string[];
    strategy_json: Record<string, any>;
    source_language?: string;
    artifact_path?: string | null;
    artifact_hash?: string | null;
    sdk_version?: string | null;
    author_reasoning: string | null;
    validation_errors: string[];
    created_at: string | null;
  } | null;
  latest_backtest: {
    id: string;
    status: string;
    total_return: number;
    max_drawdown: number;
    win_rate: number | null;
    trade_count: number;
    risk_violations: number;
    reason: string | null;
    metrics: Record<string, any>;
    created_at: string | null;
  } | null;
};

type BotForm = {
  name: string;
  description: string;
  system_prompt: string;
  persona_config?: PersonaConfig;
  mode: BotMode;
  model_group_id: string;
  allowed_symbols: string;
  max_leverage: string;
  default_leverage: string;
  allowed_directions: string;
  fee_rate: string;
  paper_initial_cash: string;
  paper_currency: string;
  paper_fee_rate: string;
  data_source_id: string;
  market_inherit_global: boolean;
  market_provider: 'ccxt' | 'mock';
  market_exchange: string;
  market_scenario: string;
  market_symbol: string;
  market_timeframe: string;
  market_seed: string;
  news_inherit_global: boolean;
  news_profile_id: string;
  openclaw_enabled: boolean;
  openclaw_command: string;
  openclaw_agent_id: string;
  exchange_adapter_id: string;
};

type ModelGroupOption = {
  id: string;
  name: string;
  is_default: boolean;
};

type MarketSources = {
  providers: Array<{ id: string; label: string }>;
  exchanges: string[];
  mock_scenarios: Array<{ id: string; label: string; description: string }>;
  data_sources?: MarketDataSource[];
};

type MarketDataSource = {
  id: string;
  name: string;
  provider: 'mock' | 'ccxt';
  exchange?: string | null;
  mock_scenario?: string | null;
  seed?: number | null;
  is_default: boolean;
  enabled: boolean;
  config?: Record<string, any>;
};

type NewsProfileOption = {
  id: string;
  name: string;
  mode: string;
  provider: string;
  is_default: boolean;
};

type EligibleAdapterOption = {
  id: string;
  name: string;
  exchange_code: string;
  is_testnet: boolean;
  eligible_for_live: boolean;
  testnet_verified_at?: string | null;
};

type PersonaPresetOption = {
  id: string;
  name: string;
  description: string;
  prompt: string;
};

type PersonaManifest = {
  base_persona: string;
  default: PersonaConfig;
  presets: PersonaPresetOption[];
};

type WorkspaceDocument = {
  file_name: string;
  owner: 'quantagent' | 'openclaw';
  writable: boolean;
  exists: boolean;
  updated_at: string | null;
  summary: string;
};

type WorkspaceStatus = {
  bot_id?: string;
  state_dir: string;
  documents: WorkspaceDocument[];
};

type BotPanelTab = 'edit' | 'trading' | 'strategy' | 'logs' | 'workspace';

const defaultForm: BotForm = {
  name: '',
  description: '',
  system_prompt: '',
  persona_config: { preset_id: 'pragmatic', custom_text: '' },
  mode: 'SIMULATION',
  model_group_id: '',
  allowed_symbols: 'BTC_USDT, ETH_USDT',
  max_leverage: '5',
  default_leverage: '5',
  allowed_directions: 'LONG, SHORT',
  fee_rate: '0.0005',
  paper_initial_cash: '10000',
  paper_currency: 'USDT',
  paper_fee_rate: '0.001',
  data_source_id: '',
  market_inherit_global: true,
  market_provider: 'mock',
  market_exchange: 'okx',
  market_scenario: 'clean_macd_long',
  market_symbol: 'ETH_USDT',
  market_timeframe: '1h',
  market_seed: '42',
  news_inherit_global: true,
  news_profile_id: '',
  openclaw_enabled: false,
  openclaw_command: 'openclaw',
  openclaw_agent_id: '',
  exchange_adapter_id: '',
};

const resolvePersonaPresetId = (
  personaConfig?: PersonaConfig,
  personaManifest?: PersonaManifest | null,
) => personaConfig?.preset_id || personaManifest?.default?.preset_id || 'pragmatic';

const toBotPersonaSelection = (
  personaConfig?: PersonaConfig,
  personaManifest?: PersonaManifest | null,
): PersonaConfig => ({
  preset_id: resolvePersonaPresetId(personaConfig, personaManifest),
  custom_text: '',
});

function eventPayload(event?: BotEvent) {
  if (!event) return {};
  return (event.payload?.payload || event.payload || {}) as Record<string, any>;
}

function prettyJson(value: unknown) {
  return JSON.stringify(value, null, 2);
}

function terminalEvent(event: BotEvent, timezone: string) {
  return [
    `$ quantagent event --type ${event.event_type} --time ${formatApiTime(event.created_at, timezone)}`,
    prettyJson(eventPayload(event)),
  ].join('\n');
}

function terminalOpenClawRecord(record: OpenClawRecord, timezone: string) {
  const header = [
    `$ openclaw transcript --line ${record.line}`,
    record.type ? `type=${record.type}` : '',
    record.role ? `role=${record.role}` : '',
    record.model ? `model=${record.model}` : '',
    record.timestamp ? `time=${formatApiTime(record.timestamp, timezone)}` : '',
  ].filter(Boolean).join(' ');
  const body = record.text?.trim() || (record.usage ? prettyJson(record.usage) : '(no visible text)');
  const usage = record.usage ? `\n\n# usage\n${prettyJson(record.usage)}` : '';
  return `${header}\n${body}${usage}`;
}

function sandboxLogFallback(botId: string, message: string): SandboxLogs {
  return {
    fetch_failed: true,
    sandbox: {
      container_name: `qa-bot-${botId}`,
      exists: false,
      status: 'client_error',
      logs: [],
      error: message,
    },
  };
}

function openClawLogFallback(botId: string, message: string): OpenClawLogs {
  return {
    fetch_failed: true,
    openclaw: {
      state_dir: `/app/data/openclaw/bots/${botId}`,
      exists: false,
      sessions_dir_exists: false,
      transcripts: [],
      errors: [{ error: message }],
    },
  };
}

function invalidateBotCache(botId: string) {
  invalidateCache('bots:list');
  invalidateCachePrefix(`bots:${botId}:`);
  invalidateCachePrefix('dashboard:');
  invalidateCachePrefix('analysis:');
  invalidateCachePrefix('market:');
  invalidateCachePrefix('strategies:');
}

function formatPct(value?: number | null) {
  if (value === null || value === undefined) return '-';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toFixed(4)}%`;
}

function formHasDirection(value: string, direction: 'LONG' | 'SHORT') {
  return value.split(',').map(item => item.trim().toUpperCase()).includes(direction);
}

function toggleFormDirection(value: string, direction: 'LONG' | 'SHORT', checked: boolean) {
  const current = new Set(value.split(',').map(item => item.trim().toUpperCase()).filter(Boolean));
  if (checked) {
    current.add(direction);
  } else {
    current.delete(direction);
  }
  const ordered = ['LONG', 'SHORT'].filter(item => current.has(item));
  return ordered.length ? ordered.join(', ') : direction;
}

const BotsPage = () => {
  const { t } = useI18n();
  const { timezone } = useDisplayTimezone();
  const [bots, setBots] = useState<Bot[]>([]);
  const [eventsByBot, setEventsByBot] = useState<Record<string, BotEvent[]>>({});
  const [sandboxLogsByBot, setSandboxLogsByBot] = useState<Record<string, SandboxLogs>>({});
  const [openClawLogsByBot, setOpenClawLogsByBot] = useState<Record<string, OpenClawLogs>>({});
  const [performanceByBot, setPerformanceByBot] = useState<Record<string, PerformanceData>>({});
  const [tokenUsageByBot, setTokenUsageByBot] = useState<Record<string, TokenUsageData>>({});
  const [strategiesByBot, setStrategiesByBot] = useState<Record<string, StrategySummary[]>>({});
  const [modelGroups, setModelGroups] = useState<ModelGroupOption[]>([]);
  const [marketSources, setMarketSources] = useState<MarketSources | null>(null);
  const [newsProfiles, setNewsProfiles] = useState<NewsProfileOption[]>([]);
  const [eligibleAdapters, setEligibleAdapters] = useState<EligibleAdapterOption[]>([]);
  const [personaManifest, setPersonaManifest] = useState<PersonaManifest | null>(null);
  const [mockAdvanceBars, setMockAdvanceBars] = useState('50');
  const [mockReplayNoticeByBot, setMockReplayNoticeByBot] = useState<Record<string, MockReplayNotice>>({});
  const [workspaceStatusByBot, setWorkspaceStatusByBot] = useState<Record<string, WorkspaceStatus>>({});
  const [loading, setLoading] = useState(true);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [panelBot, setPanelBot] = useState<Bot | null>(null);
  const [panelTab, setPanelTab] = useState<BotPanelTab>('edit');
  const [selectedLogTab, setSelectedLogTab] = useState<'events' | 'sandbox' | 'openclaw'>('events');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [formData, setFormData] = useState<BotForm>(defaultForm);
  const [saving, setSaving] = useState(false);
  const [busyBotId, setBusyBotId] = useState<string | null>(null);
  const [backtestForm, setBacktestForm] = useState({
    timeframe: '1h',
    limit: '5000',
    start_at: '',
    end_at: '',
    walk_forward: true,
  });

  const runningCount = useMemo(() => bots.filter(bot => bot.status === 'RUNNING').length, [bots]);

  const fetchBotEvents = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    return cachedRequest<BotEvent[]>(
      `bots:${botId}:events`,
      () => apiGet(`/api/bots/${botId}/events`),
      { ttlMs: cacheTtl.live, forceRefresh: options.forceRefresh },
    );
  };

  const fetchRuntimeLogs = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    return cachedRequest<SandboxLogs>(
      `bots:${botId}:runtime-logs:80`,
      () => apiGet(`/api/bots/${botId}/runtime-logs`, { params: { tail: 80 }, timeout: 3500 }),
      { ttlMs: cacheTtl.logs, forceRefresh: options.forceRefresh },
    );
  };

  const fetchOpenClawTranscripts = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    return cachedRequest<OpenClawLogs>(
      `bots:${botId}:openclaw-transcripts`,
      () => apiGet(`/api/bots/${botId}/openclaw-transcripts`, { params: { limit: 5, max_records: 80 }, timeout: 3500 }),
      { ttlMs: cacheTtl.logs, forceRefresh: options.forceRefresh },
    );
  };

  const fetchPerformance = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    return cachedRequest<PerformanceData>(
      `bots:${botId}:performance`,
      () => apiGet(`/api/bots/${botId}/performance`),
      { ttlMs: cacheTtl.live, forceRefresh: options.forceRefresh },
    );
  };

  const fetchTokenUsage = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    return cachedRequest<TokenUsageData>(
      `bots:${botId}:token-usage`,
      () => apiGet(`/api/bots/${botId}/token-usage`),
      { ttlMs: cacheTtl.live, forceRefresh: options.forceRefresh },
    );
  };

  const fetchStrategies = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    return cachedRequest<StrategySummary[]>(
      `bots:${botId}:strategies`,
      () => apiGet(`/api/bots/${botId}/strategies`),
      { ttlMs: cacheTtl.staticList, forceRefresh: options.forceRefresh },
    );
  };

  const fetchModelGroups = async () => {
    const rows = await cachedRequest<ModelGroupOption[]>('models:groups', () => apiGet('/api/models/groups'), { ttlMs: cacheTtl.config });
    setModelGroups(rows || []);
  };

  const fetchMarketSources = async () => {
    const data = await cachedRequest<MarketSources>('market:sources', () => apiGet('/api/market/sources'), { ttlMs: cacheTtl.config });
    setMarketSources(data || null);
  };

  const fetchNewsProfiles = async () => {
    const rows = await cachedRequest<NewsProfileOption[]>('news:profiles', () => apiGet('/api/news/profiles'), { ttlMs: cacheTtl.config });
    setNewsProfiles(rows || []);
  };

  const fetchEligibleAdapters = async () => {
    const rows = await cachedRequest<EligibleAdapterOption[]>('adapters:eligible-live', () => apiGet('/api/adapters/eligible-live'), { ttlMs: cacheTtl.config });
    setEligibleAdapters(rows || []);
  };

  const fetchPersonaManifest = async () => {
    const data = await cachedRequest<PersonaManifest>('bots:personas', () => apiGet('/api/bots/personas'), { ttlMs: cacheTtl.config });
    setPersonaManifest(data || null);
  };

  const fetchWorkspaceStatus = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    return cachedRequest<WorkspaceStatus>(
      `bots:${botId}:workspace-docs`,
      () => apiGet(`/api/bots/${botId}/workspace-docs`),
      { ttlMs: cacheTtl.logs, forceRefresh: options.forceRefresh },
    );
  };

  const refreshWorkspaceStatus = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    const status = await fetchWorkspaceStatus(botId, options);
    setWorkspaceStatusByBot(current => ({ ...current, [botId]: status }));
  };

  const refreshBotEvents = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    const events = await fetchBotEvents(botId, options);
    setEventsByBot(current => ({ ...current, [botId]: events }));
  };

  const refreshRuntimeLogs = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    try {
      const runtimeLogs = await fetchRuntimeLogs(botId, options);
      setSandboxLogsByBot(current => ({ ...current, [botId]: runtimeLogs }));
    } catch (err: any) {
      const message = err.response?.data?.detail || err.message || 'Failed to read runtime logs';
      setSandboxLogsByBot(current => ({ ...current, [botId]: sandboxLogFallback(botId, message) }));
    }
  };

  const refreshOpenClawTranscripts = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    try {
      const openClawLogs = await fetchOpenClawTranscripts(botId, options);
      setOpenClawLogsByBot(current => ({ ...current, [botId]: openClawLogs }));
    } catch (err: any) {
      const message = err.response?.data?.detail || err.message || 'Failed to read OpenClaw transcripts';
      setOpenClawLogsByBot(current => ({ ...current, [botId]: openClawLogFallback(botId, message) }));
    }
  };

  const refreshPerformance = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    const performance = await fetchPerformance(botId, options);
    setPerformanceByBot(current => ({ ...current, [botId]: performance }));
  };

  const refreshTokenUsage = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    const tokenUsage = await fetchTokenUsage(botId, options);
    setTokenUsageByBot(current => ({ ...current, [botId]: tokenUsage }));
  };

  const refreshBotDerivedData = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    await Promise.all([refreshBotEvents(botId, options), refreshPerformance(botId, options), refreshTokenUsage(botId, options)]);
  };

  const refreshStrategies = async (botId: string, options: { forceRefresh?: boolean } = {}) => {
    const strategies = await fetchStrategies(botId, options);
    setStrategiesByBot(current => ({ ...current, [botId]: strategies }));
  };

  const fetchBots = async (options: { includeDerived?: boolean; forceRefresh?: boolean } = {}) => {
    try {
      const nextBots = await cachedRequest<Bot[]>(
        'bots:list',
        () => apiGet('/api/bots/'),
        { ttlMs: cacheTtl.bots, forceRefresh: options.forceRefresh },
      );
      setBots(nextBots);
      if (!options.includeDerived) {
        return;
      }

      const pairs = await Promise.all(
        nextBots.map(async bot => {
          const [events, performance, tokenUsage, strategies] = await Promise.all([
            fetchBotEvents(bot.id, { forceRefresh: options.forceRefresh }).catch(() => []),
            fetchPerformance(bot.id, { forceRefresh: options.forceRefresh }).catch(() => null),
            fetchTokenUsage(bot.id, { forceRefresh: options.forceRefresh }).catch(() => null),
            fetchStrategies(bot.id, { forceRefresh: options.forceRefresh }).catch(() => []),
          ]);
          return [bot.id, events, performance, tokenUsage, strategies] as const;
        }),
      );

      setEventsByBot(Object.fromEntries(pairs.map(([id, events]) => [id, events])));
      setPerformanceByBot(Object.fromEntries(pairs.filter(([, , perf]) => perf).map(([id, , perf]) => [id, perf as PerformanceData])));
      setTokenUsageByBot(
        Object.fromEntries(pairs.filter(([, , , usage]) => usage).map(([id, , , usage]) => [id, usage as TokenUsageData])),
      );
      setStrategiesByBot(
        Object.fromEntries(pairs.map(([id, , , , strategies]) => [id, strategies as StrategySummary[]])),
      );
    } catch (err) {
      console.error('Failed to load Bot list', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchBots({ includeDerived: false, forceRefresh: true });
    fetchModelGroups().catch(err => console.error('Failed to load model groups', err));
    fetchMarketSources().catch(err => console.error('Failed to load market sources', err));
    fetchNewsProfiles().catch(err => console.error('Failed to load news profiles', err));
    fetchEligibleAdapters().catch(err => console.error('Failed to load eligible execution adapters', err));
    fetchPersonaManifest().catch(err => console.error('Failed to load personas', err));
    const timer = window.setInterval(() => fetchBots(), 15000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!panelBot || panelTab !== 'logs') return;
    const botId = panelBot.id;
    const refreshVisibleLogs = () => {
      refreshBotEvents(botId, { forceRefresh: true }).catch(() => undefined);
      if (selectedLogTab === 'sandbox') {
        refreshRuntimeLogs(botId, { forceRefresh: true }).catch(() => undefined);
      }
      if (selectedLogTab === 'openclaw') {
        refreshOpenClawTranscripts(botId, { forceRefresh: true }).catch(() => undefined);
      }
    };
    refreshVisibleLogs();
    const timer = window.setInterval(refreshVisibleLogs, 3000);
    return () => window.clearInterval(timer);
  }, [panelBot?.id, panelTab, selectedLogTab]);

  const toggleBotStatus = async (bot: Bot) => {
    setBusyBotId(bot.id);
    try {
      const action = bot.status === 'RUNNING' ? 'stop' : 'start';
      const res = await apiClient.post(`/api/bots/${bot.id}/${action}`);
      const updated = res.data.data as Bot;
      invalidateBotCache(bot.id);
      setBots(current => current.map(item => (item.id === bot.id ? { ...item, ...updated } : item)));
      refreshBotDerivedData(bot.id, { forceRefresh: true }).catch(() => undefined);
    } catch (err: any) {
      alert(t('bots.operationFailed', { error: err.response?.data?.detail || err.message }));
    } finally {
      setBusyBotId(null);
    }
  };

  const deleteBot = async (bot: Bot) => {
    if (!window.confirm(t('bots.deleteConfirm', { name: bot.name }))) {
      return;
    }
    try {
      await apiClient.delete(`/api/bots/${bot.id}`);
      invalidateBotCache(bot.id);
      setBots(current => current.filter(item => item.id !== bot.id));
      setEventsByBot(current => {
        const next = { ...current };
        delete next[bot.id];
        return next;
      });
      setPerformanceByBot(current => {
        const next = { ...current };
        delete next[bot.id];
        return next;
      });
      setTokenUsageByBot(current => {
        const next = { ...current };
        delete next[bot.id];
        return next;
      });
      setStrategiesByBot(current => {
        const next = { ...current };
        delete next[bot.id];
        return next;
      });
      setSandboxLogsByBot(current => {
        const next = { ...current };
        delete next[bot.id];
        return next;
      });
      setOpenClawLogsByBot(current => {
        const next = { ...current };
        delete next[bot.id];
        return next;
      });
      setWorkspaceStatusByBot(current => {
        const next = { ...current };
        delete next[bot.id];
        return next;
      });
      if (panelBot?.id === bot.id) {
        setPanelBot(null);
      }
    } catch (err: any) {
      alert(t('common.deleteFailed', { error: err.response?.data?.detail || err.message }));
    }
  };

  const deleteEditingBot = async () => {
    if (!editingId) return;
    const bot = bots.find(item => item.id === editingId);
    if (!bot) return;
    await deleteBot(bot);
    closeBotPanel();
  };

  const openCreateModal = () => {
    setEditingId(null);
    setFormData(defaultForm);
    setPanelBot(null);
    setIsModalOpen(true);
  };

  const openEditModal = (bot: Bot, initialTab: BotPanelTab = 'edit') => {
    const market = bot.market_config || { inherit_global: true };
    const news = bot.news_config || { inherit_global: true };
    const runtime = bot.runtime_config || {};
    const paper = bot.paper_config || {};
    setEditingId(bot.id);
    setPanelBot(bot);
    setPanelTab(initialTab);
    setSelectedLogTab('events');
    setFormData({
      name: bot.name,
      description: bot.description || '',
      system_prompt: bot.system_prompt,
      persona_config: toBotPersonaSelection(bot.persona_config, personaManifest),
      mode: bot.mode,
      model_group_id: bot.model_group_id || '',
      allowed_symbols: Array.isArray(bot.allowed_symbols) ? bot.allowed_symbols.join(', ') : '',
      max_leverage: String((bot.risk_config?.max_leverage as number | string | undefined) ?? 5),
      default_leverage: String((bot.risk_config?.default_leverage as number | string | undefined) ?? 2),
      allowed_directions: Array.isArray(bot.risk_config?.allowed_directions)
        ? (bot.risk_config?.allowed_directions as string[]).join(', ')
        : String(bot.risk_config?.allowed_directions || 'LONG, SHORT'),
      fee_rate: String((bot.risk_config?.fee_rate as number | string | undefined) ?? 0.0005),
      paper_initial_cash: String(paper.initial_cash ?? 10000),
      paper_currency: paper.currency || 'USDT',
      paper_fee_rate: String(paper.fee_rate ?? bot.risk_config?.fee_rate ?? 0.001),
      data_source_id: bot.data_source_id || '',
      market_inherit_global: market.inherit_global !== false,
      market_provider: (market.provider as 'ccxt' | 'mock') || 'mock',
      market_exchange: market.exchange || 'okx',
      market_scenario: market.scenario || 'clean_macd_long',
      market_symbol: market.symbol || bot.allowed_symbols?.[0] || 'ETH_USDT',
      market_timeframe: market.timeframe || '1h',
      market_seed: String(market.seed ?? 42),
      news_inherit_global: news.inherit_global !== false,
      news_profile_id: news.profile_id || '',
      openclaw_enabled: Boolean(runtime.openclaw_enabled),
      openclaw_command: runtime.openclaw_command || 'openclaw',
      openclaw_agent_id: runtime.openclaw_agent_id || '',
      exchange_adapter_id: bot.exchange_adapter_id || '',
    });
    setIsModalOpen(true);
    if (initialTab === 'trading') {
      refreshPerformance(bot.id, { forceRefresh: true }).catch(() => undefined);
    }
    if (initialTab === 'strategy') {
      refreshStrategies(bot.id, { forceRefresh: true }).catch(() => undefined);
    }
    if (initialTab === 'logs') {
      refreshBotEvents(bot.id, { forceRefresh: true }).catch(() => undefined);
    }
    if (initialTab === 'workspace') {
      refreshWorkspaceStatus(bot.id, { forceRefresh: true }).catch(() => undefined);
    }
  };

  const closeBotPanel = () => {
    setIsModalOpen(false);
    setPanelBot(null);
    setEditingId(null);
  };

  const rerunBacktest = async (bot: Bot, strategyId: string) => {
    setBusyBotId(bot.id);
    try {
      await apiClient.post(`/api/bots/${bot.id}/strategies/${strategyId}/backtest`, {
        timeframe: backtestForm.timeframe,
        limit: Number(backtestForm.limit || 5000),
        start_at: localInputToUtc(backtestForm.start_at, timezone),
        end_at: localInputToUtc(backtestForm.end_at, timezone),
        walk_forward: backtestForm.walk_forward,
        force_refresh: false,
      });
      invalidateBotCache(bot.id);
      await Promise.all([refreshStrategies(bot.id, { forceRefresh: true }), refreshBotEvents(bot.id, { forceRefresh: true })]);
    } catch (err: any) {
      alert(t('bots.backtestFailed', { error: err.response?.data?.detail || err.message }));
    } finally {
      setBusyBotId(null);
    }
  };

  const selectCurrentStrategy = async (bot: Bot, strategyId: string) => {
    setBusyBotId(bot.id);
    try {
      const response = await apiClient.post(`/api/bots/${bot.id}/strategies/${strategyId}/activate`);
      const activeStrategy = response.data.data as StrategySummary;
      invalidateBotCache(bot.id);
      setBots(current => current.map(item => (item.id === bot.id ? { ...item, active_strategy: activeStrategy } : item)));
      await Promise.all([
        refreshStrategies(bot.id, { forceRefresh: true }),
        refreshBotEvents(bot.id, { forceRefresh: true }),
      ]);
    } catch (err: any) {
      alert(t('bots.switchStrategyFailed', { error: err.response?.data?.detail || err.message }));
    } finally {
      setBusyBotId(null);
    }
  };

  const advanceMockMarket = async (bot: Bot) => {
    setBusyBotId(bot.id);
    try {
      const market = bot.resolved_market_config || bot.market_config || {};
      const response = await apiClient.post('/api/market/mock/advance', {
        bot_id: bot.id,
        bars: Number(mockAdvanceBars || 50),
        symbol: market.symbol || bot.allowed_symbols?.[0] || 'ETH_USDT',
        timeframe: market.timeframe || '1h',
        scenario: market.scenario || 'clean_macd_long',
        seed: Number(market.seed || 42),
      });
      const result = response.data?.data || {};
      const generatedText = Number(result.generated_bars || 0) > 0
        ? t('bots.mockGenerated', { count: result.generated_bars })
        : '';
      const resultText = t('bots.mockAdvanced', {
        bars: result.advanced_bars || mockAdvanceBars,
        position: result.replay_position || result.cursor,
        generated: generatedText,
        signals: result.triggered || 0,
      });
      setMockReplayNoticeByBot(current => ({
        ...current,
        [bot.id]: { tone: 'success', text: resultText },
      }));
      invalidateBotCache(bot.id);
      const refreshed = await Promise.allSettled([
        refreshBotEvents(bot.id, { forceRefresh: true }),
        refreshPerformance(bot.id, { forceRefresh: true }),
      ]);
      if (refreshed.some(item => item.status === 'rejected')) {
        setMockReplayNoticeByBot(current => ({
          ...current,
          [bot.id]: {
            tone: 'warning',
            text: t('bots.mockRefreshFailed', { result: resultText }),
          },
        }));
      }
    } catch (err: any) {
      const isGatewayFailure = err.response?.status === 502;
      const text = isGatewayFailure
        ? t('bots.mockBadGateway')
        : t('bots.mockFailed', { error: err.response?.data?.detail || err.message });
      setMockReplayNoticeByBot(current => ({
        ...current,
        [bot.id]: { tone: 'error', text },
      }));
    } finally {
      setBusyBotId(null);
    }
  };

  const saveBot = async () => {
    if (!formData.name.trim()) {
      alert(t('bots.nameRequired'));
      return;
    }
    setSaving(true);
    try {
      const selectedSource = (marketSources?.data_sources || []).find(source => source.id === formData.data_source_id);
      const legacyMarketConfig = selectedSource
        ? {
            inherit_global: false,
            provider: selectedSource.provider,
            exchange: selectedSource.provider === 'mock' ? 'mock' : selectedSource.exchange,
            scenario: selectedSource.mock_scenario || undefined,
            symbol: selectedSource.config?.symbol || formData.allowed_symbols.split(',')[0]?.trim() || 'ETH_USDT',
            timeframe: selectedSource.config?.timeframe || '1h',
            seed: selectedSource.seed ?? 42,
          }
        : {
            inherit_global: true,
            provider: formData.market_provider,
            exchange: formData.market_exchange,
            scenario: formData.market_scenario,
            symbol: formData.market_symbol,
            timeframe: formData.market_timeframe,
            seed: Number(formData.market_seed || 42),
          };
      const payload = {
        name: formData.name,
        description: formData.description,
        system_prompt: formData.system_prompt,
        persona_config: toBotPersonaSelection(formData.persona_config, personaManifest),
        mode: formData.mode,
        model_group_id: formData.model_group_id || null,
        data_source_id: formData.data_source_id || null,
        exchange_adapter_id: formData.mode === 'LIVE' ? formData.exchange_adapter_id || null : null,
        allowed_symbols: formData.allowed_symbols.split(',').map(s => s.trim()).filter(Boolean),
        market_config: legacyMarketConfig,
        news_config: {
          inherit_global: formData.news_inherit_global,
          profile_id: formData.news_profile_id || null,
        },
        runtime_config: {
          openclaw_enabled: formData.openclaw_enabled,
          openclaw_command: formData.openclaw_command,
          openclaw_agent_id: formData.openclaw_agent_id,
        },
        risk_config: {
          max_position_pct: 0.1,
          max_daily_loss_pct: 0.2,
          max_consecutive_losses: 3,
          max_leverage: Number(formData.max_leverage || 1),
          default_leverage: Number(formData.default_leverage || 1),
          allowed_directions: formData.allowed_directions.split(',').map(s => s.trim().toUpperCase()).filter(Boolean),
          fee_rate: Number(formData.fee_rate || 0.0005),
        },
        paper_config: {
          initial_cash: Number(formData.paper_initial_cash || 10000),
          currency: formData.paper_currency.trim().toUpperCase() || 'USDT',
          fee_rate: Number(formData.paper_fee_rate || formData.fee_rate || 0.001),
        },
      };
      const res = editingId
        ? await apiClient.put(`/api/bots/${editingId}`, payload, { params: { restart_if_running: true } })
        : await apiClient.post('/api/bots/', payload);
      const saved = res.data.data as Bot;
      invalidateBotCache(saved.id);
      setBots(current => editingId
        ? current.map(item => (item.id === saved.id ? { ...item, ...saved } : item))
        : [saved, ...current]);
      if (editingId) {
        setPanelBot(current => current && current.id === saved.id ? { ...current, ...saved } : current);
      } else {
        setIsModalOpen(false);
      }
      refreshBotEvents(saved.id, { forceRefresh: true }).catch(() => undefined);
    } catch (err: any) {
      alert(t('common.saveFailed', { error: err.response?.data?.detail || err.message }));
    } finally {
      setSaving(false);
    }
  };

  const renderStrategySummary = (bot: Bot) => {
    const strategy = strategiesByBot[bot.id]?.find(item => item.is_active) || bot.active_strategy;
    if (!strategy) {
      return (
        <div className="qa-strategy-strip">
          <div>
            <div>{t('bots.noActiveStrategy')}</div>
            <div className="qa-muted">{t('bots.generateStrategyFirst')}</div>
          </div>
        </div>
      );
    }

    const backtest = strategy.latest_backtest;
    const version = strategy.latest_version?.version || '-';
    return (
      <div className="qa-strategy-strip">
        <div>
          <div>{strategy.name}</div>
          <div className="qa-muted">v{version} · {strategy.status}</div>
        </div>
        <div>
          <div className={(backtest?.total_return || 0) >= 0 ? 'qa-success' : 'qa-danger'}>
            {formatPct((backtest?.total_return || 0) * 100)}
          </div>
          <div className="qa-muted">{t('bots.backtestTrades', { count: backtest?.trade_count ?? 0 })}</div>
        </div>
      </div>
    );
  };

  const renderMarketSummary = (bot: Bot) => {
    if (bot.data_source_error) {
      return (
        <div className="qa-market-strip">
          <div>
            <div className="qa-danger">{t('bots.dataSourceError')}</div>
            <div className="qa-muted">{bot.data_source_error}</div>
          </div>
        </div>
      );
    }
    const market = bot.resolved_market_config || bot.market_config || {};
    const provider = market.provider || 'ccxt';
    const label = provider === 'mock'
      ? `mock / ${market.scenario || 'clean_macd_long'}`
      : `ccxt / ${market.exchange || 'okx'}`;
    return (
      <div className="qa-market-strip">
        <div>
          <div>{label}</div>
          <div className="qa-muted">{market.symbol || bot.allowed_symbols?.[0] || 'ETH_USDT'} · {market.timeframe || '1h'}</div>
        </div>
      </div>
    );
  };

  const renderOpenClawStatus = (bot: Bot) => {
    const enabled = Boolean(bot.runtime_config?.openclaw_enabled);
    const status = bot.status;
    let label = t('bots.openclawDisabled');
    let className = 'qa-muted';
    if (enabled && status === 'RUNNING') {
      label = t('bots.openclawRunning');
      className = 'qa-success';
    } else if (enabled && status === 'ERROR') {
      label = t('bots.openclawFailed');
      className = 'qa-danger';
    } else if (enabled) {
      label = t('bots.openclawPending');
      className = 'qa-muted';
    }
    return (
      <div className="qa-market-strip">
        <div>
          <div className={className}>{label}</div>
          <div className="qa-muted">{bot.runtime_config?.openclaw_command || 'openclaw'}</div>
        </div>
      </div>
    );
  };

  const switchPanelTab = (tab: BotPanelTab) => {
    if (!panelBot) return;
    setPanelTab(tab);
    if (tab === 'trading') {
      refreshPerformance(panelBot.id, { forceRefresh: true }).catch(() => undefined);
    }
    if (tab === 'strategy') {
      refreshStrategies(panelBot.id, { forceRefresh: true }).catch(() => undefined);
    }
    if (tab === 'logs') {
      refreshBotEvents(panelBot.id, { forceRefresh: true }).catch(() => undefined);
    }
    if (tab === 'workspace') {
      refreshWorkspaceStatus(panelBot.id, { forceRefresh: true }).catch(() => undefined);
    }
  };

  const syncWorkspaceDocs = async (bot: Bot) => {
    setBusyBotId(bot.id);
    try {
      const response = await apiClient.post(`/api/bots/${bot.id}/workspace-docs/sync`);
      setWorkspaceStatusByBot(current => ({ ...current, [bot.id]: response.data.data as WorkspaceStatus }));
      invalidateCache(`bots:${bot.id}:workspace-docs`);
    } catch (err: any) {
      alert(t('bots.workspaceSyncFailed', { error: err.response?.data?.detail || err.message }));
    } finally {
      setBusyBotId(null);
    }
  };

  const renderBotEditPanel = () => (
    <>
      {formData.mode === 'LIVE' && (
        <div className="neu-card-inset qa-source-mode-card qa-live-execution-card">
          <div className="qa-section-head">
            <h4>{t('bots.liveExecution')}</h4>
            <span className="qa-danger">{t('bots.liveExecutionWarning')}</span>
          </div>
          <div>
            <label className="qa-label">{t('bots.verifiedAdapter')}</label>
            <select className="neu-input qa-field" value={formData.exchange_adapter_id} onChange={e => setFormData({ ...formData, exchange_adapter_id: e.target.value })}>
              <option value="">{t('bots.selectEligibleAdapter')}</option>
              {eligibleAdapters.map(adapter => (
                <option key={adapter.id} value={adapter.id}>{adapter.name} / {adapter.exchange_code.toUpperCase()} / verified</option>
              ))}
            </select>
            {eligibleAdapters.length === 0 && <div className="qa-reason">{t('bots.noEligibleAdapter')}</div>}
          </div>
          <div className="qa-meta-row">
            <span className="neu-tag">{t('bots.isolatedOnly')}</span>
            <span className="neu-tag">{t('bots.protectiveRequired')}</span>
            <span className="neu-tag">{t('bots.confirmRequired')}</span>
          </div>
        </div>
      )}

      <div className="neu-card-inset qa-market-config-box">
        <div className="qa-section-head">
          <h3>{t('bots.runtime')}</h3>
          <span className="qa-muted">{t('bots.runtimeHelp')}</span>
        </div>
        <label className="qa-inline-check">
          <input
            type="checkbox"
            checked={formData.openclaw_enabled}
            onChange={e => setFormData({ ...formData, openclaw_enabled: e.target.checked })}
          />
          {t('bots.enableOpenclaw')}
        </label>
        <div className="qa-form-row">
          <div>
            <label className="qa-label">{t('bots.openclawCommand')}</label>
            <input
              className="neu-input qa-field"
              value={formData.openclaw_command}
              onChange={e => setFormData({ ...formData, openclaw_command: e.target.value })}
            />
          </div>
          <div>
            <label className="qa-label">{t('bots.openclawAgent')}</label>
            <input
              className="neu-input qa-field"
              value={formData.openclaw_agent_id}
              onChange={e => setFormData({ ...formData, openclaw_agent_id: e.target.value })}
            />
          </div>
        </div>
      </div>

      <div className="neu-card-inset qa-market-config-box">
        <div className="qa-section-head">
          <h3>{t('bots.marketSource')}</h3>
          <span className="qa-muted">{t('bots.marketSourceHelp')}</span>
        </div>
        <div>
          <label className="qa-label">{t('bots.dataSource')}</label>
          <select
            className="neu-input qa-field"
            value={formData.data_source_id}
            onChange={e => setFormData({ ...formData, data_source_id: e.target.value, market_inherit_global: !e.target.value })}
          >
            <option value="">{t('bots.useDefaultDataSource')}</option>
            {(marketSources?.data_sources || []).map(source => (
              <option key={source.id} value={source.id}>
                {source.name} {source.is_default ? '(default)' : ''} / {source.provider === 'mock' ? source.mock_scenario : source.exchange}
              </option>
            ))}
          </select>
        </div>
        <div className="qa-reason">
          {selectedFormDataSource
            ? `${selectedFormDataSource.provider === 'mock' ? 'Mock replay' : 'CCXT market'} · ${selectedFormDataSource.provider === 'mock' ? selectedFormDataSource.mock_scenario : selectedFormDataSource.exchange} · ${selectedFormDataSource.config?.timeframe || '1h'}`
            : t('bots.defaultDataSourceHelp')}
        </div>
        {selectedFormDataSource?.provider === 'mock' && (
          <div className="neu-card-inset qa-source-mode-card">
            <div className="qa-section-head">
              <h4>{t('bots.mockReplay')}</h4>
              <span className="qa-muted">{t('bots.mockReplayHelp')}</span>
            </div>
            <div className="qa-form-row">
              <div><span className="qa-label">{t('bots.scenario')}</span><strong>{selectedFormDataSource.mock_scenario || 'clean_macd_long'}</strong></div>
              <div><span className="qa-label">{t('bots.seed')}</span><strong>{selectedFormDataSource.seed ?? 42}</strong></div>
            </div>
          </div>
        )}
        {selectedFormDataSource?.provider === 'ccxt' && (
          <div className="neu-card-inset qa-source-mode-card">
            <div className="qa-section-head">
              <h4>{t('bots.ccxtMarket')}</h4>
              <span className="qa-muted">{t('bots.ccxtMarketHelp')}</span>
            </div>
            <div><span className="qa-label">{t('bots.exchange')}</span><strong>{selectedFormDataSource.exchange || 'okx'}</strong></div>
          </div>
        )}
      </div>
      <div className="neu-card-inset qa-market-config-box">
        <div className="qa-section-head">
          <h3>{t('bots.newsSource')}</h3>
          <span className="qa-muted">{t('bots.newsSourceHelp')}</span>
        </div>
        <label className="qa-inline-check">
          <input
            type="checkbox"
            checked={formData.news_inherit_global}
            onChange={e => setFormData({ ...formData, news_inherit_global: e.target.checked })}
          />
          {t('bots.inheritNews')}
        </label>
        <div>
          <label className="qa-label">{t('bots.newsProfile')}</label>
          <select
            className="neu-input qa-field"
            value={formData.news_profile_id}
            onChange={e => setFormData({ ...formData, news_profile_id: e.target.value })}
            disabled={formData.news_inherit_global}
          >
            <option value="">{t('bots.defaultProfile')}</option>
            {newsProfiles.map(profile => (
              <option key={profile.id} value={profile.id}>
                {profile.name} / {profile.mode}{profile.is_default ? ' / default' : ''}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div>
        <label className="qa-label">{t('bots.name')}</label>
        <input type="text" className="neu-input qa-field" placeholder={t('bots.namePlaceholder')}
          value={formData.name} onChange={e => setFormData({ ...formData, name: e.target.value })} />
      </div>

      <div>
        <label className="qa-label">{t('bots.description')}</label>
        <input type="text" className="neu-input qa-field" placeholder={t('bots.descriptionPlaceholder')}
          value={formData.description} onChange={e => setFormData({ ...formData, description: e.target.value })} />
      </div>

      <div className="neu-card-inset qa-card-compact">
        <div className="qa-section-head">
          <h3>{t('bots.personaSection')}</h3>
          <span className="qa-muted">{t('bots.personaHelp')}</span>
        </div>
        <div className="qa-form-row">
          <label>
            <span className="qa-label">{t('bots.persona')}</span>
            <select
              className="neu-input qa-field"
              value={resolvePersonaPresetId(formData.persona_config, personaManifest)}
              onChange={e => setFormData({
                ...formData,
                persona_config: { preset_id: e.target.value, custom_text: '' },
              })}
            >
              {(personaManifest?.presets || []).map(preset => (
                <option key={preset.id} value={preset.id}>{preset.name}</option>
              ))}
            </select>
          </label>
        </div>
      </div>

      <div className="qa-form-row">
        <div>
          <label className="qa-label">{t('bots.runMode')}</label>
          <select className="neu-input qa-field"
            value={formData.mode} onChange={e => setFormData({ ...formData, mode: e.target.value as BotMode })}>
            <option value="SIMULATION">{t('bots.simulationMode')}</option>
            <option value="LIVE">{t('bots.liveMode')}</option>
          </select>
        </div>
        <div>
          <label className="qa-label">{t('bots.modelGroup')}</label>
          <select className="neu-input qa-field"
            value={formData.model_group_id}
            onChange={e => setFormData({ ...formData, model_group_id: e.target.value })}>
            <option value="">{t('bots.useDefaultModelGroup')}</option>
            {modelGroups.map(group => (
              <option key={group.id} value={group.id}>
                {group.name}{group.is_default ? ` · ${t('common.default')}` : ''}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="qa-form-row">
        <div>
          <label className="qa-label">{t('bots.whitelist')}</label>
          <input type="text" className="neu-input qa-field" placeholder="BTC_USDT, ETH_USDT"
            value={formData.allowed_symbols} onChange={e => setFormData({ ...formData, allowed_symbols: e.target.value })} />
        </div>
        <div>
          <label className="qa-label">{t('bots.feeRate')}</label>
          <input type="number" min="0" step="0.0001" className="neu-input qa-field"
            value={formData.fee_rate} onChange={e => setFormData({ ...formData, fee_rate: e.target.value })} />
        </div>
      </div>

      <div className="neu-card-inset qa-market-config-box">
        <div className="qa-section-head">
          <h3>{t('bots.paperAccount')}</h3>
          <span className="qa-muted">{t('bots.paperAccountHelp')}</span>
        </div>
        <div className="qa-form-row">
          <label>
            <span className="qa-label">{t('bots.paperInitialCash')}</span>
            <input
              aria-label={t('bots.paperInitialCash')}
              type="number"
              min="1"
              step="100"
              className="neu-input qa-field"
              value={formData.paper_initial_cash}
              onChange={e => setFormData({ ...formData, paper_initial_cash: e.target.value })}
            />
          </label>
          <label>
            <span className="qa-label">{t('bots.paperCurrency')}</span>
            <input
              aria-label={t('bots.paperCurrency')}
              className="neu-input qa-field"
              value={formData.paper_currency}
              onChange={e => setFormData({ ...formData, paper_currency: e.target.value })}
            />
          </label>
          <label>
            <span className="qa-label">{t('bots.paperFeeRate')}</span>
            <input
              aria-label={t('bots.paperFeeRate')}
              type="number"
              min="0"
              step="0.0001"
              className="neu-input qa-field"
              value={formData.paper_fee_rate}
              onChange={e => setFormData({ ...formData, paper_fee_rate: e.target.value })}
            />
          </label>
        </div>
      </div>
      <div className="qa-form-row">
        <div>
          <label className="qa-label">{t('bots.maxLeverage')}</label>
          <input type="number" min="1" step="1" className="neu-input qa-field"
            value={formData.max_leverage} onChange={e => setFormData({ ...formData, max_leverage: e.target.value })} />
        </div>
        <div>
          <label className="qa-label">{t('bots.defaultLeverage')}</label>
          <input type="number" min="1" step="0.5" className="neu-input qa-field"
            value={formData.default_leverage} onChange={e => setFormData({ ...formData, default_leverage: e.target.value })} />
        </div>
      </div>

      <div className="qa-form-row">
        <div>
          <label className="qa-label">{t('bots.allowedDirections')}</label>
          <div className="qa-check-row">
            <label className="qa-inline-check">
              <input
                type="checkbox"
                checked={formHasDirection(formData.allowed_directions, 'LONG')}
                onChange={e => setFormData({
                  ...formData,
                  allowed_directions: toggleFormDirection(formData.allowed_directions, 'LONG', e.target.checked),
                })}
              />
              Long
            </label>
            <label className="qa-inline-check">
              <input
                type="checkbox"
                checked={formHasDirection(formData.allowed_directions, 'SHORT')}
                onChange={e => setFormData({
                  ...formData,
                  allowed_directions: toggleFormDirection(formData.allowed_directions, 'SHORT', e.target.checked),
                })}
              />
              Short
            </label>
          </div>
        </div>
      </div>
    </>
  );

  const selectedEvents = panelBot ? eventsByBot[panelBot.id] || [] : [];
  const selectedSandboxLogs = panelBot ? sandboxLogsByBot[panelBot.id] : null;
  const selectedOpenClawLogs = panelBot ? openClawLogsByBot[panelBot.id] : null;
  const selectedPerformance = panelBot ? performanceByBot[panelBot.id] : null;
  const selectedStrategies = panelBot ? strategiesByBot[panelBot.id] || [] : [];
  const selectedWorkspaceStatus = panelBot ? workspaceStatusByBot[panelBot.id] || panelBot.workspace_status : null;
  const selectableStrategies = selectedStrategies.filter(
    strategy => strategy.is_active || strategy.latest_backtest?.status === 'PASSED',
  );
  const editingBot = editingId ? bots.find(bot => bot.id === editingId) : null;
  const selectedFormDataSource = (marketSources?.data_sources || []).find(source => source.id === formData.data_source_id);

  return (
    <div className="qa-page">
      <PageHeader
        icon={<Cpu />}
        title={t('bots.title')}
        subtitle={t('bots.subtitle', { total: bots.length, running: runningCount })}
        actions={(
          <button className="neu-btn qa-btn-primary" onClick={openCreateModal}>
            <Plus size={18} /> {t('bots.create')}
          </button>
        )}
      />

      <div className="qa-grid">
        {loading ? <p>{t('bots.loading')}</p> : bots.map(bot => {
          const isRunning = bot.status === 'RUNNING';
          const isBusy = busyBotId === bot.id;
          return (
            <div key={bot.id} className="neu-card qa-bot-card">
              <div className="qa-bot-card__top">
                <div>
                  <h3 className="qa-bot-card__title">
                    <Activity color={isRunning ? '#28a745' : 'var(--text-sub)'} size={20} />
                    {bot.name}
                  </h3>
                  <p className="qa-bot-card__description">{bot.description || t('bots.noDescription')}</p>
                </div>
                <span className={`qa-status-pill ${isRunning ? 'qa-status-pill--running' : ''}`}>{bot.status}</span>
              </div>

              <div className="qa-meta-row">
                <span className="neu-tag">{t('bots.mode')}: {bot.mode}</span>
                {bot.mode === 'LIVE' && <span className="neu-tag">{t('bots.liveGate')}: {bot.live_gate_status || 'UNCONFIGURED'}</span>}
                <span className="neu-tag">{t('bots.symbols')}: {bot.allowed_symbols?.length || 0}</span>
              </div>

              <div className="neu-card-inset qa-event-preview">{renderMarketSummary(bot)}</div>
              <div className="neu-card-inset qa-event-preview">{renderOpenClawStatus(bot)}</div>
              <div className="neu-card-inset qa-event-preview">{renderStrategySummary(bot)}</div>

              <div className="qa-actions">
                <button
                  className={`neu-btn qa-text-btn ${isRunning ? 'qa-danger' : 'qa-success'}`}
                  onClick={() => toggleBotStatus(bot)}
                  disabled={isBusy || Boolean(bot.data_source_error)}
                >
                  {isRunning ? <><Square size={16} /> {t('bots.stop')}</> : <><Play size={16} /> {t('bots.start')}</>}
                </button>
                {bot.data_source_error && <span className="qa-reason qa-danger">{t('bots.fixDataSourceFirst')}</span>}
                <div className="qa-action-group">
                  <button className="neu-btn qa-icon-btn" onClick={() => openEditModal(bot)} title={t('bots.settings')} aria-label={t('bots.settings')}>
                    <Settings size={16} />
                  </button>
                </div>
              </div>
              {mockReplayNoticeByBot[bot.id] && (
                <div className={`qa-replay-notice qa-replay-notice--${mockReplayNoticeByBot[bot.id].tone}`}>
                  {mockReplayNoticeByBot[bot.id].text}
                </div>
              )}

            </div>
          );
        })}
      </div>

      {isModalOpen && !panelBot && (
        <div className="qa-modal-backdrop">
          <div className="neu-card qa-modal">
            <div className="qa-modal__header">
              <h3 className="qa-modal__title">{t('bots.newBot')}</h3>
              <button className="neu-btn qa-icon-btn" onClick={closeBotPanel} aria-label={t('common.close')}>
                <X size={18} />
              </button>
            </div>

            <div className="neu-content qa-form">
              {renderBotEditPanel()}
            </div>

            <div className="qa-modal__footer">
              <button className="neu-btn qa-btn-primary" onClick={saveBot} disabled={saving}>
                <Save size={18} /> {saving ? t('common.saving') : t('common.save')}
              </button>
            </div>
          </div>
        </div>
      )}

      {isModalOpen && panelBot && (
        <BotModalFrame
          title={`${panelBot.name} / Settings`}
          subtitle={t('bots.panelSubtitle')}
          onClose={closeBotPanel}
        >
          <div className="qa-log-tabs" role="tablist" aria-label={t('bots.sections')}>
            <button className={`neu-btn ${panelTab === 'edit' ? 'active' : ''}`} onClick={() => switchPanelTab('edit')}>{t('bots.editBot')}</button>
            <button className={`neu-btn ${panelTab === 'trading' ? 'active' : ''}`} onClick={() => switchPanelTab('trading')}>{t('bots.trading')}</button>
            <button className={`neu-btn ${panelTab === 'strategy' ? 'active' : ''}`} onClick={() => switchPanelTab('strategy')}>{t('bots.currentStrategy')}</button>
            <button className={`neu-btn ${panelTab === 'logs' ? 'active' : ''}`} onClick={() => switchPanelTab('logs')}>{t('bots.logs')}</button>
            <button className={`neu-btn ${panelTab === 'workspace' ? 'active' : ''}`} onClick={() => switchPanelTab('workspace')}>{t('bots.workspace')}</button>
          </div>

          {panelTab === 'edit' && (
            <>
              <div className="neu-content qa-form">
                {renderBotEditPanel()}
              </div>
              <div className="qa-modal__footer">
                <button className="neu-btn qa-danger" onClick={deleteEditingBot} disabled={saving}>
                  <Trash2 size={18} /> {t('bots.deleteBot')}
                </button>
                <button className="neu-btn qa-btn-primary" onClick={saveBot} disabled={saving}>
                  <Save size={18} /> {saving ? t('common.saving') : editingBot?.status === 'RUNNING' ? t('bots.saveRestart') : t('common.save')}
                </button>
              </div>
            </>
          )}

          {panelTab === 'trading' && (
            <>
              {(panelBot.resolved_market_config?.provider || panelBot.market_config?.provider) === 'mock' && (
                <div className="qa-action-group">
                  <label>
                    <span className="qa-label">{t('bots.mockAdvanceBars')}</span>
                    <input
                      className="neu-input qa-field"
                      type="number"
                      min="1"
                      max="500"
                      value={mockAdvanceBars}
                      onChange={event => setMockAdvanceBars(event.target.value)}
                    />
                  </label>
                  <button
                    className="neu-btn qa-text-btn"
                    onClick={() => advanceMockMarket(panelBot)}
                    disabled={busyBotId === panelBot.id || panelBot.status !== 'RUNNING'}
                    title={t('bots.advanceMockTitle')}
                  >
                    <Activity size={16} /> Mock +{mockAdvanceBars}
                  </button>
                </div>
              )}
              {!selectedPerformance ? (
                <div className="neu-card-inset qa-log-entry qa-muted">{t('bots.noLedger')}</div>
              ) : (
                <>
                  <div className="qa-performance-grid">
                    <div className="neu-card-inset qa-metric">
                      <strong className={selectedPerformance.summary.estimated_total_pnl_percent >= 0 ? 'qa-success' : 'qa-danger'}>
                        {formatPct(selectedPerformance.summary.estimated_total_pnl_percent)}
                      </strong>
                      <span>{t('bots.estimatedTotalReturn')}</span>
                    </div>
                    <div className="neu-card-inset qa-metric">
                      <strong>{selectedPerformance.summary.total_trades}</strong>
                      <span>{t('bots.tradeCount')}</span>
                    </div>
                    <div className="neu-card-inset qa-metric">
                      <strong>{selectedPerformance.summary.open_trades}</strong>
                      <span>{t('bots.openPositions')}</span>
                    </div>
                    <div className="neu-card-inset qa-metric">
                      <strong>{formatPct(selectedPerformance.summary.realized_pnl_percent)}</strong>
                      <span>{t('bots.realizedReturn')}</span>
                    </div>
                  </div>

                  <div className="neu-card-inset qa-chart-panel">
                    <MiniEquityChart curve={selectedPerformance.equity_curve} />
                  </div>

                  <div className="qa-table-wrap">
                    <table className="qa-trade-table">
                      <thead>
                        <tr>
                          <th>{t('common.time')}</th>
                          <th>{t('bots.symbols')}</th>
                          <th>{t('bots.direction')}</th>
                          <th>{t('bots.entryPrice')}</th>
                          <th>{t('common.estimatedReturn')}</th>
                          <th>{t('common.status')}</th>
                          <th>{t('bots.reason')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {selectedPerformance.trades.length === 0 ? (
                          <tr>
                            <td colSpan={7} className="qa-muted">{t('bots.noTrades')}</td>
                          </tr>
                        ) : selectedPerformance.trades.map(trade => (
                          <tr key={trade.id}>
                            <td className="qa-muted">{trade.created_at ? formatApiTime(trade.created_at, timezone) : '-'}</td>
                            <td>{trade.symbol}</td>
                            <td>{trade.direction}</td>
                            <td>{trade.entry_price ?? '-'}</td>
                            <td className={(trade.estimated_pnl_percent ?? 0) >= 0 ? 'qa-success' : 'qa-danger'}>
                              {formatPct(trade.estimated_pnl_percent)}
                            </td>
                            <td>{trade.result}</td>
                            <td>{trade.reasoning}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </>
          )}

          {panelTab === 'strategy' && (
            <>
              <div className="neu-card-inset qa-backtest-controls">
                <label>
                  <span>{t('bots.timeframe')}</span>
                  <select
                    className="neu-input"
                    value={backtestForm.timeframe}
                    onChange={event => setBacktestForm(current => ({ ...current, timeframe: event.target.value }))}
                  >
                    <option value="1m">1m</option>
                    <option value="5m">5m</option>
                    <option value="15m">15m</option>
                    <option value="1h">1h</option>
                    <option value="4h">4h</option>
                    <option value="1d">1d</option>
                  </select>
                </label>
                <label>
                  <span>{t('bots.startTime')} ({timezone})</span>
                  <input
                    className="neu-input"
                    type="datetime-local"
                    value={backtestForm.start_at}
                    onChange={event => setBacktestForm(current => ({ ...current, start_at: event.target.value }))}
                  />
                </label>
                <label>
                  <span>{t('bots.endTime')} ({timezone})</span>
                  <input
                    className="neu-input"
                    type="datetime-local"
                    value={backtestForm.end_at}
                    onChange={event => setBacktestForm(current => ({ ...current, end_at: event.target.value }))}
                  />
                </label>
                <label>
                  <span>{t('bots.minCandles')}</span>
                  <input
                    className="neu-input"
                    type="number"
                    min="220"
                    max="10000"
                    value={backtestForm.limit}
                    onChange={event => setBacktestForm(current => ({ ...current, limit: event.target.value }))}
                  />
                </label>
                <label className="qa-inline-check">
                  <input
                    type="checkbox"
                    checked={backtestForm.walk_forward}
                    onChange={event => setBacktestForm(current => ({ ...current, walk_forward: event.target.checked }))}
                  />
                  {t('common.walkForward')}
                </label>
              </div>

              <BotStrategySwitcher
                strategies={selectableStrategies}
                busy={busyBotId === panelBot.id}
                onSelect={strategyId => selectCurrentStrategy(panelBot, strategyId)}
                onBacktest={strategyId => rerunBacktest(panelBot, strategyId)}
              />
            </>
          )}

          {panelTab === 'logs' && (
            <>
              <div className="qa-log-tabs">
                <button className={`neu-btn ${selectedLogTab === 'events' ? 'active' : ''}`} onClick={() => setSelectedLogTab('events')}>
                  {t('bots.quantagentEvents')}
                </button>
                <button className={`neu-btn ${selectedLogTab === 'sandbox' ? 'active' : ''}`} onClick={() => {
                  setSelectedLogTab('sandbox');
                  refreshRuntimeLogs(panelBot.id, { forceRefresh: true }).catch(() => undefined);
                }}>
                  {t('bots.sandbox')}
                </button>
                <button className={`neu-btn ${selectedLogTab === 'openclaw' ? 'active' : ''}`} onClick={() => {
                  setSelectedLogTab('openclaw');
                  refreshOpenClawTranscripts(panelBot.id, { forceRefresh: true }).catch(() => undefined);
                }}>
                  {t('bots.openclawTranscript')}
                </button>
              </div>

              <div className="qa-terminal-log">
                {selectedLogTab === 'events' && (
                  selectedEvents.length === 0 ? (
                    <pre className="qa-terminal-block">$ tail -f bot_event_logs&#10;# {t('bots.noEvents')}</pre>
                  ) : selectedEvents.map(event => (
                    <pre key={event.id} className="qa-terminal-block">{terminalEvent(event, timezone)}</pre>
                  ))
                )}

                {selectedLogTab === 'sandbox' && (
                  !selectedSandboxLogs ? (
                    <pre className="qa-terminal-block">$ docker logs qa-bot-{panelBot.id}&#10;# {t('bots.readingSandbox')}</pre>
                  ) : selectedSandboxLogs.sandbox.logs.length === 0 ? (
                    <pre className="qa-terminal-block">
                      {[
                        `$ docker logs ${selectedSandboxLogs.sandbox.container_name} --tail 80`,
                        selectedSandboxLogs.fetch_failed ? '# log_fetch_failed=true' : '',
                        `# status=${selectedSandboxLogs.sandbox.status}`,
                        `# ${selectedSandboxLogs.sandbox.error || t('bots.noStdout')}`,
                      ].filter(Boolean).join('\n')}
                    </pre>
                  ) : (
                    <pre className="qa-terminal-block">
                      {[
                        `$ docker logs ${selectedSandboxLogs.sandbox.container_name} --tail 80`,
                        `# status=${selectedSandboxLogs.sandbox.status}`,
                        '',
                        selectedSandboxLogs.sandbox.logs.map(line => formatLogLine(line, timezone)).join('\n'),
                      ].join('\n')}
                    </pre>
                  )
                )}

                {selectedLogTab === 'openclaw' && (
                  !selectedOpenClawLogs ? (
                    <pre className="qa-terminal-block">$ tail -f openclaw/sessions/*.jsonl&#10;# {t('bots.readingOpenclaw')}</pre>
                  ) : selectedOpenClawLogs.openclaw.transcripts.length === 0 ? (
                    <pre className="qa-terminal-block">
                      {[
                        `$ ls ${selectedOpenClawLogs.openclaw.state_dir}/sessions`,
                        selectedOpenClawLogs.fetch_failed ? '# log_fetch_failed=true' : '',
                        `# exists=${selectedOpenClawLogs.openclaw.exists} sessions=${selectedOpenClawLogs.openclaw.sessions_dir_exists}`,
                        `# ${selectedOpenClawLogs.openclaw.disabled_reason || selectedOpenClawLogs.openclaw.empty_reason || t('bots.noOpenclawTranscript')}`,
                      ].filter(Boolean).join('\n')}
                    </pre>
                  ) : selectedOpenClawLogs.openclaw.transcripts.map(transcript => (
                    <pre key={transcript.file} className="qa-terminal-block">
                      {[
                        `$ tail -n ${transcript.records.length} ${transcript.file}`,
                        `# updated_at=${transcript.updated_at ? formatApiTime(transcript.updated_at, timezone) : '-'}`,
                        transcript.records.map(record => terminalOpenClawRecord(record, timezone)).join('\n\n'),
                      ].join('\n')}
                    </pre>
                  ))
                )}
              </div>
            </>
          )}

          {panelTab === 'workspace' && (
            <>
              <div className="qa-action-group">
                <button className="neu-btn qa-text-btn" onClick={() => refreshWorkspaceStatus(panelBot.id, { forceRefresh: true })}>
                  <RefreshCw size={16} /> {t('bots.refresh')}
                </button>
                <button className="neu-btn qa-text-btn" onClick={() => syncWorkspaceDocs(panelBot)} disabled={busyBotId === panelBot.id}>
                  <RefreshCw size={16} /> {t('bots.sync')}
                </button>
              </div>
              <p className="qa-muted">{selectedWorkspaceStatus?.state_dir || t('bots.workspaceNotSynced')}</p>
              <div className="qa-table-wrap">
                <table className="qa-table">
                  <thead>
                    <tr>
                      <th>{t('bots.document')}</th>
                      <th>{t('bots.owner')}</th>
                      <th>{t('bots.writable')}</th>
                      <th>{t('common.status')}</th>
                      <th>{t('bots.updated')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(selectedWorkspaceStatus?.documents || []).map(doc => (
                      <tr key={doc.file_name}>
                        <td>{doc.file_name}</td>
                        <td>{doc.owner === 'quantagent' ? t('bots.quantagentControlled') : t('bots.openclawControlled')}</td>
                        <td>{doc.writable ? t('common.yes') : t('common.no')}</td>
                        <td>{doc.exists ? t('bots.generated') : t('bots.missing')}</td>
                        <td>{doc.updated_at ? formatApiTime(doc.updated_at, timezone) : '-'}</td>
                      </tr>
                    ))}
                    {!selectedWorkspaceStatus?.documents?.length && (
                      <tr>
                        <td colSpan={5} className="qa-muted">{t('bots.noWorkspaceDocs')}</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </BotModalFrame>
      )}

    </div>
  );
};

export default BotsPage;
