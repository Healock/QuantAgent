import { getData } from '../api';
import { useResource } from '../useResource';
import { QueryFeedback } from '../workspace';
import DisplayCard from '../napcat/components/display_card/container';

const load = (url: string, signal: AbortSignal) => getData<{ version: string }>(url, signal);
export function useSystemVersion() {
  return useResource('/api/sys/version', load);
}

export function SystemVersion({ release }: { release: ReturnType<typeof useSystemVersion> }) {
  return <DisplayCard title="版本"><QueryFeedback {...release} />
    {release.data && <p className="font-mono">QuantAgent {release.data.version}</p>}
  </DisplayCard>;
}
