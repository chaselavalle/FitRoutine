# FitRoutine

FitRoutine is a local web app for creating fitness profiles, browsing workouts, and managing a Monday–Sunday workout plan for each profile. It also stores completed fitness activities and shows activity counts, total minutes, and estimated calories burned.

Built with Python, Flask, Jinja, SQLite, and plain JavaScript and CSS.

## Starting on Windows

Python 3.11 or later is required. Extract the ZIP and open the folder that contains `app.py`. If you downloaded the full repository, open the `completed` folder.

Double-click **Run_FitRoutine.bat**, or open PowerShell in that folder and run:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Keep the terminal open and visit **http://127.0.0.1:5000** in your browser. To stop the app, press **Ctrl+C** in the terminal.

On future starts, you only need:

```powershell
.\.venv\Scripts\python.exe app.py
```

Local planning and activity tracking do not require a login account, an email connection, or an external database server. Internet access is needed to install the packages initially and to send emails. Email delivery is optional and requires a separate email-service connection.

## Starting on macOS or Linux

Open a terminal in the folder that contains `app.py` and run:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Visit **http://127.0.0.1:5000** and keep the terminal open. Stop the app with **Ctrl+C**. For future starts, only the last command is needed.


## Using the app

### Example profiles

The database supplied with the app ZIP contains two fictional profiles and example weekly plans. Create a new profile for your own data. These are local profiles, not login accounts.

If no database is included, the app creates a new one automatically when it starts.

### Profiles

Select an existing profile or create one using a display name, fitness level, and fitness goal. Choose **Save profile** to save changes. **Cancel** discards unsaved edits.

### Deleting a profile

Choose **Delete profile** on a profile card or while editing a profile. Review the profile name, number of scheduled workouts, and logged activity count. Confirm with **Delete profile and workouts**, or choose **Cancel** to keep the saved data.

Deleting a profile removes its weekly plan, activity logs, email preferences, and delivery history. Other profiles are unaffected. The confirmation page works without JavaScript.

### Weekly plan

View all seven days and add one or more workouts to each day. Choose **Edit or move** to change a scheduled workout, its difficulty, or its day.

**Delete** removes a saved schedule entry. When JavaScript is enabled, a confirmation prompt appears first. Deleting a scheduled entry keeps any separately logged completed activities.

### Workouts and suggestions

Browse the workout catalog, search by name or category, and filter by supported difficulty. Choose **Schedule workout**, complete the remaining fields, and save.

The app also suggests workouts based on the profile's saved fitness goal and level. Your profile level helps guide suggestions; you can still schedule any difficulty supported by the selected workout.

### Activity and progress

Open **Activity & progress** in the top navigation, then choose **Log activity**. You can also choose **Log activity** beside a workout in the weekly plan.

Record the workout, date performed, duration, optional estimated calories in kcal, and notes. Switch between **This week**, **This month**, and **All time** to view completed activity counts, total minutes, and calorie totals. Edit or delete records to correct mistakes.

Calorie estimates are entered by you, such as from a tracker or your own estimate. FitRoutine stores and totals those values. Blank calorie estimates stay unknown and are excluded from the calorie total; the page shows how many records include an estimate.

### Weekly schedule emails

Choose **Email schedule** from the weekly plan. You can download an email preview without connecting an email account. The preview does not send anything.

For real sending, choose **Connect email service** and follow the one-time Resend setup. Save a recipient, send the schedule now, or opt in to Monday **8:00 AM** weekly emails using the computer's local time.

Keep the computer and app running for automatic delivery. To stop future weekly emails, uncheck the option and save.

### Rings and weekly strip

The pink, purple, and teal rings show each category's share of **scheduled workouts**. The weekly strip marks days with at least one scheduled workout. Completed activity totals appear separately on **Activity & progress**.

### Validation and JavaScript

Profile, schedule, and activity data are validated on the server. Invalid submissions are rejected. These forms retain entered values after a failed save, and previously saved data stays unchanged. A success message appears only after the database commits.

Core workflows work without JavaScript. JavaScript adds supported-difficulty hints, confirmation prompts for deleting scheduled entries, and a browser warning when leaving a form with unsaved changes. Profile and activity deletion use separate confirmation pages.

## Where data is stored

`fitroutine.db`, beside `app.py`, stores profiles, workouts, supported difficulties, schedule entries, completed activity logs, email preferences, and weekly email delivery records.

Each profile's schedule entries make up its current recurring weekly plan. Multiple entries are allowed per day. Completed activities are stored separately and remain available after restarting the app.

The private email-service connection is stored separately in `email_config.json`, unless environment settings are used. Keep your database and private connection settings when upgrading. Do not upload private email settings or databases containing personal fitness data to GitHub.

## Running the tests

From the folder containing `app.py`, run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

On macOS or Linux, use:

```bash
.venv/bin/python -m pytest -q
```

Tests use temporary databases and isolated email settings, so you do not need to remove your saved email connection. Optional local TLS integration tests may skip if OpenSSL is unavailable.
