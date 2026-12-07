"""REQ-11: preferences, message contents, SMTP transport, weekly deduplication."""
from contextlib import closing
from datetime import datetime
from email import policy
from email.parser import BytesParser
import json
import smtplib
import sqlite3
from unittest.mock import MagicMock
import pytest
from app import create_app
import email_service as mail


@pytest.fixture
def setup(tmp_path):
    path = tmp_path / 'email.db'
    app = create_app(path)
    client = app.test_client()
    for name in ['Chase', 'John']:
        client.post('/profiles/new', data={'display_name':name,'fitness_level':'beginner','fitness_goal':'Build muscle'})
    for day, workout in [('Sunday','7'),('Monday','1'),('Monday','2')]:
        client.post('/profiles/1/entries/new', data={'day':day,'workout_id':workout,'difficulty':'beginner'})
    return path, app, client


@pytest.mark.parametrize('address', ['a@example.com','chase+fitness@example.co.uk'])
def test_email_accepts_one_mailbox(address):
    assert mail.valid_email(address)


@pytest.mark.parametrize('address', ['','a@','a@example','a..b@example.com','a@example.com\r\nBcc: victim@example.com','a@example.com,b@example.com','Name <a@example.com>'])
def test_invalid_recipient_is_rejected(address):
    assert not mail.valid_email(address)


def test_preferences_validation_opt_in_and_isolation(setup):
    path, app, client = setup
    assert b'Email setup needed' in client.get('/profiles/1/email').data
    assert client.post('/profiles/1/email',data={'email':'bad','weekly_enabled':'on'}).status_code == 400
    assert client.post('/profiles/1/email',data={'email':'','weekly_enabled':'on'}).status_code == 400
    assert client.post('/profiles/1/email',data={'email':'chase@example.com','weekly_enabled':'on'}).status_code == 302
    assert b'chase@example.com' in create_app(path).test_client().get('/profiles/1/email').data
    assert b'chase@example.com' not in client.get('/profiles/2/email').data
    assert client.post('/profiles/1/email',data={'email':'chase@example.com'}).status_code == 302
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT weekly_enabled FROM email_preferences').fetchone()[0] == 0
    assert client.get('/profiles/999/email').status_code == 404
    assert client.post('/profiles/1/email',data={'email':'a@example.com'},headers={'Origin':'https://unrelated.example'}).status_code == 403


def test_preview_includes_all_days_multiple_entries_and_only_selected_profile(setup):
    path, app, client = setup
    response = client.get('/profiles/1/email/preview')
    assert response.status_code == 200
    assert 'attachment' in response.headers['Content-Disposition']
    message = BytesParser(policy=policy.default).parsebytes(response.data)
    body = message.get_content()
    assert 'Chase' in body and 'John' not in body
    assert body.index('Monday\n') < body.index('Sunday\n')
    assert 'Walking (beginner)' in body and 'Strength training (beginner)' in body
    assert 'Tuesday\n  No workouts scheduled.' in body
    empty = BytesParser(policy=policy.default).parsebytes(client.get('/profiles/2/email/preview').data).get_content()
    assert empty.count('No workouts scheduled.') == 7
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT COUNT(*) FROM email_deliveries').fetchone()[0] == 0


def test_unconfigured_send_never_claims_success(setup,monkeypatch):
    path, app, client = setup
    monkeypatch.setattr(mail.MailConfig,'load',classmethod(lambda cls: mail.MailConfig()))
    assert client.post('/profiles/1/email/send').status_code == 503
    client.post('/profiles/1/email',data={'email':'a@example.com'})
    response = client.post('/profiles/1/email/send')
    assert response.status_code == 503
    assert b'not configured' in response.data and b'Email service accepted' not in response.data
    assert mail.send_weekly_due(path,mail.MailConfig()) == 0


def test_manual_send_uses_latest_saved_data_and_handles_failure(setup):
    path, app, client = setup
    client.post('/profiles/1/email',data={'email':'a@example.com'})
    messages = []
    app.config['EMAIL_SENDER'] = lambda message, config: messages.append(message)
    response = client.post('/profiles/1/email/send',follow_redirects=True)
    assert b'Email service accepted' in response.data
    assert messages[0]['To'] == 'a@example.com'
    assert 'Walking' in messages[0].get_content()
    def fail(message,config):
        raise mail.EmailDeliveryError('Email could not be confirmed.')
    app.config['EMAIL_SENDER'] = fail
    assert client.post('/profiles/1/email/send').status_code == 503
    assert client.get('/profiles/1/email/send').status_code == 405


