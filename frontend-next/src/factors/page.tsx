import { useState } from 'react';
import { Button } from '@heroui/button';
import { ModalBody, ModalFooter } from '@heroui/modal';
import { Link, useParams } from 'react-router-dom';
import { resourceRead, resourceWrite } from '../api';
import DisplayCard from '../napcat/components/display_card/container';
import { ConfigSelect } from '../napcat/components/network_edit/fields';
import ConfigModal from '../napcat/network_form_modal';
import { useDisplayTime } from '../system/display-time';
import { useResource } from '../useResource';
import { PageHeading, QueryFeedback } from '../workspace';

const root = '/api/factors';
export const factorPath = (id: string) => '/factors/' + encodeURIComponent(id);
export type FactorDependency = { factor_id: string; version: string; parameters?: Record<string, unknown> };
type Factor = { id: string; name: string; description: string };
type Version = { version: string; language: string; status: string; source_hash: string; source_code?: string;
  expression?: unknown; inputs: string[]; outputs: Record<string, string>; parameters: Record<string, { type: string; default?: unknown; min?: number; max?: number }>;
  dependencies: Record<string, FactorDependency>; validation_errors: string[]; tags?: string[]; timeframe?: string };
type Computation = { id: string; version: string; status: string; created_at: string; evidence_key?: string; input_hash?: string; runner_image?: string;
  parameters?: Record<string, unknown>; errors?: unknown[]; output?: { time: string; values: Record<string, number | boolean | null> }[] };
const list = (_: string, signal: AbortSignal) => resourceRead<{ items: Factor[] }>(root, signal);
const detail = (path: string, signal: AbortSignal) => resourceRead<Factor & { versions: Version[] }>(path, signal);
const computations = (path: string, signal: AbortSignal) => resourceRead<{ items: Computation[] }>(path, signal);
const computation = (id: string, signal: AbortSignal) => resourceRead<Computation>(root + '/computations/' + encodeURIComponent(id), signal);
const statusLabels: Record<string, string> = { DRAFT: '待发布', REJECTED: '校验未通过', PUBLISHED: '已发布', COMPLETED: '已完成', FAILED: '失败' };
const valueText = (value: unknown) => value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value);

function ComputationDetails({ id, close }: { id: string; close: () => void }) {
  const query = useResource(id, computation);
  const asDate = useDisplayTime();
  const row = query.data;
  const output = row?.output ?? [];
  return <ConfigModal busy={false} title="因子计算结果" onClose={close}>
    <ModalBody><QueryFeedback {...query} />
      {row && <>
        <dl className="qa-facts"><div><dt>状态</dt><dd>{statusLabels[row.status] ?? row.status}</dd></div>
          <div><dt>计算时间</dt><dd>{asDate(row.created_at)}</dd></div><div><dt>行情证据</dt><dd>{row.evidence_key ?? '—'}</dd></div>
          <div><dt>输入哈希</dt><dd>{row.input_hash ?? '—'}</dd></div><div><dt>计算环境</dt><dd>{row.runner_image ?? '—'}</dd></div></dl>
        {Object.entries(row.parameters ?? {}).map(([name, value]) => <p key={name}><strong>{name}</strong> · {valueText(value)}</p>)}
        {row.errors?.map((error, index) => <p key={index} className="nw-error">{valueText(error)}</p>)}
        {output.length ? <details open><summary>{output.length} 条计算结果</summary>
          <div className="max-h-72 overflow-auto"><ul className="qa-g-list">{output.map(item => <li key={item.time}>
            <time dateTime={item.time}>{asDate(item.time)}</time>
            <span>{Object.entries(item.values).map(([key, value]) => key + ' = ' + valueText(value)).join(' · ')}</span>
          </li>)}</ul></div>
        </details> : <p className="qa-muted">暂无输出数据。</p>}
      </>}
    </ModalBody><ModalFooter><Button data-nw-ui variant="flat" onPress={close}>关闭</Button></ModalFooter>
  </ConfigModal>;
}

