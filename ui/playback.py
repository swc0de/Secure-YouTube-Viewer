"""Playback controller: everything between the player view and libVLC.

It owns the Player, the proxy relay, the current video's formats /
subtitles / chapters, the play queue (for autoplay), the mini player and the
playback settings. All settings live in a PlaybackSettings object in memory:
nothing is written anywhere, and everything resets when the app closes.

Streams: up to 720p YouTube serves one file with audio and video. Above that
the video and audio are separate; VLC plays them together by opening the
audio as an "input slave", so no ffmpeg (and no temporary files) are needed.
Subtitles are SRT straight from YouTube, opened the same way. With a proxy
set, every one of those URLs is routed through the local relay, so VLC never
connects to the internet itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from tkinter import messagebox

import theme
import youtube
from player import ADJUST_RANGES, MAX_VOLUME, Player, VLCUnavailable, vlc_install_help
from relay import StreamRelay

from .pip import MiniPlayer

SPEEDS = (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
VOLUME_STEP = 5


def _default_adjust():
    return {k: d for k, (_lo, _hi, d) in ADJUST_RANGES.items()}


@dataclass
class PlaybackSettings:
    """Every player setting. In memory only; reset when the app closes."""
    quality: str = youtube.AUTO
    rate: float = 1.0
    volume: int = 80
    muted: bool = False
    boost: bool = False
    loop: bool = False
    autoplay: bool = True
    subtitle_lang: str | None = None   # None = captions off
    last_subtitle_lang: str | None = None
    audio_lang: str | None = None      # None = the video's default track
    adjust: dict = field(default_factory=_default_adjust)
    aspect: str = "fit"
    audio_delay: int = 0               # ms
    subtitle_delay: int = 0            # ms


class Playback:
    def __init__(self, app):
        self.app = app
        self.root = app.root
        self.view = app.player_view
        self.s = PlaybackSettings()
        self.player: Player | None = None
        self.relay = StreamRelay(lambda: youtube.make_session(self._relay_proxy))
        self._relay_proxy: str | None = None
        self.current: youtube.SearchResult | None = None
        self.info: youtube.VideoInfo | None = None
        self.selection: youtube.Selection | None = None
        self.subtitle: youtube.Subtitle | None = None
        self.queue: list = []
        self.ab: list = [None, None]          # seconds
        self.pip: MiniPlayer | None = None
        self._proxy_used = None
        self._gen = 0
        self._tick_job = None
        self._started = False       # VLC reported playing / paused for this load
        self._after_start = {}      # applied once VLC has started (pause, delays)
        self._error_shown = False
        self._ended_handled = False
        self._tip_job = None

    # ------------------------------------------------------------ helpers

    @property
    def active(self) -> bool:
        """Is anything loaded (in the player view or the mini player)?"""
        return self.player is not None and self.current is not None

    def _visible(self) -> bool:
        return self.app.current_view == "player" or self.pip is not None

    def ensure_player(self) -> bool:
        if self.player is not None:
            return True
        self.app.show_view("player", animated=False)
        self.root.update_idletasks()
        try:
            self.player = Player(self.view.video_frame)
        except VLCUnavailable:
            self.app.show_view(self.app.view_before_player(), animated=False)
            messagebox.showerror("VLC is not installed", vlc_install_help(), parent=self.root)
            return False
        return True

    def _url(self, url: str | None) -> str | None:
        """Direct URL, or the relay's local URL for it when a proxy is set."""
        if not url:
            return None
        if self._proxy_used:
            return self.relay.register(url, self.info.http_headers)
        return url

    # ------------------------------------------------------------ loading

    def play(self, result: youtube.SearchResult, queue=None):
        if not youtube.is_video_id(result.video_id):
            return
        if self.pip is not None:
            self.exit_pip(restore=False)
        if not self.ensure_player():
            return
        self._gen += 1
        gen = self._gen
        self.current = result
        if queue is not None:
            self.queue = list(queue)
        elif not any(r.video_id == result.video_id for r in self.queue):
            self.queue = []
        self.stop()
        self.info = None
        self.selection = None
        self.subtitle = None
        self.ab = [None, None]
        known = result.title != result.video_id
        self.view.set_loading(result.title if known else "Loading…", result.channel)
        self._push_bar()
        proxy = self.app.proxy
        self.app.worker.submit(youtube.resolve_video, result.video_id, proxy,
                               on_ok=lambda info: self._on_info(gen, proxy, info),
                               on_err=lambda exc: self._on_error(gen, exc))

    def _on_info(self, gen, proxy, info: youtube.VideoInfo):
        if gen != self._gen or not self._visible():
            return
        if proxy != self.app.proxy:
            return  # proxy changed while resolving; playback was cancelled
        self.info = info
        self._proxy_used = proxy
        self._relay_proxy = proxy
        self.view.title.configure(text=info.title)
        self.view.set_channel(info.channel or (self.current.channel if self.current else ""))
        self.view.set_route(bool(proxy))
        # Keep the chosen caption language from video to video, if offered.
        self.subtitle = self._find_subtitle(self.s.subtitle_lang) if self.s.subtitle_lang else None
        if self.s.audio_lang and self.s.audio_lang not in {t.lang for t in info.audio_tracks()}:
            self.s.audio_lang = None
        self._load(0)

    def _load(self, start_ms=0, paused=False):
        """(Re)open the current video with the current quality / audio / subtitles."""
        try:
            self.selection = self.info.select(self.s.quality, self.s.audio_lang)
        except youtube.YouTubeError as exc:
            self._on_error(self._gen, exc)
            return
        sel = self.selection
        self.relay.clear()
        main = self._url(sel.main.url)
        audio = self._url(sel.audio_slave.url) if sel.audio_slave else None
        sub = self._url(self.subtitle.url) if self.subtitle else None
        p = self.player
        p.set_rate(self.s.rate)
        p.set_mute(self.s.muted)
        p.set_volume(self._effective_volume())
        p.set_adjust(self.s.adjust)
        self._apply_aspect()
        self._started = False
        self._error_shown = False
        self._ended_handled = False
        self._after_start = {"paused": paused}
        self.view.hide_error()
        self.view.set_busy(True)
        p.play(main, audio_url=audio, subtitle_url=sub, start_ms=start_ms)
        if sel.video is None:
            self.view.show_notice("music", "Audio only",
                                  "Choose a video quality from the quality menu to see the picture.")
        else:
            self.view.hide_notice()
        parts = [sel.label]
        if sel.audio_slave:
            parts.append("video + separate audio")
        self.view.set_stream_info(" · ".join(parts))
        self._push_bar()
        self.panel_sync()
        self.schedule_tick()

    def _on_error(self, gen, exc):
        if gen != self._gen:
            return
        current = self.current
        self.view.show_error(
            "Can't play this video", str(exc),
            actions=[("Try again", lambda: current and self.play(current), True),
                     (self.app.back_label(), self.app.back_to_results, False)])

    def _find_subtitle(self, lang):
        if not self.info or not lang:
            return None
        subs = self.info.subtitles
        for pick in (lambda s: s.lang == lang and not s.auto,
                     lambda s: s.lang == lang and s.original,
                     lambda s: s.lang == lang,
                     lambda s: s.lang.split("-")[0] == lang.split("-")[0] and not s.auto):
            found = next((s for s in subs if pick(s)), None)
            if found:
                return found
        return None

    def stop(self):
        if self.player:
            self.player.stop()
        self.relay.clear()
        self.view.hide_up_next()

    def unload(self):
        """Leave the player: stop and forget the video."""
        self._gen += 1  # cancel any lookup that is still running
        if self.pip is not None:
            self.exit_pip(restore=False)
        self.stop()
        self.current = None
        self.info = None
        self.view.set_busy(False)
        self.view.hide_notice()

    # ------------------------------------------------------------- tick

    def schedule_tick(self):
        if self._tick_job is None:
            ms = theme.TICK_AB_MS if self.ab[1] is not None else theme.TICK_MS
            self._tick_job = self.root.after(ms, self._tick)

    def _tick(self):
        self._tick_job = None
        if self.player is None or self.current is None or not self._visible():
            return
        p = self.player
        state = p.state()
        playing = p.is_playing()
        if not self._started and (playing or state == p.vlc.State.Paused):
            self._started = True
            self.view.set_busy(False)
            p.set_audio_delay(self.s.audio_delay)
            p.set_subtitle_delay(self.s.subtitle_delay)
            if self._after_start.pop("paused", False):
                p.set_paused(True)
        time_ms, length_ms = p.time_ms(), p.length_ms()
        if not length_ms and self.info and self.info.duration:
            length_ms = self.info.duration * 1000
        # A-B repeat
        a, b = self.ab
        if a is not None and b is not None and playing and time_ms >= b * 1000:
            p.set_time(int(a * 1000))
        if p.is_ended() and not self._ended_handled:
            self._ended_handled = True
            self._on_ended()
        if p.is_error() and not self._error_shown:
            self._error_shown = True
            message = ("VLC could not play the stream. The link may have expired, or the "
                       "connection / proxy was refused.")
            current = self.current
            self.view.show_error(
                "Playback failed", message,
                actions=[("Try again", lambda: current and self.play(current), True),
                         (self.app.back_label(), self.app.back_to_results, False)])
            self.app.toast(message, "error", "Playback failed")
        chapter = self.info.chapter_at(time_ms / 1000) if self.info else None
        self.view.update_state(position=p.position(), time_ms=time_ms, length_ms=length_ms,
                               playing=playing, chapter_title=chapter.title if chapter else "")
        if self.pip is not None:
            self.pip.set_state(p.position(), playing)
        self.schedule_tick()

    def _on_ended(self):
        if self.s.loop:
            self._load(0)
            return
        nxt = self._next_item()
        if self.s.autoplay and nxt is not None:
            if self.pip is not None:
                self.play_next()
            else:
                self.view.show_up_next(nxt.title, theme.UP_NEXT_S, self.play_next, lambda: None)

    # ------------------------------------------------------------- queue

    def _next_item(self):
        if not self.current or not self.queue:
            return None
        ids = [r.video_id for r in self.queue]
        try:
            i = ids.index(self.current.video_id)
        except ValueError:
            return None
        return self.queue[i + 1] if i + 1 < len(self.queue) else None

    def play_next(self):
        nxt = self._next_item()
        if nxt is None:
            self.app.toast("This is the last video in the list.", "info")
            return
        in_pip = self.pip is not None
        if in_pip:
            self._play_in_pip(nxt)
        else:
            self.play(nxt)

    def _play_in_pip(self, result):
        """Autoplay inside the mini player: load the next video without leaving it."""
        self._gen += 1
        gen = self._gen
        self.current = result
        self.stop()
        self.info = None
        self.subtitle = None
        self.ab = [None, None]
        self.pip.title(f"Mini player · {result.title}")
        self.view.set_loading(result.title, result.channel)
        self.view.set_busy(False)
        self.view.show_notice("pip", "Playing in the mini player", "",
                              actions=[("Bring it back", lambda: self.exit_pip(restore=True), True)])
        proxy = self.app.proxy
        self.app.worker.submit(youtube.resolve_video, result.video_id, proxy,
                               on_ok=lambda info: self._on_info(gen, proxy, info),
                               on_err=lambda exc: self._on_error(gen, exc))

    # ------------------------------------------------------------ actions

    def handle(self, name, *args):
        """Control bar / keyboard actions."""
        if name == "panel":
            self.panel_change(*args)
            return
        if self.player is None or self.current is None:
            return
        x = args[0] if args else None
        actions = {
            "toggle": self.toggle_pause,
            "seek": lambda: self.seek(x),
            "volume": lambda: self.set_volume(x),
            "mute": self.toggle_mute,
            "skip_back": lambda: self.seek_by(-10000),
            "skip_fwd": lambda: self.seek_by(10000),
            "next": self.play_next,
            "loop": self.toggle_loop,
            "ab": self.cycle_ab,
            "captions": lambda: self.captions_menu(x),
            "speed": lambda: self.speed_menu(x),
            "quality": lambda: self.quality_menu(x),
            "chapters": lambda: self.chapters_menu(x),
            "settings": self.toggle_panel,
            "pip": self.toggle_pip,
            "fullscreen": self.app.toggle_fullscreen,
        }
        action = actions.get(name)
        if action:
            action()

    def toggle_pause(self):
        if self.player:
            self.player.toggle_pause()
            self.view.poke()
            self.schedule_tick()

    def seek(self, fraction):
        if self.player:
            self.player.set_position(fraction)
            self.view.poke()

    def seek_by(self, delta_ms):
        if self.player:
            self.player.seek_by(delta_ms)
            self.view.poke()

    def seek_to(self, seconds):
        if self.player:
            self.player.set_time(int(seconds * 1000))
            self.view.poke()

    def jump_percent(self, pct):
        if self.player:
            self.player.set_position(pct / 100)
            self.view.poke()

    def frame_step(self, forward=True):
        p = self.player
        if not p:
            return
        if forward:
            p.next_frame()
        else:
            # VLC 3 can only step forwards exactly. Backwards, it seeks one frame
            # back and shows the closest frame it can decode there.
            fps = self.selection.fps if self.selection else 30.0
            p.set_paused(True)
            p.set_time(max(0, p.time_ms() - int(1000 / fps)))
        self.view.poke()
        self.schedule_tick()

    # -- volume -----------------------------------------------------------

    def _max_volume(self):
        return MAX_VOLUME if self.s.boost else 100

    def _effective_volume(self):
        return min(self.s.volume, self._max_volume())

    def set_volume(self, volume):
        self.s.volume = int(min(max(volume, 0), self._max_volume()))
        self.s.muted = self.s.volume == 0 and self.s.muted
        if self.player:
            self.player.set_mute(self.s.muted)
            self.player.set_volume(self.s.volume)
        self._push_bar()

    def change_volume(self, delta):
        self.s.muted = False
        self.set_volume(self.s.volume + delta)
        self.view.poke()
        if self._tip_job:
            self.root.after_cancel(self._tip_job)
        self.view._tip(f"Volume {self.s.volume}%", self.view.controls.button_center("volume"))
        self._tip_job = self.root.after(1200, self._hide_tip)

    def _hide_tip(self):
        self._tip_job = None
        self.view._tip("", 0)

    def toggle_mute(self):
        self.s.muted = not self.s.muted
        if self.player:
            self.player.set_mute(self.s.muted)
        self._push_bar()
        self.app.toast("Muted" if self.s.muted else "Sound on", "info")

    # -- loop / A-B ----------------------------------------------------------

    def toggle_loop(self):
        self.set_loop(not self.s.loop)

    def set_loop(self, on):
        self.s.loop = bool(on)
        self._push_bar()
        self.panel_sync()
        self.app.toast("Loop is on: the video will repeat." if self.s.loop else "Loop is off.", "info")

    def cycle_ab(self):
        """A-B repeat: first press marks A, second marks B (loop starts), third clears."""
        a, b = self.ab
        if a is None:
            self.set_ab_a()
        elif b is None:
            self.set_ab_b()
        else:
            self.clear_ab()

    def _now_s(self):
        return self.player.time_ms() / 1000 if self.player else 0.0

    def set_ab_a(self):
        self.ab = [self._now_s(), None]
        self._ab_changed(f"A set at {_mmss(self.ab[0])}. Press B again to mark the end.")

    def set_ab_b(self):
        a = self.ab[0]
        now = self._now_s()
        if a is None:
            self.app.toast("Set point A first.", "warning")
            return
        if now <= a + 0.5:
            self.app.toast("Point B must come after point A.", "warning")
            return
        self.ab = [a, now]
        self._ab_changed(f"Repeating {_mmss(a)} – {_mmss(now)}.")

    def clear_ab(self):
        self.ab = [None, None]
        self._ab_changed("A-B repeat is off.")

    def _ab_changed(self, message):
        self._push_bar()
        self.panel_sync()
        self.app.toast(message, "info", "A-B repeat")

    # -- speed ---------------------------------------------------------------

    def set_rate(self, rate):
        self.s.rate = rate
        if self.player:
            self.player.set_rate(rate)
        self._push_bar()

    def step_rate(self, direction):
        i = min(range(len(SPEEDS)), key=lambda k: abs(SPEEDS[k] - self.s.rate))
        i = min(max(i + direction, 0), len(SPEEDS) - 1)
        self.set_rate(SPEEDS[i])
        self.app.toast(f"Speed {SPEEDS[i]:g}×", "info")

    def speed_menu(self, x):
        items = [("Normal" if r == 1 else f"{r:g}×", r, abs(r - self.s.rate) < 1e-6, "")
                 for r in SPEEDS]
        self.view.show_menu("speed", "Playback speed", items, self.set_rate, x)

    # -- quality / audio track --------------------------------------------------

    def quality_menu(self, x):
        if not self.info:
            return
        items = []
        for q in self.info.qualities():
            if q == youtube.AUTO:
                current = self.selection.label if self.selection else ""
                items.append(("Auto", q, self.s.quality == q, f"({current})" if current else ""))
            elif q == youtube.AUDIO_ONLY:
                items.append(("Audio only", q, self.s.quality == q, ""))
            else:
                h = int(q)
                tag = "4K" if h >= 2160 else ("HD" if h >= 720 else "")
                items.append((youtube.quality_label(h), q, self.s.quality == q, tag))
        self.view.show_menu("quality", "Quality", items, self.set_quality, x)

    def set_quality(self, quality):
        self.s.quality = quality
        self._reload("Quality: " + ("Auto" if quality == youtube.AUTO else
                                    "Audio only" if quality == youtube.AUDIO_ONLY else f"{quality}p"))

    def set_audio_track(self, lang):
        if lang == self.s.audio_lang:
            return
        self.s.audio_lang = lang
        name = next((t.name for t in self.info.audio_tracks() if t.lang == lang), lang)
        self._reload(f"Audio track: {name}")

    def _reload(self, message):
        """Re-open the stream (new quality / audio) at the same position."""
        if not self.info or not self.player:
            return
        p = self.player
        position = p.time_ms() if self._started else 0
        paused = p.is_paused()
        ab = list(self.ab)
        self._load(position, paused=paused)
        self.ab = ab
        self.app.toast(message, "info")

    # -- subtitles ---------------------------------------------------------------

    def captions_menu(self, x):
        if not self.info:
            return
        items = [("Off", None, self.subtitle is None, "")]
        for sub in self.info.subtitles:
            items.append((sub.name, sub, self.subtitle == sub, ""))
        self.view.show_menu("captions", "Subtitles / CC", items, self.set_subtitle, x)

    def set_subtitle(self, sub):
        self.subtitle = sub
        self.s.subtitle_lang = sub.lang if sub else None
        if sub:
            self.s.last_subtitle_lang = sub.lang
        if self.player and self._started:
            self.player.set_subtitle(self._url(sub.url) if sub else None)
            self.player.set_subtitle_delay(self.s.subtitle_delay)
        self._push_bar()
        self.app.toast(f"Subtitles: {sub.name}" if sub else "Subtitles off", "info")

    def toggle_captions(self):
        if not self.info:
            return
        if self.subtitle is not None:
            self.set_subtitle(None)
            return
        sub = self._find_subtitle(self.s.last_subtitle_lang) if self.s.last_subtitle_lang else None
        if sub is None:
            subs = self.info.subtitles
            sub = next((s for s in subs if not s.auto), None) or next((s for s in subs if s.original), None)
        if sub is None:
            self.app.toast("This video has no subtitles.", "info")
            return
        self.set_subtitle(sub)

    # -- chapters -----------------------------------------------------------------

    def chapters_menu(self, x=None):
        if not self.info or not self.info.chapters:
            self.app.toast("This video has no chapters.", "info")
            return
        if x is None:
            x = self.view.controls.button_center("settings")
        now = self._now_s()
        current = self.info.chapter_at(now)
        items = [(f"{_mmss(c.start)}  {_clip(c.title, 26)}", c, c == current, "")
                 for c in self.info.chapters]
        self.view.show_menu("chapters", f"Chapters ({len(self.info.chapters)})", items,
                            lambda c: self.seek_to(c.start), x)

    # -- settings panel --------------------------------------------------------------

    def toggle_panel(self):
        self.panel_sync()
        self.view.toggle_panel()

    def panel_sync(self):
        tracks = self.info.audio_tracks() if self.info else []
        current_lang = self.selection.audio.language if self.selection and self.selection.audio else None
        self.view.panel.set_state(self.s, tracks, self.s.audio_lang or current_lang, tuple(self.ab),
                                  has_chapters=bool(self.info and self.info.chapters))

    def panel_change(self, key, value):
        p = self.player
        if key == "adjust":
            name, v = value
            self.s.adjust[name] = float(v)
            if p:
                p.set_adjust(self.s.adjust)
            self.panel_sync()
        elif key == "adjust_reset":
            self.s.adjust = _default_adjust()
            if p:
                p.set_adjust(self.s.adjust)
            self.panel_sync()
        elif key == "aspect":
            self.s.aspect = value
            self._apply_aspect()
        elif key == "audio_delay":
            self.s.audio_delay = int(value)
            if p:
                p.set_audio_delay(self.s.audio_delay)
            self.panel_sync()
        elif key == "subtitle_delay":
            self.s.subtitle_delay = int(value)
            if p:
                p.set_subtitle_delay(self.s.subtitle_delay)
            self.panel_sync()
        elif key == "delay_reset":
            self.s.audio_delay = self.s.subtitle_delay = 0
            if p:
                p.set_audio_delay(0)
                p.set_subtitle_delay(0)
            self.panel_sync()
        elif key == "audio_track":
            self.set_audio_track(value)
        elif key == "loop":
            self.set_loop(value)
        elif key == "autoplay":
            self.s.autoplay = bool(value)
            self.app.toast("Autoplay next is on." if value else "Autoplay next is off.", "info")
        elif key == "boost":
            self.s.boost = bool(value)
            if not self.s.boost and self.s.volume > 100:
                self.set_volume(100)
            self._push_bar()
        elif key == "ab_a":
            self.set_ab_a()
        elif key == "ab_b":
            self.set_ab_b()
        elif key == "ab_clear":
            self.clear_ab()
        elif key == "chapters":
            self.chapters_menu()
        elif key == "pip":
            self.toggle_pip()
        elif key == "shortcuts":
            self.view.close_panel()
            self.view.toggle_shortcuts()

    def _apply_aspect(self):
        if self.player:
            w, h = self.view.stage_size()
            self.player.set_aspect(self.s.aspect, w, h)

    def on_stage_resized(self):
        if self.s.aspect == "fill":
            self._apply_aspect()

    # -- mini player ------------------------------------------------------------------

    def toggle_pip(self):
        if self.pip is not None:
            self.exit_pip(restore=True)
        else:
            self.enter_pip()

    def enter_pip(self):
        if self.player is None or self.current is None or self.pip is not None:
            return
        if self.app.is_fullscreen:
            self.app.toggle_fullscreen()
        self.view.close_panel()
        self.view.close_menu()
        title = self.info.title if self.info else self.current.title
        self.pip = MiniPlayer(self.root, title, on_toggle=self.toggle_pause,
                              on_restore=lambda: self.exit_pip(restore=True),
                              on_close=lambda: self.exit_pip(restore=True, pause=True),
                              icon_photo=getattr(self.root, "_app_icon", None))
        self.app.bind_player_keys(self.pip)
        self.pip.update_idletasks()
        self.player.move_to(self.pip.video_frame)
        self.view.show_notice("pip", "Playing in the mini player",
                              "Keep browsing; the video keeps playing on top of other windows.",
                              actions=[("Bring it back", lambda: self.exit_pip(restore=True), True)])
        self.schedule_tick()

    def exit_pip(self, restore=True, pause=False):
        if self.pip is None:
            return
        pip, self.pip = self.pip, None
        if self.player is not None:
            if pause and self.player.is_playing():
                self.player.set_paused(True)
            self.player.move_to(self.view.video_frame)
        pip.destroy()
        self.view.hide_notice()
        if self.selection is not None and self.selection.video is None:
            self.view.show_notice("music", "Audio only",
                                  "Choose a video quality from the quality menu to see the picture.")
        if restore:
            self.app.show_view("player")
        elif self.app.current_view != "player":
            self.stop()
        self.schedule_tick()

    # ------------------------------------------------------------------ view

    def _push_bar(self):
        info = self.info
        self.view.controls.set_state(
            volume=self.s.volume, muted=self.s.muted, max_volume=self._max_volume(),
            rate=self.s.rate, loop=self.s.loop, ab=tuple(self.ab),
            captions=self.subtitle is not None,
            has_captions=bool(info and info.subtitles),
            chapters=list(info.chapters) if info else [],
            quality_text=(self.selection.label.replace("Audio only", "Audio")
                          if self.selection else ""),
            has_next=self._next_item() is not None)

    def close(self):
        if self._tick_job:
            self.root.after_cancel(self._tick_job)
            self._tick_job = None
        if self.pip is not None:
            self.pip.destroy()
            self.pip = None
        if self.player:
            self.player.release()
            self.player = None
        self.relay.shutdown()


def _clip(text, n):
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _mmss(seconds):
    seconds = int(seconds or 0)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
