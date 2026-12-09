import { useId, useState } from 'react';
import { Button } from '@heroui/button';
import DisplayCard from '../napcat/components/display_card/container';
import SwitchCard from '../napcat/components/switch_card';
import { ConfigInput, ConfigSelect } from '../napcat/components/network_edit/fields';
import { getData } from '../api';
import { write } from '../groups/api';
import { useResource } from '../useResource';

const path = '/api/sys/config/agent-runtime';
const providersPath = '/api/models/providers';
const stageFields = {
  calls: '常规调用次数', token_budget: '总 token 预算（估算）', seconds: '运行时限（秒）', final_seconds: '收尾预留时间（秒）',
};
const contextFields = {
  context_window: '平台使用窗口（token）', output_tokens: '单次最大输出（token）', compact_at_percent: '压缩触发比例（%）',
  retain_percent: '近期原文保留比例（%）', headroom_tokens: '压缩余量（token）', summary_tokens: '摘要输出上限（token）',
  overflow_retries: '超窗恢复次数', compaction_retries: '压力持续时的补充压缩次数',
};
const memoryFields = {
  recent_messages: '近期消息条数', prior_research: '同源历史研究条数', estimated_tokens: '自动注入预算（估算 token）',
};
type Context = Record<keyof typeof contextFields, number> & { model_window: number | null; auto_compact: boolean };
type Model = Context & { provider_id: string; model: string };
type Runtime = { chat: Record<keyof typeof stageFields, number>; research: Record<keyof typeof stageFields, number>;
  fallback: Context; models: Model[]; memory: Record<keyof typeof memoryFields, number> };
type Provider = { id: string; name: string; last_models: string[] };
const load = (url: string, signal: AbortSignal) => getData<Runtime>(url, signal);
const loadProviders = (url: string, signal: AbortSignal) => getData<Provider[]>(url, signal);
const fieldsClass = 'grid gap-3 sm:grid-cols-2';
// The inset stroke keeps the footer inset at 16px, so a 32px card radius pairs with a 16px button radius.
const runtimeCardClass = 'rounded-[2rem] !border-0 ring-inset ring-[0.5px] ring-[var(--line-soft)]';

function NumberFields<K extends string>({ scope, labels, value }: { scope: string; labels: Record<K, string>; value: Record<NoInfer<K>, number> }) {
  return <div className={fieldsClass}>{(Object.keys(labels) as K[]).map(key => <ConfigInput key={key}
    name={`${scope}.${key}`} label={labels[key]} type="number" step={1} min={0} isRequired defaultValue={String(value[key])} />)}</div>;
}
function readFields<T extends Record<string, string>>(form: FormData, scope: string, labels: T) {
  return Object.fromEntries(Object.keys(labels).map(key => [key, Number(form.get(`${scope}.${key}`))])) as Record<keyof T, number>;
}
function ContextFields({ scope, value, known = false }: { scope: string; value: Context; known?: boolean }) {
  return <div className="grid gap-3">
    {known && <ConfigInput name={`${scope}.model_window`} label="模型实际窗口（token）" type="number"
      placeholder="未知时留空" defaultValue={value.model_window?.toString() ?? ''} min={4096} />}
    <SwitchCard name={`${scope}.auto_compact`} defaultSelected={value.auto_compact} label="自动压缩与溢出恢复" />
    <NumberFields scope={scope} labels={contextFields} value={value} />
  </div>;
}
function readContext(form: FormData, scope: string): Context {
  const window = form.get(`${scope}.model_window`);
  return { ...readFields(form, scope, contextFields), model_window: window ? Number(window) : null,
    auto_compact: form.has(`${scope}.auto_compact`) };
}
function ModelFields({ entry, scope, providers }: { entry: Model; scope: string; providers: Provider[] }) {
  const [provider, setProvider] = useState(entry.provider_id);
  const [model, setModel] = useState(entry.model);
  const suggestions = providers.find(item => item.id === provider)?.last_models ?? [];
  const options = providers.map(item => ({ key: item.id, label: item.name }));
  if (provider && !options.some(item => item.key === provider)) options.push({ key: provider, label: `未找到供应商 · ${provider}` });
  return <div className="grid gap-3">
    <input type="hidden" name={`${scope}.provider_id`} value={provider} />
    <input type="hidden" name={`${scope}.model`} value={model} />
    <ConfigSelect label="模型供应商" value={provider} onValueChange={value => { setProvider(value); setModel(''); }} options={options} />
    {suggestions.length > 0 && <ConfigSelect label="从已拉取的模型选择" value={model} onValueChange={setModel}
      options={suggestions.map(key => ({ key, label: key }))} />}
    <ConfigInput label="模型 ID" value={model} onValueChange={setModel} placeholder="填写模型的准确 ID" maxLength={160} />
    <ContextFields scope={scope} value={entry} known />
  </div>;
}

