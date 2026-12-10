import { Button } from '@heroui/button';
import { useDisplayTime } from '../system/display-time';
import type { Command, CommandResult } from './api';

export const commands = [
  { name: 'context', description: '查看下一轮对话会带入的历史及可用的运行用量' },
  { name: 'reset', description: '清空下一轮的对话上下文，保留历史记录' },
  { name: 'compact', description: '压缩较早的对话，保留近期消息原文' },
  { name: 'status', description: '查看当前阶段、最近动作或停止原因' },
  { name: 'evidence', description: '查看本轮提供、读取和引用的证据' },
] as const satisfies readonly { name: Command; description: string }[];

export function CommandMenu({ choices, selected, onSelect }: {
  choices: readonly (typeof commands)[number][]; selected: number; onSelect: (name: Command) => void;
}) {
  return <div className="napcat-surface nw-compact-frame nw-edge-actions grid max-h-44 gap-1 overflow-auto nw-scrollbar" role="group" aria-label="对话命令">
    {choices.map(({ name, description }, index) => <Button key={name} data-nw-ui type="button" size="sm"
      variant={index === selected ? 'flat' : 'light'} color={index === selected ? 'primary' : 'default'}
      className="h-auto min-h-8 shrink-0 justify-start whitespace-normal px-2 py-1 text-left" onPress={() => onSelect(name)}>
      <code>/{name}</code><span className="qa-muted">{description}</span>
    </Button>)}
  </div>;
}

export function commandError(code: string) {
  const reasons: Record<string, string> = {
    CHAT_CONTEXT_BUSY: '小组正在研究、评审或处理角色对话，完成后可调整对话上下文。',
    CHAT_CONTEXT_CHANGED: '压缩期间对话上下文已更新，请重新执行 /compact。',
    CHAT_CONTEXT_UNAVAILABLE: '当前小组架构暂未接入对话上下文管理。',
    CHAT_COMPACTION_ACTIVE: '此角色已有压缩请求在运行。',
    CHAT_COMPACTION_INVALID: '模型未返回可用的短摘要，已保留原有上下文。',
    CHAT_COMPACTION_UNAVAILABLE: '压缩时未能连接角色模型，已保留原有上下文。',
    DSH_CONVERSATION_NOT_FOUND: '找不到此角色对应的任务。',
    DSH_MODEL_ENDPOINT_UNSUPPORTED: '当前角色的模型供应商地址不可用于 DSH。',
    DSH_MODEL_KEY_UNAVAILABLE: '当前角色的模型 Key 不可用。',
    DSH_MODEL_ROUTE_CHANGED: '角色的模型配置已更新，请重新执行压缩。',
  };
  if (code.startsWith('CHAT_COMPACTION_HTTP_')) {
    return `模型供应商返回 HTTP ${code.split('_').at(-1)}，已保留原有上下文。`;
  }
  return reasons[code] ?? code;
}

const statuses: Record<string, string> = {
  QUEUED: '等待运行', ANALYZING: '运行中', COMPLETED: '已完成', FAILED: '失败',
  RUNNING: '运行中', OK: '已完成', CANCELLED: '已取消', SKIPPED: '已跳过',
  running: '运行中', retrying: '重试中', finalizing: '正在收尾', idle: '本轮回复已结束', failed: '失败',
};
const steps: Record<string, string> = { tool_call: '调用工具', tool_result: '收到工具结果', message: '角色回复', model_request: '模型请求' };
const number = (value: number) => value.toLocaleString('zh-CN');

export function CommandFeedback({ result, reasonText }: { result: CommandResult; reasonText: (code: string) => string }) {
  const displayTime = useDisplayTime();
  const { command, data } = result;
  let body;
  switch (command) {
    case 'reset':
      body = <p>已重置。下一条普通对话从新的上下文开始，历史记录仍可查看。</p>;
      break;
    case 'compact':
      body = <p>{data.changed ? <>估算用量由 {number(data.before)} 降至 {number(data.after)} tokens，保留了近期原文。</>
        : '当前可压缩的早期对话太少，继续沿用现有上下文。'}</p>;
      break;
    case 'context': {
      const { metrics } = data;
      body = <>
        <p>近期消息 {data.messages} / {data.message_limit} 条 · {data.summary ? '含历史摘要' : '暂无历史摘要'}{data.reset && ' · 已重置'}</p>
        <p>历史估算 {number(data.estimated_tokens)} / {number(data.token_limit)} tokens</p>
        {(data.summary || data.recent.length > 0) && <details>
          <summary className="qa-muted cursor-pointer">查看将带入的对话</summary>
          {data.summary && <p className="mt-1 whitespace-pre-wrap"><strong>历史摘要</strong> · {data.summary}</p>}
          <ul className="mt-1 space-y-1 p-0">{data.recent.map(({ speaker, text }, index) => <li key={index} className="whitespace-pre-wrap">
            <strong>{speaker === 'user' ? '用户' : '角色'}</strong> · {text}
          </li>)}</ul>
        </details>}
        {metrics ? <p>截至 {displayTime(metrics.at)} 的最近模型请求 · {metrics.input_tokens == null ? '供应商未返回输入用量' :
          `输入 ${number(metrics.input_tokens)}${metrics.window == null ? '' : ` / ${number(metrics.window)}`} tokens`}
          {metrics.output_tokens != null && ` · 输出 ${number(metrics.output_tokens)} tokens`}
          {metrics.remaining != null && ` · 常规调用余 ${metrics.remaining} 次${metrics.final_used ? ' · 收尾额度已用' : ''}`}</p>
          : <p className="qa-muted">暂时没有当前运行的模型用量回报。</p>}
      </>;
      break;
    }
    case 'status':
      body = data.status ? <>
        <p>任务{statuses[data.status] ?? data.status}{data.stage ? ` · 角色${statuses[data.stage] ?? data.stage}` : ' · 尚无此角色阶段记录'}
          {data.phase && data.phase !== 'running' && statuses[data.phase] && ` · ${statuses[data.phase]}`}</p>
        {data.last && steps[data.last] && <p>最近动作 · {steps[data.last]}{data.tool && ` ${data.tool}`}</p>}
        {data.reason && <p>{reasonText(data.reason)} <code>{data.reason}</code></p>}
      </> : <p>暂无任务记录。</p>;
      break;
    case 'evidence':
      body = data ? <>
        <p>平台提供 · {data.has_manifest ? data.keys.length ? data.keys.join('、') : '清单无条目' : '暂无证据清单'}</p>
        <p>读取记录 · {[...(data.file_read ? ['evidence.json（至少一页）'] : []), ...data.read_keys].join('、') || '暂无可核实记录'}</p>
        <p>结论引用 · {data.references.join('、') || '暂无可核实记录'}</p>
      </> : <p>暂无关联的任务证据。</p>;
      break;
  }
  return <div className="napcat-surface max-h-44 space-y-1 overflow-auto rounded-lg px-3 py-2 text-xs [overflow-wrap:anywhere] nw-scrollbar" role="status">
    <code className="font-semibold">/{command}</code>
    {body}
  </div>;
}
