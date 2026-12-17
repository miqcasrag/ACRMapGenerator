"""A small local web server for the page's 3D view: it serves the files of registered folders (a Stage IR, the
viewer's ground texture) to the window, which cannot read the disk itself. Only 127.0.0.1, only registered folders,
each under a random token."""

from __future__ import annotations

import mimetypes
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote


class FileServer:
    def __init__(self) -> None:
        self._roots: dict[str, Path] = {}
        self._made: dict[str, tuple[Callable[[str], bytes | None], str]] = {}  # token -> (make(rest), content type)
        self._server: ThreadingHTTPServer | None = None

    def url(self, folder: str | Path) -> str:
        """The base URL ("http://127.0.0.1:<port>/<token>/") under which folder's files are served."""
        folder = Path(folder).resolve()
        token = next((k for k, v in self._roots.items() if v == folder), None)
        if token is None:
            token = secrets.token_hex(8)
            self._roots[token] = folder
        if self._server is None:
            self._start()
        return f"http://127.0.0.1:{self._server.server_address[1]}/{token}/"

    def made_url(self, make: Callable[[str], bytes | None], content_type: str) -> str:
        """The base URL under which make(rest of the path) answers, e.g. map tiles made on request (gui/satellite.py);
        None from make, or an error in it, is a 404."""
        token = next((k for k, v in self._made.items() if v[0] is make), None)
        if token is None:
            token = secrets.token_hex(8)
            self._made[token] = (make, content_type)
        if self._server is None:
            self._start()
        return f"http://127.0.0.1:{self._server.server_address[1]}/{token}/"

    def file_url(self, path: str | Path) -> str:
        path = Path(path)
        return self.url(path.parent) + path.name

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server = None

    def _start(self) -> None:
        roots, made = self._roots, self._made

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - the http.server name
                token, _, rest = unquote(self.path.split("?")[0]).lstrip("/").partition("/")
                if token in made:
                    make, ctype = made[token]
                    try:
                        data = make(rest)
                    except Exception as e:  # a tile that could not be made: none, asked again next time
                        print(f"  {rest}: {e}")
                        data = None
                    if data is None:
                        self.send_error(404)
                        return
                else:
                    root = roots.get(token)
                    f = (root / rest).resolve() if root else None
                    if f is None or not f.is_file() or root not in f.parents:
                        self.send_error(404)
                        return
                    data = f.read_bytes()
                    ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                try:
                    self.wfile.write(data)
                except ConnectionError:  # the page let go of it (a map tile scrolled away; Windows: aborted)
                    pass

            def log_message(self, *_args) -> None:  # quiet
                pass

            def handle(self) -> None:
                try:
                    super().handle()
                except ConnectionError:  # closed before its answer (reset, aborted): nothing to say
                    pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, name="acrmg-files", daemon=True).start()
