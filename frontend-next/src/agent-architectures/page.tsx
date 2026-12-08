import { useId, useRef, useState, type FormEvent } from 'react';
import { Button } from '@heroui/button';
import { ModalBody, ModalFooter } from '@heroui/modal';
import DisplayCard from '../napcat/components/display_card/container';
import { ConfigTextarea } from '../napcat/components/network_edit/fields';
import ConfigModal from '../napcat/network_form_modal';
import { useResource } from '../useResource';
import { PageHeading, QueryFeedback } from '../workspace';
import { address, loadArchitectures, loadManifest, register, remove, type Architecture, type Registered } from './api';
import example from './example.yaml?raw';

const statuses: Record<Architecture['status'], [string, string]> = {
  adapter_verified: ['沙盒适配已验证', '此部署尚未启用小组 Worker。'],
  group_available: ['可用于小组', '小组可配置收盘触发的自动会议。'],
  not_integrated: ['待接入', '尚未接入新版 Agent Gateway。'],
  legacy_only: ['仅旧版接入', '有旧版沙盒链路，尚未接入新版 Agent Gateway。'],
  registered: ['已登记', '声明校验已通过；尚未运行契约测试。'],
};
const runtimeNames = { container: '容器', process: '进程', cli_agent: '交互式 CLI', remote_http: '远程 HTTP' };

function ArchitectureCard({ item, view }: { item: Architecture; view?: () => void }) {
  const [status, detail] = statuses[item.status];
  return <DisplayCard title={item.name} action={view && <Button size="sm" variant="flat" onPress={view}
    aria-label={`查看声明：${item.name} ${item.version}`}>查看声明</Button>}>
    <div className="grid gap-1">
      <p>{[item.id, item.version && `v${item.version}`, item.runtime && runtimeNames[item.runtime]].filter(Boolean).join(' · ')}</p>
      <p><strong>{status}</strong></p>
      <p className="qa-muted">{detail}</p>
    </div>
  </DisplayCard>;
}

function RegisterForm({ close, done }: { close: () => void; done: () => void }) {
  const formId = useId();
  const [source, setSource] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submitting = useRef(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!source.trim() || submitting.current) return;
    if (new TextEncoder().encode(source).length > 32768) { setError('agent.yaml 不能超过 32 KiB。'); return; }
    submitting.current = true;
    setBusy(true); setError('');
    try { await register(source); done(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : '登记失败。'); }
    finally { submitting.current = false; setBusy(false); }
  }

  return <ConfigModal title="登记自定义架构" onClose={close} busy={busy} size="2xl">
    <ModalBody><form id={formId} className="grid gap-4" onSubmit={submit}>
      <p className="qa-muted">粘贴符合 Issue #2 的声明。不要填入 API Key 或其他凭据。</p>
      <ConfigTextarea monospace label="agent.yaml" placeholder="schema_version: 1" value={source} onValueChange={setSource}
        isRequired isDisabled={busy} minRows={10} maxRows={20} spellCheck={false} />
      {error && <p className="nw-error" role="alert">{error}</p>}
    </form></ModalBody>
    <ModalFooter>
      <Button variant="flat" onPress={() => setSource(example)} isDisabled={busy || !!source.trim()}>填入示例</Button>
      <Button variant="light" onPress={close} isDisabled={busy}>取消</Button>
      <Button color="primary" type="submit" form={formId} isLoading={busy} isDisabled={busy || !source.trim()}>校验并登记</Button>
    </ModalFooter>
  </ConfigModal>;
}

function ManifestDetail({ item, close, done }: { item: Registered; close: () => void; done: () => void }) {
  const manifest = useResource(address(item), loadManifest);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submitting = useRef(false);

  async function removeVersion() {
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true); setError('');
    try { await remove(item); done(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : '移除失败。'); }
    finally { submitting.current = false; setBusy(false); }
  }

  return <ConfigModal title={`${item.name} · v${item.version}`} onClose={close} busy={busy} size="2xl">
    <ModalBody>
      {confirming ? <p>移除 <strong>{item.id} / {item.version}</strong> 的登记？其他版本不受影响。</p> : <>
        <QueryFeedback {...manifest} />
        {manifest.data && <ConfigTextarea monospace label="agent.yaml" value={manifest.data.manifest} isReadOnly minRows={10} maxRows={20} />}
        <p className="qa-muted">要更新声明，请使用相同 ID 登记一个新版本。</p>
      </>}
      {error && <p className="nw-error" role="alert">{error}</p>}
    </ModalBody>
    <ModalFooter>
      {confirming ? <>
        <Button variant="light" isDisabled={busy} onPress={() => setConfirming(false)}>返回</Button>
        <Button color="danger" isLoading={busy} isDisabled={busy} onPress={() => void removeVersion()}>确认移除</Button>
      </> : <>
        <Button variant="flat" color="danger" onPress={() => setConfirming(true)}>移除登记</Button>
        <Button variant="light" onPress={close}>关闭</Button>
      </>}
    </ModalFooter>
  </ConfigModal>;
}

export default function AgentArchitectures() {
  const catalog = useResource('agent-architectures', loadArchitectures);
  const [dialog, setDialog] = useState<'register' | Registered>();
  const close = () => setDialog(undefined);
  const done = () => { close(); catalog.reload(); };

  return <>
    <PageHeading label="QUANTAGENT / AGENT RUNTIME" title="Agent 架构">管理 Agent 的运行时。模型在 AI 模型管理中单独配置。</PageHeading>
    <QueryFeedback {...catalog} />
    {catalog.data && <div className="grid gap-5">
      <section className="grid gap-2" aria-labelledby="builtin-agent-heading">
        <h2 id="builtin-agent-heading" className="text-lg font-semibold">内置架构</h2>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {catalog.data.builtins.map(item => <ArchitectureCard key={item.id} item={item} />)}
        </div>
      </section>
      <section className="grid gap-2" aria-labelledby="custom-agent-heading">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="custom-agent-heading" className="text-lg font-semibold">自定义架构</h2>
          <Button size="sm" color="primary" onPress={() => setDialog('register')}>登记架构</Button>
        </div>
        <p className="qa-muted">只校验并保存声明，不拉取镜像、不执行代码，也不为架构授予权限。</p>
        {catalog.data.custom.length ? <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {catalog.data.custom.map(item => <ArchitectureCard key={`${item.id}/${item.version}`} item={item} view={() => setDialog(item)} />)}
        </div> : <p className="qa-empty">尚未登记自定义架构。</p>}
      </section>
    </div>}
    {dialog === 'register' ? <RegisterForm close={close} done={done} /> : dialog &&
      <ManifestDetail key={address(dialog)} item={dialog} close={close} done={done} />}
  </>;
}
