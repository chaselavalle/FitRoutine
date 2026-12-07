"""REQ-11: weekly schedule emails, opt-in delivery and durable weekly claims."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from pathlib import Path
import hashlib
import http.client
from http.client import HTTPSConnection
import json
import os
import re
import smtplib
import sqlite3
import ssl
import tempfile
import threading

from schedule_entry import DAYS


class EmailDeliveryError(Exception):
    """Safe, user-facing delivery failure; never include server secrets."""


def valid_email(value):
    # One ASCII mailbox, without display names, whitespace or header injection.
    if not isinstance(value, str) or len(value) > 254 or not value.isascii():
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+", value))


@dataclass(frozen=True)
class MailConfig:
    host: str = ''
    port: int = 587
    sender: str = ''
    username: str = ''
    password: str = ''
    security: str = 'starttls'
    provider: str = 'smtp'
    api_key: str = ''

    @classmethod
    def load(cls):
        file = config_path()
        try:
            values = json.loads(file.read_text()) if file.is_file() else {}
            api_key = os.environ.get('FITROUTINE_RESEND_API_KEY', values.get('api_key', ''))
            legacy_host = os.environ.get('FITROUTINE_SMTP_HOST', values.get('host', ''))
            provider = 'resend' if os.environ.get('FITROUTINE_RESEND_API_KEY') else values.get('provider', 'smtp' if legacy_host else 'resend')
            if provider == 'resend':
                return cls(sender=os.environ.get('FITROUTINE_EMAIL_FROM', values.get('sender', 'onboarding@resend.dev')),
                           provider='resend', api_key=api_key)
            read = lambda key, default='': os.environ.get('FITROUTINE_SMTP_' + key.upper(), values.get(key, default))
            return cls(str(read('host')), int(read('port', 587)), str(read('sender')),
                       str(read('username')), str(read('password')), str(read('security', 'starttls')), provider=provider)
        except (ValueError, TypeError, OSError, AttributeError):
            return cls(provider='resend')

    @property
    def ready(self):
        if self.provider == 'resend':
            return bool(valid_email(self.sender) and valid_api_key(self.api_key))
        return bool(self.provider == 'smtp' and self.host.strip() and valid_email(self.sender) and 1 <= self.port <= 65535
                    and self.security in ('starttls', 'ssl') and bool(self.username) == bool(self.password))


def config_path():
    return Path(os.environ.get('FITROUTINE_MAIL_CONFIG_FILE') or Path(__file__).with_name('email_config.json'))


def valid_api_key(value):
    return isinstance(value, str) and bool(re.fullmatch(r're_[A-Za-z0-9_-]{5,250}', value))


def save_resend_config(sender, api_key):
    """Atomically save private server settings; never return a key to the browser."""
    if 'FITROUTINE_RESEND_API_KEY' in os.environ or 'FITROUTINE_EMAIL_FROM' in os.environ:
        raise EmailDeliveryError('Email is managed by environment settings. Update those settings on this computer instead.')
    if not valid_email(sender) or not valid_api_key(api_key):
        raise EmailDeliveryError('Enter a valid sender address and a Resend API key starting with re_.')
    destination = config_path()
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=destination.parent,
                                         prefix='.fitroutine-mail-', delete=False) as file:
            temp_path = Path(file.name)
            os.chmod(temp_path, 0o600)
            json.dump({'provider':'resend','sender':sender,'api_key':api_key},file)
        os.replace(temp_path,destination)
    except OSError as error:
        raise EmailDeliveryError('Email connection could not be saved. Check that the app folder is writable and try again.') from error
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def send_resend_message(message, config):
    payload = json.dumps({'from':str(message['From']), 'to':[str(message['To'])],
                          'subject':str(message['Subject']), 'text':message.get_content()}).encode('utf-8')
    headers = {'Authorization':'Bearer ' + config.api_key, 'Content-Type':'application/json',
               'User-Agent':'FitRoutine/1.0',
               'Idempotency-Key':hashlib.sha256(str(message['Message-ID']).encode()).hexdigest()}
    connection = HTTPSConnection('api.resend.com', timeout=15, context=ssl.create_default_context())
    try:
        connection.request('POST','/emails',body=payload,headers=headers)
        response = connection.getresponse()
        body = response.read(65537)
        if response.status in (401,403):
            raise EmailDeliveryError('Resend could not authorize this send. Check your API key and verified sender. The test sender can only email your Resend account address.')
        if response.status == 429:
            raise EmailDeliveryError('The email service limit was reached. Try again later and check your Resend account limits.')
        if response.status not in (200,201):
            raise EmailDeliveryError('The email service did not confirm sending. Check your Resend dashboard and inbox before retrying.')
        if len(body) > 65536:
            raise EmailDeliveryError('The email service returned an unexpected response. Check your dashboard before retrying.')
        data = json.loads(body)
        if not isinstance(data,dict) or not isinstance(data.get('id'),str) or not data['id'].strip():
            raise EmailDeliveryError('The email service did not return a message ID. Check your dashboard before retrying.')
        return data['id']
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise EmailDeliveryError('Email could not be confirmed. Check your internet connection, Resend dashboard, and inbox before retrying.') from error
    finally:
        connection.close()


def week_start(now=None):
    today = (now or datetime.now().astimezone()).date()
    return today - timedelta(days=today.weekday())


def build_schedule_message(db, profile_id, recipient, sender, now=None):
    if not valid_email(recipient) or not valid_email(sender):
        raise EmailDeliveryError('Save a valid email address before sending.')
    profile = db.execute('SELECT * FROM profiles WHERE id=?', (profile_id,)).fetchone()
    if profile is None:
        raise EmailDeliveryError('That profile no longer exists.')
    now = now or datetime.now().astimezone()
    monday = week_start(now)
    rows = db.execute('SELECT e.day, e.difficulty, w.name FROM entries e JOIN workouts w ON w.id=e.workout_id WHERE e.profile_id=? ORDER BY e.id', (profile_id,)).fetchall()
    lines = [f"Hi {profile['display_name']},", '', f'Your FitRoutine schedule for the week of {monday.isoformat()}.',
             f"Goal: {profile['fitness_goal']}", f"Fitness level: {profile['fitness_level']}", '']
    for day in DAYS:
        lines.append(day)
        entries = [row for row in rows if row['day'] == day]
        lines.extend([f"  - {row['name']} ({row['difficulty']})" for row in entries] or ['  No workouts scheduled.'])
        lines.append('')
    lines += ['This is a snapshot of your saved recurring weekly plan at send time.',
              'To change your schedule or stop weekly emails, open FitRoutine and choose Email schedule on your weekly plan.']
    message = EmailMessage()
    message['Subject'] = f'FitRoutine: your weekly workout schedule ({monday.isoformat()})'
    message['From'], message['To'] = sender, recipient
    message['Date'], message['Message-ID'] = format_datetime(now), make_msgid(domain='fitroutine.local')
    message.set_content('\n'.join(lines))
    return message


def send_message(message, config):
    if not config.ready:
        raise EmailDeliveryError('Email sending is not configured. Choose Connect email service to finish one-time setup; preview is still available.')
    if config.provider == 'resend':
        return send_resend_message(message, config)
    context = ssl.create_default_context()
    try:
        if config.security == 'ssl':
            connection = smtplib.SMTP_SSL(config.host, config.port, timeout=15, context=context)
        else:
            connection = smtplib.SMTP(config.host, config.port, timeout=15)
        with connection as smtp:
            smtp.ehlo()
            if config.security == 'starttls':
                smtp.starttls(context=context)
                smtp.ehlo()
            if config.username:
                smtp.login(config.username, config.password)
            refused = smtp.send_message(message)
            if refused:
                raise EmailDeliveryError('The mail server refused the recipient. Check the saved address and server settings.')
    except (smtplib.SMTPException, OSError, ValueError) as error:
        raise EmailDeliveryError('Email could not be confirmed. Check SMTP settings and your inbox before retrying.') from error


def send_weekly_due(database, config=None, now=None, sender=send_message):
    """One attempt per profile/week from Monday 08:00, with current-week catch-up.

    Claim commits before contacting the email service, preventing simultaneous workers from duplicating
    automatic sends. Failed/interrupted claims require a manual retry. Service
    acceptance cannot prove final inbox delivery.
    """
    config = config or MailConfig.load()
    if not config.ready:
        return 0
    now = now or datetime.now().astimezone()
    if now.weekday() == 0 and now.hour < 8:
        return 0
    week = week_start(now).isoformat()
    count = 0
    with closing(sqlite3.connect(database, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        profiles = db.execute('SELECT profile_id FROM email_preferences WHERE weekly_enabled=1').fetchall()
        for profile in profiles:
            profile_id = profile['profile_id']
            with db:
                # Recheck opt-in atomically while claiming this week's job.
                claimed = db.execute("INSERT OR IGNORE INTO email_deliveries(profile_id,week,status,updated_at) SELECT profile_id,?,'pending',? FROM email_preferences WHERE profile_id=? AND weekly_enabled=1",
                                     (week, now.isoformat(), profile_id)).rowcount
            if not claimed:
                continue
            try:
                prefs = db.execute('SELECT * FROM email_preferences WHERE profile_id=? AND weekly_enabled=1', (profile_id,)).fetchone()
                if prefs is None:
                    status, detail = 'skipped', 'Weekly emails were disabled before sending.'
                else:
                    message = build_schedule_message(db, profile_id, prefs['email'], config.sender, now)
                    sender(message, config)
                    count += 1
                    status, detail = 'accepted', 'Email service accepted the message. Inbox delivery is not guaranteed.'
            except EmailDeliveryError as error:
                status, detail = 'failed', str(error)
            with db:
                db.execute('UPDATE email_deliveries SET status=?,detail=?,updated_at=? WHERE profile_id=? AND week=?',
                           (status, detail, now.isoformat(), profile_id, week))
    return count


def start_weekly_worker(database):
    stop = threading.Event()
    def work():
        while not stop.is_set():
            try:
                send_weekly_due(database)
            except (sqlite3.Error, OSError):
                pass  # Retry the scheduler on next tick, without crashing the app.
            stop.wait(60)
    thread = threading.Thread(target=work, name='fitroutine-weekly-email', daemon=True)
    thread.start()
    return stop


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Send due opt-in weekly schedules once. Uses local computer time.')
    parser.add_argument('--database', default=str(Path(__file__).with_name('fitroutine.db')))
    args = parser.parse_args()
    # Initialize/migrate schema without starting a web server.
    from app import create_app
    create_app(args.database)
    print('Messages accepted by email service:', send_weekly_due(args.database))
