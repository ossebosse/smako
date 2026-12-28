"""Leave room for municipal publication without extending the scheduled task."""
import json

import pytest

from grocery_data import local_relay as relay
from grocery_data.relay_config import RelayTransport


@pytest.mark.parametrize('budget,expected', [(3299, None), (3300, 600), (4000, 1300)])
def test_delivery_reserve_can_defer_collection(tmp_path, monkeypatch, budget, expected):
    monkeypatch.setattr(relay, 'monotonic', lambda: 0.0)
    calls = []

    def run_scope(scope, **kwargs):
        calls.append(kwargs['collection_seconds'])
        return 0

    result = relay.run_municipalities(tmp_path, RelayTransport(),
        scopes=[{'municipality_code': '1280'}], run_scope=run_scope, budget_seconds=budget)
    assert calls == ([] if expected is None else [expected])
    assert result == (1 if expected is None else 0)
    if expected is None:
        status = json.loads((tmp_path / 'municipal-relay-status.json').read_bytes())
        assert status['municipalities'][0]['reason'] == 'run_window'


def test_elapsed_first_scope_reduces_next_collection_not_delivery_reserve(tmp_path, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(relay, 'monotonic', lambda: clock[0])
    calls = []

    def run_scope(scope, **kwargs):
        calls.append(kwargs['collection_seconds'])
        clock[0] += 4500
        return 0

    assert relay.run_municipalities(tmp_path, RelayTransport(), scopes=[
        {'municipality_code': '1281'}, {'municipality_code': '1280'},
    ], run_scope=run_scope) == 0
    assert calls == [7200, 3000]
    assert calls[-1] + relay.ACTIVATION_TIMEOUT_SECONDS == 10200 - 4500


def test_scope_starved_by_a_peer_goes_first_next_run(tmp_path, monkeypatch):
    """Malmö Willys starved behind Lund for three weeks (2026-11)."""
    clock = [0.0]
    monkeypatch.setattr(relay, 'monotonic', lambda: clock[0])
    order = []

    def run_scope(scope, **kwargs):
        code = scope.name.removeprefix('municipality-')
        order.append(code)
        if len(order) % 2 == 1:      # whoever runs first uses most of the window
            clock[0] += 5000
            return 0
        return 2                      # the second one runs out of collection time

    scopes = [{'municipality_code': '1281'}, {'municipality_code': '1280'}]
    for _ in range(4):
        relay.run_municipalities(tmp_path, RelayTransport(), scopes=scopes, run_scope=run_scope)
    firsts = order[0::2]
    assert set(firsts[:2]) == {'1280', '1281'}     # turns alternate
    assert firsts[0] != firsts[1] and firsts[1] != firsts[2] and firsts[2] != firsts[3]


def _queue_run(tmp_path, monkeypatch, results, *, state=None):
    """Two live municipalities and two that are only in the server's collection queue."""
    monkeypatch.setattr(relay, 'monotonic', lambda: 0.0)
    monkeypatch.setenv('PRICE_COLLECTION_CADENCE', 'mon_thu')
    if state is not None:
        (tmp_path / 'municipal-schedule.json').write_text(json.dumps(state), encoding='utf-8')
    ran = []

    def run_scope(scope, **kwargs):
        code = scope.name.removeprefix('municipality-')
        ran.append(code)
        return results.get(code, 0)

    relay.run_municipalities(tmp_path, RelayTransport(), run_scope=run_scope, scopes=[
        {'municipality_code': '0180', 'queued': True}, {'municipality_code': '1480', 'queued': True},
        {'municipality_code': '1281'}, {'municipality_code': '1280'}])
    rows = json.loads((tmp_path / 'municipal-relay-status.json').read_bytes())['municipalities']
    return ran, {row['municipality_code']: row.get('status') for row in rows}


def test_the_live_municipalities_come_before_the_queue(tmp_path, monkeypatch):
    waited = {'jobs': {'0180': {'waiting_since': '2026-12-01T00:00:00+00:00', 'squeezed': True}}}
    ran, _ = _queue_run(tmp_path, monkeypatch, {}, state=waited)
    assert set(ran[:2]) == {'1280', '1281'} and set(ran[2:]) == {'0180', '1480'}


@pytest.mark.parametrize('refused', ['1281', '0180'])
def test_a_refusal_stops_the_queue_until_the_next_night(tmp_path, monkeypatch, refused):
    ran, status = _queue_run(tmp_path, monkeypatch, {refused: relay.REFUSED})
    left = {'0180', '1480'} - {refused}
    assert not left & set(ran) and {status[code] for code in left} == {'refused_by_the_shop'}
    ran, status = _queue_run(tmp_path, monkeypatch, {})
    assert not {'0180', '1480'} & set(ran)


def test_the_queue_does_not_take_the_window_of_a_live_retry(tmp_path, monkeypatch):
    ran, status = _queue_run(tmp_path, monkeypatch, {'1280': 1, '1281': 1})
    assert '0180' in ran  # both had their turn; what follows is the next start, minutes later
    ran, status = _queue_run(tmp_path, monkeypatch, {})
    assert ran == [] and status['1480'] == 'live_municipality_retries_soon'


def test_a_server_that_does_not_know_the_queue_still_names_the_live_ones(monkeypatch):
    import subprocess
    from types import SimpleNamespace

    asked = []

    def receiver(command, **kwargs):
        asked.append(command[-1])
        if command[-1] == '--queued':
            raise subprocess.CalledProcessError(code, command)
        return SimpleNamespace(stdout='{"municipalities": [{"municipality_code": "1280"}]}')

    monkeypatch.setattr(relay, '_receiver_command', receiver)
    code = 2
    assert relay.registered_scopes(RelayTransport()) == [{'municipality_code': '1280'}]
    assert asked == ['--queued', 'relay-scopes']
    code = 255  # no contact is not an old server
    with pytest.raises(subprocess.CalledProcessError):
        relay.registered_scopes(RelayTransport())


def test_the_queues_files_go_to_their_own_inbox(tmp_path, monkeypatch):
    sent, asked = [], []
    monkeypatch.setattr(relay.source_cli, 'push', lambda args: sent.append(args.transport.inbox))
    monkeypatch.setattr(relay, 'remote_activate', lambda digest, transport: asked.append(transport.inbox))

    def run_scope(scope, *, push, activate, **kwargs):
        push(type('A', (), {'artifact': None}))
        activate('0' * 64)
        return 0

    relay.run_municipalities(tmp_path, RelayTransport(inbox='/data/source-inbox/municipality-1281'), run_scope=run_scope,
        scopes=[{'municipality_code': '1281'}, {'municipality_code': '0180', 'queued': True}])
    assert sent == asked == ['/data/source-inbox/municipality-1281', '/data/source-inbox/queued']
