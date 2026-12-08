from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tomllib
from uuid import uuid4

from quantagent import __version__
from quantagent.services import agent_activity as activity


def test_activity_terminal_and_safe_payload(monkeypatch):
    tick = datetime(2026, 12, 7, tzinfo=timezone.utc)
    monkeypatch.setattr(activity, '_activities', activity.OrderedDict())
    monkeypatch.setattr(activity, 'now', lambda: tick)
    group = uuid4()
    primary = activity.Activity('conversation', group, 'Group', uuid4(), role='researcher')
    child = activity.Activity('backtest', group, 'Group', uuid4(), parent=primary.id)
    primary.update('tool_running', tool='qa_backtest')
    child.update('failed', error='contains a raw server response', tool='untrusted')
    primary.update('completed')
    before = activity.snapshot()['items']
    assert before[1]['parent_run_id'] == primary.id
    assert all('error' not in item and 'tool' not in item for item in before)
    primary.update('generating')
    assert activity.snapshot()['items'] == before
    tick += timedelta(seconds=3)
    assert [item['run_id'] for item in activity.snapshot()['items']] == [child.id]
    tick += timedelta(seconds=30)
    assert activity.snapshot()['items'] == []


def test_release_metadata():
    root = Path(__file__).resolve().parents[2]
    assert __version__ == '0.0.2-beta.1'
    project = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))
    assert project['project']['version'] == '0.0.2b1'
    assert 'ARG QUANTAGENT_VERSION=0.0.2-beta.1' in (root / 'Dockerfile').read_text(encoding='utf-8')
    for package in ('frontend-legacy', 'frontend-next'):
        assert json.loads((root / package / 'package.json').read_text(encoding='utf-8'))['version'] == __version__
        lock = json.loads((root / package / 'package-lock.json').read_text(encoding='utf-8'))
        assert lock['version'] == lock['packages']['']['version'] == __version__
