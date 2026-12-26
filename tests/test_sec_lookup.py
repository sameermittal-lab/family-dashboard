import time

import pytest
from fakes import FakeResponse
from fdtest import example_config, write_config

from dashboard import lookup, secrets_store


def test_browse_lists_folders_only(client, home):
    (home / "Pictures" / "2024").mkdir(parents=True)
    (home / "Pictures" / ".hidden").mkdir()
    (home / "Pictures" / "secret.txt").write_text("x")
    data = client.get(f"/api/browse?path={home / 'Pictures'}").get_json()
    assert [f["name"] for f in data["folders"]] == ["2024"]


@pytest.mark.parametrize("path,code", [("relative/dir", 400), ("/definitely/not/here", 404), ("a" * 2000, 400)])
def test_browse_rejects_bad_paths(client, path, code):
    assert client.get("/api/browse", query_string={"path": path}).status_code == code


def test_browse_times_out_on_a_hung_share(client, monkeypatch):
    monkeypatch.setattr(lookup, "FS_TIMEOUT_S", 0.2)
    monkeypatch.setattr(lookup, "_list_dirs", lambda p: time.sleep(1))
    r = client.get("/api/browse", query_string={"path": "/mnt/nas"})
    assert r.status_code == 504 and "did not respond" in r.get_json()["error"]


@pytest.mark.parametrize("name", ["../etc", "a/b", "c:\\x", "..", "x" * 300])
def test_resolve_folder_rejects_traversal(client, name):
    assert client.get("/api/resolve-folder", query_string={"name": name}).get_json() == {"path": ""}


def test_youtube_results_are_sanitized(client, home, monkeypatch):
    write_config(example_config())
    secrets_store.set_secret("music.youtubeApiKey", "yt-key-1234567890")
    items = [{"id": {"videoId": "dQw4w9WgXcQ"}, "snippet": {"title": "<script>x</script>Song &amp; Dance", "channelTitle": "Ch",
                                                             "thumbnails": {"default": {"url": "javascript:alert(1)"}}}},
             {"id": {"videoId": "bad id!"}, "snippet": {"title": "nope"}}]
    seen = {}
    def fake_get(*args, **kwargs):
        seen.update(kwargs.get("params") or {})
        return FakeResponse(payload={"items": items})
    monkeypatch.setattr(lookup.requests, "get", fake_get)
    res = client.get("/api/youtube/search?q=song").get_json()["results"]
    assert seen["videoEmbeddable"] == "true" and seen["videoSyndicated"] == "true"
    assert res == [{"videoId": "dQw4w9WgXcQ", "title": "x Song & Dance", "channel": "Ch", "thumbnail": ""}]


def test_youtube_without_key_explains(client):
    assert "YouTube Data API key" in client.get("/api/youtube/search?q=song").get_json()["error"]
