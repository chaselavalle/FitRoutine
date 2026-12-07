"""REQ-11 simplified Resend connection: credentials, HTTPS payload and failures."""
from contextlib import closing
from datetime import datetime
from email.message import EmailMessage
import json
import sqlite3
from unittest.mock import MagicMock
import pytest
from app import create_app
import email_service as mail


@pytest.fixture
def setup(tmp_path,monkeypatch):
    monkeypatch.setenv('FITROUTINE_MAIL_CONFIG_FILE',str(tmp_path/'email_config.json'))
    monkeypatch.delenv('FITROUTINE_RESEND_API_KEY',raising=False)
    monkeypatch.delenv('FITROUTINE_EMAIL_FROM',raising=False)
    app=create_app(tmp_path/'app.db')
    client=app.test_client()
    client.post('/profiles/new',data={'display_name':'Chase','fitness_level':'beginner','fitness_goal':'Strength'})
    return app,client,tmp_path/'email_config.json'


def message():
    m=EmailMessage()
    m['From']='onboarding@resend.dev';m['To']='chase@example.com'
    m['Subject']='Weekly schedule';m['Message-ID']='<unique@fitroutine.local>'
    m.set_content('Monday\n  Walking (beginner)\n')
    return m


def test_setup_saves_key_once_and_never_returns_secret(setup):
    app,client,path=setup
    key='re_private_example_key'
    page=client.post('/profiles/1/email/setup',data={'sender':'onboarding@resend.dev','api_key':key},follow_redirects=True)
    assert page.status_code==200 and b'Email connection saved' in page.data
    assert key.encode() not in page.data
    page=client.get('/profiles/1/email/setup')
    assert key.encode() not in page.data and b'A key is saved' in page.data
    assert json.loads(path.read_text())['api_key']==key
    assert mail.MailConfig.load().provider=='resend' and mail.MailConfig.load().ready
    assert client.post('/profiles/1/email/setup',data={'sender':'sender@example.com','api_key':''}).status_code==302
    assert json.loads(path.read_text())['api_key']==key
    with closing(sqlite3.connect(app.config['DATABASE'])) as db:
        assert db.execute('SELECT COUNT(*) FROM email_preferences').fetchone()[0]==0


def test_invalid_or_cross_site_setup_preserves_config(setup):
    app,client,path=setup
    assert client.post('/profiles/1/email/setup',data={'sender':'bad','api_key':'secret'}).status_code==400
    assert not path.exists()
    assert client.post('/profiles/1/email/setup',data={'sender':'onboarding@resend.dev','api_key':'re_test_example'},headers={'Origin':'https://unrelated.example'}).status_code==403
    assert client.get('/profiles/999/email/setup').status_code==404


def test_environment_managed_connection_is_not_silently_overwritten(setup,monkeypatch):
    app,client,path=setup
    monkeypatch.setenv('FITROUTINE_RESEND_API_KEY','re_environment_key')
    assert mail.MailConfig.load().ready
    response=client.post('/profiles/1/email/setup',data={'sender':'onboarding@resend.dev','api_key':'re_other_key'})
    assert response.status_code==400 and b'environment settings' in response.data
    assert b're_environment_key' not in response.data
    assert not path.exists()


def test_resend_posts_documented_payload_and_stable_idempotency_key(monkeypatch):
    factory=MagicMock();connection=factory.return_value
    response=connection.getresponse.return_value
    response.status=200;response.read.return_value=b'{"id":"email-123"}'
    monkeypatch.setattr(mail,'HTTPSConnection',factory)
    config=mail.MailConfig(sender='onboarding@resend.dev',provider='resend',api_key='re_test_key')
    assert mail.send_message(message(),config)=='email-123'
    factory.assert_called_once()
    assert factory.call_args.args==('api.resend.com',)
    assert 'context' in factory.call_args.kwargs
    call=connection.request.call_args
    assert call.args==('POST','/emails')
    payload=json.loads(call.kwargs['body'])
    assert payload['to']==['chase@example.com']
    assert 'Walking (beginner)' in payload['text']
    assert call.kwargs['headers']['Authorization']=='Bearer re_test_key'
    first=call.kwargs['headers']['Idempotency-Key']
    mail.send_message(message(),config)
    assert connection.request.call_args.kwargs['headers']['Idempotency-Key']==first
    connection.close.assert_called()