@pytest.mark.parametrize('security',['starttls','ssl'])
def test_tls_and_authenticated_smtp(monkeypatch,security):
    config = mail.MailConfig('smtp.example.com',587,'sender@example.com','user','secret',security)
    factory = MagicMock()
    session = factory.return_value.__enter__.return_value
    session.send_message.return_value = {}
    monkeypatch.setattr(mail.smtplib,'SMTP_SSL' if security=='ssl' else 'SMTP',factory)
    mail.send_message('message',config)
    session.login.assert_called_once_with('user','secret')
    session.send_message.assert_called_once_with('message')
    if security == 'starttls':
        session.starttls.assert_called_once()
        assert session.method_calls.index(('starttls',(),{'context':session.starttls.call_args.kwargs['context']})) < session.method_calls.index(('login',('user','secret'),{}))
    else:
        assert 'context' in factory.call_args.kwargs


def test_smtp_failure_is_safe_and_does_not_expose_credentials(monkeypatch):
    config = mail.MailConfig('smtp.example.com',587,'sender@example.com','user','SUPERSECRET')
    monkeypatch.setattr(mail.smtplib,'SMTP',MagicMock(side_effect=smtplib.SMTPException('SUPERSECRET')))
    with pytest.raises(mail.EmailDeliveryError) as error:
        mail.send_message('message',config)
    assert 'SUPERSECRET' not in str(error.value)


def test_weekly_due_time_durable_claim_and_opt_out(setup):
    path, app, client = setup
    config = mail.MailConfig('smtp.example.com',587,'sender@example.com')
    client.post('/profiles/1/email',data={'email':'a@example.com','weekly_enabled':'on'})
    messages = []
    send = lambda m,c: messages.append(m)
    assert mail.send_weekly_due(path,config,datetime(2026,12,7,7,59),send) == 0
    assert mail.send_weekly_due(path,config,datetime(2026,12,7,8,0),send) == 1
    assert mail.send_weekly_due(path,config,datetime(2026,12,8,9,0),send) == 0
    assert len(messages) == 1
    assert '2026-12-07' in messages[0]['Subject']
    assert mail.send_weekly_due(path,config,datetime(2026,12,14,8,0),send) == 1
    client.post('/profiles/1/email',data={'email':'a@example.com'})
    assert mail.send_weekly_due(path,config,datetime(2026,12,21,8,0),send) == 0
    assert b'accepted' in client.get('/profiles/1/email').data


def test_weekly_catchup_failure_and_delete_cleanup(setup):
    path, app, client = setup
    config = mail.MailConfig('smtp.example.com',587,'sender@example.com')
    client.post('/profiles/1/email',data={'email':'a@example.com','weekly_enabled':'on'})
    calls = []
    def fail(message,config):
        calls.append(message)
        raise mail.EmailDeliveryError('Email could not be confirmed.')
    assert mail.send_weekly_due(path,config,datetime(2026,12,9,10),fail) == 0
    assert mail.send_weekly_due(path,config,datetime(2026,12,10,10),fail) == 0
    assert len(calls) == 1
    assert b'failed' in client.get('/profiles/1/email').data
    client.post('/profiles/1/delete',data={'confirm':'delete'})
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT COUNT(*) FROM email_preferences').fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM email_deliveries').fetchone()[0] == 0


def test_email_settings_write_failure_preserves_previous_value(setup):
    path, app, client = setup
    client.post('/profiles/1/email',data={'email':'a@example.com'})
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TRIGGER fail_email BEFORE UPDATE ON email_preferences BEGIN SELECT RAISE(ABORT,'failed'); END")
    response = client.post('/profiles/1/email',data={'email':'b@example.com'})
    assert response.status_code == 503
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT email FROM email_preferences').fetchone()[0] == 'a@example.com'


