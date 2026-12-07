"""REQ-10: goal matching, level boundaries, and scheduling handoff."""
import sqlite3
from contextlib import closing
from urllib.parse import urlparse, parse_qs
import re
import pytest
from app import create_app
from recommendations import recommend_workouts
from workout import WORKOUTS, Workout

@pytest.mark.parametrize('goal,category', [('Build muscle','strength'),('Get stronger','strength'),('Improve endurance','cardio'),('Lose weight','cardio'),('Improve flexibility','mobility'),('WEIGHT-LOSS','cardio')])
def test_goal_matches_category(goal, category):
    results, summary = recommend_workouts(goal, 'beginner', WORKOUTS)
    assert len(results) == 3
    assert all(r['workout'].category == category and r['workout'].supports('beginner') for r in results)
    assert 'Matched goal:' in summary

def test_multiple_goals_get_varied_unique_matches():
    results, _ = recommend_workouts('Build strength and endurance', 'intermediate', WORKOUTS)
    assert [r['workout'].category for r in results[:2]] == ['strength', 'cardio']
    assert len({r['workout'].workout_id for r in results}) == len(results)

def test_unknown_goal_falls_back_without_partial_keyword_match():
    results, summary = recommend_workouts('Enjoy springtime', 'advanced', WORKOUTS)
    assert 'did not match' in summary
    assert all(r['workout'].supports('advanced') for r in results)
    assert {r['workout'].category for r in results} == {'strength','cardio','mobility'}

def test_unavailable_level_never_suggests_unsupported_workout():
    results, summary = recommend_workouts('Get stronger', 'beginner', [Workout(9,'Heavy lifting',['advanced'],'strength')])
    assert results == []
    assert 'No matching workouts support your level' in summary
    assert recommend_workouts('Get stronger','beginner',WORKOUTS,limit=0)[0] == []

def test_goal_edit_updates_suggestions_and_schedule_handoff(tmp_path):
    path = tmp_path / 'test.db'
    client = create_app(path).test_client()
    client.post('/profiles/new',data={'display_name':'Chase','fitness_level':'beginner','fitness_goal':'Build muscle'})
    client.post('/profiles/new',data={'display_name':'John','fitness_level':'advanced','fitness_goal':'Improve flexibility'})
    for route in ['plan','workouts']:
        page = client.get('/profiles/1/'+route)
        assert page.status_code == 200
        assert b'Matches your strength goal' in page.data
    html = client.get('/profiles/1/plan').text
    link = re.search(r'href="([^"]+)"[^>]*>Add to weekly plan', html).group(1).replace('&amp;', '&')
    values = {k:v[0] for k,v in parse_qs(urlparse(link).query).items()}
    assert values['difficulty'] == 'beginner'
    assert client.get(link).status_code == 200
    values['day'] = 'Monday'
    assert client.post('/profiles/1/entries/new',data=values).status_code == 302
    client.post('/profiles/1/edit',data={'display_name':'Chase','fitness_level':'beginner','fitness_goal':'Improve endurance'})
    restarted = create_app(path).test_client()
    assert b'Matches your cardio goal' in restarted.get('/profiles/1/plan').data
    assert b'Matches your mobility goal' in restarted.get('/profiles/2/plan').data
    assert b'Matches your cardio goal' not in restarted.get('/profiles/2/plan').data
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT workout_id, day, difficulty FROM entries').fetchall() == [(int(values['workout_id']), 'Monday', 'beginner')]
