"""Profile deletion must be explicit, isolated, persistent and atomic."""
from contextlib import closing
import sqlite3

import pytest
from app import create_app


@pytest.fixture
def setup(tmp_path):
    path = tmp_path / 'delete.db'
    client = create_app(path).test_client()
    for name in ['Alex', 'Jordan']:
        client.post('/profiles/new', data={'display_name': name, 'fitness_level':'beginner', 'fitness_goal':'Consistency'})
    for profile_id in [1, 1, 2]:
        client.post(f'/profiles/{profile_id}/entries/new', data={'day':'Monday', 'workout_id':'1', 'difficulty':'beginner'})
    return path, client


def snapshot(path):
    with closing(sqlite3.connect(path)) as db:
        return (db.execute('SELECT * FROM profiles ORDER BY id').fetchall(),
                db.execute('SELECT * FROM entries ORDER BY id').fetchall())


def test_confirmation_and_cancel_do_not_delete(setup):
    path, client = setup
    before = snapshot(path)
    page = client.get('/profiles/1/delete')
    assert page.status_code == 200
    assert b'Delete Alex?' in page.data
    assert b'2 scheduled workouts' in page.data
    assert b'Cancel' in page.data
    assert b'permanently deletes' in page.data
    client.get('/profiles/1/edit')  # The Cancel link simply returns here.
    assert snapshot(path) == before
    assert b'/profiles/1/delete' in client.get('/profiles/1/edit').data
    assert b'/profiles/1/delete' in client.get('/').data


@pytest.mark.parametrize('data', [{}, {'confirm':'no'}])
def test_post_without_explicit_confirmation_is_refused(setup, data):
    path, client = setup
    before = snapshot(path)
    assert client.post('/profiles/1/delete', data=data).status_code == 400
    assert snapshot(path) == before


def test_delete_removes_only_selected_profile_and_its_plan_after_restart(setup):
    path, client = setup
    before_profiles, before_entries = snapshot(path)
    page = client.post('/profiles/1/delete', data={'confirm':'delete'}, follow_redirects=True)
    assert page.status_code == 200
    assert b'Profile deleted.' in page.data
    profiles, entries = snapshot(path)
    assert profiles == [before_profiles[1]]
    assert entries == [before_entries[2]]
    restarted = create_app(path).test_client()
    for url in ['/profiles/1/edit','/profiles/1/plan','/profiles/1/delete']:
        assert restarted.get(url).status_code == 404
    assert restarted.get('/profiles/2/plan').status_code == 200
    assert restarted.post('/profiles/1/delete', data={'confirm':'delete'}).status_code == 404
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
        assert db.execute('SELECT COUNT(*) FROM workouts').fetchone()[0] == 12


def test_last_profile_can_be_deleted_and_new_one_created(setup):
    path, client = setup
    for profile_id in [1,2]:
        assert client.post(f'/profiles/{profile_id}/delete', data={'confirm':'delete'}).status_code == 302
    assert b'No profiles yet.' in client.get('/').data
    assert snapshot(path) == ([], [])
    assert client.post('/profiles/new', data={'display_name':'New', 'fitness_level':'advanced', 'fitness_goal':'Strength'}).status_code == 302


@pytest.mark.parametrize('table', ['entries', 'profiles'])
def test_failure_rolls_back_both_profile_and_workout_deletion(setup, table):
    path, client = setup
    before = snapshot(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute(f"CREATE TRIGGER fail_delete BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT, 'simulated failure'); END")
    page = client.post('/profiles/1/delete', data={'confirm':'delete'}, follow_redirects=True)
    assert page.status_code == 503
    assert b'Profile could not be deleted.' in page.data
    assert b'Profile deleted.' not in page.data
    assert snapshot(path) == before


def test_cross_site_profile_delete_is_rejected(setup):
    path, client = setup
    before = snapshot(path)
    assert client.post('/profiles/1/delete', data={'confirm':'delete'}, headers={'Origin':'https://unrelated.example'}).status_code == 403
    assert snapshot(path) == before
