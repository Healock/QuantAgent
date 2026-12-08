import json
from collections import deque
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from quantagent.services import agent_group_dsh as dsh
from quantagent.services.agent_group_tool_errors import ToolRejection
from quantagent.services.deepseek_harness import HarnessError, HarnessEvent, Role, role_session_id


OUTPUT = {"action": "HOLD", "reason": "没有足够证据", "evidence": ["market"]}
JSON = json.dumps(OUTPUT, ensure_ascii=False)


@pytest.mark.parametrize("reply", [JSON, f"说明\r\n```JSON \r\n{JSON}\r\n```\r\n补充说明"])
def test_dsh_parses_only_the_formal_json(reply):
    assert dsh.validate_reply(reply, dsh.InitialReview, {"market"}) == OUTPUT


@pytest.mark.parametrize("reply", [f"```json\n{JSON}\n```\n```json\n{JSON}", f"说明 {JSON}",
                                  f"```json\n{JSON}\n```\n```json\n{JSON}\n```", '{"action": "HOLD"}'])
def test_dsh_rejects_ambiguous_or_incomplete_json(reply):
    with pytest.raises(dsh.IncompleteReply, match="DSH_INVALID_REPLY"):
        dsh.validate_reply(reply, dsh.InitialReview, {"market"})


@pytest.fixture
def session(monkeypatch):
    row = SimpleNamespace(id=uuid4(), group_id=uuid4())
    role = Role.REVIEWER
    sid = role_session_id(row.group_id, role)
    history = AsyncMock()
    monkeypatch.setattr(dsh, "stage_event", history)
    monkeypatch.setattr(dsh, "record_conversation_event", AsyncMock())
    monkeypatch.setattr(dsh, "retry_delay", AsyncMock())
    return row, role, sid, history


def make_harness(sid, *attempts):
    queue = deque()
    harness = SimpleNamespace(model_failure=None, wait_idle=AsyncMock())

    async def prompt(role, text):
        code, events = attempts[harness.prompt.await_count - 1]
        harness.model_failure = code
        queue.extend(HarnessEvent(method, sid, data) for method, data in events)

    harness.prompt = AsyncMock(side_effect=prompt)
    harness.next_event = AsyncMock(side_effect=queue.popleft)
    return harness


def evidence(call_id, path="/workspace/evidence.json"):
    return [("tool/call", {"name": "read", "callId": call_id, "arguments": json.dumps({"file_path": path})}),
            ("tool/result", {"toolCallId": call_id, "text": "frozen evidence"})]


def answer(text=JSON):
    return [("assistant/message", {"text": text}), ("turn/end", {"reason": "completed"})]


async def test_dsh_corrects_format_and_reuses_successful_read(session):
    row, role, sid, history = session
    harness = make_harness(sid, (None, evidence("read") + answer('{"action":"HOLD","unexpected":"secret"}')),
                           (None, answer(f"补充说明\n```json\n{JSON}\n```")))
    assert await dsh.complete_turn(harness, row, role, "official task", schema=dsh.InitialReview, refs={"market"}) == OUTPUT
    correction = harness.prompt.await_args.args[1]
    assert "reason (missing)" in correction and "unexpected (extra_forbidden)" in correction and "secret" not in correction
    history.assert_awaited_once_with(row, role, "retrying", reason="DSH_INVALID_REPLY", attempt=2, max_attempts=3)


@pytest.mark.parametrize("valid", [True, False])
async def test_budget_final_answer_keeps_validation_and_is_never_retried(session, valid):
    row, role, sid, history = session
    harness = make_harness(sid, (None, evidence("read") + answer(JSON if valid else "{}")))
    harness.runtime_budget = SimpleNamespace(final_used=False, time_left=lambda: 60)

    async def send_final(role, text):
        harness.runtime_budget.final_used = True
        await send_events(role, text)

    send_events = harness.prompt.side_effect
    harness.prompt.side_effect = send_final
    if valid:
        assert await dsh.complete_turn(harness, row, role, "official task", schema=dsh.InitialReview, refs={"market"}) == OUTPUT
    else:
        with pytest.raises(dsh.TurnFailure, match="DSH_MODEL_FINAL_FAILED") as failure:
            await dsh.complete_turn(harness, row, role, "official task", schema=dsh.InitialReview, refs={"market"})
        assert failure.value.diagnostic["final_cause"] == "DSH_INVALID_REPLY"
    harness.prompt.assert_awaited_once()
    history.assert_not_awaited()


async def test_dsh_requires_handoff_in_addition_to_evidence(session):
    row, role, sid, history = session
    harness = make_harness(sid, (None, evidence("base") + answer()),
                           (None, evidence("review", "review.json") + answer()))
    assert await dsh.complete_turn(harness, row, role, "official task", schema=dsh.InitialReview, refs={"market"},
                                   require_handoff=True) == OUTPUT
    assert "/workspace/review.json" in harness.prompt.await_args.args[1]
    history.assert_awaited_once_with(row, role, "retrying", reason="DSH_REVIEW_HANDOFF_NOT_READ", attempt=2, max_attempts=3)


