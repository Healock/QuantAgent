import { useEffect, useState, type ReactNode } from 'react';
import { Button } from '@heroui/button';
import { ModalBody, ModalFooter } from '@heroui/modal';
import InsightsRounded from '@mui/icons-material/InsightsRounded';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import DisplayCard from './napcat/components/display_card/container';
import { ConfigInput } from './napcat/components/network_edit/fields';
import ConfigModal from './napcat/network_form_modal';
import PureLayout from './napcat/layouts/pure';
import PageLoading from './napcat/page_loading';
import Login from './napcat/pages/web_login';
import { sendAuth } from './api';
import { clearResourceCache } from './resource-cache';

type Session = { enabled: boolean; authenticated: boolean };
const isLogin = (pathname: string) => /^\/login\/?$/i.test(pathname);

function nextLocation(search: string) {
  const next = new URLSearchParams(search).get('next') || '/';
  if (!next.startsWith('/') || /[\\\x00-\x20]/.test(next) || next.startsWith('//')) return '/';
  const target = new URL(next, window.location.origin);
  if (target.origin !== window.location.origin || target.pathname.startsWith('//') || isLogin(target.pathname)) return '/';
  return target.pathname + target.search + target.hash;
}

export function AuthGate({ children, dark, toggleTheme }: { children: ReactNode; dark: boolean; toggleTheme: () => void }) {
  const { pathname, search, hash } = useLocation();
  const navigate = useNavigate();
  const next = nextLocation(search);
  const isLegacy = /^\/legacy(?:\/|$)/i.test(next.split(/[?#]/, 1)[0]);
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const recheckRestoredSession = (event: PageTransitionEvent) => {
      if (!event.persisted) return;
      clearResourceCache();
      setSession(null);
      setError(false);
      setAttempt(value => value + 1);
    };
    window.addEventListener('pageshow', recheckRestoredSession);
    return () => window.removeEventListener('pageshow', recheckRestoredSession);
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/auth/session', { cache: 'no-store', signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error();
        const value = await response.json() as Session;
        if (typeof value.enabled !== 'boolean' || typeof value.authenticated !== 'boolean') throw new Error();
        if (!controller.signal.aborted) setSession(value);
      }).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [attempt]);
  useEffect(() => {
    if (session?.authenticated && isLogin(pathname) && isLegacy) window.location.replace(next);
  }, [session, pathname, next, isLegacy]);

  if (!session) return <PureLayout dark={dark}>{error ? <div className="flex flex-col gap-4">
    <p className="nw-error" role="alert">无法连接登录服务。</p>
    <Button data-nw-ui color="primary" onPress={() => { setError(false); setAttempt(value => value + 1); }}>重试</Button>
  </div> : <PageLoading loading />}</PureLayout>;
  if (isLogin(pathname)) {
    if (session.authenticated) return isLegacy ? null : <Navigate to={next} replace />;
    return <Login name="QuantAgent" icon={<InsightsRounded />} dark={dark} toggleTheme={toggleTheme} onSubmit={async token => {
      const result = await sendAuth('/login', { token });
      if (result?.authenticated !== true) throw new Error('登录服务未确认会话。');
      if (isLegacy) window.location.replace(next);
      else {
        setSession({ ...session, authenticated: true });
        navigate(next, { replace: true });
      }
    }} />;
  }
  if (!session.authenticated) return <Navigate to={'/login?next=' + encodeURIComponent(pathname + search + hash)} replace />;
  return children;
}

export function SystemAccess() {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [token, setToken] = useState('');
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  async function action(type: '/logout' | '/reset-token') {
    setBusy(true); setError('');
    try {
      const result = await sendAuth(type);
      if (type === '/logout') window.location.replace('/login');
      else { setToken(result.token); setConfirm(false); }
    } catch (err) { setError(err instanceof Error ? err.message : '操作失败。'); }
    finally { setBusy(false); }
  }
  if (token) return <DisplayCard title="Token 已重置" action={
    <div className="nw-actions">
      <Button data-nw-ui color="primary" onPress={() => void navigator.clipboard.writeText(token).then(
        () => setStatus('已复制。'), () => setStatus('无法自动复制，请手动复制。'))}>复制 Token</Button>
      <Button data-nw-ui variant="light" onPress={() => window.location.replace('/login')}>重新登录</Button>
    </div>
  }>
    <div className="flex flex-col gap-4">
      <p>旧 Token 和所有登录会话均已失效。新 Token 只会在此显示一次，请先保存再重新登录。</p>
      <ConfigInput label="新 Token" isReadOnly value={token} onFocus={event => event.currentTarget.select()} />
      {status && <p role="status">{status}</p>}
    </div>
  </DisplayCard>;
  return <DisplayCard title="系统管理" action={
    <div className="nw-actions">
      <Button data-nw-ui color="primary" isDisabled={busy} onPress={() => { setError(''); setConfirm(true); }}>重置登录 Token</Button>
      <Button data-nw-ui variant="light" className="max-sm:min-w-0 max-sm:px-2" isDisabled={busy} onPress={() => void action('/logout')}>退出登录</Button>
      <Button as={Link} to="/" role="link" variant="light" className="max-sm:min-w-0 max-sm:px-2">返回工作台</Button>
    </div>
  }>
    <div className="flex flex-col gap-4">
      <p>重置后，旧 Token 和所有已登录的设备都会失效。</p>
      {!confirm && error && <p role="alert" className="nw-error">{error}</p>}
    </div>
    {confirm && <ConfigModal title="重置登录 Token" busy={busy} onClose={() => { setError(''); setConfirm(false); }}>
      <ModalBody>
        <p>此操作会让旧 Token 和所有已登录的设备立即失效。请保存新 Token 后再重新登录。</p>
        {error && <p role="alert" className="nw-error">{error}</p>}
      </ModalBody>
      <ModalFooter>
        <Button data-nw-ui color="primary" variant="light" isDisabled={busy} onPress={() => { setError(''); setConfirm(false); }}>取消</Button>
        <Button data-nw-ui color="danger" isLoading={busy} onPress={() => void action('/reset-token')}>确认重置</Button>
      </ModalFooter>
    </ConfigModal>}
  </DisplayCard>;
}
