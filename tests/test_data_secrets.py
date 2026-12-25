import json
import os
import stat
import sys

import pytest

from dashboard import paths, redact, secrets_store

SECRET = "owm-test-secret-9f8e7d6c"
CLIENT = {"installed": {"client_id": "123.apps.googleusercontent.com", "client_secret": "GOCSPX-client-secret-xyz",
                        "redirect_uris": ["http://localhost"]}}


def _put(client, h, name, value):
    return client.put(f"/api/credentials/{name}", data=json.dumps({"value": value}), headers=h)


def test_credentials_are_write_only(client, unsafe_headers):
    assert _put(client, unsafe_headers, "weather.apiKey", SECRET).get_json() == {"ok": True, "name": "weather.apiKey", "set": True}
    for path in ("/api/credentials", "/api/config", "/api/config/schema", "/api/status"):
        body = client.get(path).get_data(as_text=True)
        assert SECRET not in body, path
    listing = {c["name"]: c["set"] for c in client.get("/api/credentials").get_json()["credentials"]}
    assert listing["weather.apiKey"] is True and listing["voice.geminiApiKey"] is False
    assert client.delete("/api/credentials/weather.apiKey", headers={"X-FD-Request": "1"}).get_json()["set"] is False
    assert secrets_store.get_secret("weather.apiKey") is None


def test_file_store_is_private_and_outside_config(client, home, unsafe_headers):
    _put(client, unsafe_headers, "voice.geminiApiKey", SECRET)
    assert SECRET not in (home / "config.json").read_text()
    store = home / "secrets.local.json"
    assert json.loads(store.read_text())["voice.geminiApiKey"] == SECRET
    if os.name == "posix":
        assert stat.S_IMODE(store.stat().st_mode) == 0o600


@pytest.mark.parametrize("name,value,code", [
    ("nope", "x" * 10, 404), ("weather.apiKey", "", 400), ("weather.apiKey", "x" * 1001, 400),
    ("weather.apiKey", "abc\x00def", 400), ("weather.apiKey", 12345, 400), ("google.oauthClient", "{not json", 400),
    ("google.oauthClient", json.dumps({"other": {}}), 400),
])
def test_rejects_bad_credentials(client, unsafe_headers, name, value, code):
    assert _put(client, unsafe_headers, name, value).status_code == code


def test_oauth_client_is_written_as_private_credentials_file(client, home, unsafe_headers):
    assert _put(client, unsafe_headers, "google.oauthClient", json.dumps(CLIENT)).status_code == 200
    assert json.loads((home / "credentials.json").read_text())["installed"]["client_id"] == CLIENT["installed"]["client_id"]
    if os.name == "posix":
        assert stat.S_IMODE((home / "credentials.json").stat().st_mode) == 0o600
    assert client.get("/api/oauth/status").get_json()["client_configured"] is True
    assert "GOCSPX-client-secret-xyz" not in redact.redact_text("secret is GOCSPX-client-secret-xyz")
    client.delete("/api/credentials/google.oauthClient", headers={"X-FD-Request": "1"})
    assert not (home / "credentials.json").exists() and list((home / "config-backups").glob("credentials.removed-*.json"))


def test_secret_values_are_redacted_from_logs(client, home, unsafe_headers, app_module):
    _put(client, unsafe_headers, "music.youtubeApiKey", "yt-key-abcdef123456")
    app_module.log.warning("debug dump yt-key-abcdef123456 at C:\\Users\\Dad\\Pictures\\x.jpg")
    for h in app_module.log.handlers:
        h.flush()
    text = (paths.LOG_DIR / "app.log").read_text()
    assert "yt-key-abcdef123456" not in text and "Dad" not in text and "<redacted>" in text


class _FakeVault:
    priority = 5

    def __init__(self):
        self.data = {}

    def set_password(self, s, n, v):
        self.data[(s, n)] = v

    def get_password(self, s, n):
        return self.data.get((s, n))

    def delete_password(self, s, n):
        self.data.pop((s, n))


def test_keyring_backend_is_used_when_available(home, monkeypatch):
    import keyring
    WinVaultKeyring = type("WinVaultKeyring", (_FakeVault,), {})
    vault = WinVaultKeyring()
    monkeypatch.setenv("DASHBOARD_SECRETS_BACKEND", "")
    monkeypatch.setattr(keyring, "get_keyring", lambda: vault)
    monkeypatch.setattr(keyring, "set_password", vault.set_password)
    monkeypatch.setattr(keyring, "get_password", vault.get_password)
    monkeypatch.setattr(keyring, "delete_password", vault.delete_password)
    secrets_store.reset_for_tests()
    assert secrets_store.backend_name() == "windows-credential-manager"
    secrets_store.set_secret("weather.apiKey", SECRET)
    assert vault.data[("FamilyDashboard", "weather.apiKey")] == SECRET
    assert not (home / "secrets.local.json").exists()
    secrets_store.reset_for_tests()
    assert secrets_store.get_secret("weather.apiKey") == SECRET
    secrets_store.delete_secret("weather.apiKey")
    assert vault.data == {}
    monkeypatch.setenv("DASHBOARD_SECRETS_BACKEND", "file")
    secrets_store.reset_for_tests()


def test_unusable_keyring_falls_back_to_file(home, monkeypatch):
    import keyring
    from keyring.backends import fail
    monkeypatch.setenv("DASHBOARD_SECRETS_BACKEND", "")
    monkeypatch.setattr(keyring, "get_keyring", lambda: fail.Keyring())
    secrets_store.reset_for_tests()
    assert secrets_store.backend_name() == "file"
    monkeypatch.setenv("DASHBOARD_SECRETS_BACKEND", "file")
    secrets_store.reset_for_tests()


@pytest.mark.skipif(sys.platform != "win32", reason="real Windows Credential Manager only on Windows")
def test_real_windows_credential_manager_roundtrip(home, monkeypatch):
    monkeypatch.setenv("DASHBOARD_SECRETS_BACKEND", "keyring")
    secrets_store.reset_for_tests()
    assert secrets_store.backend_name() == "windows-credential-manager"
    secrets_store.set_secret("weather.apiKey", "ci-roundtrip-value")
    secrets_store.reset_for_tests()
    assert secrets_store.get_secret("weather.apiKey") == "ci-roundtrip-value"
    secrets_store.delete_secret("weather.apiKey")
    monkeypatch.setenv("DASHBOARD_SECRETS_BACKEND", "file")
    secrets_store.reset_for_tests()
