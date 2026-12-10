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
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlencode, urlparse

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
# Formats are chosen by this app (see VideoInfo.select), not by yt_dlp, so it
# only needs to list them. This selector just keeps extract_info from failing.
LIST_FORMATS = "bv*+ba/b"

# The quality menu. Above 720p YouTube only serves separate video and audio
# streams; those are played as one by giving VLC the audio as an input slave.
QUALITY_LADDER = (2160, 1440, 1080, 720, 480, 360)
AUTO = "auto"
AUDIO_ONLY = "audio"
AUTO_MAX_HEIGHT = 1080   # "Auto" picks the best quality up to this
# Prefer codecs every VLC build decodes well (in hardware where possible).
_VCODEC_RANK = ("avc1", "vp9", "vp09", "av01")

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
    view_count: int | None = None
    timestamp: int | None = None   # upload time (approximate, from "3 days ago")

    @property
    def thumbnail_url(self) -> str:
        # Built from the validated ID only, so we never follow arbitrary URLs.
        return f"https://i.ytimg.com/vi/{self.video_id}/mqdefault.jpg"


@dataclass(frozen=True)
class MediaFormat:
    format_id: str
    url: str
    ext: str
    vcodec: str | None       # None for audio-only formats
    acodec: str | None       # None for video-only formats
    height: int | None       # quality class: 1080 for "1080p", also for 1920x800
    fps: float | None
    tbr: float | None        # bitrate in kbit/s
    language: str | None
    note: str

    @property
    def has_video(self) -> bool:
        return self.vcodec is not None

    @property
    def has_audio(self) -> bool:
        return self.acodec is not None


@dataclass(frozen=True)
class Subtitle:
    lang: str
    name: str
    url: str
    auto: bool         # automatic captions (speech recognition / auto-translated)
    original: bool = False  # the original-language automatic captions


@dataclass(frozen=True)
class Chapter:
    start: float
    end: float
    title: str


@dataclass(frozen=True)
class AudioTrack:
    lang: str
    name: str
    default: bool


@dataclass(frozen=True)
class Selection:
    """What to give VLC: one URL, or a video URL plus an audio slave."""
    quality: str                  # a QUALITY_LADDER height as text, AUTO or AUDIO_ONLY
    video: MediaFormat | None
    audio: MediaFormat | None

    @property
    def main(self) -> MediaFormat:
        return self.video or self.audio

    @property
    def audio_slave(self) -> MediaFormat | None:
        return self.audio if self.video is not None else None

    @property
    def height(self) -> int | None:
        return self.video.height if self.video else None

    @property
    def fps(self) -> float:
        return (self.video.fps if self.video and self.video.fps else 0) or 30.0

    @property
    def label(self) -> str:
        if self.video is None:
            return "Audio only"
        return quality_label(self.video.height)


def quality_label(height) -> str:
    if height is None:
        return "Audio only"
    return f"{height}p"


