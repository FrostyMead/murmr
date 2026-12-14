"""Shared test setup."""
import os
import sys

import pytest


@pytest.fixture(autouse=True)
def isolate_user_data(monkeypatch, tmp_path):
    """No test should use the developer's settings, credentials or WSL training data."""
    from whispa import privacy

    for key in ("APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    monkeypatch.setattr(privacy, "delete_wsl_copies", lambda: None)


# Offscreen Qt otherwise falls back to a much wider font than people see; measure layouts
# with the real system fonts.
if sys.platform == "win32" and os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
