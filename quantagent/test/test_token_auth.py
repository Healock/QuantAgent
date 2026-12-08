import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from quantagent.api.core import create_app
from quantagent.core.logger import log_manager
from quantagent.core.token_auth import COOKIE, TokenStore

ORIGIN = 'https://quant.example.test'


@pytest.fixture
def operator(tmp_path, monkeypatch):
    path = tmp_path / 'auth' / 'state.sqlite3'
    monkeypatch.setenv('QUANTAGENT_AUTH_DB', str(path))
    monkeypatch.setenv('QUANTAGENT_ENV', 'production')
    monkeypatch.setenv('QUANTAGENT_TOKEN_LOGIN', 'false')
    monkeypatch.setenv('QUANTAGENT_ADMIN_TOKEN', 'retired-token')
    monkeypatch.setenv('QUANTAGENT_PUBLIC_ORIGIN', ORIGIN)
    app = create_app()
    return app, path, app.state.token_store.rotate()


def sign_in(client, token):
    return client.post('/api/auth/login', headers={'Origin': ORIGIN}, json={'token': token})


def test_single_token_protects_apis_and_docs_and_rotation_revokes_all_sessions(operator):
    app, path, token = operator
    assert token.encode() not in path.read_bytes()
    assert not TokenStore(path).valid('')
    with TestClient(app, base_url=ORIGIN) as first, TestClient(app, base_url=ORIGIN) as second:
        assert first.get('/healthz').status_code == 200
        assert first.get('/api/auth/session').json() == {'enabled': True, 'authenticated': False}
        for path in ('/api', '/api/sys/runtime', '/api/sys/activities', '/api/sys/version', '/openapi.json', '/docs'):
            assert first.get(path, headers={'X-QuantAgent-Admin-Token': 'retired-token'}).status_code == 401
        assert first.post('/api/auth/reset-token').status_code == 401
        for invalid in ('x' * 43, '\u6d4b' * 43, 123):
            rejected = sign_in(first, invalid)
            assert rejected.status_code == 401 and str(invalid) not in rejected.text
        assert first.post('/api/auth/login', json={'token': 'x' * 1500}).status_code == 413
        assert first.post('/api/auth/login', headers={'Origin': 'https://foreign.example'}, json={'token': token}).status_code == 403
        login = sign_in(first, token)
        assert login.status_code == 200 and token not in login.text
        assert all(word in login.headers['set-cookie'].lower() for word in ('httponly', 'secure', 'samesite=strict'))
        assert sign_in(second, token).status_code == 200
        assert first.get('/api/sys/runtime').status_code == 200
        assert first.get('/api/sys/activities').json()['data']['items'] is not None
        assert first.get('/api/sys/version').json()['data']['version'] == '0.0.2-beta.1'
        assert first.post('/api/no-such-endpoint', headers={'Origin': 'https://foreign.example'}).status_code == 403
        assert first.post('/api/no-such-endpoint', headers={'Origin': ORIGIN}).status_code in {404, 405}
        old_session = first.cookies.get(COOKIE)
        rotation = first.post('/api/auth/reset-token', headers={'Origin': ORIGIN})
        assert rotation.status_code == 200 and 'no-store' in rotation.headers['cache-control']
        new = rotation.json()['token']
        assert new != token
        assert not first.cookies.get(COOKIE)
        assert second.get('/api/sys/runtime').status_code == 401
        assert second.post('/api/auth/reset-token').status_code == 401
        assert first.get('/api/sys/runtime', headers={'Cookie': f'{COOKIE}={old_session}'}).status_code == 401
        assert sign_in(first, token).status_code == 401
        assert sign_in(first, new).status_code == 200
        assert first.post('/api/auth/logout').status_code == 200
        assert first.get('/api/sys/runtime').status_code == 401


def test_cli_changes_running_apps_store_and_restart_preserves_token(operator):
    app, path, token = operator
    with TestClient(app, base_url=ORIGIN) as client:
        assert sign_in(client, token).status_code == 200
        next_token = subprocess.check_output([sys.executable, '-m', 'quantagent.core.token_auth'],
                                             env={**os.environ, 'QUANTAGENT_AUTH_DB': str(path)}, text=True).strip()
        assert len(next_token) == 43 and next_token != token
        assert client.get('/api/sys/runtime').status_code == 401
        assert sign_in(client, token).status_code == 401
        assert sign_in(client, next_token).status_code == 200
    with TestClient(create_app(), base_url=ORIGIN) as client:
        assert sign_in(client, next_token).status_code == 200


def test_log_websocket_rejects_cross_origin_and_disconnects_after_rotation(operator):
    app, _, token = operator
    with TestClient(app, base_url=ORIGIN) as client:
        with pytest.raises(WebSocketDisconnect), client.websocket_connect('/api/sys/ws/logs'):
            pass
        assert sign_in(client, token).status_code == 200
        endpoint = 'wss://quant.example.test/api/sys/ws/logs'
        headers = {'Cookie': f'{COOKIE}={client.cookies.get(COOKIE)}'}
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(endpoint, headers={**headers, 'Origin': 'https://foreign.example'}):
            pass
        with client.websocket_connect(endpoint, headers={**headers, 'Origin': ORIGIN}) as ws:
            client.portal.call(log_manager.broadcast, 'INFO', 'test', 'before rotation')
            assert ws.receive_json()['msg'] == 'before rotation'
            app.state.token_store.rotate()
            client.portal.call(log_manager.broadcast, 'INFO', 'test', 'after rotation')
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 1008


def test_scoped_rpc_does_not_grant_operator_access(operator):
    app, _, _ = operator
    payload = {'run_id': 'missing', 'tool_name': 'get_account', 'arguments': {}}
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.post('/api/agent-tools/rpc', json=payload).status_code == 401
        assert client.post('/api/agent-tools/rpc', json=payload, headers={'X-Agent-Tool-Token': 'fake'}).status_code == 403
        assert client.get('/api/bots/', headers={'X-Agent-Tool-Token': 'fake'}).status_code == 401
