import { useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Button } from '@heroui/button';
import { ModalBody, ModalFooter } from '@heroui/modal';
import ConfigModal from '../napcat/network_form_modal';
import { ConfigInput, ConfigSelect, ConfigTextarea } from '../napcat/components/network_edit/fields';
import { modelPath, saveModel, sceneLabel, type Binding, type ModelGroup, type Provider, type Scene } from './api';

type FormProps = { close: () => void; saved: (message: string) => void };
const presets = [
  ['google', 'Google Gemini', 'https://generativelanguage.googleapis.com/v1beta'],
  ['openai', 'OpenAI', 'https://api.openai.com/v1'],
  ['anthropic', 'Anthropic', 'https://api.anthropic.com/v1'],
  ['deepseek', 'DeepSeek', 'https://api.deepseek.com/v1'],
  ['openrouter', 'OpenRouter', 'https://openrouter.ai/api/v1'],
  ['alibaba-cloud', '阿里云 Qwen', 'https://dashscope.aliyuncs.com/compatible-mode/v1'],
] as const;

function Editor({ title, close, saved, submit, children }: FormProps & {
  title: string; submit: () => Promise<string>; children: (busy: boolean) => ReactNode;
}) {
  const form = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function save(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError('');
    try { const message = await submit(); saved(message); close(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : '保存失败。'); }
    finally { setBusy(false); }
  }
  return <ConfigModal title={title} onClose={close} busy={busy} size="2xl">
    <ModalBody>
      <form id={form} className="grid gap-4 w-full" onSubmit={save}>
        {children(busy)}
        {error && <p role="alert" className="nw-error">{error}</p>}
      </form>
    </ModalBody>
    <ModalFooter>
      <Button data-nw-ui variant="light" isDisabled={busy} onPress={close}>取消</Button>
      <Button data-nw-ui color="primary" type="submit" form={form} isLoading={busy}>保存</Button>
    </ModalFooter>
  </ConfigModal>;
}

export function ProviderForm({ provider, ...props }: FormProps & { provider?: Provider }) {
  const [preset, setPreset] = useState('custom');
  const [name, setName] = useState(provider?.name ?? '');
  const [baseUrl, setBaseUrl] = useState(provider?.base_url ?? '');
  const [description, setDescription] = useState(provider?.description ?? '');
  function selectPreset(key: string) {
    const selected = presets.find(item => item[0] === key);
    setPreset(key);
    setName(selected?.[0] ?? '');
    setBaseUrl(selected?.[2] ?? '');
  }
  async function submit() {
    let url: URL;
    try { url = new URL(baseUrl.trim()); }
    catch { throw new Error('请填写完整的 API 地址。'); }
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
      throw new Error('API 地址须为 HTTP(S)，不能包含凭据、查询参数或片段。');
    }
    if (!name.trim()) throw new Error('请填写供应商名称。');
    await saveModel(modelPath('providers', provider?.id), provider ? 'PUT' : 'POST', {
      name: name.trim(), base_url: url.href.replace(/\/+$/, ''), description: description.trim(),
    });
    return '供应商已保存。';
  }
  return <Editor {...props} title={provider ? '编辑供应商' : '添加供应商'} submit={submit}>{busy => <>
    {!provider && <ConfigSelect label="供应商预设" value={preset} onValueChange={selectPreset} isDisabled={busy}
      options={[{ key: 'custom', label: '自定义' }, ...presets.map(([key, label]) => ({ key, label }))]} />}
    <ConfigInput label="供应商名称" value={name} onValueChange={setName} isRequired isDisabled={busy} maxLength={80} />
    <ConfigInput label="API 地址" type="url" value={baseUrl} onValueChange={setBaseUrl} isRequired isDisabled={busy} maxLength={300} />
    <ConfigTextarea label="描述" value={description} onValueChange={setDescription} minRows={2} isDisabled={busy} />
    <p className="text-default-600">连接测试会把已保存的 Key 发送到此地址，只填写你信任的 API 地址。</p>
  </>}</Editor>;
}

export function KeyForm({ provider, ...props }: FormProps & { provider: Provider }) {
  const [key, setKey] = useState('');
  async function submit() {
    if (!key.trim()) throw new Error('请输入新 Key。');
    await saveModel(modelPath('providers', provider.id) + '/key', 'PUT', { api_key: key.trim() });
    return 'Key 已保存，可以测试连接。';
  }
  return <Editor {...props} title={`设置 Key：${provider.name}`} submit={submit}>{busy => <>
    <p className="text-default-600">当前 Key：{provider.api_key_masked || '未配置'}。保存会替换当前 Key。</p>
    <ConfigInput label="新 API Key" type="password" autoComplete="new-password" value={key} onValueChange={setKey}
      isRequired isDisabled={busy} />
  </>}</Editor>;
}

export function SceneForm({ scene, ...props }: FormProps & { scene?: Scene }) {
  const [name, setName] = useState(scene?.name ?? '');
  const [description, setDescription] = useState(scene?.description ?? '');
  async function submit() {
    if (!name.trim()) throw new Error('请填写场景名称。');
    await saveModel(modelPath('scenes', scene?.id), scene ? 'PUT' : 'POST', { name: name.trim(), description: description.trim() });
    return '场景已保存。';
  }
  return <Editor {...props} title={scene ? '编辑场景' : '添加场景'} submit={submit}>{busy => <>
    <ConfigInput label="场景名称" value={name} onValueChange={setName} isRequired isDisabled={busy || scene?.is_builtin} maxLength={80} />
    <ConfigTextarea label="描述" value={description} onValueChange={setDescription} minRows={2} isDisabled={busy} />
  </>}</Editor>;
}