@pytest.mark.parametrize('status',[401,403,429,500])
def test_provider_errors_are_actionable_and_hide_secrets(monkeypatch,status):
    connection=MagicMock();response=connection.getresponse.return_value
    response.status=status;response.read.return_value=b're_SUPERSECRET provider details'
    monkeypatch.setattr(mail,'HTTPSConnection',lambda *a,**kw:connection)
    with pytest.raises(mail.EmailDeliveryError) as error:
        mail.send_message(message(),mail.MailConfig(sender='onboarding@resend.dev',provider='resend',api_key='re_SUPERSECRET'))
    assert 're_SUPERSECRET' not in str(error.value)
    if status==403: assert 'account address' in str(error.value)
    connection.close.assert_called_once()


@pytest.mark.parametrize('body',[b'{}',b'not-json',b'{"id":null}',b'[]',b'x'*65537])
def test_success_without_valid_provider_id_is_not_reported_as_sent(monkeypatch,body):
    connection=MagicMock();response=connection.getresponse.return_value
    response.status=200;response.read.return_value=body
    monkeypatch.setattr(mail,'HTTPSConnection',lambda *a,**kw:connection)
    with pytest.raises(mail.EmailDeliveryError):
        mail.send_message(message(),mail.MailConfig(sender='onboarding@resend.dev',provider='resend',api_key='re_test_key'))


def test_setup_write_failure_is_clear_and_does_not_echo_key(setup,monkeypatch):
    app,client,path=setup
    monkeypatch.setattr(mail.os,'replace',MagicMock(side_effect=OSError('failure')))
    result=client.post('/profiles/1/email/setup',data={'sender':'onboarding@resend.dev','api_key':'re_test_key'})
    assert result.status_code==400 and b'could not be saved' in result.data
    assert b're_test_key' not in result.data and not path.exists()
    assert not list(path.parent.glob('.fitroutine-mail-*'))


def test_api_connection_failure_does_not_claim_success(monkeypatch):
    connection=MagicMock();connection.request.side_effect=OSError('offline')
    monkeypatch.setattr(mail,'HTTPSConnection',lambda *a,**kw:connection)
    with pytest.raises(mail.EmailDeliveryError,match='could not be confirmed'):
        mail.send_message(message(),mail.MailConfig(sender='onboarding@resend.dev',provider='resend',api_key='re_test_key'))
    connection.close.assert_called_once()


def test_real_https_api_exchange_from_saved_profile(setup,tmp_path,monkeypatch):
    """Real HTTPS request to a local stand-in for the documented provider API."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import shutil
    if shutil.which('openssl') is None:
        pytest.skip('OpenSSL is unavailable for the optional local TLS integration test.')
    import ssl
    import subprocess
    import threading
    app,client,path=setup
    cert,key=tmp_path/'api-cert.pem',tmp_path/'api-key.pem'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1'],check=True,capture_output=True)
    captured=[]
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            captured.append((self.path,json.loads(self.rfile.read(int(self.headers['Content-Length']))),self.headers.get('Authorization')))
            body=b'{"id":"local-api-email-123"}'
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def log_message(self,*args): pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key)
    server.socket=context.wrap_socket(server.socket,server_side=True)
    original=mail.HTTPSConnection
    def local_connection(host,**kwargs):
        assert host=='api.resend.com'
        return original('127.0.0.1',server.server_port,timeout=kwargs['timeout'],context=ssl.create_default_context(cafile=str(cert)))
    monkeypatch.setattr(mail,'HTTPSConnection',local_connection)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        client.post('/profiles/1/email/setup',data={'sender':'onboarding@resend.dev','api_key':'re_local_test_key'})
        client.post('/profiles/1/email',data={'email':'chase@example.com'})
        client.post('/profiles/1/entries/new',data={'day':'Monday','workout_id':'1','difficulty':'beginner'})
        result=client.post('/profiles/1/email/send',follow_redirects=True)
        assert result.status_code==200 and b'Email service accepted' in result.data
        assert captured[0][0]=='/emails'
        assert captured[0][1]['to']==['chase@example.com']
        assert 'Chase' in captured[0][1]['text'] and 'Walking (beginner)' in captured[0][1]['text']
        assert captured[0][2]=='Bearer re_local_test_key'
        assert b're_local_test_key' not in result.data
    finally:
        server.shutdown();server.server_close();thread.join(2)
