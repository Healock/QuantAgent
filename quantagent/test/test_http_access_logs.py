import logging
from collections import deque

import pytest
from fastapi import APIRouter, Request, Response
from fastapi.testclient import TestClient

from quantagent.api.core import create_app
from quantagent.core.logger import LogBroadcaster, QuantAgentLogHandler, log_manager
from quantagent.core.token_auth import COOKIE


@pytest.mark.parametrize("token_login", [False, True])
def test_api_access_status_reaches_history_and_live_without_request_details(monkeypatch, caplog, tmp_path, token_login):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('QUANTAGENT_ENV', raising=False)
    monkeypatch.delenv('QUANTAGENT_ADMIN_TOKEN', raising=False)
    monkeypatch.setenv('QUANTAGENT_AUTH_DB', str(tmp_path / 'auth.sqlite3'))
    monkeypatch.setenv('QUANTAGENT_TOKEN_LOGIN', str(token_login).lower())
    monkeypatch.setattr(log_manager, 'entries', deque(maxlen=500))
    caplog.set_level(logging.INFO, logger='quantagent.http')
    logger = logging.getLogger('quantagent.http')
    handler = QuantAgentLogHandler()
    logger.addHandler(handler)
    app = create_app()

    router = APIRouter()

    @router.post('/{item}')
    async def probe(item: str, request: Request, status: int = 200):
        await request.body()
        return Response(status_code=status)

    app.include_router(router, prefix='/api/test-access')

    @app.get('/api/test-access-error')
    async def crash():
        raise RuntimeError('intentional test error')

    def logs(client):
        return [row for row in client.get('/api/sys/logs').json()['data'] if row['module'] == 'quantagent.http']

    try:
        with TestClient(app, base_url='https://quant.example.test', raise_server_exceptions=False) as client:
            expected_auth_logs = []
            if token_login:
                assert client.get('/api/sys/logs/live').status_code == 401
                assert client.get('/api/test-access/private-path?status=404').status_code == 401
                expected_auth_logs.append(('WARNING', 'GET [unrouted] -> 401'))
                token = app.state.token_store.rotate()
                assert client.post('/api/auth/login', json={'token': token}).status_code == 200
                expected_auth_logs.append(('INFO', 'POST /api/auth/login -> 200'))
            headers = {"Cookie": f"{COOKIE}={client.cookies.get(COOKIE)}"} if token_login else {}
            with client.websocket_connect('wss://quant.example.test/api/sys/ws/logs', headers=headers) as socket:
                response = client.post(
                    '/api/test-access/private-path?private-query=1',
                    headers={'Authorization': 'Bearer private-header'}, json={'token': 'private-body'},
                )
                assert response.status_code == 200
                live = socket.receive_json()
                assert live['msg'] == 'POST /api/test-access/{item} -> 200'
                assert live['level'] == 'INFO'

            initial = client.get('/api/sys/logs/live').json()['data']
            assert initial['reset'] is True
            assert initial['entries'][-1]['msg'] == live['msg']
            after = initial['cursor']
            assert client.get('/api/sys/logs/live', params={'after': after}).json()['data'] == {
                'entries': [], 'cursor': after, 'reset': False,
            }
            assert client.get('/api/strategy-sdk/contract').status_code == 200
            updated = client.get('/api/sys/logs/live', params={'after': after}).json()['data']
            assert updated['reset'] is False
            assert [entry['msg'] for entry in updated['entries']] == ['GET /api/strategy-sdk/contract -> 200']
            assert updated['cursor'] != after
            assert client.post('/api/test-access/another-path?status=404').status_code == 404
            assert client.get('/api/test-access-error').status_code == 500
            assert client.get('/api/unknown-private-path').status_code == 404
            assert client.get('/healthz').status_code == 200
            assert client.get('/api/auth/session').status_code == 200
            client.get('/assets/example.js')
            history = logs(client)
            assert logs(client) == history
            assert [(row['level'], row['msg']) for row in history] == expected_auth_logs + [
                ('INFO', 'POST /api/test-access/{item} -> 200'),
                ('INFO', 'GET /api/strategy-sdk/contract -> 200'),
                ('WARNING', 'POST /api/test-access/{item} -> 404'),
                ('ERROR', 'GET /api/test-access-error -> 500'),
                ('WARNING', 'GET [unrouted] -> 404'),
            ]
            assert all('private-' not in row['msg'] for row in history)
    finally:
        logger.removeHandler(handler)


def test_live_log_batch_resets_cursor_after_entries_are_evicted():
    manager = LogBroadcaster(max_entries=60)
    assert manager.live_batch(None) == {'entries': [], 'cursor': None, 'reset': True}
    expired = manager.ingest('INFO', 'test', 'expired')['id']
    for index in range(60):
        manager.ingest('INFO', 'test', str(index))

    batch = manager.live_batch(expired)
    assert batch['reset'] is True
    assert [entry['msg'] for entry in batch['entries']] == [str(index) for index in range(10, 60)]
    assert batch['cursor'] == batch['entries'][-1]['id']
