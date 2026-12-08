import { formatApiTime } from '../services/chartTime';
import { useDisplayTimezone } from '../services/displayTimezone';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Activity, Bot, MessageSquare, RefreshCw, Send, Sparkles, TestTube2 } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { FeedbackBanner, PageHeader } from '../components/ui';
import { apiClient, apiErrorMessage, apiGet } from '../services/apiClient';
import { useI18n } from '../i18n';

type BotRow = {
  id: string;
  name: string;
  status: string;
  mode: string;
  runtime_config?: {
    openclaw_enabled?: boolean;
  };
  allowed_symbols?: string[];
  resolved_market_config?: {
    provider?: string;
    scenario?: string;
    symbol?: string;
    timeframe?: string;
    seed?: number;
  };
};

type ConversationMessage = {
  id: string;
  event_type: string;
  role: 'user' | 'assistant' | 'status' | 'system';
  text: string;
  payload: Record<string, any>;
  openclaw_meta?: {
    model?: string;
    provider?: string;
    duration_ms?: number;
    usage?: Record<string, number>;
    session_file?: string;
  } | null;
  created_at: string | null;
};

type TranscriptRecord = {
  line: number;
  timestamp?: string | null;
  type?: string | null;
  role?: string | null;
  model?: string | null;
  text?: string;
  usage?: Record<string, any> | null;
};

type ConversationData = {
  bot: BotRow;
  messages: ConversationMessage[];
  openclaw: {
    state_dir: string;
    exists: boolean;
    sessions_dir_exists: boolean;
    session_dirs?: string[];
    transcripts: Array<{
      file: string;
      updated_at: string | null;
      records: TranscriptRecord[];
    }>;
    errors: Array<Record<string, any>>;
  };
};

function formatUsage(usage?: Record<string, number>) {
  if (!usage) return null;
  const input = usage.input ?? usage.input_tokens ?? usage.prompt_tokens ?? 0;
  const output = usage.output ?? usage.output_tokens ?? usage.completion_tokens ?? 0;
  const total = usage.total ?? usage.total_tokens ?? input + output;
  return `${total} tokens · in ${input} / out ${output}`;
}

function compactText(text: string, emptyText: string) {
  return text?.trim() || emptyText;
}

function formatEvidenceNumber(value: unknown, digits = 4) {
  const number = Number(value);
  if (!Number.isFinite(number)) return value === undefined || value === null ? '-' : String(value);
  return Number.isInteger(number) ? String(number) : number.toFixed(digits).replace(/\.?0+$/, '');
}

function evidenceSummaryFromMessage(item: ConversationMessage) {
  if (item.event_type === 'chat_user_message') return null;
  return item.payload?.evidence_summary || item.payload?.evidence?.context_summary || null;
}

