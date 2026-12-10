"""Import CustomTkinter without letting it write to disk.

On Linux, CustomTkinter's FontManager creates ~/.fonts and copies its Roboto
and "shapes" fonts there at import time. That would leave files behind, so the
copy is suppressed during the import and the same fonts are instead
registered in memory with fontconfig (FcConfigAppFontAddFile), which Tk uses
for font lookup. On Windows CustomTkinter already loads them privately
(AddFontResourceEx with FR_PRIVATE), which writes nothing.

Everything in ui/ imports customtkinter from here: `from .ctk_setup import ctk`.
"""

from __future__ import annotations

import os
import shutil
import sys

_FONT_DIR = os.path.realpath(os.path.expanduser("~/.fonts"))


def _is_user_font_dir(path) -> bool:
    try:
        return os.path.realpath(os.path.expanduser(str(path))).startswith(_FONT_DIR)
    except (TypeError, ValueError):
        return False


def _import_without_font_copy():
    real_mkdir, real_copy = os.mkdir, shutil.copy

    def mkdir(path, *args, **kwargs):
        if _is_user_font_dir(path):
            return None
        return real_mkdir(path, *args, **kwargs)

    def copy(src, dst, *args, **kwargs):
        if _is_user_font_dir(dst):
            return dst  # pretend it worked; fonts are registered in memory below
        return real_copy(src, dst, *args, **kwargs)

    os.mkdir, shutil.copy = mkdir, copy
    try:
        import customtkinter
    finally:
        os.mkdir, shutil.copy = real_mkdir, real_copy
    return customtkinter


def _register_fonts_in_memory(font_files):
    try:
        import ctypes
        import ctypes.util

        lib = ctypes.util.find_library("fontconfig")
        if not lib:
            return
        fc = ctypes.cdll.LoadLibrary(lib)
        fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        fc.FcConfigAppFontAddFile.restype = ctypes.c_int
        for path in font_files:
            if os.path.isfile(path):
                fc.FcConfigAppFontAddFile(None, os.fsencode(path))
    except OSError:
        pass


if sys.platform.startswith("linux"):
    ctk = _import_without_font_copy()
else:
    import customtkinter as ctk  # noqa: E402

ASSET_DIR = os.path.join(os.path.dirname(os.path.abspath(ctk.__file__)), "assets", "fonts")
FONT_REGULAR = os.path.join(ASSET_DIR, "Roboto", "Roboto-Regular.ttf")
FONT_MEDIUM = os.path.join(ASSET_DIR, "Roboto", "Roboto-Medium.ttf")

if sys.platform.startswith("linux"):
    _register_fonts_in_memory([
        os.path.join(ASSET_DIR, "CustomTkinter_shapes_font.otf"), FONT_REGULAR, FONT_MEDIUM])

# Always dark; never ask the OS (avoids darkdetect's gsettings subprocess).
ctk.set_appearance_mode("dark")
