"""The GUI page loads without a script error, in a headless Chrome or Edge (skipped when there is none).

The page is plain scripts sharing one global scope (web/app.js and the files after it). A function declared in a
later file does not exist yet while an earlier one loads, so a call to it at the top of a file fails only in the
app, at start. Loading the page here catches that, without pywebview: the code that waits for it does not run.
"""

import functools
import http.server
import re
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

import acr_map_generator

WEB = Path(acr_map_generator.__file__).parent / "gui" / "web"
BROWSERS = [
    "google-chrome",
    "chromium",
    "chromium-browser",
    "chrome",
    "msedge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]
# put first in the page: every error from a script, written into the page once it has loaded
COLLECT = """<script>window.__errs = [];
addEventListener("error", (e) => __errs.push(`${e.message} @${(e.filename || "").split("/").pop()}:${e.lineno}`));
addEventListener("load", () => setTimeout(() => {
  const d = document.createElement("pre"); d.id = "__errs"; d.textContent = "ERRS[" + __errs.join(" | ") + "]";
  document.body.append(d);
}, 1000));</script>
"""


def _browser() -> str | None:
    for b in BROWSERS:
        found = shutil.which(b) or (b if Path(b).is_file() else None)
        if found:
            return found
    return None


class _Page(http.server.SimpleHTTPRequestHandler):
    """The web folder, its index.html with the collector before the first script."""

    def do_GET(self):  # noqa: N802 - http.server's name
        if self.path.split("?")[0] in ("/", "/index.html"):
            text = (WEB / "index.html").read_text(encoding="utf-8")
            i = text.index("<script src=")
            body = (text[:i] + COLLECT + text[i:]).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()

    def log_message(self, *args):
        pass


def test_the_page_loads_without_a_script_error(tmp_path):
    browser = _browser()
    if browser is None:
        pytest.skip("no Chrome or Edge to load the page in")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Page, directory=str(WEB)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/index.html"
        args = [browser, "--headless=new", "--disable-gpu", "--no-sandbox", f"--user-data-dir={tmp_path}"]
        args += ["--virtual-time-budget=5000", "--dump-dom", url]
        dom = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=120).stdout
    finally:
        server.shutdown()
    found = re.search(r'<pre id="__errs">ERRS\[(.*?)\]</pre>', dom, re.S)
    assert found, "the page did not finish loading"
    assert found.group(1) == "", found.group(1)