def test_review_handoff_chunks_preserve_original_text_within_dsh_read_line_cap():
    body = ("\u6b63\u6587\U0001f4dd\t\r\n\"\\" * 2_000) + "Last line without newline"
    handoff = dsh.sandbox.readable_review_handoff({"candidate": {"artifact": {"body": body}}, "evidence_keys": ["market"]})
    assert "".join(handoff["candidate"]["artifact"]["body"]["text_chunks"]) == body
    assert handoff["evidence_keys"] == ["market"]
    assert max(len(line.encode("utf-16-le")) // 2 for line in json.dumps(handoff, ensure_ascii=False, indent=1).splitlines()) < 2_000


async def test_dsh_retries_confirmed_temporary_model_and_tool_failures(session):
    row, role, sid, history = session
    tool = [("tool/call", {"name": "qa_workspace", "callId": "lookup", "arguments": '{"operation":"search"}'}),
            ("tool/result", {"toolCallId": "lookup", "failed": True, "text": "WORKSPACE_TOOL_FAILED"})]
    harness = make_harness(sid,
        ("DSH_MODEL_CONNECTION_FAILED", [("turn/end", {"reason": "error", "error_code": "TRANSPORT"})]),
        (None, evidence("read") + tool + answer()), (None, answer()))
    assert await dsh.complete_turn(harness, row, role, "official task", schema=dsh.InitialReview, refs={"market"}) == OUTPUT
    assert "DSH_MODEL_CONNECTION_FAILED" in harness.prompt.await_args_list[1].args[1]
    assert "qa_workspace/search" in harness.prompt.await_args_list[2].args[1]
    assert [call.kwargs["reason"] for call in history.await_args_list] == ["DSH_MODEL_CONNECTION_FAILED", "DSH_TOOL_CALL_FAILED"]


@pytest.mark.parametrize("valid_final", [True, False])
async def test_dsh_tool_denial_does_not_trigger_retry_but_final_reply_is_validated(session, valid_final):
    row, role, sid, history = session
    denial = ToolRejection("BACKTEST_NOT_AVAILABLE", "Only revision #1 may be tested in this task.").response()
    events = evidence("read") + [
        ("tool/call", {"name": "qa_backtest", "callId": "first", "arguments": '{"id":1}'}),
        ("tool/result", {"toolCallId": "first", "text": '{"status":"ERROR"}'}),
        ("tool/call", {"name": "qa_backtest", "callId": "denied", "arguments": '{"id":2}'}),
        ("tool/result", {"toolCallId": "denied", "failed": True, "text": "Error: " + denial["error"]}),
    ]
    harness = make_harness(sid, (None, events + answer(JSON if valid_final else '{}')), (None, answer()))
    assert await dsh.complete_turn(harness, row, role, "official task", schema=dsh.InitialReview, refs={"market"}) == OUTPUT
    assert [call.kwargs["reason"] for call in history.await_args_list] == ([] if valid_final else ["DSH_INVALID_REPLY"])


async def test_dsh_does_not_retry_a_tool_already_recovered_in_same_turn(session):
    row, role, sid, history = session
    failed = [("tool/call", {"name": "read", "callId": "first", "arguments": '{}'}),
              ("tool/result", {"toolCallId": "first", "failed": True, "text": "not found"})]
    harness = make_harness(sid, (None, failed + evidence("second") + answer()))
    assert await dsh.complete_turn(harness, row, role, "official task", schema=dsh.InitialReview, refs={"market"}) == OUTPUT
    history.assert_not_awaited()


@pytest.mark.parametrize(("code", "diagnostic", "count"), [
    ("DSH_MODEL_AUTH_REJECTED", {"reason": "error", "error_code": "AUTH"}, 1),
    (None, {"reason": "aborted", "cancel_kind": "user"}, 1),
    ("DSH_MODEL_RATE_LIMITED", {"reason": "error", "error_code": "QUOTA"}, 1),
    ("DSH_MODEL_RATE_LIMITED", {"reason": "error", "error_code": "RATE_LIMIT"}, 3),
])
async def test_dsh_hard_errors_and_retry_budget(session, code, diagnostic, count):
    row, role, sid, history = session
    attempt = (code, [("turn/end", diagnostic)])
    harness = make_harness(sid, *([attempt] * count))
    with pytest.raises(dsh.TurnFailure, match=code or "DSH_TURN_FAILED"):
        await dsh.complete_turn(harness, row, role, "official task")
    assert harness.prompt.await_count == count and history.await_count == count - 1


async def test_dsh_does_not_replay_when_turn_may_still_be_running(session):
    row, role, sid, history = session
    harness = make_harness(sid, ("DSH_MODEL_CONNECTION_FAILED", [("turn/end", {"reason": "error"})]))
    harness.wait_idle.side_effect = HarnessError("unable to confirm idle")
    with pytest.raises(HarnessError):
        await dsh.complete_turn(harness, row, role, "official task")
    harness.prompt.assert_awaited_once()
    history.assert_not_awaited()


async def test_dsh_reports_the_truncated_model_request_in_diagnostic(session):
    from quantagent.services.dsh_model_metrics import ModelRequestMetrics

    row, role, sid, history = session
    harness = make_harness(sid, (None, [("turn/end", {"reason": "max-tokens", "turn": 1})]))
    original_prompt = harness.prompt.side_effect

    async def prompt(role, text):
        await original_prompt(role, text)
        harness.last_model_request = ModelRequestMetrics(2, 32768, output_tokens=30000,
                                                         reasoning_tokens=29000, stop_reason="max_tokens")

    harness.prompt.side_effect = prompt
    with pytest.raises(dsh.TurnFailure) as failed:
        await dsh.complete_turn(harness, row, role, "official task")
    assert failed.value.diagnostic == {"turn": 1, "end_kind": "max-tokens", "model_request": {
        "index": 2, "requested_max_tokens": 32768, "output_tokens": 30000,
        "reasoning_tokens": 29000, "stop_reason": "max_tokens"}}
    assert harness.model_work_id == row.id
    history.assert_not_awaited()
