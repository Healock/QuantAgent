import httpx
import pytest
from fastapi import HTTPException
from types import SimpleNamespace
from unittest.mock import AsyncMock

from quantagent.api.routers import models


@pytest.mark.parametrize(
    'base,header,credential,body,expected',
    [
        ('https://generativelanguage.googleapis.com/v1beta', 'x-goog-api-key', 'sample-secret-token',
         {'models': [{'name': 'models/research-fixture'}]}, 'research-fixture'),
        ('https://generativelanguage.googleapis.com/v1beta/openai', 'authorization', 'Bearer sample-secret-token',
         {'data': [{'id': 'fixture'}]}, 'fixture'),
        ('https://api.anthropic.com/v1', 'x-api-key', 'sample-secret-token',
         {'data': [{'id': 'fixture'}]}, 'fixture'),
        ('https://example.invalid/v1', 'authorization', 'Bearer sample-secret-token',
         {'data': [{'id': 'fixture'}, {'id': 'sample-secret-token'}]}, 'fixture'),
    ],
)
async def test_model_list_uses_headers_and_does_not_persist_key_in_results(monkeypatch, base, header, credential, body, expected):
    provider = SimpleNamespace(base_url=base, api_key_encrypted='ciphertext', last_models=[], save=AsyncMock())
    monkeypatch.setattr(models.ModelProvider, 'get_or_none', AsyncMock(return_value=provider))
    monkeypatch.setattr(models, 'decrypt_secret', lambda _: 'sample-secret-token')
    client = httpx.AsyncClient

    def respond(request):
        assert str(request.url) == base + '/models'
        assert request.headers[header] == credential
        if header == 'x-api-key':
            assert request.headers['anthropic-version'] == '2023-06-01'
        return httpx.Response(200, json=body)

    monkeypatch.setattr(models.httpx, 'AsyncClient', lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    result = await models.test_provider('provider')
    assert result['data'] == {'models': [expected], 'count': 1}
    assert provider.last_models == [expected]
    provider.save.assert_awaited_once()


async def test_model_list_failure_does_not_expose_provider_response(monkeypatch):
    provider = SimpleNamespace(base_url='https://example.invalid/v1', api_key_encrypted='ciphertext', save=AsyncMock())
    monkeypatch.setattr(models.ModelProvider, 'get_or_none', AsyncMock(return_value=provider))
    monkeypatch.setattr(models, 'decrypt_secret', lambda _: 'sample-secret-token')
    client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(403, text='sample-secret-token in remote error'))
    monkeypatch.setattr(models.httpx, 'AsyncClient', lambda **kwargs: client(transport=transport, **kwargs))

    with pytest.raises(HTTPException) as failure:
        await models.test_provider('provider')
    assert failure.value.status_code == 502
    assert failure.value.detail == 'Provider responded with HTTP 403'
    provider.save.assert_not_awaited()
