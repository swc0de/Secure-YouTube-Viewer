"""python-vlc wrapper that renders video inside a Tk frame."""

from __future__ import annotations

import os
import sys

from youtube import USER_AGENT

# Options that stop libVLC contacting anything except the stream URL we give
# it, and stop it saving anything (no media library, no stats, no config).
VLC_ARGS = [
    "--quiet",
    "--ignore-config",               # don't read or write a vlcrc
    "--no-metadata-network-access",  # no album-art / metadata lookups
    "--no-video-title-show",
    "--no-stats",
    "--no-media-library",            # no ml.xspf / history
    "--no-lua",                      # no Lua playlist/meta scripts (they fetch URLs)
    "--no-auto-preparse",
    "--no-sub-autodetect-file",      # don't scan the disk for subtitle files
    "--no-snapshot-preview",
    "--no-osd",
    "--network-caching=1500",
]


class VLCUnavailable(RuntimeError):
    pass


def load_vlc():
    """Import python-vlc and check libVLC is really there. Raises VLCUnavailable."""
    try:
        import vlc  # noqa: WPS433 - import is the check
    except Exception as exc:  # OSError / ImportError / NameError depending on version
        raise VLCUnavailable(str(exc)) from None
    try:
        if not vlc.libvlc_get_version():
            raise VLCUnavailable("libVLC not found")
    except Exception as exc:
        raise VLCUnavailable(str(exc)) from None
    return vlc


def vlc_install_help() -> str:
    common = ("This app plays video through VLC media player, which isn't installed "
              "(or its 64/32-bit version doesn't match Python's).\n\n")
    if sys.platform.startswith("win"):
        how = ("Install VLC from https://www.videolan.org/vlc/ (choose the 64-bit "
               "Windows installer if your Python is 64-bit), then start this app again.")
    elif sys.platform == "darwin":
        how = ("Install VLC from https://www.videolan.org/vlc/ (or `brew install --cask vlc`) "
               "into /Applications, then start this app again.")
    else:
        how = ("Install VLC with your package manager, for example:\n"
               "    sudo apt install vlc\n    sudo dnf install vlc\n"
               "then start this app again.")
    return common + how


# Picture adjustments (VLC "adjust" filter): name -> (min, max, default).
ADJUST_RANGES = {
    "brightness": (0.0, 2.0, 1.0),
    "contrast": (0.0, 2.0, 1.0),
    "saturation": (0.0, 3.0, 1.0),
    "hue": (-180.0, 180.0, 0.0),
    "gamma": (0.1, 3.0, 1.0),
}
ASPECTS = ("fit", "fill", "16:9", "4:3", "21:9")
MAX_VOLUME = 200  # libVLC amplifies above 100 %