function RuntimeForm({ value }: { value: Runtime }) {
  const [entries, setEntries] = useState(() => value.models.map((entry, id) => ({ id, entry })));
  const [nextId, setNextId] = useState(entries.length);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const providers = useResource(providersPath, loadProviders);
  const formId = useId();

  async function save(form: FormData) {
    setBusy(true); setNotice(''); setError('');
    try {
      const models = entries.map(({ id }) => {
        const scope = `model.${id}`;
        return { ...readContext(form, scope), provider_id: String(form.get(`${scope}.provider_id`)),
          model: String(form.get(`${scope}.model`)).trim() };
      });
      if (models.some(item => !item.model || !item.provider_id)) throw new Error('请选择供应商并填写模型 ID。');
      await write(path, 'PUT', { chat: readFields(form, 'chat', stageFields), research: readFields(form, 'research', stageFields),
        fallback: readContext(form, 'fallback'), memory: readFields(form, 'memory', memoryFields), models });
      setNotice('Agent 运行配置已保存，仅对新运行生效。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '保存失败。');
    } finally { setBusy(false); }
  }

  return <DisplayCard title="Agent 运行配置" className={runtimeCardClass} action={
    <Button data-nw-ui type="submit" form={formId} color="primary" className="rounded-2xl" isLoading={busy} isDisabled={busy}>
      保存运行配置
    </Button>
  }>
    <form id={formId} className="grid gap-4" onSubmit={event => { event.preventDefault(); if (!busy) void save(new FormData(event.currentTarget)); }}>
      <p className="qa-muted">普通对话和研究分别使用各自的预算。每个角色阶段另保留 1 次收尾调用；已给出有效结论时不使用。</p>
      <fieldset className="grid gap-2" disabled={busy}>
        <legend className="mb-2 font-semibold">普通对话</legend>
        <NumberFields scope="chat" labels={stageFields} value={value.chat} />
      </fieldset>
      <fieldset className="grid gap-2" disabled={busy}>
        <legend className="mb-2 font-semibold">研究与评审</legend>
        <NumberFields scope="research" labels={stageFields} value={value.research} />
      </fieldset>
      <details className="border-t border-[var(--line-soft)] pt-3">
        <summary className="cursor-pointer font-semibold">高级设置 · 模型窗口、压缩与记忆</summary>
        <div className="grid gap-4 py-3">
          <fieldset className="grid gap-2" disabled={busy}>
            <legend className="mb-2 font-semibold">未知模型的默认策略</legend>
            <p className="qa-muted">窗口只是平台使用预算，不代表供应商的真实容量。已识别的官方 DeepSeek 模型使用其内置窗口，可通过下方覆盖。</p>
            <ContextFields scope="fallback" value={value.fallback} />
          </fieldset>
          {entries.map(({ id, entry }, index) => <fieldset key={id} className="grid gap-2 border-t border-[var(--line-soft)] pt-2" disabled={busy}>
            <legend className="font-semibold">模型配置 {index + 1}</legend>
            <ModelFields entry={entry} scope={`model.${id}`} providers={providers.data ?? []} />
            <div><Button data-nw-ui size="sm" variant="flat" onPress={() => setEntries(items => items.filter(item => item.id !== id))}>
              移除此模型配置
            </Button></div>
          </fieldset>)}
          <div><Button data-nw-ui size="sm" variant="flat" isDisabled={busy || !providers.data?.length || entries.length >= 100}
            onPress={() => { setEntries(items => [...items, { id: nextId, entry: { ...value.fallback, provider_id: '', model: '' } }]); setNextId(nextId + 1); }}>
            添加模型配置
          </Button>{providers.error && <p role="alert" className="nw-error">无法读取模型供应商：{providers.error}
            <Button data-nw-ui size="sm" variant="light" onPress={providers.reload}>重试</Button></p>}</div>
          <fieldset className="grid gap-2 border-t border-[var(--line-soft)] pt-2" disabled={busy}>
            <legend className="font-semibold">跨任务记忆</legend>
            <NumberFields scope="memory" labels={memoryFields} value={value.memory} />
            <p className="qa-muted">记忆仅供参考，不作为当轮证据；已发布的历史资料仍可通过共享工作区查阅。</p>
          </fieldset>
        </div>
      </details>
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert" className="nw-error">{error}</p>}
    </form>
  </DisplayCard>;
}

export default function AgentRuntimeSettings() {
  const config = useResource(path, load);
  if (config.data) return <RuntimeForm value={config.data} />;
  return <DisplayCard title="Agent 运行配置" className={runtimeCardClass}>
    {config.error ? <div className="grid gap-2">
      <p role="alert" className="nw-error">{config.error}</p>
      <div><Button data-nw-ui variant="flat" onPress={config.reload}>重试</Button></div>
    </div> : <p role="status">正在读取 Agent 运行配置…</p>}
  </DisplayCard>;
}