@dataclass
class VideoInfo:
    """Everything the player needs about one video. Kept in memory only."""
    video_id: str
    title: str
    channel: str
    duration: int | None
    http_headers: dict
    formats: list[MediaFormat]
    subtitles: list[Subtitle]
    chapters: list[Chapter]

    # -- quality ------------------------------------------------------------

    def qualities(self) -> list[str]:
        """Menu entries the video really offers: AUTO, heights high to low, AUDIO_ONLY."""
        heights = {f.height for f in self.formats if f.has_video and f.height}
        out = [AUTO] + [str(h) for h in QUALITY_LADDER if h in heights]
        if any(f.has_audio for f in self.formats):
            out.append(AUDIO_ONLY)
        return out

    def select(self, quality: str = AUTO, audio_lang: str | None = None) -> Selection:
        """Pick the formats for a menu entry. Falls back to the closest lower quality."""
        if quality == AUDIO_ONLY:
            audio = self._best_audio(audio_lang)
            if audio is not None:
                return Selection(AUDIO_ONLY, None, audio)
            quality = AUTO
        heights = sorted({f.height for f in self.formats if f.has_video and f.height},
                         reverse=True)
        if not heights:
            raise YouTubeError("No playable video stream was found.")
        if quality == AUTO:
            limit = AUTO_MAX_HEIGHT
        else:
            try:
                limit = int(quality)
            except ValueError:
                limit = AUTO_MAX_HEIGHT
        target = next((h for h in heights if h <= limit), heights[-1])
        candidates = [f for f in self.formats if f.has_video and f.height == target]
        audio = self._best_audio(audio_lang)
        muxed = [f for f in candidates if f.has_audio]
        video_only = [f for f in candidates if not f.has_audio]
        # A muxed file carries the default audio track. Use it unless another
        # language was chosen (then: video-only + that audio as a slave).
        muxed_lang = muxed[0].language if muxed else None
        if muxed and muxed_lang is None:
            default = self._best_audio(None)
            muxed_lang = default.language if default else None
        if muxed and (audio_lang is None or audio is None or not video_only
                      or muxed_lang is None or muxed_lang == audio.language):
            return Selection(quality, max(muxed, key=lambda f: f.tbr or 0), None)
        if audio is None:
            if muxed:
                return Selection(quality, max(muxed, key=lambda f: f.tbr or 0), None)
            raise YouTubeError("No audio stream was found for this video.")
        video = min(video_only, key=_video_rank)
        return Selection(quality, video, audio)

    # -- audio --------------------------------------------------------------

    def audio_tracks(self) -> list[AudioTrack]:
        """Distinct audio languages (dubbed tracks). One entry means "no choice"."""
        tracks: dict[str, AudioTrack] = {}
        for f in self.formats:
            if f.has_video or not f.has_audio:
                continue
            lang = f.language or "und"
            name = (f.note.split(",")[0].strip() or lang)
            default = "default" in f.note or "original" in f.note
            if lang not in tracks or (default and not tracks[lang].default):
                tracks[lang] = AudioTrack(lang, name, default)
        return sorted(tracks.values(), key=lambda t: (not t.default, t.name.lower()))

    def _best_audio(self, lang: str | None) -> MediaFormat | None:
        audio = [f for f in self.formats if f.has_audio and not f.has_video]
        if not audio:
            return None
        if lang:
            chosen = [f for f in audio if (f.language or "und") == lang]
            audio = chosen or audio
        if len({f.language for f in audio}) > 1:  # default / original track first
            default = [f for f in audio if "default" in f.note or "original" in f.note]
            audio = default or audio
        plain = [f for f in audio if "DRC" not in f.note]  # skip dynamic-range-compressed copies
        audio = plain or audio
        return max(audio, key=lambda f: ((f.acodec or "").startswith("mp4a"), f.tbr or 0))

    # -- chapters -----------------------------------------------------------

    def chapter_at(self, seconds: float) -> Chapter | None:
        for chapter in self.chapters:
            if chapter.start <= seconds < chapter.end:
                return chapter
        return None


def _video_rank(f: MediaFormat):
    codec = (f.vcodec or "").split(".")[0]
    rank = _VCODEC_RANK.index(codec) if codec in _VCODEC_RANK else len(_VCODEC_RANK)
    return (rank, -(f.fps or 0), -(f.tbr or 0))


def _quality_class(f: dict) -> int | None:
    m = re.match(r"(\d{3,4})p", f.get("format_note") or "")
    if m:
        return int(m.group(1))
    w, h = f.get("width"), f.get("height")
    if w and h:
        return min(w, h)
    return h


def _safe_url(url) -> bool:
    """Only https URLs are ever handed to VLC or the relay."""
    try:
        parsed = urlparse(url or "")
    except ValueError:
        return False
    return parsed.scheme == "https" and bool(parsed.hostname)


def _is_youtube_text_url(url) -> bool:
    try:
        parsed = urlparse(url or "")
    except ValueError:
        return False
    return parsed.scheme == "https" and parsed.hostname in _YT_HOSTS