function renderEvidenceSummary(item: ConversationMessage, timezone: string, t: (key: string, params?: Record<string, string | number | boolean | null | undefined>) => string) {
  const evidence = evidenceSummaryFromMessage(item);
  if (!evidence) return null;

  const market = evidence.market;
  const news = evidence.news;
  const account = evidence.account;
  const strategy = evidence.strategy;
  const hasEvidence = market || news || account || strategy;
  if (!hasEvidence) return null;

  return (
    <div className="qa-evidence-block">
      <div className="qa-evidence-block__title">{t('conversation.evidence')}</div>
      {market && (
        <div className="qa-evidence-row">
          <strong>{t('conversation.market')}</strong>
          <span>
            {market.symbol || '-'} {market.timeframe || '-'} · {market.provider || '-'}
            {market.exchange ? `/${market.exchange}` : market.scenario ? `/${market.scenario}` : ''}
            {market.window_candles ? ` · ${market.window_candles} candles` : ''}
          </span>
          <span>
            {market.window_start ? formatApiTime(market.window_start, timezone) : '-'} - {market.window_end ? formatApiTime(market.window_end, timezone) : '-'}
          </span>
          <span>
            latest {formatEvidenceNumber(market.latest_close)}{market.close_change_pct !== undefined ? ` · change ${formatEvidenceNumber(market.close_change_pct)}%` : ''}
          </span>
        </div>
      )}
      {news && (
        <div className="qa-evidence-row">
          <strong>{t('conversation.news')}</strong>
          <span>
            {news.profile || '-'}{news.mode ? `/${news.mode}` : ''} · {news.event_count ?? 0} events
          </span>
          {news.latest_headline && <span>{news.latest_headline}</span>}
        </div>
      )}
      {account && (
        <div className="qa-evidence-row">
          <strong>{t('conversation.account')}</strong>
          <span>
            {account.currency || 'USDT'} cash {formatEvidenceNumber(account.current_cash, 2)}
            {account.realized_pnl !== undefined ? ` · realized PnL ${formatEvidenceNumber(account.realized_pnl, 2)}` : ''}
          </span>
        </div>
      )}
      {strategy && (
        <div className="qa-evidence-row">
          <strong>{t('conversation.strategy')}</strong>
          <span>
            {strategy.active_name || strategy.active_id || 'none'}
            {strategy.active_version ? ` · ${strategy.active_version}` : ''}
            {strategy.active_status ? ` · ${strategy.active_status}` : ''}
          </span>
        </div>
      )}
    </div>
  );
}

