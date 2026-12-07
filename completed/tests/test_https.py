"""NFR-5: certificate-backed local HTTPS; optional OpenSSL is only a test tool."""
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest


@pytest.mark.skipif(shutil.which('openssl') is None, reason='Optional TLS smoke test needs the OpenSSL CLI.')
def test_local_https_with_verified_certificate(tmp_path):
    cert, key = tmp_path / 'cert.pem', tmp_path / 'key.pem'
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                    '-keyout', str(key), '-out', str(cert), '-days', '1',
                    '-subj', '/CN=127.0.0.1', '-addext', 'subjectAltName=IP:127.0.0.1'],
                   check=True, capture_output=True)
    context = ssl.create_default_context(cafile=str(cert))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    address = f'https://127.0.0.1:{port}'
    with (tmp_path / 'server.log').open('w') as log:
        process = subprocess.Popen([sys.executable, 'app.py', '--database', str(tmp_path / 'tls.db'),
                                    '--port', str(port), '--cert', str(cert), '--key', str(key)],
                                   cwd=Path(__file__).resolve().parents[1], stdout=log, stderr=log)
    try:
        deadline = time.monotonic() + 15
        while True:
            try:
                with urlopen(address, context=context, timeout=2) as response:
                    assert response.status == 200
                break
            except OSError:
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise
                time.sleep(.05)
        data = urlencode({'display_name':'TLS Example', 'fitness_level':'beginner', 'fitness_goal':'Consistency'}).encode()
        with urlopen(Request(address + '/profiles/new', data=data), context=context, timeout=3) as response:
            assert response.url.startswith('https://')
            assert b'Profile saved.' in response.read()
        data = urlencode({'day':'Monday', 'workout_id':'1', 'difficulty':'beginner'}).encode()
        with urlopen(Request(address + '/profiles/1/entries/new', data=data), context=context, timeout=3) as response:
            assert response.url.startswith('https://')
            assert b'Schedule entry saved.' in response.read()
        print('\nNFR-5: verified local TLS certificate, profile save and schedule save over HTTPS passed.')
    finally:
        process.terminate()
        process.wait(timeout=5)