function FactorVersionDetails({ version, path, refresh }: { version: Version; path: string; refresh: () => void }) {
  const listQuery = useResource(path + '/computations?version=' + encodeURIComponent(version.version), computations);
  const [selected, setSelected] = useState('');
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const asDate = useDisplayTime();
  async function publish() {
    if (busy) return;
    setBusy(true); setError('');
    try { await resourceWrite(path + '/versions/' + encodeURIComponent(version.version) + '/publish', 'POST'); setConfirm(false); refresh(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : '发布失败。'); }
    finally { setBusy(false); }
  }
  return <>
    <p className="font-semibold mt-2">{version.language.toUpperCase()} · {statusLabels[version.status] ?? version.status}</p>
    <dl className="qa-facts">
      <div><dt>输入</dt><dd>{version.inputs?.join(' · ') || '—'}</dd></div>
      <div><dt>输出</dt><dd>{Object.entries(version.outputs ?? {}).map(([name, type]) => name + ' (' + type + ')').join(' · ') || '—'}</dd></div>
      <div><dt>版本哈希</dt><dd className="font-mono text-xs">{version.source_hash || '—'}</dd></div>
      {version.timeframe && <div><dt>周期</dt><dd>{version.timeframe}</dd></div>}
      {!!version.tags?.length && <div><dt>标签</dt><dd>{version.tags.join(' · ')}</dd></div>}
    </dl>
    <ul className="qa-g-list" aria-label="版本参数">{Object.entries(version.parameters ?? {}).map(([name, spec]) => <li key={name}>
      <strong>{name}</strong><span>{spec.type} · 默认 {valueText(spec.default)}{(spec.min != null || spec.max != null) && (' · 范围 ' + valueText(spec.min) + ' 至 ' + valueText(spec.max))}</span>
    </li>)}</ul>
    <ul className="qa-g-list" aria-label="依赖因子">{Object.entries(version.dependencies ?? {}).map(([key, dep]) => <li key={key}>
      <Link className="qa-link" to={factorPath(dep.factor_id)}>{key} · 版本 {dep.version}</Link><span>{valueText(dep.parameters)}</span>
    </li>)}</ul>
    {!!version.validation_errors?.length && <ul className="nw-error">{version.validation_errors.map((item, index) => <li key={index}>{item}</li>)}</ul>}
    {(version.source_code || version.expression != null) && <details><summary>查看因子定义</summary><pre className="qa-g-json">{version.source_code || JSON.stringify(version.expression, null, 2)}</pre></details>}
    {version.status === 'DRAFT' && <Button data-nw-ui className="mt-2" color="primary" size="sm" onPress={() => { setError(''); setConfirm(true); }}>发布版本</Button>}
    {confirm && <ConfigModal busy={busy} title="发布因子版本" onClose={() => { if (!busy) setConfirm(false); }}>
      <ModalBody><p>发布版本 {version.version} 后，可供策略和 Agent 引用。</p>{error && <p className="nw-error" role="alert">{error}</p>}</ModalBody>
      <ModalFooter><Button data-nw-ui variant="light" isDisabled={busy} onPress={() => setConfirm(false)}>取消</Button>
        <Button data-nw-ui color="primary" isLoading={busy} onPress={publish}>确认发布</Button></ModalFooter>
    </ConfigModal>}
    <h3 className="font-semibold mt-4">计算记录</h3><QueryFeedback {...listQuery} />
    {listQuery.data?.items.length === 0 && <p className="qa-muted">暂无计算记录。</p>}
    <ul className="qa-g-list">{listQuery.data?.items.map(row => <li key={row.id}>
      <span>{asDate(row.created_at)} · {statusLabels[row.status] ?? row.status}</span>
      <Button data-nw-ui size="sm" variant="flat" onPress={() => setSelected(row.id)}>查看结果</Button>
    </li>)}</ul>
    {selected && <ComputationDetails id={selected} close={() => setSelected('')} />}
  </>;
}

function FactorDetail({ id }: { id: string }) {
  const path = root + '/' + encodeURIComponent(id);
  const query = useResource(path, detail);
  const [selected, setSelected] = useState('');
  const row = query.data;
  const version = row?.versions.find(item => item.version === selected) ?? row?.versions[0];
  return <>
    <Link className="qa-link qa-back" to="/factors">← 返回因子中心</Link>
    <PageHeading label="WORKSPACE / FACTORS" title={row?.name ?? '因子详情'}>{row?.description}</PageHeading>
    <QueryFeedback {...query} />
    {row && <DisplayCard title="因子版本">
      {version ? <><ConfigSelect label="因子版本" disallowEmptySelection value={version.version} onValueChange={setSelected}
        options={row.versions.map(item => ({ key: item.version, label: item.version }))} />
        <FactorVersionDetails key={version.version} version={version} path={path} refresh={query.reload} />
      </> : <p className="qa-muted">尚无版本。</p>}
    </DisplayCard>}
  </>;
}

function FactorList() {
  const query = useResource('factors', list);
  return <>
    <PageHeading label="WORKSPACE / FACTORS" title="因子中心" />
    <DisplayCard title="因子目录"><QueryFeedback {...query} />
      {query.data?.items.length === 0 && <p className="qa-muted">暂无登记因子。</p>}
      <ul className="qa-g-list">{query.data?.items.map(item => <li key={item.id}>
        <Link className="qa-link" to={factorPath(item.id)}>{item.name}</Link><span>{item.description}</span>
      </li>)}</ul>
    </DisplayCard>
  </>;
}

export default function FactorPage() {
  const { factorId } = useParams();
  return factorId ? <FactorDetail key={factorId} id={factorId} /> : <FactorList />;
}