def parse_video_info(info: dict) -> VideoInfo:
    """Turn a yt_dlp info dict into a VideoInfo (no network access)."""
    video_id = info.get("id") or ""
    if not is_video_id(video_id):
        raise YouTubeError("YouTube returned an unexpected video ID.")
    formats = []
    for f in info.get("formats") or []:
        vcodec = f.get("vcodec")
        acodec = f.get("acodec")
        vcodec = None if vcodec in (None, "none") else vcodec
        acodec = None if acodec in (None, "none") else acodec
        if not vcodec and not acodec:
            continue  # storyboards
        # Plain progressive HTTPS only: no HLS/DASH manifests.
        if f.get("protocol") not in ("https", "http") or not _safe_url(f.get("url")):
            continue
        formats.append(MediaFormat(
            format_id=str(f.get("format_id") or ""),
            url=f["url"],
            ext=f.get("ext") or "",
            vcodec=vcodec,
            acodec=acodec,
            height=_quality_class(f) if vcodec else None,
            fps=float(f["fps"]) if f.get("fps") else None,
            tbr=float(f.get("tbr") or f.get("abr") or f.get("vbr") or 0) or None,
            language=f.get("language"),
            note=f.get("format_note") or "",
        ))
    headers = {}
    for f in info.get("formats") or []:
        if f.get("http_headers"):
            headers = dict(f["http_headers"])
            break
    headers.update(info.get("http_headers") or {})
    headers["User-Agent"] = USER_AGENT
    for name in list(headers):
        if name.lower() == "cookie":
            del headers[name]
    return VideoInfo(
        video_id=video_id,
        title=info.get("title") or video_id,
        channel=info.get("channel") or info.get("uploader") or "",
        duration=int(info["duration"]) if info.get("duration") else None,
        http_headers=headers,
        formats=formats,
        subtitles=_parse_subtitles(info),
        chapters=_parse_chapters(info),
    )


def _pick_sub_url(entries) -> str | None:
    by_ext = {e.get("ext"): e.get("url") for e in entries or [] if _is_youtube_text_url(e.get("url"))}
    # SRT straight from YouTube: VLC reads it natively, no conversion needed.
    return by_ext.get("srt") or by_ext.get("vtt")


def _parse_subtitles(info: dict) -> list[Subtitle]:
    subs: list[Subtitle] = []
    for lang, entries in (info.get("subtitles") or {}).items():
        if lang == "live_chat":
            continue
        url = _pick_sub_url(entries)
        if url:
            name = (entries[0].get("name") if entries else None) or lang
            subs.append(Subtitle(lang, name, url, auto=False))
    subs.sort(key=lambda s: s.name.lower())
    auto = info.get("automatic_captions") or {}
    originals = [lang for lang in auto if lang.endswith("-orig")]
    covered = set()
    for lang in originals:
        url = _pick_sub_url(auto[lang])
        base = lang[:-5]
        if url:
            name = (auto[lang][0].get("name") or base).replace(" (Original)", "")
            subs.append(Subtitle(base, f"{name} (auto-generated)", url, auto=True, original=True))
            covered.add(base)
    translated = []
    for lang, entries in auto.items():
        if lang.endswith("-orig") or lang in covered:
            continue
        url = _pick_sub_url(entries)
        if url:
            name = (entries[0].get("name") if entries else None) or lang
            translated.append(Subtitle(lang, f"{name} (auto-translated)", url, auto=True))
    translated.sort(key=lambda s: s.name.lower())
    return subs + translated


def _parse_chapters(info: dict) -> list[Chapter]:
    chapters = []
    for c in info.get("chapters") or []:
        try:
            start, end = float(c["start_time"]), float(c["end_time"])
        except (KeyError, TypeError, ValueError):
            continue
        if end > start:
            chapters.append(Chapter(start, end, (c.get("title") or "").strip() or "Chapter"))
    return chapters if len(chapters) > 1 else []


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
        # Turn "3 days ago" in listings into an (approximate) upload time.
        "extractor_args": {"youtubetab": {"approximate_date": [""]},
                           # The app plays plain progressive streams only, so
                           # don't fetch HLS / DASH manifests it would ignore.
                           "youtube": {"skip": ["hls", "dash"]}},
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
    return _entries_to_results(info)


def _int_or_none(value):
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _entries_to_results(info, videos_only=False) -> list[SearchResult]:
    """Turn yt_dlp's flat playlist/search entries into SearchResults.

    videos_only also drops Shorts, live streams and premieres (anything
    without a fixed length), which don't belong in a "top videos" list.
    """
    results, seen = [], set()
    for entry in (info or {}).get("entries") or []:
        if not entry:
            continue
        vid = entry.get("id") or ""
        if not is_video_id(vid) or vid in seen:
            continue  # skip channels/playlists that sneak into results
        if videos_only and ("/shorts/" in (entry.get("url") or "")
                            or not entry.get("duration")
                            or entry.get("live_status") in ("is_live", "is_upcoming")):
            continue
        seen.add(vid)
        results.append(SearchResult(
            video_id=vid,
            title=entry.get("title") or "(untitled)",
            channel=entry.get("channel") or entry.get("uploader") or "",
            duration=_int_or_none(entry.get("duration")),
            view_count=_int_or_none(entry.get("view_count")),
            timestamp=_int_or_none(entry.get("timestamp") or entry.get("release_timestamp")),
        ))
    return results


