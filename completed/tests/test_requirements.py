"""Regression checks for the completed requirements and failure paths."""
from contextlib import closing
import sqlite3
import time

import pytest
from app import create_app
from manage import backup_database, restore_database, seed_demo
from workout import Workout


def add_profile(client, name='Sample'):
    return client.post('/profiles/new', data={'display_name': name, 'fitness_level': 'beginner', 'fitness_goal': 'Consistency'})


def add_entry(client, profile=1, **changes):
    fields = {'day': 'Monday', 'workout_id': '1', 'difficulty': 'beginner'}
    fields.update(changes)
    return client.post(f'/profiles/{profile}/entries/new', data=fields)


def rows(path, table):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(f'SELECT * FROM {table} ORDER BY id').fetchall()


@pytest.mark.parametrize('level', ['Beginner', ' beginner ', 'BEGINNER', 'expert'])
def test_exact_lowercase_fitness_level(tmp_path, level):
    path = tmp_path / 'test.db'
    client = create_app(path).test_client()
    assert client.post('/profiles/new', data={'display_name':'A', 'fitness_level':level, 'fitness_goal':'X'}).status_code == 400
    assert rows(path, 'profiles') == []


def test_all_missing_schedule_fields_are_identified(tmp_path):
    client = create_app(tmp_path / 'test.db').test_client()
    add_profile(client)
    page = client.post('/profiles/1/entries/new', data={})
    assert page.status_code == 400
    for message in [b'Choose Monday through Sunday.', b'Choose an available workout.', b'Difficulty is required.']:
        assert message in page.data


def test_multiple_entries_cancel_and_profile_isolation(tmp_path):
    path = tmp_path / 'test.db'
    client = create_app(path).test_client()
    add_profile(client, 'Alex')
    add_profile(client, 'Jordan')
    add_entry(client)
    add_entry(client, workout_id='2')
    before = rows(path, 'entries')
    client.get('/profiles/1/entries/1/edit?day=Sunday')
    client.get('/profiles/1/plan')  # Leaving the form performs no write.
    assert rows(path, 'entries') == before
    client.post('/profiles/1/edit', data={'display_name':' Edited ', 'fitness_level':'advanced', 'fitness_goal':' Stronger '})
    assert rows(path, 'profiles')[0][1:] == ('Edited', 'advanced', 'Stronger')
    assert rows(path, 'profiles')[1][1] == 'Jordan'
    assert len(rows(path, 'entries')) == 2
    assert client.post('/profiles/2/entries/1/edit', data={'day':'Sunday', 'workout_id':'2', 'difficulty':'advanced'}).status_code == 404
    assert rows(path, 'entries') == before


@pytest.mark.parametrize('operation', ['INSERT', 'UPDATE'])
def test_profile_save_failure_retains_form_and_database(tmp_path, operation):
    path = tmp_path / 'test.db'
    client = create_app(path).test_client()
    add_profile(client)
    before = rows(path, 'profiles')
    with closing(sqlite3.connect(path)) as db:
        db.execute(f"CREATE TRIGGER fail_save BEFORE {operation} ON profiles BEGIN SELECT RAISE(ABORT, 'simulated failure'); END")
    url = '/profiles/new' if operation == 'INSERT' else '/profiles/1/edit'
    page = client.post(url, data={'display_name':'Retry me', 'fitness_level':'advanced', 'fitness_goal':'Keep these values'})
    assert page.status_code == 503
    assert b'Profile could not be saved. Try again.' in page.data
    assert b'value="Retry me"' in page.data
    assert b'value="Keep these values"' in page.data
    assert b'Profile saved.' not in page.data
    assert rows(path, 'profiles') == before


@pytest.mark.parametrize('operation', ['INSERT', 'UPDATE', 'DELETE'])
def test_schedule_write_failure_is_atomic(tmp_path, operation):
    path = tmp_path / 'test.db'
    client = create_app(path).test_client()
    add_profile(client)
    add_entry(client)
    before = rows(path, 'entries')
    with closing(sqlite3.connect(path)) as db:
        db.execute(f"CREATE TRIGGER fail_save BEFORE {operation} ON entries BEGIN SELECT RAISE(ABORT, 'simulated failure'); END")
    if operation == 'INSERT':
        page = add_entry(client, day='Sunday')
    elif operation == 'UPDATE':
        page = client.post('/profiles/1/entries/1/edit', data={'day':'Sunday', 'workout_id':'2', 'difficulty':'advanced'})
    else:
        page = client.post('/profiles/1/entries/1/delete')
    assert page.status_code == 503
    assert b'could not be' in page.data
    if operation != 'DELETE':
        assert b'<option selected>Sunday</option>' in page.data
    assert rows(path, 'entries') == before


def test_catalog_filter_and_database_persistence(tmp_path):
    path = tmp_path / 'test.db'
    client = create_app(path).test_client()
    add_profile(client)
    page = client.get('/profiles/1/workouts?level=advanced&q=walking')
    assert b'No matching workouts.' in page.data
    page = client.get('/profiles/1/workouts?level=beginner&q=walking')
    assert b'Walking' in page.data and b'Interval running' not in page.data
    assert len(rows(path, 'workouts')) == 12
    reopened = create_app(path).test_client()
    assert b'Walking' in reopened.get('/profiles/1/workouts').data


