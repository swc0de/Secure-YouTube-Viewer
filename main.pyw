"""Secure YouTube Viewer - entry point.

The .pyw extension makes Windows start this with pythonw.exe, so no console
window is ever shown. There is no console, so nothing here (or anywhere in the
app) uses print(): errors are shown in message boxes.
"""

import sys

sys.dont_write_bytecode = True  # don't leave __pycache__ files behind

import os  # noqa: E402
import subprocess  # noqa: E402


class _NullStream:
    """Stand-in for stdout/stderr, which are None under pythonw. Keeps nothing."""

    encoding = "utf-8"

    def write(self, data):
        return len(data)

    def flush(self):
        pass

    def isatty(self):
        return False


def _no_console_setup():
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, _NullStream())

    if sys.platform.startswith("win"):
        import ctypes

        # If we were started with python.exe and own the console window
        # (double-clicked, not run from an existing terminal), hide it.
        kernel32 = ctypes.windll.kernel32
        hwnd = kernel32.GetConsoleWindow()
        if hwnd:
            pids = (ctypes.c_uint * 2)()
            if kernel32.GetConsoleProcessList(pids, 2) <= 1:
                ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE
                kernel32.FreeConsole()

        # Every subprocess anyone starts (yt_dlp's JS runtime / ffmpeg probes)
        # gets CREATE_NO_WINDOW, so no console window ever flashes up.
        no_window = subprocess.CREATE_NO_WINDOW
        original_init = subprocess.Popen.__init__

        def popen_init(self, *args, creationflags=0, **kwargs):
            original_init(self, *args, creationflags=creationflags | no_window, **kwargs)

        subprocess.Popen.__init__ = popen_init

    elif sys.platform.startswith("linux"):
        # VLC's OpenGL video output would otherwise make Mesa store compiled
        # shaders in ~/.cache/mesa_shader_cache.
        os.environ["MESA_SHADER_CACHE_DISABLE"] = "true"
        os.environ["MESA_GLSL_CACHE_DISABLE"] = "true"
        # libVLC draws into our window from its own threads; Xlib must be put
        # in thread-safe mode before Tk opens the display.
        try:
            import ctypes
            import ctypes.util

            x11 = ctypes.util.find_library("X11")
            if x11:
                ctypes.cdll.LoadLibrary(x11).XInitThreads()
        except OSError:
            pass


def _fatal(message):
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror("Secure YouTube Viewer", message, parent=root)
        root.destroy()
    except Exception:
        pass
    sys.exit(1)


def main():
    _no_console_setup()

    try:
        import tkinter as tk
    except ImportError:
        sys.exit(1)  # nothing can be shown without Tk

    missing = []
    for module, package in (("yt_dlp", "yt-dlp"), ("requests", "requests"),
                            ("PIL", "Pillow"), ("customtkinter", "customtkinter"),
                            ("vlc", "python-vlc")):
        try:
            if module == "customtkinter":
                # Only check it's installed: it must be imported through
                # ui.ctk_setup so it can't write fonts to disk.
                import importlib.util
                if importlib.util.find_spec(module) is None:
                    raise ImportError(module)
            else:
                __import__(module)
        except ImportError:
            missing.append(package)
        except Exception:
            pass  # python-vlc raises OSError when VLC itself is missing; handled in the UI
    if missing:
        _fatal("Some Python packages are missing: " + ", ".join(missing) +
               "\n\nInstall them with:\n    pip install -r requirements.txt")

    from ui import App, create_root

    root = create_root()

    def excepthook(exc_type, exc, tb):
        from tkinter import messagebox
        try:
            messagebox.showerror("Secure YouTube Viewer", f"Unexpected error:\n\n{exc}")
        except Exception:
            pass

    sys.excepthook = excepthook
    App(root)
    root.mainloop()


if __name__ == "__main__":
    # Run from the script's own folder so local modules are found when the
    # .pyw is double-clicked from elsewhere.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    main()
