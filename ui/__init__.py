"""tkinter / CustomTkinter user interface.

Modules: app (main window), sidebar, topbar, cards (results grid), player_view,
settings_view, home_view, widgets (shared widgets), icons (Pillow-drawn icons),
worker (background threads), ctk_setup (disk-safe CustomTkinter import).
"""

from .ctk_setup import ctk  # noqa: F401  (must be imported before anything else)
from .app import App, create_root  # noqa: E402,F401
