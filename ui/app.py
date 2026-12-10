"""Main window: wires the sidebar, top bar, views, worker threads, player and
proxy together.

Threading model: Tk is only ever touched from the main thread. Every yt_dlp
call and network request runs on ui.worker.Worker's daemon threads, and
results come back through a root.after() pump. mainloop never blocks.
"""

from __future__ import annotations

import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox

from PIL import ImageTk

import theme
import youtube
from player import VLCUnavailable, load_vlc, vlc_install_help

from . import icons
from .cards import ResultsGrid
from .ctk_setup import ctk
from .home_view import HomeView
from .playback import Playback
from .player_view import PlayerView
from .settings_view import SettingsView
from .sidebar import Sidebar
from .topbar import TopBar
from .widgets import ToastManager, animate
from .worker import Worker

APP_TITLE = "Secure YouTube Viewer"
THUMB_SIZE = (320, 180)
HERO_THUMB_SIZE = (1280, 720)
VIEW_LABELS = {"home": "Home", "results": "results", "settings": "Settings"}


def create_root() -> ctk.CTk:
    root = ctk.CTk(fg_color=theme.BG)
    theme.configure_scaling(ctk.ScalingTracker.get_widget_scaling(root))
    theme.configure_fonts(tkfont.families(root))
    root.title(APP_TITLE)
    root.geometry("%dx%d" % theme.WINDOW_SIZE)
    root.minsize(*theme.WINDOW_MIN)
    # Our own in-memory window icon (stop CustomTkinter swapping in its own).
    root._iconbitmap_method_called = True
    root._app_icon = ImageTk.PhotoImage(icons.window_icon(64), master=root)
    root.iconphoto(True, root._app_icon)
    return root


