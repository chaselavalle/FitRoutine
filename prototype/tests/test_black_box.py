"""Black-box checks through Flask's HTTP interface; TC-10 restarts a server process."""
from http.client import HTTPException
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode

import pytest
from app import create_app

RESULTS = []


@pytest.fixture
def client(tmp_path):
    return create_app(tmp_path / "black_box.db").test_client()


def profile(client, name="Chase"):
    return client.post("/profiles/new", data={"display_name": name,
                       "fitness_level": "beginner", "fitness_goal": "Fitness"})


def record(tc, actual):
    RESULTS.append({"tc_id": tc, "actual": actual, "result": "Pass"})


def test_TC01_empty_name_rejected(client):
    response = profile(client, "")
    assert response.status_code == 400
    assert b"Display name is required." in response.data
    assert b"No profiles yet." in client.get("/").data
    record("TC-01", "HTTP 400; display-name error; no profile created.")


def test_TC02_one_character_name_saved(client):
    response = profile(client, "C")
    assert response.status_code == 302
    assert b"C's weekly plan" in client.get("/profiles/1/plan").data
    record("TC-02", "HTTP 302; profile C saved and reopened.")


def test_TC03_whitespace_name_rejected(client):
    response = profile(client, " ")
    assert response.status_code == 400
    assert b"Display name is required." in response.data
    assert b"No profiles yet." in client.get("/").data
    record("TC-03", "HTTP 400; whitespace-only name rejected; no profile created.")


def test_TC04_missing_fields_identified(client):
    form = client.get("/profiles/new").data
    for field in [b'Display name *', b'Fitness level *', b'Fitness goal *']:
        assert field in form
    response = client.post("/profiles/new", data={})
    assert response.status_code == 400
    for error in [b"Display name is required.", b"Fitness level is required.", b"Fitness goal is required."]:
        assert error in response.data
    assert b"No profiles yet." in client.get("/").data
    record("TC-04", "All three required labels marked; HTTP 400; all three field errors; no profile created.")


def test_TC05_profile_edit_reopens(client):
    profile(client)
    response = client.post("/profiles/1/edit", data={"display_name": "Chase L",
        "fitness_level": "advanced", "fitness_goal": "Build strength"}, follow_redirects=True)
    form = client.get("/profiles/1/edit").data
    assert b"Profile saved." in response.data
    assert b'value="Chase L"' in form
    assert b'value="advanced" selected' in form
    assert b'value="Build strength"' in form
    record("TC-05", "Save confirmation; reopened form contains Chase L, advanced, Build strength.")


def test_TC06_valid_entry_saved(client):
    profile(client)
    response = client.post("/profiles/1/entries/new", data={"day": "Monday",
        "workout_id": "1", "difficulty": "beginner"}, follow_redirects=True)
    assert b"Schedule entry saved." in response.data
    form = client.get("/profiles/1/entries/1/edit").data
    assert b'<option selected>Monday</option>' in form
    assert b'value="1" selected' in form
    assert b'value="beginner" selected' in form
    record("TC-06", "Save confirmation; reopened entry contains Monday, Walking, beginner.")


def test_TC07_invalid_day_rejected(client):
    profile(client)
    response = client.post("/profiles/1/entries/new", data={"day": "Funday",
        "workout_id": "1", "difficulty": "beginner"})
    assert response.status_code == 400
    assert b"Choose Monday through Sunday." in response.data
    assert b"Walking</strong>" not in client.get("/profiles/1/plan").data
    record("TC-07", "HTTP 400; day error; no schedule entry created.")


def test_TC08_unavailable_workout_rejected(client):
    profile(client)
    response = client.post("/profiles/1/entries/new", data={"day": "Monday",
        "workout_id": "999", "difficulty": "beginner"})
    assert response.status_code == 400
    assert b"Choose an available workout." in response.data
    assert b"/entries/1/edit" not in client.get("/profiles/1/plan").data
    record("TC-08", "HTTP 400; workout error; no schedule entry created.")


