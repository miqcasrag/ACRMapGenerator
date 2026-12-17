"""Is there a newer release? The app asks GitHub for the project's latest release when it starts (Settings can turn it
off) and shows a link to it when it is newer than the app, with the notes of every release since the app's (someone
who skipped a few sees them all). Nothing is downloaded or installed; nothing about the user or their projects is sent:
one anonymous request with the app's generic User-Agent.

Drafts and pre-releases are never offered."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request

from . import paths
from .registry import USER_AGENT

RELEASES = "https://api.github.com/repos/icq4ever/ACRMapGenerator/releases?per_page=30"
SETTING = "check_updates"  # settings.json: false turns the check off (on by default)
# to see the notice without a newer release: the app checks as if it were this version ("0.6.0"); for trying it only
AS_VERSION = "ACRMG_UPDATE_AS"


def version_key(v: str) -> tuple[int, ...] | None:
    """ "v0.7.3" or "0.7.3" as (0, 7, 3); None for what is not a plain version (a dev build, a tag of another kind)."""
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)", (v or "").strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def is_newer(latest: str, current: str) -> bool:
    a, b = version_key(latest), version_key(current)
    if a is None or b is None:
        return False
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def enabled() -> bool:
    return paths.load_settings().get(SETTING, True) is not False


def set_enabled(on: bool) -> None:
    s = paths.load_settings()
    if on:
        s.pop(SETTING, None)
    else:
        s[SETTING] = False
    paths.save_settings(s)


def releases(timeout: float = 5.0) -> list[dict] | None:
    """The published releases, newest first: [{"version", "url", "name", "date", "notes"}] (notes: the release's text,
    Markdown); None when GitHub cannot be reached."""
    req = urllib.request.Request(RELEASES, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    out = []
    for rel in data if isinstance(data, list) else []:
        tag, url = str(rel.get("tag_name") or ""), str(rel.get("html_url") or "")
        if rel.get("draft") or rel.get("prerelease") or version_key(tag) is None:
            continue
        if not url.startswith("https://github.com/"):
            continue
        out.append(
            {
                "version": tag.lstrip("v"),
                "url": url,
                "name": str(rel.get("name") or tag),
                "date": str(rel.get("published_at") or "")[:10],
                "notes": str(rel.get("body") or ""),
            }
        )
    out.sort(key=lambda r: version_key(r["version"]), reverse=True)
    return out


def check(current: str | None = None) -> dict | None:
    """{"current", "latest", "url", "name", "releases"} when a newer release is out (releases: every one newer than
    the app, newest first, with its notes); None when there is none, when the check is off, when it cannot be told
    (a source tree without a version) or when GitHub cannot be reached."""
    trying = os.environ.get(AS_VERSION)
    if current is None:
        current = trying or paths.app_version()

    def why(text: str) -> None:  # trying the notice (AS_VERSION): say on the console why it does not show
        if trying:
            print(f"update check as {current}: {text}", file=sys.stderr)

    if not enabled():
        return why("off in Settings (Updates)")
    if version_key(current) is None:
        return why("not a plain version")
    rels = releases()
    if rels is None:
        return why("GitHub could not be reached")
    newer = [r for r in rels if is_newer(r["version"], current)]
    if not newer:
        return why("no newer release")
    top = newer[0]
    return {"current": current, "latest": top["version"], "url": top["url"], "name": top["name"], "releases": newer}