class App:
    def __init__(self, root: ctk.CTk):
        self.root = root
        self.proxy: str | None = None     # in memory only, never saved
        self.worker = Worker(root)
        self._thread_local = threading.local()

        self.results: list[youtube.SearchResult] = []
        self.thumbs: dict[str, object] = {}   # video_id -> PIL image (memory only)
        self.last_query: str | None = None
        self._search_gen = 0
        self._fullscreen = False
        self._view = None
        self._return_view = "home"   # where "Back" in the player goes
        self._transition = None

        # Home page data: in memory only, reused for the session.
        self.home_category = youtube.HOME_CATEGORY_KEYS[0]
        self.home_feeds: dict[str, youtube.TopFeed] = {}
        self.home_thumbs: dict[str, object] = {}       # video_id -> PIL image
        self.home_hero_thumbs: dict[str, object] = {}  # video_id -> large PIL image
        self._home_gen: dict[str, int] = {}

        root.report_callback_exception = self._report_exception
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.grid_columnconfigure(1, weight=1)
        root.grid_rowconfigure(1, weight=1)

        self.toasts = ToastManager(root)
        self.sidebar = Sidebar(root, on_navigate=self.navigate)
        self.sidebar.grid(row=0, column=0, rowspan=2, sticky="ns")
        self.topbar = TopBar(root, on_submit=self.submit,
                             on_proxy_click=lambda: self.navigate("settings"))
        self.topbar.grid(row=0, column=1, sticky="ew")
        self.content = tk.Frame(root, bg=theme.BG, highlightthickness=0, bd=0)
        self.content.grid(row=1, column=1, sticky="nsew")

        self.views = {
            "home": HomeView(self.content,
                             categories=[(c.key, c.label) for c in youtube.HOME_CATEGORIES],
                             on_play=self.play, on_category=self.load_home,
                             on_refresh=lambda: self.load_home(self.home_category, refresh=True)),
            "results": ResultsGrid(self.content, on_card_click=self.play),
            "player": PlayerView(self.content, on_back=self.back_to_results,
                                 on_action=lambda *a: self.playback.handle(*a)),
            "settings": SettingsView(self.content, on_apply=self.apply_proxy,
                                     on_clear=lambda: self.set_proxy(None)),
        }
        self.grid: ResultsGrid = self.views["results"]
        self.home: HomeView = self.views["home"]
        self.player_view: PlayerView = self.views["player"]
        self.settings: SettingsView = self.views["settings"]
        self.playback = Playback(self)
        self.player_view.on_stage_resized = self.playback.on_stage_resized
        self.grid.show_state("search", "Search for something",
                             "Results appear here. You can also paste a YouTube link or video ID.",
                             header="Search")

        self.root.bind_all("<MouseWheel>", self._on_wheel, add="+")
        self.root.bind_all("<Button-4>", self._on_wheel, add="+")
        self.root.bind_all("<Button-5>", self._on_wheel, add="+")
        self._bind_keys()
        self.show_view("home", animated=False)
        self.load_home(self.home_category)
        self.topbar.focus()
        # Tell the user right away if VLC is missing (search still works).
        root.after(400, self._check_vlc)

    # ------------------------------------------------------------ navigation

    def navigate(self, key):
        if self._view == "player":
            self.leave_player()
        if key == "home":
            self.show_view("home")
        elif key == "search":
            self.show_view("results")
            self.topbar.focus()
        elif key == "settings":
            self.show_view("settings")

    def show_view(self, name, animated=True):
        if name == self._view:
            return
        old = self.views.get(self._view)
        new = self.views[name]
        if self._view == "player":
            self.player_view.deactivate()
        if self._transition:
            self._transition.cancel()
        if old is not None:
            old.place_forget()
        self._view = name
        nav = self._return_view if name == "player" else name
        self.sidebar.set_active({"results": "search"}.get(nav, nav))
        offset = theme.px(36)
        new.place(x=offset if animated else 0, y=0, relwidth=1, relheight=1)
        new.lift()
        if animated:
            def step(t):
                new.place_configure(x=int(offset * (1 - t)))
            self._transition = animate(new, theme.TRANSITION_MS, step)
        if name == "player":
            self.player_view.activate()

    # ------------------------------------------------------------ helpers

    def toast(self, message, kind="info", title=None):
        self.toasts.show(message, kind, title)

    def _report_exception(self, exc, val, tb):
        # Unexpected but non-fatal: tell the user without a blocking dialog.
        try:
            self.toast(str(val) or exc.__name__, "error", "Something went wrong")
        except Exception:
            messagebox.showerror(APP_TITLE, f"Unexpected error:\n\n{val}", parent=self.root)

    def _session(self):
        """One requests.Session per worker thread (Sessions aren't thread-safe)."""
        local = self._thread_local
        if getattr(local, "proxy", object()) != self.proxy:
            if getattr(local, "session", None):
                local.session.close()
            local.session = youtube.make_session(self.proxy)
            local.proxy = self.proxy
        return local.session

    def _check_vlc(self):
        try:
            load_vlc()
        except VLCUnavailable:
            # Fatal for playback, so this one stays a real dialog.
            messagebox.showwarning("VLC is not installed", vlc_install_help(), parent=self.root)

    # -------------------------------------------------------------- proxy

    def apply_proxy(self, text):
        try:
            proxy = youtube.normalize_proxy(text)
        except youtube.InputError as exc:
            self.settings.show_error(str(exc))
            self.toast(str(exc), "error", "Invalid proxy")
            return
        self.settings.show_error("")
        self.set_proxy(proxy)

    def set_proxy(self, proxy):
        if proxy == self.proxy:
            return
        self.proxy = proxy
        self.topbar.set_proxy(proxy)
        self.sidebar.set_proxy(proxy)
        self.settings.set_proxy(proxy)
        if self.playback.active:
            # The running stream was opened over the old route; stop it.
            if self._view == "player":
                self.back_to_results()
            else:
                self.playback.unload()
        if proxy:
            self.toast("Search, thumbnails and video now go through your proxy.", "success",
                       "Proxy enabled")
        else:
            self.toast("Connecting directly: YouTube can see your IP address.", "warning",
                       "Proxy disabled")

    # --------------------------------------------------------------- home

    def load_home(self, category, refresh=False):
        """Show a home page category: from memory if we have it, else fetch it."""
        if category not in youtube.HOME_CATEGORY_KEYS:
            return
        self.home_category = category
        self.worker.cancel_pending("home")  # old category's queued thumbnails
        feed = None if refresh else self.home_feeds.get(category)
        if feed is not None:
            self.home.show_feed(feed)
            self._load_home_thumbs(feed)
            return
        gen = self._home_gen.get(category, 0) + 1
        self._home_gen[category] = gen
        self.home.show_loading(category)
        self.worker.submit(youtube.fetch_top, category, self.proxy,
                           on_ok=lambda feed: self._on_home_feed(gen, feed),
                           on_err=lambda exc: self._on_home_error(gen, category, exc),
                           group="home")

    def _on_home_feed(self, gen, feed):
        if gen != self._home_gen.get(feed.category):
            return
        self.home_feeds[feed.category] = feed
        self._prune_home_thumbs()
        if feed.category != self.home_category:
            return
        self.home.show_feed(feed)
        self._load_home_thumbs(feed)
        failed = [label for label, _reason in feed.failed if label not in feed.sources]
        if failed:
            self.toast(f"“{failed[0]}” isn't available right now, so this list comes from "
                       f"{' + '.join(feed.sources)}.", "info", "Using a backup source")

    def _on_home_error(self, gen, category, exc):
        if gen != self._home_gen.get(category) or category != self.home_category:
            return
        self.home.show_error(category, str(exc),
                             on_retry=lambda: self.load_home(category, refresh=True))

    def _prune_home_thumbs(self):
        keep = {v.video_id for feed in self.home_feeds.values() for v in feed.videos}
        for cache in (self.home_thumbs, self.home_hero_thumbs):
            for video_id in [k for k in cache if k not in keep]:
                del cache[video_id]

    def _load_home_thumbs(self, feed):
        """Fill the page from memory; fetch the rest in parallel on the workers."""
        hero = self.home.hero_pending()
        if hero is not None:
            if hero.video_id in self.home_hero_thumbs:
                self.home.set_hero_thumbnail(hero.video_id, self.home_hero_thumbs[hero.video_id])
            else:
                self.worker.submit(self._load_home_thumb, hero, True,
                                   on_ok=self._on_home_thumb,
                                   on_err=lambda exc, r=hero: self._on_home_thumb((r.video_id, None, True)),
                                   group="home")
        for result in self.home.pending_thumbnails():
            if result.video_id in self.home_thumbs:
                self.home.set_thumbnail(result.video_id, self.home_thumbs[result.video_id])
                continue
            self.worker.submit(self._load_home_thumb, result, False,
                               on_ok=self._on_home_thumb,
                               on_err=lambda exc, r=result: self._on_home_thumb((r.video_id, None, False)),
                               group="home")

    def _load_home_thumb(self, result, hires):
        size = HERO_THUMB_SIZE if hires else THUMB_SIZE
        image = youtube.fetch_thumbnail(self._session(), result, size, hires=hires)
        return result.video_id, image, hires

    def _on_home_thumb(self, data):
        video_id, image, hires = data
        if image is not None:
            (self.home_hero_thumbs if hires else self.home_thumbs)[video_id] = image  # memory only
        if hires:
            self.home.set_hero_thumbnail(video_id, image)
        else:
            self.home.set_thumbnail(video_id, image)

    # ------------------------------------------------------------- search

    def submit(self, text):
        try:
            kind, value = youtube.parse_input(text)
        except youtube.InputError as exc:
            self.toast(str(exc), "warning")
            return
        if kind == "video":
            self.play(youtube.SearchResult(value, value, "", None))
        else:
            self.search(value)

    def search(self, query):
        self._search_gen += 1
        gen = self._search_gen
        self.last_query = query
        self.worker.cancel_pending("search")
        if self._view == "player":
            self.leave_player()
        self.show_view("results")
        self.grid.show_loading(query)
        self.worker.submit(youtube.search, query, self.proxy,
                           on_ok=lambda res: self._on_results(gen, query, res),
                           on_err=lambda exc: self._on_search_error(gen, query, exc),
                           group="search")

    def _on_search_error(self, gen, query, exc):
        if gen != self._search_gen:
            return
        self.grid.show_state("wifi_off", "Search failed", str(exc),
                             actions=[("Try again", lambda: self.search(query), True)],
                             tone="error", header=f"Results for “{query}”")

    def _on_results(self, gen, query, results):
        if gen != self._search_gen:
            return
        self.thumbs.clear()
        self.results = results
        if not results:
            self.grid.show_state("search", "No results",
                                 f"Nothing matched “{query}”. Try different words.",
                                 header=f"Results for “{query}”")
            return
        self.grid.show_results(query, results)
        for result in results:
            self.worker.submit(self._load_thumb, result,
                               on_ok=lambda data, g=gen: self._on_thumb(g, data),
                               on_err=lambda exc, r=result, g=gen: self._on_thumb(g, (r.video_id, None)),
                               group="search")

    def _load_thumb(self, result):
        image = youtube.fetch_thumbnail(self._session(), result, THUMB_SIZE)
        return result.video_id, image

    def _on_thumb(self, gen, data):
        if gen != self._search_gen:
            return
        video_id, image = data
        if image is not None:
            self.thumbs[video_id] = image  # memory only
        self.grid.set_thumbnail(video_id, image)

    def _on_wheel(self, event):
        view = self.views.get(self._view)
        if not isinstance(view, ResultsGrid):  # results and home
            return
        widget = self.root.winfo_containing(event.x_root, event.y_root)
        if not view.contains(widget):
            return
        if event.num in (4, 5):  # X11 wheel buttons
            view.scroll(-3 if event.num == 4 else 3)
            return
        # Windows reports multiples of 120 per notch, macOS small raw deltas.
        notches = event.delta / 120 if abs(event.delta) >= 120 else event.delta
        view.scroll(-int(notches * 3) or (-1 if event.delta > 0 else 1))

    # ------------------------------------------------------------ playback

    @property
    def current_view(self):
        return self._view

    @property
    def is_fullscreen(self):
        return self._fullscreen

    def play(self, result: youtube.SearchResult, queue=None):
        if not youtube.is_video_id(result.video_id):
            return
        if self._view not in (None, "player"):
            self._return_view = self._view  # "Back" returns to the page we came from
            if queue is None:
                queue = self._queue_for(self._view)
        self.player_view.set_back_label(self.back_label())
        self.root.focus_set()  # so shortcuts reach the player, not the search box
        self.show_view("player")
        self.playback.play(result, queue)

    def _queue_for(self, view):
        """The list autoplay continues through: the page the video was picked from."""
        if view == "home":
            feed = self.home_feeds.get(self.home_category)
            return list(feed.videos) if feed else []
        if view == "results":
            return list(self.results)
        return []

    def toggle_fullscreen(self):
        if self._view != "player" and not self._fullscreen:
            return
        self._fullscreen = not self._fullscreen
        self.root.attributes("-fullscreen", self._fullscreen)
        if self._fullscreen:
            # Cover the whole window with the content area (switches it from
            # grid to place; the sidebar and top bar stay underneath).
            self.content.place(x=0, y=0, relwidth=1, relheight=1)
            self.content.lift()
        else:
            self.content.place_forget()
            self.content.grid(row=1, column=1, sticky="nsew")
        self.player_view.set_fullscreen(self._fullscreen)

    def leave_player(self):
        """Navigating away from the player. With the mini player open the
        video keeps playing; otherwise it stops."""
        if self._fullscreen:
            self.toggle_fullscreen()
        self.player_view.close_overlays()
        if self.playback.pip is None:
            self.playback.unload()

    def back_to_results(self, show=True):
        self.leave_player()
        if show:
            self.show_view(self._return_view)

    def view_before_player(self):
        return self._view if self._view not in (None, "player") else self._return_view

    def back_label(self):
        return "Back to " + VIEW_LABELS.get(self._return_view, "results")

    # -------------------------------------------------------------- keys

    def _bind_keys(self):
        self.bind_player_keys(self.root)

    def bind_player_keys(self, widget):
        widget.bind("<Key>", self._on_key, add="+")

    def _on_key(self, event):
        if isinstance(event.widget, tk.Entry) or isinstance(self.root.focus_get(), tk.Entry):
            if event.keysym != "Escape":
                return None  # typing in a text box (CTkEntry wraps a tk.Entry)
        pb = self.playback
        key = event.keysym
        shift = bool(event.state & 0x1)
        if key == "Escape":
            self._on_escape()
            return "break"
        if key == "F11":
            self.toggle_fullscreen()
            return "break"
        in_player = self._view == "player" or pb.pip is not None
        if not in_player or not pb.active:
            return None
        v = self.player_view
        char = event.char
        actions = {
            "space": pb.toggle_pause, "k": pb.toggle_pause, "K": pb.toggle_pause,
            "Left": lambda: pb.seek_by(-10000 if shift else -5000),
            "Right": lambda: pb.seek_by(10000 if shift else 5000),
            "Up": lambda: pb.change_volume(5),
            "Down": lambda: pb.change_volume(-5),
            "m": pb.toggle_mute, "M": pb.toggle_mute,
            "l": pb.toggle_loop, "L": pb.toggle_loop,
            "b": pb.cycle_ab, "B": pb.cycle_ab,
            "c": pb.toggle_captions, "C": pb.toggle_captions,
            "n": pb.play_next, "N": pb.play_next,
            "p": pb.toggle_pip, "P": pb.toggle_pip,
            "s": lambda: self._view == "player" and pb.toggle_panel(),
            "S": lambda: self._view == "player" and pb.toggle_panel(),
            "f": self.toggle_fullscreen, "F": self.toggle_fullscreen,
            "less": lambda: pb.step_rate(-1), "greater": lambda: pb.step_rate(1),
            "comma": lambda: pb.frame_step(False), "period": lambda: pb.frame_step(True),
            "question": lambda: self._view == "player" and v.toggle_shortcuts(),
        }
        action = actions.get(key)
        if action is None and char in "<>?,.":
            action = {"<": actions["less"], ">": actions["greater"], "?": actions["question"],
                      ",": actions["comma"], ".": actions["period"]}.get(char) if char else None
        if action is None and len(char) == 1 and char.isdigit():
            action = lambda d=int(char): pb.jump_percent(d * 10)
        if action is None:
            return None
        if key in ("f", "F") and pb.pip is not None:
            return None
        action()
        return "break"

    def _on_escape(self, _event=None):
        if self._view == "player" and self.player_view.close_overlays():
            return
        if self._fullscreen:
            self.toggle_fullscreen()
        elif self._view == "player" and not isinstance(self.root.focus_get(), tk.Entry):
            self.back_to_results()

    # ------------------------------------------------------------- closing

    def close(self):
        self.worker.close()
        self.playback.close()
        self.thumbs.clear()
        self.proxy = None
        self.root.destroy()
