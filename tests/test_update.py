"""The check for a newer release (core/update.py): versions compared, the setting, and no request when off."""

from __future__ import annotations

import json

from acr_map_generator.core import update


def test_versions_are_compared_as_numbers():
    assert update.version_key("v0.7.10") == (0, 7, 10)
    assert update.is_newer("0.7.10", "0.7.9")
    assert update.is_newer("v0.8", "0.7.3")
    assert update.is_newer("0.7.3.1", "0.7.3")
    assert not update.is_newer("0.7.3", "0.7.3")
    assert not update.is_newer("v0.7.2", "0.7.3")
    assert not update.is_newer("0.8.0-beta.1", "0.7.3")  # not a plain version: never offered
    assert not update.is_newer("0.8.0", "")  # a source tree without a version: never told


def _rel(v):
    return {"version": v, "url": f"https://github.com/x/y/releases/tag/v{v}", "name": v, "date": "", "notes": f"in {v}"}


def test_every_newer_release_is_offered_with_its_notes(monkeypatch):
    monkeypatch.setattr(update, "releases", lambda timeout=5.0: [_rel("0.8.1"), _rel("0.8.0"), _rel("0.7.3")])
    u = update.check("0.7.3")
    assert (u["current"], u["latest"], u["url"]) == ("0.7.3", "0.8.1", _rel("0.8.1")["url"])
    assert [r["notes"] for r in u["releases"]] == ["in 0.8.1", "in 0.8.0"]  # the ones since this app's, newest first
    assert update.check("0.8.1") is None
    monkeypatch.setattr(update, "releases", lambda timeout=5.0: None)  # offline
    assert update.check("0.7.3") is None


def test_off_in_settings_asks_nothing(monkeypatch):
    asked = []
    monkeypatch.setattr(update, "releases", lambda timeout=5.0: asked.append(1))
    assert update.enabled()
    update.set_enabled(False)
    assert not update.enabled()
    assert update.check("0.7.3") is None and asked == []
    update.set_enabled(True)
    assert update.enabled()


def test_the_releases_are_read_from_githubs_answer(monkeypatch):
    class Answer:
        def __init__(self, data):
            self.data = json.dumps(data).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self.data

    def gh(tag, **kw):
        return {"tag_name": tag, "html_url": f"https://github.com/x/y/releases/tag/{tag}", "name": tag, **kw}

    answer = [
        gh("v0.8.0", body="**New**", published_at="2027-01-02T10:00:00Z"),
        gh("v0.9.0", draft=True),
        gh("v0.8.1-beta", prerelease=True),
        gh("v0.7.10", body=None),
        {"tag_name": "v1.0.0", "html_url": "https://evil.example/x"},
    ]
    seen = {}

    def urlopen(req, timeout):
        seen["ua"] = req.get_header("User-agent")
        return Answer(answer)

    monkeypatch.setattr(update.urllib.request, "urlopen", urlopen)
    rels = update.releases()
    assert [r["version"] for r in rels] == ["0.8.0", "0.7.10"]  # no drafts, pre-releases or links elsewhere
    assert rels[0]["notes"] == "**New**" and rels[0]["date"] == "2027-01-02" and rels[1]["notes"] == ""
    assert seen["ua"] == update.USER_AGENT  # the app's generic one, nothing about the user

    def offline(req, timeout):
        raise OSError("no network")

    monkeypatch.setattr(update.urllib.request, "urlopen", offline)
    assert update.releases() is None


def test_the_app_can_check_as_an_older_version_to_try_the_notice(monkeypatch):
    monkeypatch.setattr(update, "releases", lambda timeout=5.0: [_rel("0.7.2"), _rel("0.7.0")])
    monkeypatch.setattr(update.paths, "app_version", lambda: "0.7.3")
    assert update.check() is None
    monkeypatch.setenv(update.AS_VERSION, "0.6.0")
    assert update.check()["current"] == "0.6.0" and len(update.check()["releases"]) == 2