type BindingDraft = Binding & { key: number };
const blankBinding = (key: number): BindingDraft => ({ key, scene_id: '', provider_id: '', model_name: '' });
const unverifiedTag = '[unverified_builtin]';

export function GroupForm({ group, providers, scenes, ...props }: FormProps & { group?: ModelGroup; providers: Provider[]; scenes: Scene[] }) {
  const [name, setName] = useState(group?.name ?? '');
  const unverified = group?.config_status === 'unverified_builtin';
  const [description, setDescription] = useState(() => (group?.description ?? '').replace(unverifiedTag, '').trim());
  const [showDescription, setShowDescription] = useState(false);
  const [bindings, setBindings] = useState<BindingDraft[]>(() => group?.bindings.length ? group.bindings.map(
    ({ scene_id, provider_id, model_name }, key) => ({ key, scene_id, provider_id, model_name }),
  ) : [blankBinding(0)]);
  const nextKey = useRef(bindings.length);
  const providerOptions = providers.map(item => ({ key: item.id, label: item.name }));
  function update(key: number, value: Partial<Binding>) {
    setBindings(current => current.map(row => row.key === key ? { ...row, ...value } : row));
  }
  function addBinding() {
    const row = blankBinding(nextKey.current++);
    setBindings(current => [...current, row]);
  }
  async function submit() {
    if (!name.trim()) throw new Error('请填写模型组名称。');
    if (bindings.some(row => !row.scene_id || !row.provider_id || !row.model_name)) {
      throw new Error('请补全场景、供应商和模型，或移除未完成的绑定。');
    }
    // The API replaces all rows; preserve legacy settings this form does not edit.
    const fallbacks = group?.fallbacks.map(({ scene_id, provider_id, model_name, priority, enabled }) =>
      ({ scene_id, provider_id, model_name, priority, enabled })) ?? [];
    await saveModel(modelPath('groups', group?.id), group ? 'PUT' : 'POST', {
      name: name.trim(), description: `${unverified ? `${unverifiedTag} ` : ''}${description.trim()}`.trim(),
      bindings: bindings.map(({ scene_id, provider_id, model_name }) => ({ scene_id, provider_id, model_name })),
      is_default: group?.is_default ?? false, fallbacks,
    });
    return '模型组已保存。';
  }
  return <Editor {...props} title={group ? '编辑模型组' : '创建模型组'} submit={submit}>{busy => <>
    <ConfigInput label="模型组名称" value={name} onValueChange={setName} isRequired isDisabled={busy} maxLength={100} />
    <div className="grid gap-3">
      {bindings.map((row, index) => {
        const usedScenes = new Set(bindings.filter(other => other.key !== row.key).map(other => other.scene_id));
        const sceneOptions = scenes.filter(scene => !usedScenes.has(scene.id)).map(scene => ({ key: scene.id, label: sceneLabel(scene) }));
        const provider = providers.find(item => item.id === row.provider_id);
        const available = provider?.last_models ?? [];
        const modelOptions = available.map(value => ({ key: value, label: value }));
        if (row.model_name && !available.includes(row.model_name)) modelOptions.unshift({ key: row.model_name, label: `${row.model_name}（原配置）` });
        return <fieldset key={row.key} className="min-w-0">
          <legend className="mb-2 text-sm font-semibold">{bindings.length === 1 ? '场景绑定' : `场景绑定 ${index + 1}`}</legend>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            <ConfigSelect label="场景" value={row.scene_id} onValueChange={scene_id => update(row.key, { scene_id })}
              placeholder="选择场景" isDisabled={busy} disallowEmptySelection options={sceneOptions} />
            <ConfigSelect label="供应商" value={row.provider_id} onValueChange={provider_id => update(row.key, { provider_id, model_name: '' })}
              placeholder="选择供应商" isDisabled={busy} disallowEmptySelection options={providerOptions} />
            <ConfigSelect label="模型" value={row.model_name} onValueChange={model_name => update(row.key, { model_name })}
              placeholder={provider && !modelOptions.length ? '请先拉取模型' : '选择模型'} isDisabled={busy || !modelOptions.length}
              disallowEmptySelection options={modelOptions} />
          </div>
          {bindings.length > 1 && <Button data-nw-ui size="sm" variant="light" className="mt-1" isDisabled={busy}
            onPress={() => setBindings(current => current.filter(item => item.key !== row.key))}>移除此绑定</Button>}
        </fieldset>;
      })}
      <div className="flex flex-wrap gap-2">
        <Button data-nw-ui size="sm" variant="flat" color="primary" isDisabled={busy || bindings.length >= scenes.length}
          onPress={addBinding}>添加场景</Button>
        <Button data-nw-ui size="sm" variant="light" isDisabled={busy} aria-expanded={showDescription}
          onPress={() => setShowDescription(open => !open)}>{showDescription ? '收起描述' : '描述（选填）'}</Button>
      </div>
      {showDescription && <ConfigTextarea label="描述" value={description} onValueChange={setDescription} minRows={2} isDisabled={busy} />}
    </div>
  </>}</Editor>;
}
