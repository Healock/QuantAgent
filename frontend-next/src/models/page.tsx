import { useState } from 'react';
import { Button } from '@heroui/button';
import { Tab, Tabs } from '@heroui/tabs';
import { Link } from 'react-router-dom';
import { QueryFeedback } from '../workspace';
import DisplayCard from '../napcat/components/display_card/container';
import { useResource } from '../useResource';
import { loadGroups, loadProviders, loadScenes, modelPath, saveModel, sceneLabel, type ModelGroup, type Provider, type Scene } from './api';
import { GroupForm, KeyForm, ProviderForm, SceneForm } from './forms';

type Edit = { kind: 'provider'; row?: Provider } | { kind: 'key'; row: Provider } |
  { kind: 'scene'; row?: Scene } | { kind: 'group'; row?: ModelGroup };

export default function ModelSettings() {
  const providers = useResource('model-providers', loadProviders);
  const scenes = useResource('model-scenes', loadScenes);
  const groups = useResource('model-groups', loadGroups);
  const [edit, setEdit] = useState<Edit>();
  const [testing, setTesting] = useState<string>();
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const close = () => setEdit(undefined);
  function open(target: Edit) {
    setNotice(''); setError(''); setEdit(target);
  }
  function saved(reload: () => void) {
    return (message: string) => { setNotice(message); reload(); };
  }
  async function test(provider: Provider) {
    if (testing) return;
    setTesting(provider.id); setNotice(''); setError('');
    try {
      const result = await saveModel<{ count: number }>(modelPath('providers', provider.id) + '/test', 'POST');
      setNotice(`${provider.name} 连接成功，已拉取 ${result.count} 个模型。`);
      providers.reload();
    } catch (reason) {
      const detail = reason instanceof Error ? reason.message : '请求失败。';
      setError(`${provider.name} 连接测试失败。${detail}请检查 API 地址、Key 和网络。`);
    } finally { setTesting(undefined); }
  }

  return <>
    <header className="qa-page-heading">
      <h2>AI 模型管理</h2>
      <Link className="qa-link" to="/groups">返回交易小组</Link>
    </header>
    {notice && <p role="status" className="nw-success">{notice}</p>}
    {error && <p role="alert" className="nw-error">{error}</p>}
    <Tabs aria-label="模型管理视图">
      <Tab key="providers" title="供应商与 Key">
        <div className="grid gap-4">
          <div><Button data-nw-ui color="primary" isDisabled={!!testing} onPress={() => open({ kind: 'provider' })}>添加供应商</Button></div>
          <QueryFeedback {...providers} />
          {providers.data?.length === 0 && <p className="qa-empty">暂无供应商。</p>}
          <section className="qa-bot-grid" aria-label="供应商列表">{providers.data?.map(row => <DisplayCard key={row.id} title={row.name} action={
            <div className="flex flex-wrap gap-2">
              <Button data-nw-ui size="sm" variant="flat" isDisabled={!!testing} onPress={() => open({ kind: 'provider', row })}>编辑供应商</Button>
              <Button data-nw-ui size="sm" variant="flat" isDisabled={!!testing} onPress={() => open({ kind: 'key', row })}>设置 Key</Button>
              <Button data-nw-ui size="sm" color="primary" variant="flat" isLoading={testing === row.id}
                isDisabled={!row.has_api_key || !!testing} onPress={() => void test(row)}>测试连接并拉取模型</Button>
            </div>
          }>
            <div className="grid gap-2 min-w-0">
              <p className="qa-muted break-all">{row.base_url}</p>
              {row.description && <p className="qa-muted break-words">{row.description}</p>}
              <p>Key：{row.api_key_masked || (row.has_api_key ? '已配置' : '未配置')}</p>
              <p className="qa-muted">已拉取 {row.last_models.length} 个模型</p>
            </div>
          </DisplayCard>)}</section>
        </div>
      </Tab>
      <Tab key="scenes" title="场景">
        <div className="grid gap-4">
          <div><Button data-nw-ui color="primary" onPress={() => open({ kind: 'scene' })}>添加场景</Button></div>
          <QueryFeedback {...scenes} />
          {scenes.data?.length === 0 && <p className="qa-empty">暂无场景。</p>}
          <section className="qa-bot-grid" aria-label="场景列表">{scenes.data?.map(row =>
            <DisplayCard key={row.id} title={sceneLabel(row)} action={<Button data-nw-ui size="sm" variant="flat"
              onPress={() => open({ kind: 'scene', row })}>编辑场景</Button>}>
              <p className="qa-muted break-words">{row.is_builtin ? '内置场景' : '自定义场景'}{row.description && ` · ${row.description}`}</p>
            </DisplayCard>)}</section>
        </div>
      </Tab>
      <Tab key="groups" title="模型组">
        <div className="grid gap-4">
          <div><Button data-nw-ui color="primary" isDisabled={!providers.data?.length || !scenes.data?.length}
            onPress={() => open({ kind: 'group' })}>创建模型组</Button></div>
          <QueryFeedback {...groups} />
          {providers.error && <QueryFeedback {...providers} />}
          {scenes.error && <QueryFeedback {...scenes} />}
          {groups.data?.length === 0 && <p className="qa-empty">暂无模型组。</p>}
          <section className="qa-bot-grid" aria-label="模型组列表">{groups.data?.map(row =>
            <DisplayCard key={row.id} title={row.name} action={<Button data-nw-ui size="sm" variant="flat"
              isDisabled={!providers.data || !scenes.data} onPress={() => open({ kind: 'group', row })}>编辑模型组</Button>}>
              <p>已绑定 {row.bindings.length} 个场景</p>
              {row.config_status === 'unverified_builtin' && <p className="qa-muted">内置配置，尚未验证</p>}
            </DisplayCard>)}</section>
        </div>
      </Tab>
    </Tabs>
    {edit?.kind === 'provider' && <ProviderForm provider={edit.row} close={close} saved={saved(providers.reload)} />}
    {edit?.kind === 'key' && <KeyForm provider={edit.row} close={close} saved={saved(providers.reload)} />}
    {edit?.kind === 'scene' && <SceneForm scene={edit.row} close={close} saved={saved(scenes.reload)} />}
    {edit?.kind === 'group' && providers.data && scenes.data && <GroupForm group={edit.row} providers={providers.data}
      scenes={scenes.data} close={close} saved={saved(groups.reload)} />}
  </>;
}
