from contextlib import contextmanager
from pathlib import Path
import sqlite3

from flask import Flask, abort, redirect, render_template, request, url_for
from profiles import LEVELS, Profile
from schedule_entry import DAYS, ScheduleEntry
from workout import WORKOUTS


def create_app(database_path=None):
    app = Flask(__name__)
    app.config["DATABASE"] = str(database_path or Path(__file__).with_name("fitroutine.db"))
    workouts = {w.workout_id: w for w in WORKOUTS}

    @contextmanager
    def connect():
        db = sqlite3.connect(app.config["DATABASE"])
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            # commit successful writes, or roll back if an error occurs
            with db:
                yield db
        finally:
            # sqlite's own context manager does not close the connection
            db.close()

    with connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS profiles (
                id INTEGER PRIMARY KEY, display_name TEXT NOT NULL,
                fitness_level TEXT NOT NULL, fitness_goal TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL,
                day TEXT NOT NULL, workout_id INTEGER NOT NULL, difficulty TEXT NOT NULL,
                FOREIGN KEY (profile_id) REFERENCES profiles(id));
        """)

    def find_profile(db, profile_id):
        profile = db.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        if profile is None:
            abort(404)
        return profile

    @app.get("/")
    def index():
        with connect() as db:
            profiles = db.execute("SELECT * FROM profiles ORDER BY id").fetchall()
        return render_template("index.html", profiles=profiles)

    @app.route("/profiles/new", methods=["GET", "POST"])
    @app.route("/profiles/<int:profile_id>/edit", methods=["GET", "POST"])
    def edit_profile(profile_id=None):
        values = {"display_name": "", "fitness_level": "", "fitness_goal": ""}
        errors = {}
        if profile_id is not None:
            with connect() as db:
                values = dict(find_profile(db, profile_id))
        if request.method == "POST":
            values = {key: request.form.get(key, "").strip()
                      for key in ("display_name", "fitness_level", "fitness_goal")}
            errors = Profile(values["display_name"], values["fitness_level"], values["fitness_goal"]).validate()
            if not errors:
                fields = (values["display_name"], values["fitness_level"], values["fitness_goal"])
                with connect() as db:
                    if profile_id is None:
                        cursor = db.execute("INSERT INTO profiles (display_name, fitness_level, fitness_goal) VALUES (?, ?, ?)", fields)
                        profile_id = cursor.lastrowid
                    else:
                        db.execute("UPDATE profiles SET display_name=?, fitness_level=?, fitness_goal=? WHERE id=?", fields + (profile_id,))
                return redirect(url_for("plan", profile_id=profile_id, message="Profile saved."))
        return render_template("profile.html", values=values, errors=errors, levels=LEVELS,
                               profile_id=profile_id), (400 if errors else 200)

    @app.get("/profiles/<int:profile_id>/plan")
    def plan(profile_id):
        with connect() as db:
            profile = find_profile(db, profile_id)
            entries = db.execute("SELECT * FROM entries WHERE profile_id=? ORDER BY id", (profile_id,)).fetchall()
        return render_template("plan.html", profile=profile, entries=entries, workouts=workouts,
                               days=DAYS, message=request.args.get("message", ""))

    @app.route("/profiles/<int:profile_id>/entries/new", methods=["GET", "POST"])
    @app.route("/profiles/<int:profile_id>/entries/<int:entry_id>/edit", methods=["GET", "POST"])
    def edit_entry(profile_id, entry_id=None):
        values = {"day": "", "workout_id": "", "difficulty": ""}
        errors = {}
        with connect() as db:
            profile = find_profile(db, profile_id)
            if entry_id is not None:
                entry = db.execute("SELECT * FROM entries WHERE id=? AND profile_id=?", (entry_id, profile_id)).fetchone()
                if entry is None:
                    abort(404)
                values = dict(entry)
        if request.method == "POST":
            values = {key: request.form.get(key, "") for key in ("day", "workout_id", "difficulty")}
            try:
                workout_id = int(values["workout_id"])
            except ValueError:
                workout_id = None
            entry = ScheduleEntry(values["day"], workout_id, values["difficulty"])
            errors = entry.validate(workouts)
            if not errors:
                fields = (entry.day, entry.workout_id, entry.difficulty)
                with connect() as db:
                    if entry_id is None:
                        db.execute("INSERT INTO entries (day, workout_id, difficulty, profile_id) VALUES (?, ?, ?, ?)", fields + (profile_id,))
                    else:
                        db.execute("UPDATE entries SET day=?, workout_id=?, difficulty=? WHERE id=? AND profile_id=?", fields + (entry_id, profile_id))
                return redirect(url_for("plan", profile_id=profile_id, message="Schedule entry saved."))
        return render_template("entry.html", profile=profile, values=values, errors=errors,
                               days=DAYS, workouts=WORKOUTS, levels=LEVELS), (400 if errors else 200)

    @app.post("/profiles/<int:profile_id>/entries/<int:entry_id>/delete")
    def delete_entry(profile_id, entry_id):
        with connect() as db:
            find_profile(db, profile_id)
            result = db.execute("DELETE FROM entries WHERE id=? AND profile_id=?", (entry_id, profile_id))
            if result.rowcount == 0:
                abort(404)
        return redirect(url_for("plan", profile_id=profile_id, message="Schedule entry deleted."))

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000)
