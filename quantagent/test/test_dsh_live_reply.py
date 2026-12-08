import json
from uuid import uuid4

import pytest

from quantagent.services.deepseek_harness import Role
from quantagent.services.dsh_live_reply import clear_reply, live_reply, public_text, start_reply
from quantagent.services.dsh_model_metrics import ModelRequestMetrics, ModelSSEMetrics


@pytest.mark.parametrize("protocol,private,visible", [
    ("deepseek-official", {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hidden"}},
     {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "回复"}}),
    ("google", {"candidates": [{"content": {"parts": [{"text": "hidden", "thought": True}]}}]},
     {"candidates": [{"content": {"parts": [{"text": "回复"}]}}]}),
    ("openai", {"choices": [{"delta": {"reasoning_content": "hidden"}}]},
     {"choices": [{"delta": {"content": "回复"}}]}),
])
def test_live_preview_updates_before_stream_ends(protocol, private, visible):
    group, work = uuid4(), uuid4()
    scope = group, work, Role.RESEARCHER
    draft = start_reply(scope, "fixture-secret")
    try:
        def surface(event):
            for text in public_text(protocol, event):
                draft.append(text)

        meter = ModelSSEMetrics(protocol, ModelRequestMetrics(1, None), surface)
        wire = b"".join(b"data: " + json.dumps(event, ensure_ascii=False).encode() + b"\r\n\r\n"
                        for event in (private, visible))
        for byte in wire:
            meter.feed(bytes([byte]))
        assert live_reply(group, Role.RESEARCHER, work)[0]["text"] == "回复"
        assert live_reply(group, Role.REVIEWER, work) is None
        assert live_reply(group, Role.RESEARCHER, uuid4()) is None
        draft.append(" fixture-se")
        assert "fixture-se" not in live_reply(group, Role.RESEARCHER, None)[0]["text"]
        draft.append("cret\n```json\n{\"partial\":")
        assert live_reply(group, Role.RESEARCHER, work)[0]["text"] == "回复 [redacted]\n"
    finally:
        clear_reply(scope, draft)


async def test_broker_exposes_small_chunks_while_upstream_is_still_open():
    import asyncio

    import httpx
    from aiohttp.test_utils import TestClient, TestServer

    from quantagent.services.dsh_live_reply import finish_message
    from quantagent.services.dsh_sandbox import broker_app, destination

    scope = uuid4(), uuid4(), Role.RESEARCHER
    proceed = asyncio.Event()
    target = destination("https://api.deepseek.com", "deepseek-flash")
    chunks = [b'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"private"}}\n\n',
              b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"first"}}\n\n',
              b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":" second"}}\n\n']

    class Upstream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield chunks[0]
            yield chunks[1]
            await proceed.wait()
            yield chunks[2]

    def respond(request):
        return httpx.Response(200, stream=Upstream(), headers={"Content-Type": "text/event-stream"})

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as upstream:
            app = broker_app(target, "fixture-secret", upstream, budget=100, reply_scope=lambda: scope)
            async with TestClient(TestServer(app)) as client:
                async with asyncio.timeout(5):
                    response = await client.post(target.path, json={"model": "deepseek-flash", "stream": True, "max_tokens": 100})
                    try:
                        assert response.status == 200
                        assert await response.content.readexactly(len(chunks[0]) + len(chunks[1])) == b"".join(chunks[:2])
                        assert live_reply(scope[0], scope[2], scope[1])[0]["text"] == "first"
                    finally:
                        proceed.set()
                    assert await response.read() == chunks[2]
                    assert live_reply(scope[0], scope[2], scope[1])[0]["text"] == "first second"
                    finish_message(scope, "first second")
                    assert live_reply(scope[0], scope[2], scope[1]) is None
    finally:
        clear_reply(scope)
