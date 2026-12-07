"""Local data maintenance for FitRoutine (NFR-4). Stop the app before restore."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

DEFAULT_DATABASE = Path(__file__).with_name('fitroutine.db')


def validate_database(path):
    if not Path(path).is_file():
        raise ValueError('Database file does not exist.')
    # Read-only: never create a missing source or modify a backup during checks.
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Database integrity check failed.')
        if db.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('Database contains broken profile or workout references.')
        for table, columns in [('profiles', {'id', 'display_name', 'fitness_level', 'fitness_goal'}),
                               ('entries', {'id', 'profile_id', 'day', 'workout_id', 'difficulty'})]:
            actual = {row[1] for row in db.execute(f'PRAGMA table_info({table})')}
            if not columns.issubset(actual):
                raise ValueError('This file is not a FitRoutine database.')


def backup_database(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination or destination.exists():
        raise ValueError('Choose a new backup filename; existing files are never overwritten.')
    validate_database(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as src:
            with closing(sqlite3.connect(destination)) as dest:
                src.backup(dest)
        validate_database(destination)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return destination


def restore_database(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination:
        raise ValueError('Backup and destination must be different files.')
    validate_database(source)
    safeguard = None
    if destination.exists():
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        safeguard = destination.with_name(destination.name + '.before-restore-' + stamp + '.db')
        backup_database(destination, safeguard)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as src:
        with closing(sqlite3.connect(destination)) as dest:
            src.backup(dest)
    validate_database(destination)
    return safeguard


def seed_demo(database):
    from app import create_app
    create_app(database)
    with closing(sqlite3.connect(database)) as db:
        with db:
            if db.execute('SELECT COUNT(*) FROM profiles').fetchone()[0]:
                raise ValueError('Demo setup requires an empty database. Existing profiles were left unchanged.')
            for name, level, goal, entries in [
                ('Alex Morgan', 'beginner', 'Build strength and stay consistent.',
                 [('Monday', 2, 'beginner'), ('Tuesday', 1, 'beginner'),
                  ('Thursday', 4, 'beginner'), ('Friday', 6, 'beginner'), ('Saturday', 5, 'beginner')]),
                ('Jordan Taylor', 'intermediate', 'Make more time for movement.',
                 [('Monday', 3, 'intermediate'), ('Wednesday', 9, 'intermediate'), ('Sunday', 7, 'intermediate')])]:
                cursor = db.execute('INSERT INTO profiles (display_name, fitness_level, fitness_goal) VALUES (?, ?, ?)', (name, level, goal))
                db.executemany('INSERT INTO entries (profile_id, day, workout_id, difficulty) VALUES (?, ?, ?, ?)',
                               [(cursor.lastrowid, *entry) for entry in entries])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=DEFAULT_DATABASE)
    sub = parser.add_subparsers(dest='command', required=True)
    backup = sub.add_parser('backup', help='Create a verified new SQLite backup.')
    backup.add_argument('file', type=Path)
    restore = sub.add_parser('restore', help='Stop the app before restoring data.')
    restore.add_argument('file', type=Path)
    restore.add_argument('--replace', action='store_true', help='Confirm replacement of the current database.')
    sub.add_parser('seed-demo', help='Create fictional profiles, only if no profiles exist.')
    args = parser.parse_args()
    try:
        if args.command == 'backup':
            print('Backup verified:', backup_database(args.database, args.file))
        elif args.command == 'restore':
            if not args.replace:
                parser.error('Stop FitRoutine, then add --replace to confirm restoring the saved backup.')
            safeguard = restore_database(args.file, args.database)
            print('Restore verified. Restart FitRoutine to view the restored data.')
            if safeguard:
                print('Previous database preserved:', safeguard)
        else:
            seed_demo(args.database)
            print('Two fictional sample profiles and their weekly plans are ready.')
    except (ValueError, sqlite3.Error, OSError) as error:
        parser.exit(1, f'Could not complete operation: {error}\n')


if __name__ == '__main__':
    main()
