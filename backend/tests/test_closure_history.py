"""Fotografías inmutables, atomicidad, permisos y reintentos HTTP."""
import pytest
from sqlalchemy import event
from app.auth import AuthContext
from app.models.cash_closure import CashClosure, CashClosureEvent
from test_sales_closures import api, amounts, payload


def test_confirm_reopen_edit_confirm_preserves_snapshots(api):
    client, db, identity = api
    day = client.post('/sales', json=payload()).json()['date']
    path = '/cash-closures/' + day
    first = client.post(path + '/confirm', json=amounts('1.00')).json()
    original = client.get(path + '/history').json()
    # SQLite drops timezone information on reload; PostgreSQL retains it.
    assert {**original[0]['snapshot'], 'confirmed_at': first['confirmed_at']} == first
    assert original[0]['snapshot']['confirmed_at'].removesuffix('Z') == first['confirmed_at']
    assert original[0]['actor_id'] == 'cashier'
    assert original[0]['occurred_at']
    assert first['difference'] == '0.70'
    assert client.post(path + '/confirm', json=amounts('1.00')).json() == first
    client.post('/sales', json=payload())
    assert client.get(path).json() == first
    identity['ctx'] = AuthContext('admin2', 'org_a', 'org:admin', frozenset())
    assert client.post(path + '/reopen', json={'expected_revision': 1}).json()['revision'] == 2
    assert client.post(path + '/reopen', json={'expected_revision': 1}).status_code == 200
    assert client.put(path, json=amounts('2.00', 2)).json()['revision'] == 3
    # A saved draft must not masquerade as a successful reopening retry.
    assert client.post(path + '/reopen', json={'expected_revision': 2}).status_code == 409
    second = client.post(path + '/confirm', json=amounts('3.00', 3)).json()
    events = client.get(path + '/history').json()
    assert events[0] == original[0]
    assert [(e['kind'], e['revision']) for e in events] == [('confirmed', 1), ('reopened', 2), ('confirmed', 4)]
    assert events[1]['actor_id'] == 'admin2' and events[1]['snapshot']['status'] == 'draft'
    assert events[1]['snapshot']['sales_total'] == '0.30'
    assert {**events[2]['snapshot'], 'confirmed_at': second['confirmed_at']} == second
    assert second['sales_total'] == '0.60'
    assert client.get(path + '/history?after_revision=1&limit=1').json() == events[1:2]
    assert db.query(CashClosureEvent).count() == 3
    assert client.post(path + '/confirm', json=amounts('99.00', 3)).status_code == 409
    assert client.get(path + '/history').json() == events


def test_history_permissions_and_scope(api):
    client, _, identity = api
    path = '/cash-closures/2026-11-07'
    assert client.post(path + '/confirm', json=amounts('1.00')).status_code == 200
    identity['ctx'] = AuthContext('other', 'org_b', 'org:admin', frozenset())
    assert client.get(path + '/history').json() == []
    assert client.post(path + '/confirm', json=amounts('2.00')).status_code == 200
    assert client.get(path + '/history').json()[0]['snapshot']['total'] == '2.00'
    assert client.get('/cash-closures/2026-11-06/history').json() == []
    identity['ctx'] = AuthContext('employee', 'org_a', 'org:member', frozenset())
    assert client.get(path + '/history').status_code == 403
    identity['ctx'] = AuthContext('manager', 'org_a', 'org:encargado', frozenset())
    assert client.get(path + '/history').json()[0]['snapshot']['total'] == '1.00'
    assert client.post(path + '/reopen', json={'expected_revision': 1}).status_code == 403
    assert client.put(path + '/history', json={}).status_code == 405
    assert client.delete(path + '/history').status_code == 405


@pytest.mark.parametrize('operation', ['confirm', 'reopen'])
def test_event_failure_rolls_back_current_state(api, operation):
    client, db, _ = api
    path = '/cash-closures/2026-11-07'
    if operation == 'reopen':
        assert client.post(path + '/confirm', json=amounts('1.00')).status_code == 200
    before = client.get(path).json()
    def fail(*args):
        raise RuntimeError('event storage failed')
    event.listen(CashClosureEvent, 'before_insert', fail)
    try:
        with pytest.raises(RuntimeError, match='event storage failed'):
            client.post(path + '/' + operation, json=amounts('1.00') if operation == 'confirm' else {'expected_revision': 1})
    finally:
        event.remove(CashClosureEvent, 'before_insert', fail)
        db.rollback()
    assert client.get(path).json() == before
    assert db.query(CashClosureEvent).count() == (1 if operation == 'reopen' else 0)
    assert db.query(CashClosure).count() == (1 if operation == 'reopen' else 0)
