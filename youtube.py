"""Everything that talks to YouTube: input validation, search, stream lookup and
thumbnails.

Privacy rules enforced here:
  * yt_dlp never writes a cache, never loads cookies and never logs anything.
  * Every request uses one fixed, generic desktop User-Agent.
  * Thumbnails are returned as in-memory bytes / PIL images only.
  * The optional proxy (kept only in memory by the caller) is applied to every
    request made from this module.

All functions here block and must be called from a worker thread, never from
the Tk main loop.
"""

from __future__ import annotations

import http.cookiejar
import io
import os
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import requests
import yt_dlp

# One fixed, generic desktop browser User-Agent for every request we make.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
MAX_QUERY_LEN = 100
SEARCH_RESULTS = 30
STREAM_FORMAT = "best[ext=mp4][acodec!=none][vcodec!=none]/best"

_PROXY_SCHEMES = ("http", "https", "socks4", "socks4a", "socks5", "socks5h")
_YT_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtube-nocookie.com", "www.youtube-nocookie.com",
}


class InputError(ValueError):
    """The user typed something we refuse to send anywhere."""


class YouTubeError(RuntimeError):
    """A YouTube request failed. The message is safe to show to the user."""


@dataclass(frozen=True)
class SearchResult:
    video_id: str
    title: str
    channel: str
    duration: int | None

    @property
    def thumbnail_url(self) -> str:
        # Built from the validated ID only, so we never follow arbitrary URLs.
        return f"https://i.ytimg.com/vi/{self.video_id}/mqdefault.jpg"


@dataclass(frozen=True)
class Stream:
    video_id: str
    title: str
    url: str
    duration: int | None
    http_headers: dict
    channel: str = ""


# --------------------------------------------------------------------------
# Input validation
# --------------------------------------------------------------------------

def is_video_id(text: str) -> bool:
    return bool(VIDEO_ID_RE.match(text))


def parse_input(text: str) -> tuple[str, str]:
    """Classify what the user typed.

    Returns ("video", video_id) or ("search", query). Raises InputError for
    anything we refuse to handle.
    """
    text = (text or "").strip()
    if not text:
        raise InputError("Type something to search for, or paste a YouTube link.")

    video_id = _video_id_from_url(text)
    if video_id:
        return "video", video_id
    if is_video_id(text):
        return "video", text
    if "://" in text or text.lower().startswith(("www.", "youtube.", "youtu.be")):
        raise InputError("That doesn't look like a valid YouTube video link.")
    if len(text) > MAX_QUERY_LEN:
        raise InputError(f"Search queries are limited to {MAX_QUERY_LEN} characters.")
    # Strip control characters; nothing else needs escaping because yt_dlp
    # URL-encodes the query itself.
    query = "".join(ch for ch in text if ch.isprintable())
    if not query.strip():
        raise InputError("Type something to search for, or paste a YouTube link.")
    return "search", query


def _video_id_from_url(text: str) -> str | None:
    candidate = text if "://" in text else "https://" + text
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.split("/") if p]
    vid = None
    if host == "youtu.be" and parts:
        vid = parts[0]
    elif host in _YT_HOSTS:
        if parsed.path == "/watch":
            vid = (parse_qs(parsed.query).get("v") or [None])[0]
        elif len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v", "e"):
            vid = parts[1]
    if vid and is_video_id(vid):
        return vid
    return None


def normalize_proxy(text: str) -> str | None:
    """Validate a proxy URL typed by the user. Returns None for 'no proxy'."""
    text = (text or "").strip()
    if not text:
        return None
    if "://" not in text:
        raise InputError(
            "Proxy must include a scheme, e.g. socks5h://127.0.0.1:9050 "
            "or http://127.0.0.1:8080"
        )
    parsed = urlparse(text)
    if parsed.scheme.lower() not in _PROXY_SCHEMES:
        raise InputError("Proxy scheme must be one of: " + ", ".join(_PROXY_SCHEMES))
    try:
        port = parsed.port
    except ValueError:
        port = None
    if not parsed.hostname or not port:
        raise InputError("Proxy must include a host and port, e.g. socks5h://127.0.0.1:9050")
    return text


# --------------------------------------------------------------------------
# yt_dlp
# --------------------------------------------------------------------------

class _DiscardLogger:
    """yt_dlp logger that throws every message away."""

    def debug(self, msg):  # noqa: D401 - yt_dlp interface
        pass

    info = warning = error = debug