def test_real_local_tls_smtp_accepts_the_schedule(setup,tmp_path,monkeypatch):
    """Actual SMTP protocol over verified TLS on loopback, without external mail."""
    import shutil
    if shutil.which('openssl') is None:
        pytest.skip('OpenSSL is unavailable for the optional local TLS integration test.')
    import socket
    import ssl
    import subprocess
    import threading
    path, app, client = setup
    cert, key = tmp_path/'cert.pem', tmp_path/'key.pem'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1'],check=True,capture_output=True)
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(cert,key)
    client_context = ssl.create_default_context(cafile=str(cert))
    monkeypatch.setattr(mail.ssl,'create_default_context',lambda:client_context)
    captured, errors = [], []
    listener = socket.socket()
    listener.bind(('127.0.0.1',0))
    listener.listen(1)
    listener.settimeout(5)
    port = listener.getsockname()[1]
    def serve():
        try:
            raw,_ = listener.accept()
            raw.settimeout(5)
            with server_context.wrap_socket(raw,server_side=True) as connection:
                stream = connection.makefile('rwb')
                def reply(value): stream.write(value); stream.flush()
                reply(b'220 localhost test SMTP\r\n')
                while True:
                    line = stream.readline()
                    if line.startswith(b'ehlo'):
                        reply(b'250-localhost\r\n250 SIZE 100000\r\n')
                    elif line.lower().startswith((b'mail from:',b'rcpt to:')):
                        reply(b'250 OK\r\n')
                    elif line.lower().startswith(b'data'):
                        reply(b'354 Send message\r\n')
                        data = []
                        while (row:=stream.readline()) != b'.\r\n':
                            if not row: raise RuntimeError('Unexpected SMTP disconnect')
                            data.append(row)
                        captured.append(b''.join(data))
                        reply(b'250 Accepted\r\n')
                    elif line.lower().startswith(b'quit'):
                        reply(b'221 Bye\r\n'); break
                    else:
                        raise RuntimeError('Unexpected SMTP command')
                stream.close()
        except Exception as error:
            errors.append(error)
        finally:
            listener.close()
    thread = threading.Thread(target=serve,daemon=True)
    thread.start()
    config = mail.MailConfig('127.0.0.1',port,'sender@example.com',security='ssl')
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        message = mail.build_schedule_message(db,1,'recipient@example.com',config.sender,datetime(2026,12,7,8))
    mail.send_message(message,config)
    thread.join(6)
    assert not errors and not thread.is_alive()
    received = BytesParser(policy=policy.default).parsebytes(captured[0])
    assert received['To'] == 'recipient@example.com'
    assert 'Walking (beginner)' in received.get_content()
    assert '2026-12-07' in received['Subject']


def test_concurrent_workers_claim_week_once(setup):
    from concurrent.futures import ThreadPoolExecutor
    import time
    path, app, client = setup
    client.post('/profiles/1/email',data={'email':'a@example.com','weekly_enabled':'on'})
    config = mail.MailConfig('smtp.example.com',587,'sender@example.com')
    sent = []
    def sender(message,config):
        time.sleep(.05)
        sent.append(message)
    def tick(_):
        return mail.send_weekly_due(path,config,datetime(2026,12,7,8),sender)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(tick,range(2))) == 1
    assert len(sent) == 1


def test_private_configuration_and_environment_override(tmp_path,monkeypatch):
    monkeypatch.setattr(mail,'__file__',str(tmp_path/'email_service.py'))
    for key in ['HOST','PORT','SENDER','USERNAME','PASSWORD','SECURITY']:
        monkeypatch.delenv('FITROUTINE_SMTP_'+key,raising=False)
    (tmp_path/'email_config.json').write_text(json.dumps({'host':'smtp.example.com','sender':'sender@example.com','port':465,'security':'ssl'}))
    assert mail.MailConfig.load().ready
    monkeypatch.setenv('FITROUTINE_SMTP_PORT','587')
    monkeypatch.setenv('FITROUTINE_SMTP_SECURITY','starttls')
    assert mail.MailConfig.load().port == 587
    monkeypatch.setenv('FITROUTINE_SMTP_PORT','invalid')
    assert not mail.MailConfig.load().ready


def test_broken_or_insecure_configuration_disables_sending(tmp_path,monkeypatch):
    monkeypatch.setattr(mail,'__file__',str(tmp_path/'email_service.py'))
    for key in ['HOST','PORT','SENDER','USERNAME','PASSWORD','SECURITY']:
        monkeypatch.delenv('FITROUTINE_SMTP_'+key,raising=False)
    (tmp_path/'email_config.json').write_text('{broken json')
    assert not mail.MailConfig.load().ready
    assert not mail.MailConfig('smtp.example.com',25,'sender@example.com',security='none').ready
    assert not mail.MailConfig('smtp.example.com',587,'sender@example.com','user','').ready


def test_worker_starts_checks_and_stops(monkeypatch):
    import threading
    checked = threading.Event()
    monkeypatch.setattr(mail,'send_weekly_due',lambda db:checked.set())
    stop = mail.start_weekly_worker('test.db')
    assert checked.wait(2)
    stop.set()
