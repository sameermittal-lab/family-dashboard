import json
import logging
import threading

import pytest

from dashboard import notes


def _post(client, h, body):
    return client.post("/api/notes", data=json.dumps(body), headers=h)


@pytest.mark.parametrize("body,field", [
    ({"text": ""}, "text"), ({"text": "x" * 501}, "text"), ({"text": 5}, "text"),
    ({"text": "ok", "color": "red"}, "color"), ({"text": "ok", "author": "a" * 41}, "author"),
    ({"text": "ok", "pinned": "yes"}, "pinned"),
])
def test_note_validation(client, unsafe_headers, body, field):
    r = _post(client, unsafe_headers, body)
    assert r.status_code == 400 and field in r.get_json()["fields"]


def test_concurrent_adds_are_not_lost(home):
    errors = []

    def add(i):
        _, err = notes.add({"text": f"note {i}"})
        if err:
            errors.append(err)
    threads = [threading.Thread(target=add, args=(i,)) for i in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len(notes.load()) == 40
    assert len({n["id"] for n in notes.load()}) == 40


def test_concurrent_pin_and_delete_keep_file_valid(home):
    ids = [notes.add({"text": f"n{i}"})[0]["id"] for i in range(10)]
    threads = [threading.Thread(target=notes.set_pin, args=(i,)) for i in ids] + \
              [threading.Thread(target=notes.delete, args=(i,)) for i in ids[:5]]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    remaining = json.loads((home / "notes.json").read_text())
    assert sorted(n["id"] for n in remaining) == sorted(ids[5:])
    assert all(n["pinned"] for n in remaining)


def test_corrupt_notes_file_is_kept_and_app_continues(client, home):
    (home / "notes.json").write_text("{broken")
    assert client.get("/api/notes").get_json()["notes"] == []
    assert list(home.glob("notes.corrupt-*.json"))


def test_note_text_is_never_logged(client, unsafe_headers, caplog):
    with caplog.at_level(logging.DEBUG, logger="dashboard"):
        note = _post(client, unsafe_headers, {"text": "Grandma surgery Tuesday", "author": "Mom"}).get_json()
        client.post(f"/api/notes/{note['id']}/pin", headers=unsafe_headers)
        client.delete(f"/api/notes/{note['id']}", headers={"X-FD-Request": "1"})
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "Grandma" not in text and "Mom" not in text and note["id"] in text


def test_pin_explicit_and_unknown(client, unsafe_headers):
    note = _post(client, unsafe_headers, {"text": "hi"}).get_json()
    r = client.post(f"/api/notes/{note['id']}/pin", data=json.dumps({"pinned": True}), headers=unsafe_headers)
    assert r.get_json()["pinned"] is True
    r = client.post(f"/api/notes/{note['id']}/pin", data=json.dumps({"pinned": True}), headers=unsafe_headers)
    assert r.get_json()["pinned"] is True
    assert client.post("/api/notes/abcdef0123/pin", headers=unsafe_headers).status_code == 404
    assert client.delete("/api/notes/abcdef0123", headers={"X-FD-Request": "1"}).status_code == 404
    assert client.delete("/api/notes/../../x", headers={"X-FD-Request": "1"}).status_code in (400, 404)
