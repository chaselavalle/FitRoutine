"""FitRoutine: server-rendered profile and weekly-plan workflows (UC-1 and UC-2)."""
from contextlib import contextmanager
from pathlib import Path
import argparse
import sqlite3
from datetime import date

from flask import Flask, Response, abort, redirect, render_template, request, url_for
from profiles import LEVELS, Profile
from schedule_entry import DAYS, ScheduleEntry
from workout import WORKOUTS, Workout
from recommendations import recommend_workouts
from activity import validate_activity, period_start, summarize_activities
from email_service import MailConfig, EmailDeliveryError, valid_email, build_schedule_message, send_message, start_weekly_worker, save_resend_config


def create_app(database_path=None, workout_catalog=None):
    app = Flask(__name__)
    app.config["DATABASE"] = str(database_path or Path(__file__).with_name("fitroutine.db"))
    app.jinja_env.policies['compiler.ascii_str'] = False

    @contextmanager
    def connect():
        db = sqlite3.connect(app.config["DATABASE"], timeout=2)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                yield db
        finally:
            db.close()

    with connect() as db:
        # Existing profile/entry IDs and data are retained when opening older versions.
        db.executescript("""
            CREATE TABLE IF NOT EXISTS profiles (
                id INTEGER PRIMARY KEY, display_name TEXT NOT NULL,
                fitness_level TEXT NOT NULL, fitness_goal TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL,
                day TEXT NOT NULL, workout_id INTEGER NOT NULL, difficulty TEXT NOT NULL,
                FOREIGN KEY (profile_id) REFERENCES profiles(id));
            CREATE INDEX IF NOT EXISTS entries_profile_id ON entries(profile_id);
            CREATE TABLE IF NOT EXISTS email_preferences (
                profile_id INTEGER PRIMARY KEY REFERENCES profiles(id) ON DELETE CASCADE,
                email TEXT NOT NULL, weekly_enabled INTEGER NOT NULL DEFAULT 0 CHECK(weekly_enabled IN (0,1)));
            CREATE TABLE IF NOT EXISTS email_deliveries (
                profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                week TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
                PRIMARY KEY(profile_id,week));
            CREATE TABLE IF NOT EXISTS workouts (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                category TEXT NOT NULL, description TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS activities (
                id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                workout_id INTEGER NOT NULL REFERENCES workouts(id), workout_name TEXT NOT NULL,
                performed_on TEXT NOT NULL, duration_minutes INTEGER NOT NULL CHECK(duration_minutes BETWEEN 1 AND 1440),
                estimated_calories INTEGER CHECK(estimated_calories BETWEEN 0 AND 20000),
                notes TEXT NOT NULL DEFAULT '');
            CREATE INDEX IF NOT EXISTS activities_profile_date ON activities(profile_id, performed_on);
            CREATE TABLE IF NOT EXISTS workout_difficulties (
                workout_id INTEGER NOT NULL REFERENCES workouts(id),
                difficulty TEXT NOT NULL,
                PRIMARY KEY (workout_id, difficulty));
        """)
        for workout in (WORKOUTS if workout_catalog is None else workout_catalog):
            db.execute("INSERT OR IGNORE INTO workouts VALUES (?, ?, ?, ?)",
                       (workout.workout_id, workout.name, workout.category, workout.description))
            db.executemany("INSERT OR IGNORE INTO workout_difficulties VALUES (?, ?)",
                           [(workout.workout_id, level) for level in workout.supported_difficulties])

    def catalog(db):
        supported = {}
        for row in db.execute("SELECT * FROM workout_difficulties"):
            supported.setdefault(row['workout_id'], []).append(row['difficulty'])
        return {row['id']: Workout(row['id'], row['name'],
                    [level for level in LEVELS if level in supported.get(row['id'], [])],
                    row['category'], row['description'])
                for row in db.execute("SELECT * FROM workouts ORDER BY id")}

    def find_profile(db, profile_id):
        profile = db.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        if profile is None:
            abort(404)
        return profile

    @app.before_request
    def reject_cross_site_writes():
        # Protect local data from form submissions on unrelated websites.
        if request.method == 'POST':
            origin = request.headers.get('Origin')
            if request.headers.get('Sec-Fetch-Site') == 'cross-site' or (
                    origin and origin.rstrip('/') != request.host_url.rstrip('/')):
                abort(403)

    @app.after_request
    def response_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'"
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(sqlite3.Error)
    def database_error(error):
        app.logger.error("Database operation failed: %s", error)
        return render_template('error.html', title='Data is temporarily unavailable',
                               detail='Your request could not be completed. Please try again.'), 503

    @app.errorhandler(404)
    def not_found(error):
        return render_template('error.html', title='Page not found',
                               detail='That profile or workout entry could not be found.'), 404

    @app.get("/")
    def index():
        with connect() as db:
            profiles = db.execute("SELECT p.*, COUNT(e.id) AS entry_count FROM profiles p LEFT JOIN entries e ON e.profile_id=p.id GROUP BY p.id ORDER BY p.id").fetchall()
        return render_template("index.html", profiles=profiles,
                               message=request.args.get("message", ""))

    @app.route("/profiles/<int:profile_id>/delete", methods=["GET", "POST"])
    def delete_profile(profile_id):
        with connect() as db:
            profile = find_profile(db, profile_id)
            entry_count = db.execute("SELECT COUNT(*) FROM entries WHERE profile_id=?",
                                     (profile_id,)).fetchone()[0]
            activity_count = db.execute('SELECT COUNT(*) FROM activities WHERE profile_id=?', (profile_id,)).fetchone()[0]
        error = ""
        status = 200
        if request.method == "POST":
            if request.form.get("confirm") != "delete":
                error = "Use the confirmation button below to delete this profile."
                status = 400
            else:
                try:
                    # Both removals commit together; any failure restores the entire plan.
                    with connect() as db:
                        find_profile(db, profile_id)
                        db.execute("DELETE FROM entries WHERE profile_id=?", (profile_id,))
                        db.execute("DELETE FROM profiles WHERE id=?", (profile_id,))
                except sqlite3.Error:
                    error = "Profile could not be deleted. Your profile and workouts have not changed. Try again."
                    status = 503
                else:
                    return redirect(url_for("index", message="Profile deleted."))
        return render_template("delete_profile.html", profile=profile,
                               entry_count=entry_count, activity_count=activity_count, error=error), status

    @app.route("/profiles/new", methods=["GET", "POST"])
    @app.route("/profiles/<int:profile_id>/edit", methods=["GET", "POST"])
    def edit_profile(profile_id=None):
        values = {"display_name": "", "fitness_level": "", "fitness_goal": ""}
        errors, save_error = {}, ""
        if profile_id is not None:
            with connect() as db:
                values = dict(find_profile(db, profile_id))
        if request.method == "POST":
            values = {key: request.form.get(key, "") for key in values if key != 'id'}
            # Only free-text fields are trimmed; level values must be exact lowercase (R2).
            for key in ('display_name', 'fitness_goal'):
                values[key] = values[key].strip()
            errors = Profile(values["display_name"], values["fitness_level"], values["fitness_goal"]).validate()
            if not errors:
                fields = (values["display_name"], values["fitness_level"], values["fitness_goal"])
                try:
                    with connect() as db:
                        if profile_id is None:
                            cursor = db.execute("INSERT INTO profiles (display_name, fitness_level, fitness_goal) VALUES (?, ?, ?)", fields)
                            saved_id = cursor.lastrowid
                        else:
                            db.execute("UPDATE profiles SET display_name=?, fitness_level=?, fitness_goal=? WHERE id=?", fields + (profile_id,))
                            saved_id = profile_id
                except sqlite3.Error:
                    save_error = "Profile could not be saved. Try again."
                else:
                    return redirect(url_for("plan", profile_id=saved_id, message="Profile saved."))
        return render_template("profile.html", values=values, errors=errors, levels=LEVELS,
                               profile_id=profile_id, save_error=save_error), (503 if save_error else 400 if errors else 200)

    @app.route('/profiles/<int:profile_id>/email', methods=['GET', 'POST'])
    def email_settings(profile_id):
        with connect() as db:
            profile = find_profile(db, profile_id)
            prefs = db.execute('SELECT * FROM email_preferences WHERE profile_id=?', (profile_id,)).fetchone()
            latest = db.execute('SELECT * FROM email_deliveries WHERE profile_id=? ORDER BY week DESC LIMIT 1', (profile_id,)).fetchone()
        values = dict(prefs) if prefs else {'email': '', 'weekly_enabled': 0}
        error, status = '', 200
        if request.method == 'POST':
            values = {'email': request.form.get('email', '').strip(), 'weekly_enabled': int(request.form.get('weekly_enabled') == 'on')}
            if values['email'] and not valid_email(values['email']):
                error, status = 'Enter one valid email address, such as name@example.com.', 400
            elif values['weekly_enabled'] and not values['email']:
                error, status = 'Enter an email address to enable weekly emails.', 400
            else:
                try:
                    with connect() as db:
                        db.execute('INSERT INTO email_preferences(profile_id,email,weekly_enabled) VALUES (?,?,?) ON CONFLICT(profile_id) DO UPDATE SET email=excluded.email,weekly_enabled=excluded.weekly_enabled',
                                   (profile_id, values['email'], values['weekly_enabled']))
                except sqlite3.Error:
                    error, status = 'Email settings could not be saved. Try again.', 503
                else:
                    return redirect(url_for('email_settings', profile_id=profile_id, message='Email settings saved.'))
        return render_template('email.html', profile=profile, values=values, error=error,
                               latest=latest, email_ready=MailConfig.load().ready, email_provider=MailConfig.load().provider,
                               message=request.args.get('message', '')), status

    @app.route('/profiles/<int:profile_id>/email/setup', methods=['GET', 'POST'])
    def email_setup(profile_id):
        with connect() as db:
            profile = find_profile(db, profile_id)
        config = MailConfig.load()
        sender = config.sender if config.provider == 'resend' and config.sender else 'onboarding@resend.dev'
        error, status = '', 200
        if request.method == 'POST':
            sender = request.form.get('sender', '').strip()
            # Blank keeps a saved Resend key. It is never put back in a form.
            key = request.form.get('api_key', '').strip() or (config.api_key if config.provider == 'resend' else '')
            try:
                save_resend_config(sender, key)
            except EmailDeliveryError as failure:
                error, status = str(failure), 400
            else:
                return redirect(url_for('email_settings', profile_id=profile_id, message='Email connection saved. Send a schedule to verify delivery.'))
        return render_template('email_setup.html', profile=profile, sender=sender,
                               has_key=config.provider == 'resend' and bool(config.api_key),
                               error=error), status

    @app.get('/profiles/<int:profile_id>/email/preview')
    def email_preview(profile_id):
        with connect() as db:
            find_profile(db, profile_id)
            prefs = db.execute('SELECT * FROM email_preferences WHERE profile_id=?', (profile_id,)).fetchone()
            recipient = prefs['email'] if prefs and valid_email(prefs['email']) else 'preview@example.com'
            config = MailConfig.load()
            message = build_schedule_message(db, profile_id, recipient, config.sender if config.ready else 'preview@fitroutine.example')
        return Response(message.as_bytes(), mimetype='message/rfc822',
                        headers={'Content-Disposition': 'attachment; filename="fitroutine-weekly-preview.eml"'})

    @app.post('/profiles/<int:profile_id>/email/send')
    def email_send(profile_id):
        with connect() as db:
            find_profile(db, profile_id)
            prefs = db.execute('SELECT * FROM email_preferences WHERE profile_id=?', (profile_id,)).fetchone()
            config = MailConfig.load()
            try:
                if prefs is None or not valid_email(prefs['email']):
                    raise EmailDeliveryError('Save a valid email address before sending.')
                message = build_schedule_message(db, profile_id, prefs['email'], config.sender if config.ready else 'preview@fitroutine.example')
                app.config.get('EMAIL_SENDER', send_message)(message, config)
            except EmailDeliveryError as error:
                return render_template('error.html', profile={'id': profile_id}, title='Email was not confirmed', detail=str(error)), 503
        return redirect(url_for('email_settings', profile_id=profile_id, message='Email service accepted your schedule. Check your inbox or spam folder.'))

    @app.get('/profiles/<int:profile_id>/activities')
    def activity_progress(profile_id):
        period = request.args.get('period', 'week')
        if period not in ('week', 'month', 'all'):
            abort(400)
        with connect() as db:
            profile = find_profile(db, profile_id)
            records = db.execute('SELECT * FROM activities WHERE profile_id=? AND performed_on>=? ORDER BY performed_on DESC,id DESC',
                                 (profile_id, period_start(period))).fetchall()
        return render_template('activities.html', profile=profile, records=records,
                               totals=summarize_activities(records), period=period,
                               message=request.args.get('message', ''))

    @app.route('/profiles/<int:profile_id>/activities/new', methods=['GET', 'POST'])
    @app.route('/profiles/<int:profile_id>/activities/<int:activity_id>/edit', methods=['GET', 'POST'])
    def edit_activity(profile_id, activity_id=None):
        values = {'workout_id': request.args.get('workout_id', ''), 'performed_on': date.today().isoformat(),
                  'duration_minutes': '', 'estimated_calories': '', 'notes': ''}
        with connect() as db:
            profile = find_profile(db, profile_id)
            workouts = catalog(db)
            if activity_id is not None:
                row = db.execute('SELECT * FROM activities WHERE id=? AND profile_id=?', (activity_id, profile_id)).fetchone()
                if row is None:
                    abort(404)
                values = {key: ('' if row[key] is None else str(row[key])) for key in values}
        errors, save_error = {}, ''
        if request.method == 'POST':
            values = {key: request.form.get(key, '') for key in values}
            cleaned, errors = validate_activity(values, workouts)
            if not errors:
                fields = (cleaned['workout_id'], workouts[cleaned['workout_id']].name, cleaned['performed_on'],
                          cleaned['duration_minutes'], cleaned['estimated_calories'], cleaned['notes'])
                try:
                    with connect() as db:
                        if activity_id is None:
                            db.execute('INSERT INTO activities(workout_id,workout_name,performed_on,duration_minutes,estimated_calories,notes,profile_id) VALUES (?,?,?,?,?,?,?)', fields + (profile_id,))
                        else:
                            db.execute('UPDATE activities SET workout_id=?,workout_name=?,performed_on=?,duration_minutes=?,estimated_calories=?,notes=? WHERE id=? AND profile_id=?', fields + (activity_id, profile_id))
                except sqlite3.Error:
                    save_error = 'Activity could not be saved. Your saved data has not changed. Try again.'
                else:
                    return redirect(url_for('activity_progress', profile_id=profile_id,
                                            period='all' if cleaned['performed_on'] < period_start('week') else 'week',
                                            message='Activity saved.'))
        return render_template('activity_form.html', profile=profile, values=values, workouts=workouts,
                               errors=errors, save_error=save_error, activity_id=activity_id,
                               today=date.today().isoformat()), (503 if save_error else 400 if errors else 200)

    @app.route('/profiles/<int:profile_id>/activities/<int:activity_id>/delete', methods=['GET', 'POST'])
    def delete_activity(profile_id, activity_id):
        with connect() as db:
            profile = find_profile(db, profile_id)
            record = db.execute('SELECT * FROM activities WHERE id=? AND profile_id=?', (activity_id, profile_id)).fetchone()
            if record is None:
                abort(404)
        error, status = '', 200
        if request.method == 'POST':
            if request.form.get('confirm') != 'delete':
                error, status = 'Use the confirmation button to delete this activity.', 400
            else:
                try:
                    with connect() as db:
                        db.execute('DELETE FROM activities WHERE id=? AND profile_id=?', (activity_id, profile_id))
                except sqlite3.Error:
                    error, status = 'Activity could not be deleted. Your saved data has not changed.', 503
                else:
                    return redirect(url_for('activity_progress', profile_id=profile_id, period='all', message='Activity deleted.'))
        return render_template('activity_delete.html', profile=profile, record=record, error=error), status

    @app.get("/profiles/<int:profile_id>/plan")
    def plan(profile_id):
        with connect() as db:
            profile = find_profile(db, profile_id)
            entries = db.execute("SELECT * FROM entries WHERE profile_id=? ORDER BY id", (profile_id,)).fetchall()
            workouts = catalog(db)
        counts = {category: sum(1 for e in entries if workouts[e['workout_id']].category == category)
                  for category in ('strength', 'cardio', 'mobility')}
        active_days = len({e['day'] for e in entries})
        recommendations, recommendation_summary = recommend_workouts(profile['fitness_goal'], profile['fitness_level'], workouts.values())
        return render_template("plan.html", profile=profile, entries=entries, workouts=workouts,
                               counts=counts, active_days=active_days, days=DAYS,
                               recommendations=recommendations, recommendation_summary=recommendation_summary,
                               message=request.args.get("message", ""))

    @app.get('/profiles/<int:profile_id>/workouts')
    def workout_list(profile_id):
        with connect() as db:
            profile = find_profile(db, profile_id)
            workouts = catalog(db)
        recommendations, recommendation_summary = recommend_workouts(profile['fitness_goal'], profile['fitness_level'], workouts.values())
        level = request.args.get('level', '')
        query = request.args.get('q', '').strip()
        matches = [w for w in workouts.values() if (not level or w.supports(level))
                   and query.casefold() in (w.name + ' ' + w.category).casefold()]
        return render_template('workouts.html', profile=profile, workouts=matches,
                               levels=LEVELS, selected_level=level, query=query,
                               recommendations=recommendations, recommendation_summary=recommendation_summary)

    @app.route("/profiles/<int:profile_id>/entries/new", methods=["GET", "POST"])
    @app.route("/profiles/<int:profile_id>/entries/<int:entry_id>/edit", methods=["GET", "POST"])
    def edit_entry(profile_id, entry_id=None):
        values = {"day": "", "workout_id": "", "difficulty": ""}
        errors, save_error = {}, ""
        with connect() as db:
            profile = find_profile(db, profile_id)
            workouts = catalog(db)
            if entry_id is not None:
                entry = db.execute("SELECT * FROM entries WHERE id=? AND profile_id=?", (entry_id, profile_id)).fetchone()
                if entry is None:
                    abort(404)
                values = dict(entry)
        if request.method == 'GET' and entry_id is None:
            for key in values:
                values[key] = request.args.get(key, '')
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
                try:
                    with connect() as db:
                        if entry_id is None:
                            db.execute("INSERT INTO entries (day, workout_id, difficulty, profile_id) VALUES (?, ?, ?, ?)", fields + (profile_id,))
                        else:
                            db.execute("UPDATE entries SET day=?, workout_id=?, difficulty=? WHERE id=? AND profile_id=?", fields + (entry_id, profile_id))
                except sqlite3.Error:
                    save_error = 'Schedule entry could not be saved. Try again.'
                else:
                    return redirect(url_for("plan", profile_id=profile_id, message="Schedule entry saved."))
        return render_template("entry.html", profile=profile, values=values, errors=errors,
                               days=DAYS, workouts=list(workouts.values()), levels=LEVELS,
                               entry_id=entry_id, save_error=save_error), (503 if save_error else 400 if errors else 200)

    @app.post("/profiles/<int:profile_id>/entries/<int:entry_id>/delete")
    def delete_entry(profile_id, entry_id):
        try:
            with connect() as db:
                find_profile(db, profile_id)
                result = db.execute("DELETE FROM entries WHERE id=? AND profile_id=?", (entry_id, profile_id))
                if result.rowcount == 0:
                    abort(404)
        except sqlite3.Error:
            return render_template('error.html', profile={'id': profile_id}, title='Entry could not be deleted',
                                   detail='Your saved schedule has not changed. Return to the plan and try again.'), 503
        return redirect(url_for("plan", profile_id=profile_id, message="Schedule entry deleted."))

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Run the local FitRoutine demonstration.')
    parser.add_argument('--port', type=int, default=5000)
    parser.add_argument('--database', default=None)
    parser.add_argument('--cert', help='TLS certificate PEM file for an HTTPS demo.')
    parser.add_argument('--key', help='TLS private key PEM file.')
    args = parser.parse_args()
    if bool(args.cert) != bool(args.key):
        parser.error('--cert and --key must be provided together')
    app = create_app(args.database)
    worker_stop = start_weekly_worker(app.config['DATABASE'])
    try:
        app.run(host="127.0.0.1", port=args.port,
                ssl_context=(args.cert, args.key) if args.cert else None)
    finally:
        worker_stop.set()
