import { useId, useState } from 'react';
import { Button } from '@heroui/button';
import DisplayCard from '../napcat/components/display_card/container';
import { InlineLoading } from '../napcat/page_loading';
import { ConfigInput, ConfigSelect } from '../napcat/components/network_edit/fields';
import { write } from '../groups/api';
import { displayPath, useDisplayConfig } from './display-time';

const labels: Record<string, string> = {
  'Asia/Shanghai': '北京时间 · Asia/Shanghai', 'Asia/Hong_Kong': '香港 · Asia/Hong_Kong',
  'Asia/Tokyo': '东京 · Asia/Tokyo', 'America/New_York': '纽约 · America/New_York', 'Europe/London': '伦敦 · Europe/London',
};

export default function TimezoneSettings() {
  const { config, error, retry, accept } = useDisplayConfig();
  const formId = useId();
  const [draft, setDraft] = useState('');
  const [custom, setCustom] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState('');
  const selected = custom ? draft.trim() : draft || config?.display_timezone || '';
  async function save() {
    if (!config || !selected || busy || selected === config.display_timezone) return;
    setBusy(true); setFailure(''); setSaved(false);
    try {
      try { new Intl.DateTimeFormat('zh-CN', { timeZone: selected }); }
      catch { throw new Error('请输入有效的 IANA 时区，例如 Pacific/Auckland。'); }
      accept(await write(displayPath, 'PUT', { display_timezone: selected }));
      setCustom(false); setDraft(''); setSaved(true);
    } catch (cause) {
      setFailure(cause instanceof Error ? cause.message : '保存失败。');
    } finally { setBusy(false); }
  }
  return <DisplayCard title="时间显示" action={config ?
    <Button data-nw-ui type="submit" form={formId} color="primary" isLoading={busy} isDisabled={busy || !selected || selected === config.display_timezone}>保存时区</Button> :
    error && <Button data-nw-ui variant="flat" onPress={retry}>重试</Button>
  }>
    <div className="flex flex-col gap-3">
      <p className="qa-muted">全平台统一使用此时区显示时间，不改变交易或会议的触发时刻。</p>
      {config ? <form id={formId} className="flex flex-col items-start gap-3" onSubmit={event => { event.preventDefault(); void save(); }}>
        <ConfigSelect label="显示时区" value={custom ? '__custom__' : selected} onValueChange={value => {
          setCustom(value === '__custom__'); setDraft(value === '__custom__' ? '' : value); setSaved(false); setFailure('');
        }} disallowEmptySelection isDisabled={busy} options={[
          ...config.timezone_options.map(key => ({ key, label: labels[key] ?? key })), { key: '__custom__', label: '其他 IANA 时区' },
        ]} />
        {custom && <ConfigInput label="IANA 时区" placeholder="Pacific/Auckland" value={draft} onValueChange={setDraft} isDisabled={busy} maxLength={100} />}
        {saved && <p role="status">显示时区已更新。</p>}
        {failure && <p className="nw-error" role="alert">{failure}</p>}
      </form> : error ? <>
        <p role="alert" className="nw-error">{error}</p>
      </> : <InlineLoading />}
    </div>
  </DisplayCard>;
}
