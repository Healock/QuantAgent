import { useState } from 'react';
import { Button } from '@heroui/button';
import { ModalBody, ModalFooter } from '@heroui/modal';
import { Link, useNavigate } from 'react-router-dom';
import DisplayCard from '../napcat/components/display_card/container';
import ConfigModal from '../napcat/network_form_modal';
import { useResource } from '../useResource';
import { QueryFeedback } from '../workspace';
import { groupStrategyPath, loadAccountStrategies, loadGroupDrafts, promoteGroupDraft, type StrategyCatalogItem } from './api';

const loadCandidates = (accountId: string, signal: AbortSignal) =>
  accountId ? loadAccountStrategies(accountId, signal) : Promise.resolve([]);

export function GroupStrategyDrafts({ groupId, accountId }: { groupId: string; accountId?: string | null }) {
  const drafts = useResource(groupId, loadGroupDrafts);
  const candidates = useResource(accountId ?? '', loadCandidates);
  const navigate = useNavigate();
  const [selected, setSelected] = useState<StrategyCatalogItem>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function promote() {
    if (!selected?.latest_version || !accountId || busy) return;
    setBusy(true);
    setError('');
    try {
      const response = await promoteGroupDraft(selected.id, selected.latest_version.id, accountId);
      navigate(groupStrategyPath(groupId, response.data.id));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '登记失败。');
    } finally {
      setBusy(false);
    }
  }

  const groupCandidates = candidates.data?.filter(row => row.latest_version?.strategy_json.promotion?.group_id === groupId);
  return <DisplayCard title="小组策略">
    <QueryFeedback {...drafts} />
    {accountId && <QueryFeedback {...candidates} />}
    {drafts.data?.length === 0 && <p className="qa-muted">暂无 Agent 登记的策略草稿。</p>}
    {!!drafts.data?.length && !accountId && <p className="qa-muted">配置模拟执行账户后可登记待回测版本。</p>}
    <ul className="qa-g-list">{drafts.data?.map(row => <li key={row.id}>
      <div><p>{row.name} · {row.latest_version?.version ?? '—'}</p>
        <p className="qa-muted">{row.latest_version?.validation_status === 'PASSED' ? '校验通过' : '未通过校验'}</p></div>
      {accountId && row.latest_version?.validation_status === 'PASSED' &&
        <Button data-nw-ui size="sm" variant="flat" onPress={() => { setError(''); setSelected(row); }}>登记为待回测版本</Button>}
    </li>)}</ul>
    {!!groupCandidates?.length && <ul className="qa-g-list" aria-label="已登记策略">{groupCandidates.map(row => <li key={row.id}>
      <Link className="qa-link" to={groupStrategyPath(groupId, row.id)}>{row.name} · {row.latest_version?.version} · 策略与回测</Link>
    </li>)}</ul>}
    {selected && <ConfigModal busy={busy} title="登记策略版本" onClose={() => { if (!busy) setSelected(undefined); }}>
      <ModalBody>
        <p>{selected.name} · {selected.latest_version?.version}。登记后可运行平台回测。</p>
        {error && <p className="nw-error" role="alert">{error}</p>}
      </ModalBody>
      <ModalFooter>
        <Button data-nw-ui variant="light" isDisabled={busy} onPress={() => setSelected(undefined)}>取消</Button>
        <Button data-nw-ui color="primary" isDisabled={!accountId} isLoading={busy} onPress={promote}>确认登记</Button>
      </ModalFooter>
    </ConfigModal>}
  </DisplayCard>;
}
