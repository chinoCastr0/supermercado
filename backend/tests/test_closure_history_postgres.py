"""Real PostgreSQL migration and concurrent transitions on disposable databases."""
import pytest
from alembic import command
from sqlalchemy import text
from scripts.migrate_database import alembic_config, upgrade_database
from test_concurrency_postgres import pg_api, client, race, LOCK_CLOSURE, DAY
from test_sales_closures import amounts


def test_migration_records_only_observed_legacy_state(pg_engine):
    with pg_engine.begin() as c:
        command.upgrade(alembic_config(c), '0009_order_history')
        c.exec_driver_sql("""INSERT INTO cash_closures(organization_id,date,amounts,total,sales_total,status,confirmed_at,revision)
            VALUES ('org_a','2026-10-17','{"cash":["10.01","0.00"],"transfers":["0.00"],"posnet":["0.00"],"orders":["0.00"]}',
                10.01,9.00,'confirmed','2026-10-18T02:00:00Z',7),
                ('org_b','2026-10-17','{}',0,0,'draft',NULL,2)""")
        before = list(c.execute(text('SELECT * FROM cash_closures ORDER BY id')).mappings())
    upgrade_database(pg_engine)
    upgrade_database(pg_engine)
    with pg_engine.connect() as c:
        assert list(c.execute(text('SELECT * FROM cash_closures ORDER BY id')).mappings()) == before
        rows = list(c.execute(text('SELECT * FROM cash_closure_events ORDER BY id')).mappings())
        assert len(rows) == 2
        assert all(r['kind'] == 'legacy' and r['actor_id'] is None and r['occurred_at'] for r in rows)
        assert rows[0]['snapshot']['difference'] == '1.01'
        assert rows[0]['revision'] == 7 and rows[0]['snapshot']['status'] == 'confirmed'
        assert rows[1]['snapshot']['confirmed_at'] is None


@pytest.mark.parametrize('same', [False, True])
def test_concurrent_confirmations_append_once(pg_api, same):
    app, engine = pg_api
    path = f'/cash-closures/{DAY}'
    assert client(app).put(path, json=amounts('0.00')).status_code == 200
    first, second = race(app, engine, LOCK_CLOSURE, {'day': DAY},
        lambda c: c.post(path + '/confirm', json=amounts('1.00', 1)),
        lambda c: c.post(path + '/confirm', json=amounts('1.00' if same else '2.00', 1)))
    assert first.status_code == 200
    assert second.status_code == (200 if same else 409)
    events = client(app).get(path + '/history').json()
    assert len(events) == 1 and events[0]['snapshot'] == first.json()
    # Two concurrent reopens likewise persist exactly one event.
    a, b = race(app, engine, LOCK_CLOSURE, {'day': DAY},
        lambda c: c.post(path + '/reopen', json={'expected_revision': 2}),
        lambda c: c.post(path + '/reopen', json={'expected_revision': 2}))
    assert a.status_code == b.status_code == 200
    assert client(app).put(path, json=amounts('3.00', 3)).status_code == 200
    assert client(app).post(path + '/confirm', json=amounts('3.00', 4)).status_code == 200
    history = client(app).get(path + '/history').json()
    assert history[0] == events[0]
    assert [(e['kind'], e['revision']) for e in history] == [('confirmed', 2), ('reopened', 3), ('confirmed', 5)]


def test_simultaneous_first_confirmations_keep_one_snapshot(pg_api):
    app, engine = pg_api
    path = f'/cash-closures/{DAY}'
    insert = """INSERT INTO cash_closures(organization_id,date,amounts,total,sales_total,status)
                VALUES ('org_a',:day,'{}',0,0,'draft')"""
    responses = race(app, engine, insert, {'day': DAY},
        lambda c: c.post(path + '/confirm', json=amounts('1.00')),
        lambda c: c.post(path + '/confirm', json=amounts('2.00')))
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(r.json() for r in responses if r.status_code == 200)
    events = client(app).get(path + '/history').json()
    assert len(events) == 1 and events[0]['snapshot'] == winner
