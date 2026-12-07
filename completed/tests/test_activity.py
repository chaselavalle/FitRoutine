"""REQ-12 / UC-3: stored activities, honest totals, isolation and persistence."""
from contextlib import closing
from datetime import date, timedelta
import sqlite3
import pytest
from activity import validate_activity, period_start, summarize_activities
from app import create_app
from manage import backup_database, restore_database
from workout import WORKOUTS

CATALOG={w.workout_id:w for w in WORKOUTS}


def fields(**changes):
    values={'workout_id':'1','performed_on':date.today().isoformat(),'duration_minutes':'30','estimated_calories':'120','notes':'Walk outside'}
    values.update(changes)
    return values


@pytest.mark.parametrize('field,value',[('workout_id','999'),('performed_on','2026-02-30'),('performed_on',''),('performed_on',(date.today()+timedelta(days=1)).isoformat()),('duration_minutes','0'),('duration_minutes','1441'),('duration_minutes','1.5'),('duration_minutes',''),('estimated_calories','-1'),('estimated_calories','20001'),('estimated_calories','NaN'),('notes','x'*501)])
def test_activity_rejects_invalid_field(field,value):
    _,errors=validate_activity(fields(**{field:value}),CATALOG)
    assert field in errors


@pytest.mark.parametrize('minutes,calories',[('1','0'),('1440','20000'),('30','')])
def test_activity_accepts_boundaries_and_unknown_calories(minutes,calories):
    cleaned,errors=validate_activity(fields(duration_minutes=minutes,estimated_calories=calories),CATALOG)
    assert errors=={}
    assert cleaned['duration_minutes']==int(minutes)
    assert cleaned['estimated_calories']==(int(calories) if calories else None)


def test_summary_keeps_unknown_calories_distinct_from_zero():
    assert summarize_activities([])=={'count':0,'minutes':0,'calories':None,'calorie_count':0}
    assert summarize_activities([{'duration_minutes':10,'estimated_calories':None}])['calories'] is None
    assert summarize_activities([{'duration_minutes':10,'estimated_calories':None},{'duration_minutes':20,'estimated_calories':0},{'duration_minutes':30,'estimated_calories':100}])=={'count':3,'minutes':60,'calories':100,'calorie_count':2}


def test_period_bounds_cover_monday_sunday_and_month_start():
    assert period_start('week',date(2026,12,7))=='2026-12-07'
    assert period_start('week',date(2026,12,13))=='2026-12-07'
    assert period_start('month',date(2026,12,31))=='2026-12-01'
    assert period_start('all')=='0001-01-01'
    with pytest.raises(ValueError):period_start('invalid')


@pytest.fixture
def setup(tmp_path):
    path=tmp_path/'activity.db';app=create_app(path);client=app.test_client()
    for name in ['Chase','John']:
        client.post('/profiles/new',data={'display_name':name,'fitness_level':'beginner','fitness_goal':'Fitness'})
    return path,app,client


def test_log_edit_delete_and_confirmed_progress(setup):
    path,app,client=setup
    assert b'No activities logged' in client.get('/profiles/1/activities').data
    assert b'Activity &amp; progress' in client.get('/profiles/1/plan').data
    form=client.get('/profiles/1/activities/new?workout_id=1')
    assert form.status_code==200 and b'Save activity' in form.data
    page=client.post('/profiles/1/activities/new',data=fields(),follow_redirects=True)
    assert page.status_code==200 and b'Activity saved.' in page.data and b'120' in page.data
    assert b'30 minutes' in page.data
    assert b'Walk outside' not in client.get('/profiles/2/activities').data
    assert client.get('/profiles/2/activities/1/edit').status_code==404
    assert client.post('/profiles/2/activities/1/delete',data={'confirm':'delete'}).status_code==404
    client.post('/profiles/1/activities/1/edit',data=fields(duration_minutes='40',estimated_calories='160',notes='Updated'))
    restarted=create_app(path).test_client()
    assert b'Updated' in restarted.get('/profiles/1/activities').data
    assert restarted.get('/profiles/1/activities/1/delete').status_code==200
    assert restarted.post('/profiles/1/activities/1/delete',data={}).status_code==400
    assert b'Updated' in restarted.get('/profiles/1/activities').data
    result=restarted.post('/profiles/1/activities/1/delete',data={'confirm':'delete'},follow_redirects=True)
    assert b'Activity deleted.' in result.data and b'No activities logged' in result.data


def test_period_filters_totals_and_schedule_independence(setup):
    path,app,client=setup
    client.post('/profiles/1/entries/new',data={'day':'Monday','workout_id':'1','difficulty':'beginner'})
    assert b'No activities logged' in client.get('/profiles/1/activities').data
    client.post('/profiles/1/activities/new',data=fields())
    past=client.post('/profiles/1/activities/new',data=fields(estimated_calories='',performed_on=(date.today()-timedelta(days=40)).isoformat()),follow_redirects=True)
    assert b'2 records' in past.data  # Older saved activities must be visible immediately.
    client.post('/profiles/1/entries/1/delete')
    page=client.get('/profiles/1/activities?period=all')
    assert b'2 records' in page.data and b'1 of 2 activities' in page.data
    assert b'1 records' in client.get('/profiles/1/activities?period=week').data
    assert b'1 records' in client.get('/profiles/1/activities?period=month').data
    assert client.get('/profiles/1/activities?period=invalid').status_code==400
    assert client.get('/profiles/999/activities').status_code==404


def test_bad_edit_does_not_change_saved_activity(setup):
    path,app,client=setup
    client.post('/profiles/1/activities/new',data=fields())
    result=client.post('/profiles/1/activities/1/edit',data=fields(duration_minutes='0',estimated_calories='NaN'))
    assert result.status_code==400 and b'Activity not saved' in result.data
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT duration_minutes,estimated_calories FROM activities').fetchone()==(30,120)
    assert client.post('/profiles/1/activities/new',data=fields(),headers={'Origin':'https://unrelated.example'}).status_code==403


@pytest.mark.parametrize('operation',['INSERT','UPDATE','DELETE'])
def test_failed_activity_writes_preserve_totals(setup,operation):
    path,app,client=setup
    client.post('/profiles/1/activities/new',data=fields())
    with closing(sqlite3.connect(path)) as db:
        db.execute(f"CREATE TRIGGER fail_activity BEFORE {operation} ON activities BEGIN SELECT RAISE(ABORT,'simulated failure'); END")
    route='/profiles/1/activities/'+('new' if operation=='INSERT' else '1/edit' if operation=='UPDATE' else '1/delete')
    result=client.post(route,data={'confirm':'delete'} if operation=='DELETE' else fields(duration_minutes='60'))
    assert result.status_code==503 and b'could not be' in result.data
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT COUNT(*),SUM(duration_minutes),SUM(estimated_calories) FROM activities').fetchone()==(1,30,120)


def test_backup_restore_and_profile_delete_include_activity_logs(setup,tmp_path):
    path,app,client=setup
    client.post('/profiles/1/activities/new',data=fields())
    client.post('/profiles/2/activities/new',data=fields(notes='Other profile'))
    backup=tmp_path/'backup.db';backup_database(path,backup)
    confirmation=client.get('/profiles/1/delete')
    assert b'logged fitness activities' in confirmation.data
    client.post('/profiles/1/delete',data={'confirm':'delete'})
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT profile_id FROM activities').fetchall()==[(2,)]
    restore_database(backup,path)
    page=create_app(path).test_client().get('/profiles/1/activities')
    assert b'Walk outside' in page.data and b'120' in page.data
