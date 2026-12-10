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


class Player:
    """One libVLC instance + media player drawn into `video_frame`."""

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

    # -- playback ---------------------------------------------------------

    def play(self, url: str, user_agent: str = USER_AGENT):
        self._attach()
        media = self.instance.media_new(url)
        media.add_option(f":http-user-agent={user_agent}")
        media.add_option(":http-referrer=")
        media.add_option(":no-http-forward-cookies")
        self.mp.set_media(media)
        media.release()
        self.mp.play()

    def toggle_pause(self):
        if self.mp.get_state() == self.vlc.State.Ended:
            self.mp.stop()
            self.mp.play()
        else:
            self.mp.pause()

    def stop(self):
        self.mp.stop()

    def is_playing(self) -> bool:
        return bool(self.mp.is_playing())

    def state(self):
        return self.mp.get_state()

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

    def seek_by(self, delta_ms: int):
        length = self.length_ms()
        target = max(0, self.time_ms() + delta_ms)
        if length:
            target = min(target, length - 500)
        self.mp.set_time(int(target))

    def set_volume(self, volume: int):
        self.mp.audio_set_volume(int(volume))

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
