from contextlib import closing
import sqlite3
from app import create_app


def test_profile_and_schedule_changes_persist_after_restart(tmp_path):
    # arrange
    path = tmp_path / "test.db"
    client = create_app(path).test_client()
    # act
    response = client.post("/profiles/new", data={"display_name": "Chase", "fitness_level": "beginner", "fitness_goal": "Get stronger"}, follow_redirects=True)
    # assert
    assert response.status_code == 200
    assert b"Profile saved." in response.data
    # act
    response = client.post("/profiles/1/entries/new", data={"day": "Monday", "workout_id": "2", "difficulty": "beginner"}, follow_redirects=True)
    # assert
    assert b"Schedule entry saved." in response.data
    # act
    response = client.post("/profiles/1/entries/1/edit", data={"day": "Sunday", "workout_id": "3", "difficulty": "advanced"}, follow_redirects=True)
    restarted = create_app(path).test_client()
    page = restarted.get("/profiles/1/plan")
    # assert
    assert response.status_code == 200
    assert b"Interval running" in page.data
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT day, workout_id, difficulty FROM entries").fetchone() == ("Sunday", 3, "advanced")
    # act
    response = restarted.post("/profiles/1/entries/1/delete", follow_redirects=True)
    # assert
    assert b"Schedule entry deleted." in response.data
    assert b"Interval running</strong>" not in create_app(path).test_client().get("/profiles/1/plan").data


def test_invalid_updates_leave_saved_data_unchanged(tmp_path):
    # arrange
    app = create_app(tmp_path / "test.db")
    client = app.test_client()
    client.post("/profiles/new", data={"display_name": "Chase", "fitness_level": "beginner", "fitness_goal": "Fitness"})
    client.post("/profiles/1/entries/new", data={"day": "Monday", "workout_id": "1", "difficulty": "beginner"})
    # act
    profile = client.post("/profiles/1/edit", data={"display_name": " ", "fitness_level": "expert", "fitness_goal": ""})
    entry = client.post("/profiles/1/entries/1/edit", data={"day": "Funday", "workout_id": "1", "difficulty": "advanced"})
    # assert
    assert profile.status_code == 400
    assert b"Display name is required." in profile.data
    assert b"Fitness goal is required." in profile.data
    assert b"Choose beginner, intermediate, or advanced." in profile.data
    assert entry.status_code == 400
    assert b"Choose Monday through Sunday." in entry.data
    assert b"supported by this workout" in entry.data
    with closing(sqlite3.connect(app.config["DATABASE"])) as db:
        assert db.execute("SELECT display_name, fitness_level, fitness_goal FROM profiles").fetchone() == ("Chase", "beginner", "Fitness")
        assert db.execute("SELECT day, difficulty FROM entries").fetchone() == ("Monday", "beginner")


def test_entries_stay_with_the_selected_profile(tmp_path):
    # arrange
    client = create_app(tmp_path / "test.db").test_client()
    for name in ["Chase", "John"]:
        client.post("/profiles/new", data={"display_name": name, "fitness_level": "beginner", "fitness_goal": "Fitness"})
    client.post("/profiles/1/entries/new", data={"day": "Monday", "workout_id": "1", "difficulty": "beginner"})
    # act
    edit = client.get("/profiles/2/entries/1/edit")
    delete = client.post("/profiles/2/entries/1/delete")
    # assert
    assert edit.status_code == 404
    assert delete.status_code == 404
    assert b"Walking</strong>" not in client.get("/profiles/2/plan").data
    assert b"Walking</strong>" in client.get("/profiles/1/plan").data


def test_cancel_links_and_valid_profile_edit(tmp_path):
    # arrange
    client = create_app(tmp_path / "test.db").test_client()
    client.post("/profiles/new", data={"display_name": "Chase", "fitness_level": "beginner", "fitness_goal": "Fitness"})
    # act
    form = client.get("/profiles/1/edit")
    entry_form = client.get("/profiles/1/entries/new")
    response = client.post("/profiles/1/edit", data={"display_name": "Chase L", "fitness_level": "advanced", "fitness_goal": "Strength"}, follow_redirects=True)
    # assert
    assert b"Cancel" in form.data
    assert b"Cancel" in entry_form.data
    assert b"Chase L" in response.data
    assert b"Strength" in response.data
    assert b"Chase L" in client.get("/").data
