import json
from uuid import uuid4

import pytest

from quantagent.services.deepseek_harness import Role
from quantagent.services.dsh_live_reply import clear_reply, live_reply, start_reply
from quantagent.services.dsh_model_metrics import ModelRequestMetrics, ModelSSEMetrics


@pytest.mark.parametrize("protocol,thought,visible", [
    ("deepseek-official", {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hidden"}},
     {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "回复"}}),
    ("google", {"candidates": [{"content": {"parts": [{"text": "hidden", "thought": True}]}}]},
     {"candidates": [{"content": {"parts": [{"text": "回复"}]}}]}),
    ("openai", {"choices": [{"delta": {"reasoning_content": "hidden"}}]},
     {"choices": [{"delta": {"content": "回复"}}]}),
])
def test_live_preview_updates_before_stream_ends(protocol, thought, visible):
    group, work = uuid4(), uuid4()
    scope = group, work, Role.RESEARCHER
    draft = start_reply(scope, "fixture-secret")
    try:
        meter = ModelSSEMetrics(protocol, ModelRequestMetrics(1, None), lambda event: draft.feed(protocol, event))
        for event in (thought, visible):
            wire = b"data: " + json.dumps(event, ensure_ascii=False).encode() + b"\r\n\r\n"
            for byte in wire:
                meter.feed(bytes([byte]))
            preview = live_reply(group, Role.RESEARCHER, work)[0]
            assert preview["reasoning"] == "hidden"
            assert preview["thinking"] is (event is thought)
        assert live_reply(group, Role.RESEARCHER, work)[0]["text"] == "回复"
        assert live_reply(group, Role.REVIEWER, work) is None
        assert live_reply(group, Role.RESEARCHER, uuid4()) is None
        draft.text += " fixture-se"
        draft.reasoning += " fixture-se"
        assert "fixture-se" not in live_reply(group, Role.RESEARCHER, None)[0]["text"]
        draft.text += "cret\n```json\n{\"partial\":"
        assert live_reply(group, Role.RESEARCHER, work)[0]["reasoning"] == "hidden "
        draft.reasoning += "cret"
        assert live_reply(group, Role.RESEARCHER, work)[0]["reasoning"] == "hidden [redacted]"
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

    saved = asyncio.Event()

    async def persist(metrics, _elapsed, outcome, reasoning):
        assert metrics.index == 1
        assert outcome == "forwarded"
        assert reasoning == "private"
        saved.set()

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as upstream:
            app = broker_app(target, "fixture-secret", upstream, budget=100, reply_scope=lambda: scope, persist_metrics=persist)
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
                    await saved.wait()
                    finish_message(scope, "first second")
                    assert live_reply(scope[0], scope[2], scope[1]) is None
    finally:
        clear_reply(scope)


async def test_preview_stream_updates_and_clears_without_a_timeline_read():
    import asyncio

    from quantagent.services.dsh_live_reply import stream_reply

    scope = uuid4(), uuid4(), Role.RESEARCHER
    stream = stream_reply(scope[0], scope[2], scope[1])
    try:
        assert await anext(stream) == "data: null\n\n"
        reply = start_reply(scope, "fixture-secret")
        for text, expected in [("first", "first"), (" second", "first second")]:
            reply.feed("openai", {"choices": [{"delta": {"reasoning_content": text}}]})
            frame = json.loads((await asyncio.wait_for(anext(stream), 0.5))[6:])
            assert frame["id"] == str(reply.id)
            assert frame["reasoning"] == expected
        clear_reply(scope)
        assert await asyncio.wait_for(anext(stream), 0.5) == "data: null\n\n"
    finally:
        clear_reply(scope)
        await stream.aclose()
