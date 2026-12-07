"""Keep every test independent of the developer's saved email connection."""
import os

import pytest


@pytest.fixture(autouse=True)
def isolate_email_configuration(tmp_path, monkeypatch):
    # Test-specific setup may configure this temporary file afterward. Nothing
    # reads or overwrites the real email_config.json or inherited credentials.
    for name in list(os.environ):
        if name.startswith('FITROUTINE_SMTP_') or name in {
                'FITROUTINE_RESEND_API_KEY', 'FITROUTINE_EMAIL_FROM'}:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('FITROUTINE_MAIL_CONFIG_FILE', str(tmp_path / 'email_config.json'))