# --------------------------------------------------------------------------
# Home page: "top videos right now"
# --------------------------------------------------------------------------
#
# YouTube removed its Trending page (/feed/trending) in July 2025, and the
# YouTube Charts site's data API refuses requests that don't come from its own
# web page. What still works through yt_dlp, with no cookies or account:
#
#   * The official chart playlists published by YouTube's "YouTube Music
#     Global Charts" channel (Daily / Weekly Top Music Videos). These are
#     ranked by YouTube itself and updated every day; music only.
#   * YouTube search with filters: uploaded this week (or month), videos only,
#     sorted by view count. YouTube's sort is loose, so we re-rank by the
#     view count it reports.
#
# Each category tries its sources in order. A source that fails or returns
# fewer than HOME_COUNT videos is topped up from the next one, so the page is
# only empty when every source failed.

HOME_COUNT = 25

# Search filter ("sp") values: sort by view count + upload date + type video.
SP_THIS_WEEK = "CAMSBAgDEAE="
SP_THIS_MONTH = "CAMSBAgEEAE="

CHART_DAILY_MUSIC_GLOBAL = "PL4fGSI1pDJn6t3TXLGiiJdD-sZbrG3tG0"   # Daily Top Music Videos - Global
CHART_WEEKLY_MUSIC_GLOBAL = "PL4fGSI1pDJn5kI81J1fYWK5eZRl1zJ5kM"  # Top 100 Music Videos Global
CHARTS_CHANNEL = "YouTube Music Global Charts"


@dataclass(frozen=True)
class FeedSource:
    """One place the home page can get a ranked list of videos from."""
    label: str                       # shown to the user, e.g. "YouTube Charts · ..."
    playlist: str | None = None      # an official chart playlist ID, or...
    queries: tuple[str, ...] = ()    # ...view-sorted searches merged into one list
    sp: str = SP_THIS_WEEK


@dataclass(frozen=True)
class HomeCategory:
    key: str
    label: str
    sources: tuple[FeedSource, ...]


HOME_CATEGORIES: tuple[HomeCategory, ...] = (
    HomeCategory("all", "All", (
        FeedSource("Most viewed uploads this week", queries=("the", "video", "official")),
        FeedSource("Most viewed uploads this month", queries=("the", "video", "official"),
                   sp=SP_THIS_MONTH),
        FeedSource("YouTube Charts · Top Music Videos (Global, weekly)",
                   playlist=CHART_WEEKLY_MUSIC_GLOBAL),
    )),
    HomeCategory("music", "Music", (
        FeedSource("YouTube Charts · Daily Top Music Videos (Global)",
                   playlist=CHART_DAILY_MUSIC_GLOBAL),
        FeedSource("YouTube Charts · Top Music Videos (Global, weekly)",
                   playlist=CHART_WEEKLY_MUSIC_GLOBAL),
        FeedSource("Most viewed music videos this week",
                   queries=("official music video", "official video")),
    )),
    HomeCategory("gaming", "Gaming", (
        FeedSource("Most viewed gaming videos this week", queries=("gaming", "gameplay")),
        FeedSource("Most viewed gaming videos this month", queries=("gaming", "gameplay"),
                   sp=SP_THIS_MONTH),
    )),
    HomeCategory("movies", "Movies & Trailers", (
        FeedSource("Most viewed trailers this week", queries=("official trailer", "teaser trailer")),
        FeedSource("Most viewed trailers this month", queries=("official trailer", "trailer"),
                   sp=SP_THIS_MONTH),
    )),
)
HOME_CATEGORY_KEYS = tuple(c.key for c in HOME_CATEGORIES)


@dataclass
class TopFeed:
    category: str
    videos: list[SearchResult]
    sources: list[str]                                  # labels of the sources used
    failed: list[tuple[str, str]] = field(default_factory=list)  # (label, reason)

    @property
    def used_fallback(self) -> bool:
        return bool(self.failed) or len(self.sources) > 1


def _list_url(url: str, proxy: str | None, limit: int) -> dict:
    opts = _ydl_opts(proxy, extract_flat="in_playlist", noplaylist=False,
                     playlistend=limit, lazy_playlist=False)
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