class Player:
    """One libVLC instance + media player drawn into a Tk frame.

    Nothing here touches the disk: media, audio and subtitle slaves are all
    opened from URLs (YouTube, or the local relay when a proxy is set).
    """

    def __init__(self, video_frame):
        self.vlc = load_vlc()
        self._frame = video_frame
        self.instance = self.vlc.Instance(VLC_ARGS)
        if self.instance is None:
            raise VLCUnavailable("libVLC failed to start")
        self.mp = self.instance.media_player_new()
        # Let Tk receive mouse/keyboard events instead of VLC's video window.
        self.mp.video_set_mouse_input(False)
        self.mp.video_set_key_input(False)
        self._attached = False

    def _attach(self):
        if self._attached:
            return
        self._frame.update_idletasks()
        handle = self._frame.winfo_id()
        if sys.platform.startswith("win"):
            self.mp.set_hwnd(handle)
        elif sys.platform == "darwin":
            self.mp.set_nsobject(_mac_nsview(handle))
        else:
            self.mp.set_xwindow(handle)
        self._attached = True

    def move_to(self, frame):
        """Draw into another Tk frame (the mini player) without restarting playback.

        libVLC reads the window handle only when it creates its video output,
        so the video track is switched off and on again to rebuild it there.
        """
        self._frame = frame
        self._attached = False
        self._attach()
        track = self.mp.video_get_track()
        if track is not None and track >= 0:
            now = self.mp.get_time()
            self.mp.video_set_track(-1)
            self.mp.video_set_track(track)
            # The new video output can only start drawing at a keyframe; a
            # seek to the same moment makes VLC decode from the last one
            # instead of waiting (seconds, on long-GOP streams) for the next.
            if now and now > 0:
                self.mp.set_time(now)

    # -- playback ---------------------------------------------------------

    def play(self, url: str, audio_url: str | None = None, subtitle_url: str | None = None,
             start_ms: int = 0, user_agent: str = USER_AGENT):
        """Play `url`. Above 720p, `audio_url` is YouTube's separate audio
        stream, added as an input slave so VLC plays both in sync without
        ffmpeg. `subtitle_url` (SRT) is added the same way."""
        self._attach()
        media = self.instance.media_new(url)
        media.add_option(f":http-user-agent={user_agent}")
        media.add_option(":http-referrer=")
        media.add_option(":no-http-forward-cookies")
        if start_ms > 0:
            media.add_option(f":start-time={start_ms / 1000:.3f}")
        if audio_url:
            media.slaves_add(self.vlc.MediaSlaveType.audio, 4, audio_url)
        if subtitle_url:
            media.slaves_add(self.vlc.MediaSlaveType.subtitle, 4, subtitle_url)
        self.mp.set_media(media)
        media.release()
        self.mp.play()

    def set_subtitle(self, url: str | None):
        """Switch subtitles while playing; None turns them off."""
        if url:
            self.mp.add_slave(self.vlc.MediaSlaveType.subtitle, url, True)
        else:
            self.mp.video_set_spu(-1)

    def toggle_pause(self):
        if self.mp.get_state() == self.vlc.State.Ended:
            self.mp.stop()
            self.mp.play()
        else:
            self.mp.pause()

    def set_paused(self, paused: bool):
        self.mp.set_pause(1 if paused else 0)

    def stop(self):
        self.mp.stop()

    def is_playing(self) -> bool:
        return bool(self.mp.is_playing())

    def state(self):
        return self.mp.get_state()

    def is_paused(self) -> bool:
        return self.mp.get_state() == self.vlc.State.Paused

    def is_error(self) -> bool:
        return self.mp.get_state() == self.vlc.State.Error

    def is_ended(self) -> bool:
        return self.mp.get_state() == self.vlc.State.Ended

    def position(self) -> float:
        pos = self.mp.get_position()
        return max(0.0, pos) if pos is not None else 0.0

    def set_position(self, fraction: float):
        self.mp.set_position(min(max(fraction, 0.0), 0.999))

    def time_ms(self) -> int:
        return max(0, self.mp.get_time())

    def length_ms(self) -> int:
        return max(0, self.mp.get_length())

    def set_time(self, ms: int):
        length = self.length_ms()
        ms = max(0, int(ms))
        if length:
            ms = min(ms, length - 250)
        self.mp.set_time(ms)

    def seek_by(self, delta_ms: int):
        self.set_time(self.time_ms() + delta_ms)

    def next_frame(self):
        """Show the next frame (pauses first). Exact: VLC decodes one frame."""
        if not self.is_paused():
            self.set_paused(True)
        self.mp.next_frame()

    # -- audio ------------------------------------------------------------

    def set_volume(self, volume: int):
        self.mp.audio_set_volume(int(min(max(volume, 0), MAX_VOLUME)))

    def set_mute(self, muted: bool):
        self.mp.audio_set_mute(bool(muted))

    def set_rate(self, rate: float):
        self.mp.set_rate(float(rate))

    def set_audio_delay(self, ms: int):
        self.mp.audio_set_delay(int(ms) * 1000)   # libVLC wants microseconds

    def set_subtitle_delay(self, ms: int):
        self.mp.video_set_spu_delay(int(ms) * 1000)

    # -- picture ----------------------------------------------------------

    def set_adjust(self, values: dict):
        """Brightness / contrast / saturation / hue / gamma (see ADJUST_RANGES)."""
        opt = self.vlc.VideoAdjustOption
        neutral = all(abs(values.get(k, d) - d) < 1e-3 for k, (_lo, _hi, d) in ADJUST_RANGES.items())
        self.mp.video_set_adjust_int(opt.Enable, 0 if neutral else 1)
        if neutral:
            return
        for name, member in (("brightness", opt.Brightness), ("contrast", opt.Contrast),
                             ("saturation", opt.Saturation), ("hue", opt.Hue),
                             ("gamma", opt.Gamma)):
            lo, hi, default = ADJUST_RANGES[name]
            self.mp.video_set_adjust_float(member, float(min(max(values.get(name, default), lo), hi)))

    def set_aspect(self, aspect: str, view_w: int = 16, view_h: int = 9):
        """fit: whole picture; fill: crop to the window; or force a ratio."""
        if aspect == "fill":
            self.mp.video_set_aspect_ratio(None)
            self.mp.video_set_crop_geometry(f"{max(1, view_w)}:{max(1, view_h)}")
        elif aspect in ASPECTS and aspect != "fit":
            self.mp.video_set_crop_geometry(None)
            self.mp.video_set_aspect_ratio(aspect)
        else:
            self.mp.video_set_crop_geometry(None)
            self.mp.video_set_aspect_ratio(None)

    def release(self):
        try:
            self.mp.stop()
            self.mp.release()
            self.instance.release()
        except Exception:
            pass


def _mac_nsview(handle):
    """Tk on macOS gives a Tk window id, but VLC needs an NSView pointer."""
    import ctypes
    import tkinter

    prefix = getattr(sys, "base_prefix", sys.prefix)
    for name in (f"libtk{tkinter.TkVersion}.dylib", "libtk8.6.dylib", "libtk9.0.dylib"):
        path = os.path.join(prefix, "lib", name)
        if os.path.exists(path):
            lib = ctypes.cdll.LoadLibrary(path)
            fn = lib.TkMacOSXGetRootControl
            fn.restype = ctypes.c_void_p
            fn.argtypes = [ctypes.c_void_p]
            return fn(handle)
    return handle