def test_backup_restore_preserves_exact_saved_state(tmp_path):
    path, backup = tmp_path / 'test.db', tmp_path / 'backup.db'
    seed_demo(path)
    expected = {t: rows(path, t) for t in ('profiles', 'entries', 'workouts')}
    backup_database(path, backup)
    client = create_app(path).test_client()
    client.post('/profiles/1/entries/1/delete')
    add_profile(client, 'Later')
    safeguard = restore_database(backup, path)
    assert safeguard.is_file()
    assert len(rows(safeguard, 'profiles')) == 3
    assert {t: rows(path, t) for t in expected} == expected
    assert b'Alex Morgan' in create_app(path).test_client().get('/').data
    with pytest.raises(ValueError):
        backup_database(path, backup)  # Cannot clobber an existing backup.


def test_invalid_restore_does_not_change_current_database(tmp_path):
    path, invalid = tmp_path / 'test.db', tmp_path / 'invalid.db'
    seed_demo(path)
    before = path.read_bytes()
    with closing(sqlite3.connect(invalid)) as db:
        db.execute('CREATE TABLE unrelated (id INTEGER)')
    with pytest.raises(ValueError):
        restore_database(invalid, path)
    assert path.read_bytes() == before
    with pytest.raises(ValueError):
        seed_demo(path)
    assert path.read_bytes() == before


def test_nfr3_specified_load(tmp_path):
    path = tmp_path / 'load.db'
    catalog = [Workout(i, f'Exercise {i}', ['beginner']) for i in range(1, 51)]
    client = create_app(path, workout_catalog=catalog).test_client()
    for i in range(10):
        add_profile(client, f'Sample {i}')
    # Put the entire 100-entry load on the selected profile.
    for i in range(100):
        add_entry(client, day=['Monday','Sunday'][i % 2], workout_id=str(i % 50 + 1))
    assert len(rows(path, 'entries')) == 100
    assert len(rows(path, 'profiles')) == 10
    assert len(rows(path, 'workouts')) == 50
    start = time.perf_counter()
    profile = client.get('/profiles/1/edit')
    plan = client.get('/profiles/1/plan')
    elapsed = time.perf_counter() - start
    assert profile.status_code == plan.status_code == 200
    assert elapsed < 3
    print(f'\nNFR-3: profile + 100-entry plan; 10 profiles, 50 workouts: {elapsed:.4f} seconds (local HTTP test client).')


def test_legacy_database_is_upgraded_without_losing_entries(tmp_path):
    path = tmp_path / 'old.db'
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""CREATE TABLE profiles (id INTEGER PRIMARY KEY, display_name TEXT, fitness_level TEXT, fitness_goal TEXT);
        CREATE TABLE entries (id INTEGER PRIMARY KEY, profile_id INTEGER, day TEXT, workout_id INTEGER, difficulty TEXT);
        INSERT INTO profiles VALUES (5, 'Existing', 'beginner', 'Stay active');
        INSERT INTO entries VALUES (9, 5, 'Sunday', 1, 'beginner');""")
    client = create_app(path).test_client()
    assert b'Walking</strong>' in client.get('/profiles/5/plan').data
    assert rows(path, 'entries') == [(9, 5, 'Sunday', 1, 'beginner')]


def test_unrelated_websites_cannot_submit_local_changes(tmp_path):
    path = tmp_path / 'test.db'
    client = create_app(path).test_client()
    data = {'display_name':'Injected', 'fitness_level':'beginner', 'fitness_goal':'Unwanted'}
    assert client.post('/profiles/new', data=data, headers={'Origin':'https://unrelated.example'}).status_code == 403
    assert client.post('/profiles/new', data=data, headers={'Sec-Fetch-Site':'cross-site'}).status_code == 403
    assert rows(path, 'profiles') == []
    assert client.post('/profiles/new', data=data, headers={'Origin':'http://localhost'}).status_code == 302


def test_rendered_forms_have_labels_and_unique_ids(tmp_path):
    from html.parser import HTMLParser

    class Markup(HTMLParser):
        def __init__(self):
            super().__init__()
            self.ids, self.labels, self.inputs, self.descriptions = [], set(), [], []
        def handle_starttag(self, tag, attributes):
            attrs = dict(attributes)
            if attrs.get('id'):
                self.ids.append(attrs['id'])
            if tag == 'label':
                self.labels.add(attrs.get('for'))
            if tag in ('input', 'select'):
                self.inputs.append(attrs.get('id'))
                self.descriptions.extend(attrs.get('aria-describedby', '').split())

    client = create_app(tmp_path / 'test.db').test_client()
    add_profile(client)
    pages = [client.get('/profiles/new'), client.get('/profiles/1/edit'),
             client.post('/profiles/1/edit', data={}), client.get('/profiles/1/entries/new'),
             client.post('/profiles/1/entries/new', data={}), client.get('/profiles/1/workouts')]
    for page in pages:
        markup = Markup()
        markup.feed(page.data.decode())
        assert len(markup.ids) == len(set(markup.ids))
        assert all(field in markup.labels for field in markup.inputs)
        assert all(description in markup.ids for description in markup.descriptions)