def fetch_source(source: FeedSource, proxy: str | None,
                 count: int = HOME_COUNT) -> list[SearchResult]:
    """Ranked videos from one source. Raises YouTubeError on failure."""
    try:
        if source.playlist:
            info = _list_url(f"https://www.youtube.com/playlist?list={source.playlist}",
                             proxy, count + 10)
            return _entries_to_results(info, videos_only=True)
        # Several view-sorted searches, run in parallel and merged, so one
        # odd query can't dominate the list.
        urls = [
            "https://www.youtube.com/results?" + urlencode({"search_query": q, "sp": source.sp})
            for q in source.queries
        ]
        with ThreadPoolExecutor(max_workers=len(urls)) as pool:
            infos = list(pool.map(lambda u: _list_url(u, proxy, 40), urls))
    except YouTubeError:
        raise
    except Exception as exc:  # yt_dlp raises many types
        raise _friendly(exc) from None
    merged, seen = [], set()
    for info in infos:
        for video in _entries_to_results(info, videos_only=True):
            if video.video_id not in seen:
                seen.add(video.video_id)
                merged.append(video)
    merged.sort(key=lambda v: v.view_count or 0, reverse=True)
    return merged


def home_category(key: str) -> HomeCategory:
    for category in HOME_CATEGORIES:
        if category.key == key:
            return category
    raise InputError("Unknown category.")


def fetch_top(category: str, proxy: str | None, count: int = HOME_COUNT,
              fetch=None) -> TopFeed:
    """The top `count` videos for a home page category, via the fallback chain.

    `fetch` (default fetch_source) is the per-source loader; tests pass their
    own to simulate failures.
    """
    fetch = fetch or fetch_source
    cat = home_category(category)
    feed = TopFeed(category, [], [])
    seen: set[str] = set()
    for source in cat.sources:
        try:
            videos = fetch(source, proxy, count)
        except Exception as exc:  # noqa: BLE001 - recorded, then the next source is tried
            feed.failed.append((source.label, str(exc) or type(exc).__name__))
            continue
        fresh = [v for v in videos if v.video_id not in seen]
        if not fresh:
            feed.failed.append((source.label, "returned no videos"))
            continue
        if len(videos) < count:
            feed.failed.append((source.label, f"returned only {len(videos)} videos"))
        seen.update(v.video_id for v in fresh)
        feed.videos.extend(fresh)
        feed.sources.append(source.label)
        if len(feed.videos) >= count:
            break
    if not feed.videos:
        reason = feed.failed[-1][1] if feed.failed else "no sources are configured"
        raise YouTubeError(f"None of the {len(cat.sources)} sources for {cat.label} answered. "
                           f"Last error: {reason}")
    feed.videos = feed.videos[:count]
    return feed


def resolve_video(video_id: str, proxy: str | None) -> VideoInfo:
    """Look up a video's formats, subtitles and chapters (nothing is downloaded)."""
    if not is_video_id(video_id):
        raise InputError("Invalid video ID.")
    opts = _ydl_opts(proxy, format=LIST_FORMATS)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(
                f"https://www.youtube.com/watch?v={video_id}", download=False)
    except Exception as exc:
        raise _friendly(exc) from None
    video = parse_video_info(info)
    if not video.formats:
        raise YouTubeError("No playable stream was found for this video.")
    return video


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


def fetch_thumbnail(session: requests.Session, result: SearchResult, size=(320, 180),
                    hires: bool = False):
    """Download a thumbnail into memory and return a PIL image (never touches disk).

    hires asks for the large 16:9 frame (used by the home page's featured
    video) and falls back to the 4:3 "hq" image, cropped to 16:9.
    """
    from PIL import Image

    if not is_video_id(result.video_id):
        raise InputError("Invalid video ID.")
    if hires:
        # Built from the validated ID only, never from a URL YouTube sent us.
        for name, crop in (("maxresdefault", False), ("hqdefault", True)):
            resp = session.get(f"https://i.ytimg.com/vi/{result.video_id}/{name}.jpg", timeout=15)
            if resp.status_code == 200:
                break
        else:
            crop = False
            resp = session.get(result.thumbnail_url, timeout=15)
    else:
        crop = False
        resp = session.get(result.thumbnail_url, timeout=15)
    resp.raise_for_status()
    if len(resp.content) > 2_000_000:
        raise YouTubeError("Thumbnail too large")
    img = Image.open(io.BytesIO(resp.content))
    img = img.convert("RGB")
    if crop:  # 4:3 frame with black bars: keep the 16:9 middle
        w, h = img.size
        band = int(w * 9 / 16)
        top = (h - band) // 2
        img = img.crop((0, top, w, top + band))
    img.thumbnail(size)
    return img