def _ydl_opts(proxy: str | None, **extra) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "no_color": True,
        "logger": _DiscardLogger(),
        "cachedir": False,          # no ~/.cache/yt-dlp
        "cookiefile": None,         # never load a cookie file...
        "cookiesfrombrowser": None,  # ...or browser cookies
        "skip_download": True,
        "noplaylist": True,
        "consoletitle": False,
        "http_headers": {"User-Agent": USER_AGENT},
        "socket_timeout": 20,
        # YouTube needs a JavaScript runtime to unlock most streams; let
        # yt_dlp use whichever supported one is installed (deno is preferred).
        "js_runtimes": {"deno": {}, "node": {}, "bun": {}, "quickjs": {}},
        # Never download extra solver code from the internet at run time.
        "remote_components": [],
    }
    if proxy:
        opts["proxy"] = proxy
    opts.update(extra)
    return opts


def _friendly(exc: Exception) -> YouTubeError:
    msg = str(exc)
    msg = re.sub(r"^(ERROR:\s*)?(\[[^\]]+\]\s*)?([A-Za-z0-9_-]{11}:\s*)?", "", msg)
    if "not a bot" in msg or "Sign in to confirm" in msg:
        msg = ("YouTube is asking this connection to sign in to prove it isn't a bot. "
               "This app never uses cookies or accounts; try again later or use a "
               "different proxy / VPN exit.")
    elif "Private video" in msg or "unavailable" in msg.lower():
        msg = "This video is private or unavailable."
    msg = msg.split(" Use --cookies")[0].split(" See  https://")[0]
    return YouTubeError(msg.strip() or "YouTube request failed.")


def search(query: str, proxy: str | None, count: int = SEARCH_RESULTS) -> list[SearchResult]:
    opts = _ydl_opts(proxy, extract_flat="in_playlist")
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{count}:{query}", download=False)
    except Exception as exc:  # yt_dlp raises many types
        raise _friendly(exc) from None
    results = []
    for entry in (info or {}).get("entries") or []:
        vid = entry.get("id") or ""
        if not is_video_id(vid):
            continue  # skip channels/playlists that sneak into results
        results.append(SearchResult(
            video_id=vid,
            title=entry.get("title") or "(untitled)",
            channel=entry.get("channel") or entry.get("uploader") or "",
            duration=int(entry["duration"]) if entry.get("duration") else None,
        ))
    return results


def resolve_stream(video_id: str, proxy: str | None) -> Stream:
    if not is_video_id(video_id):
        raise InputError("Invalid video ID.")
    opts = _ydl_opts(proxy, format=STREAM_FORMAT)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(
                f"https://www.youtube.com/watch?v={video_id}", download=False)
    except Exception as exc:
        raise _friendly(exc) from None
    url = info.get("url")
    if not url:
        raise YouTubeError("No playable stream with both audio and video was found.")
    headers = dict(info.get("http_headers") or {})
    headers["User-Agent"] = USER_AGENT
    headers.pop("Cookie", None)
    return Stream(
        video_id=video_id,
        title=info.get("title") or video_id,
        url=url,
        duration=int(info["duration"]) if info.get("duration") else None,
        http_headers=headers,
        channel=info.get("channel") or info.get("uploader") or "",
    )


# --------------------------------------------------------------------------
# Plain HTTP (thumbnails and the stream relay)
# --------------------------------------------------------------------------

def make_session(proxy: str | None) -> requests.Session:
    """A requests session that never reads cookies, .netrc or env settings."""
    s = requests.Session()
    s.trust_env = False  # ignore .netrc and environment config...
    s.headers.clear()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "*/*",
                      "Accept-Language": "en-US,en;q=0.9"})
    s.cookies.set_policy(_NoCookies())
    # trust_env=False also drops the CA-bundle env vars; keep honoring those
    # (needed behind corporate / antivirus TLS inspection).
    ca_bundle = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("SSL_CERT_FILE")
    if ca_bundle and os.path.isfile(ca_bundle):
        s.verify = ca_bundle
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    else:
        # ...but keep honoring the OS proxy settings, like yt_dlp does, so all
        # traffic takes the same route.
        s.proxies = _system_proxies()
    return s


def _system_proxies() -> dict:
    import urllib.request
    found = urllib.request.getproxies()
    return {k: v for k, v in found.items() if k in ("http", "https")}


class _NoCookies(http.cookiejar.DefaultCookiePolicy):
    """Refuse to store any cookie a server tries to set."""

    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False


def fetch_thumbnail(session: requests.Session, result: SearchResult, size=(320, 180)):
    """Download a thumbnail into memory and return a PIL image (never touches disk)."""
    from PIL import Image

    resp = session.get(result.thumbnail_url, timeout=15)
    resp.raise_for_status()
    if len(resp.content) > 2_000_000:
        raise YouTubeError("Thumbnail too large")
    img = Image.open(io.BytesIO(resp.content))
    img = img.convert("RGB")
    img.thumbnail(size)
    return img