def test_TC09_unsupported_difficulty_rejected(client):
    profile(client)
    response = client.post("/profiles/1/entries/new", data={"day": "Monday",
        "workout_id": "1", "difficulty": "advanced"})
    assert response.status_code == 400
    assert b"Choose a difficulty supported by this workout." in response.data
    assert b"Walking</strong>" not in client.get("/profiles/1/plan").data
    record("TC-09", "HTTP 400; difficulty error; no schedule entry created.")


def test_TC10_saved_changes_survive_process_restart(tmp_path):
    # use an actual subprocess so this checks a server shutdown and restart
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    database = str(tmp_path / "restart.db")
    code = "from app import create_app; import sys; create_app(sys.argv[1]).run(host='127.0.0.1', port=int(sys.argv[2]))"

    def start():
        # keep server errors available if startup fails
        log_path = tmp_path / "server.log"
        with log_path.open("a", encoding="utf-8") as log:
            process = subprocess.Popen([sys.executable, "-c", code, database, str(port)],
                cwd=Path(__file__).resolve().parents[1], stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("Test server stopped before startup:\n" +
                                       log_path.read_text(encoding="utf-8", errors="replace"))
                try:
                    with urlopen(base_url, timeout=1) as response:
                        assert response.status == 200
                        assert b"FitRoutine" in response.read()
                    return process
                except HTTPError:
                    # an actual HTTP error should still fail the test
                    raise
                except (OSError, HTTPException):
                    # startup can briefly refuse or reset a connection on windows
                    time.sleep(0.05)
            raise RuntimeError("Test server did not become ready:\n" +
                               log_path.read_text(encoding="utf-8", errors="replace"))
        except BaseException:
            process.terminate()
            process.wait(timeout=5)
            raise

    def post(path, values):
        request = Request(base_url + path, data=urlencode(values).encode(), method="POST")
        with urlopen(request, timeout=5) as response:
            return response.read()

    process = start()
    try:
        post("/profiles/new", {"display_name": "Chase", "fitness_level": "beginner", "fitness_goal": "Fitness"})
        post("/profiles/1/edit", {"display_name": "Chase L", "fitness_level": "advanced", "fitness_goal": "Strength"})
        post("/profiles/1/entries/new", {"day": "Monday", "workout_id": "1", "difficulty": "beginner"})
        post("/profiles/1/entries/1/edit", {"day": "Sunday", "workout_id": "3", "difficulty": "advanced"})
        post("/profiles/1/entries/new", {"day": "Tuesday", "workout_id": "2", "difficulty": "beginner"})
        post("/profiles/1/entries/2/delete", {})
    finally:
        process.terminate(); process.wait(timeout=5)
    process = start()
    try:
        with urlopen(base_url + "/profiles/1/edit", timeout=5) as response:
            form = response.read()
        assert b'value="Chase L"' in form
        assert b'value="advanced" selected' in form
        assert b'value="Strength"' in form
        with urlopen(base_url + "/profiles/1/entries/1/edit", timeout=5) as response:
            form = response.read()
        assert b'<option selected>Sunday</option>' in form
        assert b'value="3" selected' in form
        assert b'value="advanced" selected' in form
        with urlopen(base_url + "/profiles/1/plan", timeout=5) as response:
            plan = response.read()
        assert b"Interval running</strong>" in plan
        assert b"Strength training</strong>" not in plan
        assert b"/entries/2/edit" not in plan
    finally:
        process.terminate(); process.wait(timeout=5)
    record("TC-10", "After server process restart: profile edits and Sunday/Interval running/advanced retained; deleted second entry absent.")


def teardown_module():
    # store actual observations only for assertions that passed
    destination = os.environ.get("FITROUTINE_RESULTS_FILE")
    if destination:
        Path(destination).write_text(json.dumps(RESULTS, indent=2), encoding="utf-8")
