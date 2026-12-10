"""A tiny local HTTP relay used when a proxy is configured.

Why: VLC 3 only applies --http-proxy to plain-http URLs. YouTube streams are
https, and VLC's HTTPS stack ignores that option (it only reads the system
http_proxy setting) and cannot use SOCKS at all, so Tor / SOCKS VPNs would be
bypassed and YouTube would see the real IP.

So when a proxy is set, VLC is pointed at http://127.0.0.1:<port>/<token>
(one token per stream: video, the separate audio track above 720p, and
subtitles).
This relay fetches the real stream with `requests` through the proxy (fixed
User-Agent, no cookies) and passes it on, including Range requests so seeking
works. VLC itself then never opens a connection to the internet. Nothing is
buffered to disk: data is copied chunk by chunk from socket to socket.
"""

from __future__ import annotations

import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

_CHUNK = 64 * 1024
_PASS_RESPONSE_HEADERS = ("Content-Type", "Content-Length", "Content-Range",
                          "Accept-Ranges", "Last-Modified", "ETag")


class StreamRelay:
    def __init__(self, session_factory):
        """session_factory() must return a configured requests.Session."""
        self._session_factory = session_factory
        self._lock = threading.Lock()
        self._routes: dict[str, tuple[str, dict]] = {}
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # -- public API -------------------------------------------------------

    def register(self, upstream_url: str, headers: dict) -> str:
        """Return a local URL that serves `upstream_url`.

        Routes add up (video + audio + subtitles play at once) until clear()."""
        self._ensure_started()
        token = secrets.token_urlsafe(24)
        with self._lock:
            self._routes[token] = (upstream_url, dict(headers))
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/{token}"

    def clear(self):
        with self._lock:
            self._routes.clear()

    def shutdown(self):
        self.clear()
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()

    # -- internals --------------------------------------------------------

    def _lookup(self, token: str):
        with self._lock:
            return self._routes.get(token)

    def _ensure_started(self):
        if self._server is not None:
            return
        relay = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # never log anything
                pass

            def do_HEAD(self):
                self._serve(send_body=False)

            def do_GET(self):
                self._serve(send_body=True)

            def _serve(self, send_body: bool):
                route = relay._lookup(self.path.lstrip("/"))
                if route is None:
                    self.send_error(404)
                    return
                url, headers = route
                req_headers = dict(headers)
                rng = self.headers.get("Range")
                if rng:
                    req_headers["Range"] = rng
                session = relay._session_factory()
                try:
                    method = session.get if send_body else session.head
                    with method(url, headers=req_headers, stream=True,
                                timeout=(15, 30), allow_redirects=True) as up:
                        self.send_response(up.status_code)
                        for name in _PASS_RESPONSE_HEADERS:
                            if name in up.headers:
                                self.send_header(name, up.headers[name])
                        if "Content-Length" not in up.headers:
                            self.send_header("Connection", "close")
                            self.close_connection = True
                        self.end_headers()
                        if send_body:
                            for chunk in up.iter_content(_CHUNK):
                                if relay._lookup(self.path.lstrip("/")) is None:
                                    break  # playback was stopped / changed
                                self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass  # VLC closed the connection (normal when seeking)
                except requests.RequestException:
                    try:
                        self.send_error(502)
                    except OSError:
                        pass
                finally:
                    session.close()

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        name="stream-relay", daemon=True)
        self._thread.start()