const ConversationPage = () => {
  const { t } = useI18n();
  const { timezone } = useDisplayTimezone();
  const [searchParams, setSearchParams] = useSearchParams();
  const [bots, setBots] = useState<BotRow[]>([]);
  const [selectedBotId, setSelectedBotId] = useState(searchParams.get('bot') || '');
  const [conversation, setConversation] = useState<ConversationData | null>(null);
  const [message, setMessage] = useState('');
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [toolBusy, setToolBusy] = useState('');
  const streamRef = useRef<HTMLDivElement | null>(null);
  const sendingRef = useRef(false);

  const selectedBot = useMemo(
    () => bots.find(bot => bot.id === selectedBotId) || null,
    [bots, selectedBotId],
  );

  const loadBots = async () => {
    const rows = await apiGet<BotRow[]>('/api/bots/');
    setBots(rows);
    if (!selectedBotId && rows.length) {
      setSelectedBotId(rows[0].id);
      setSearchParams({ bot: rows[0].id });
    }
  };

  const loadConversation = async (botId = selectedBotId) => {
    if (!botId) return;
    const data = await apiGet<ConversationData>(`/api/bots/${botId}/conversation`, {
      params: { limit: 120, _: Date.now() },
      timeout: 5000,
    });
    setConversation(data);
  };

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    loadBots()
      .catch(err => {
        if (!cancelled) setError(apiErrorMessage(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!selectedBotId) return;
    setSearchParams({ bot: selectedBotId });
    loadConversation(selectedBotId).catch(err => setError(apiErrorMessage(err)));
    const timer = window.setInterval(() => {
      loadConversation(selectedBotId).catch(() => undefined);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [selectedBotId]);

  useEffect(() => {
    const stream = streamRef.current;
    if (!stream) return;
    window.requestAnimationFrame(() => {
      stream.scrollTop = stream.scrollHeight;
    });
  }, [conversation?.messages.length, conversation?.messages.at(-1)?.id]);

  const sendMessage = async () => {
    const text = message.trim();
    if (!selectedBotId || !text) return;
    if (sendingRef.current) return;
    sendingRef.current = true;
    setSending(true);
    setError('');
    try {
      await apiClient.post(`/api/bots/${selectedBotId}/chat`, {
        message: text,
        scene: 'real_time_analysis',
      });
      setMessage('');
      await loadConversation(selectedBotId);
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  };

  const runResearchTool = async (toolName: string) => {
    if (!selectedBotId) return;
    setToolBusy(toolName);
    setError('');
    try {
      if (toolName === 'generate_strategy') {
        await apiClient.post(`/api/bots/${selectedBotId}/strategies/generate-python`);
      } else if (toolName === 'revise_strategy') {
        await apiClient.post(`/api/bots/${selectedBotId}/chat`, {
          message: t('conversation.revisePrompt'),
          scene: 'strategy_research',
        });
      } else if (toolName === 'advance_mock') {
        const market = selectedBot?.resolved_market_config || {};
        await apiClient.post('/api/market/mock/advance', {
          bot_id: selectedBotId,
          bars: 50,
          symbol: market.symbol || selectedBot?.allowed_symbols?.[0] || 'ETH_USDT',
          timeframe: market.timeframe || '1h',
          scenario: market.scenario || 'clean_macd_long',
          seed: Number(market.seed || 42),
        });
      } else {
        await apiClient.post(`/api/bots/${selectedBotId}/research-tools/${toolName}`, {
          symbol: selectedBot?.resolved_market_config?.symbol || selectedBot?.allowed_symbols?.[0],
          limit: toolName === 'strategy_backtest_artifact' ? 5000 : toolName === 'market_get_candles' ? 100 : 20,
          timeframe: selectedBot?.resolved_market_config?.timeframe || '1h',
        });
      }
      await loadConversation(selectedBotId);
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setToolBusy('');
    }
  };

  return (
    <div className="qa-page">
      <PageHeader
        icon={<MessageSquare size={22} />}
        title={t('conversation.title')}
        subtitle={t('conversation.subtitle')}
        actions={(
          <button className="neu-btn qa-text-btn" onClick={() => loadConversation()} disabled={!selectedBotId}>
            <RefreshCw size={16} /> {t('common.refresh')}
          </button>
        )}
      />

      <div className="neu-card-inset qa-filter-bar">
        <select
          className="neu-input"
          value={selectedBotId}
          onChange={event => setSelectedBotId(event.target.value)}
        >
          {bots.map(bot => (
            <option key={bot.id} value={bot.id}>
              {bot.name} · {bot.status}
            </option>
          ))}
        </select>
        {selectedBot && (
          <>
            <span className="neu-tag">{selectedBot.mode}</span>
            <span className={`neu-tag ${selectedBot.status === 'RUNNING' ? 'qa-success' : 'qa-muted'}`}>{selectedBot.status}</span>
            <span className="neu-tag">{t('conversation.openclawStatus', { status: selectedBot.runtime_config?.openclaw_enabled ? t('conversation.enabled') : t('conversation.disabled') })}</span>
          </>
        )}
      </div>

      {error && <FeedbackBanner tone="danger">{error}</FeedbackBanner>}

      <div className="qa-conversation-layout">
        <section className="neu-card qa-conversation-panel">
          <div className="qa-action-group qa-conversation-tools">
            <button className="neu-btn qa-text-btn" disabled={!selectedBotId || Boolean(toolBusy)} onClick={() => runResearchTool('generate_strategy')}>
              <Sparkles size={16} /> {t('conversation.generateStrategy')}
            </button>
            <button className="neu-btn qa-text-btn" disabled={!selectedBotId || Boolean(toolBusy)} onClick={() => runResearchTool('revise_strategy')}>
              <Sparkles size={16} /> {t('conversation.reviseStrategy')}
            </button>
            <button className="neu-btn qa-text-btn" disabled={!selectedBotId || Boolean(toolBusy)} onClick={() => runResearchTool('strategy_backtest_artifact')}>
              <TestTube2 size={16} /> {t('conversation.runBacktest')}
            </button>
            {selectedBot?.resolved_market_config?.provider === 'mock' && (
              <button className="neu-btn qa-text-btn" disabled={!selectedBotId || Boolean(toolBusy) || selectedBot.status !== 'RUNNING'} onClick={() => runResearchTool('advance_mock')}>
                <Activity size={16} /> {t('conversation.advanceMock')}
              </button>
            )}
          </div>
          <div className="qa-conversation-stream" ref={streamRef}>
            {loading ? (
              <div className="qa-empty">{t('conversation.loading')}</div>
            ) : !conversation?.messages.length ? (
              <div className="qa-empty">{t('conversation.empty')}</div>
            ) : conversation.messages.map(item => (
              <div key={item.id} className={`qa-chat-bubble qa-chat-bubble--${item.role}`}>
                <div className="qa-chat-bubble__meta">
                  <span>{item.role === 'assistant' ? 'OpenClaw' : item.role === 'user' ? t('conversation.you') : item.event_type}</span>
                  <span>{item.created_at ? formatApiTime(item.created_at, timezone) : '-'}</span>
                </div>
                <div className="qa-chat-bubble__text">{compactText(item.text, t('conversation.emptyMessage'))}</div>
                {renderEvidenceSummary(item, timezone, t)}
                {item.openclaw_meta && (
                  <div className="qa-chat-bubble__usage">
                    {item.openclaw_meta.provider}/{item.openclaw_meta.model}
                    {item.openclaw_meta.duration_ms ? ` · ${(item.openclaw_meta.duration_ms / 1000).toFixed(1)}s` : ''}
                    {formatUsage(item.openclaw_meta.usage) ? ` · ${formatUsage(item.openclaw_meta.usage)}` : ''}
                  </div>
                )}
              </div>
            ))}
          </div>

          <div className="neu-card-inset qa-conversation-input">
            <input
              className="neu-input"
              placeholder={t('conversation.inputPlaceholder')}
              value={message}
              onChange={event => setMessage(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Enter') sendMessage();
              }}
            />
            <button className="neu-btn qa-btn-primary" onClick={sendMessage} disabled={sending || !selectedBotId}>
              <Send size={16} /> {sending ? t('conversation.sending') : t('conversation.send')}
            </button>
          </div>
        </section>

        <aside className="neu-card qa-conversation-side">
          <h3><Bot size={18} /> {t('conversation.transcript')}</h3>
          {!conversation ? (
            <div className="qa-muted">{t('conversation.selectBotTranscript')}</div>
          ) : (
            <>
              <div className="qa-kv-list">
                <div><span>state</span><strong>{conversation.openclaw.exists ? 'exists' : 'missing'}</strong></div>
                <div><span>sessions</span><strong>{conversation.openclaw.sessions_dir_exists ? 'found' : 'empty'}</strong></div>
                <div><span>files</span><strong>{conversation.openclaw.transcripts.length}</strong></div>
              </div>

              <div className="qa-transcript-list">
                {conversation.openclaw.transcripts.length === 0 ? (
                  <pre className="qa-terminal-block">
                    {`$ find ${conversation.openclaw.state_dir} -path '*/sessions/*.jsonl'\n# ${t('conversation.noTranscript')}`}
                  </pre>
                ) : conversation.openclaw.transcripts.map(transcript => (
                  <div key={transcript.file} className="qa-transcript-file">
                    <div className="qa-transcript-file__head">
                      <strong>{transcript.file}</strong>
                      <span>{transcript.updated_at ? formatApiTime(transcript.updated_at, timezone) : '-'}</span>
                    </div>
                    {transcript.records.slice(-8).map(record => (
                      <pre key={`${transcript.file}-${record.line}`} className="qa-terminal-block">
                        {[
                          `$ transcript line ${record.line}`,
                          record.model ? `# model=${record.model}` : '',
                          record.usage ? `# usage=${JSON.stringify(record.usage)}` : '',
                          record.text || t('conversation.noVisibleText'),
                        ].filter(Boolean).join('\n')}
                      </pre>
                    ))}
                  </div>
                ))}
              </div>
            </>
          )}
        </aside>
      </div>
    </div>
  );
};

export default ConversationPage;
