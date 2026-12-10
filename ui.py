"""tkinter user interface.

Threading model: Tk is only ever touched from the main thread. Every yt_dlp
call and network request runs on a small pool of daemon worker threads; each
worker hands its result back by queueing a callback, and the main thread runs
those callbacks from a root.after() pump. mainloop never blocks.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import youtube
from player import Player, VLCUnavailable, load_vlc, vlc_install_help
from relay import StreamRelay

APP_TITLE = "Secure YouTube Viewer"

# Dark theme palette
BG = "#121212"
SURFACE = "#1e1e1e"
SURFACE_HOVER = "#2a2a2a"
FG = "#e8e8e8"
FG_DIM = "#9a9a9a"
ACCENT = "#3ea6ff"
ACCENT_DARK = "#1f6fb2"
ERROR = "#ff6b6b"

THUMB_W, THUMB_H = 320, 180
CARD_W = THUMB_W + 16
CARD_PAD = 8
POLL_MS = 30
TICK_MS = 250


# --------------------------------------------------------------------------
# Background work
# --------------------------------------------------------------------------

class Worker:
    """Runs callables on daemon threads and delivers results via root.after().

    Daemon threads mean a slow network call can never keep the app alive after
    the window is closed.
    """

    def __init__(self, root: tk.Tk, threads: int = 6):
        self.root = root
        self._tasks: queue.Queue = queue.Queue()
        self._results: queue.Queue = queue.Queue()
        self._closed = False
        for i in range(threads):
            threading.Thread(target=self._run, name=f"worker-{i}", daemon=True).start()
        self.root.after(POLL_MS, self._pump)

    def submit(self, fn, *args, on_ok=None, on_err=None):
        self._tasks.put((fn, args, on_ok, on_err))

    def cancel_pending(self):
        try:
            while True:
                self._tasks.get_nowait()
        except queue.Empty:
            pass

    def close(self):
        self._closed = True
        self.cancel_pending()

    def _run(self):
        while True:
            fn, args, on_ok, on_err = self._tasks.get()
            if self._closed:
                continue
            try:
                result = fn(*args)
            except BaseException as exc:  # noqa: BLE001 - shown to the user
                if on_err:
                    self._results.put((on_err, exc))
            else:
                if on_ok:
                    self._results.put((on_ok, result))

    def _pump(self):
        if self._closed:
            return
        try:
            for _ in range(50):
                callback, value = self._results.get_nowait()
                callback(value)
        except queue.Empty:
            pass
        self.root.after(POLL_MS, self._pump)


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------

class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.proxy: str | None = None     # in memory only, never saved
        self.worker = Worker(root)
        self.player: Player | None = None
        self.relay = StreamRelay(lambda: youtube.make_session(self._relay_proxy))
        self._relay_proxy: str | None = None
        self._thread_local = threading.local()

        self.results: list[youtube.SearchResult] = []
        self.cards: list[tk.Frame] = []
        self.thumbs: dict[str, object] = {}   # video_id -> PhotoImage (memory only)
        self._search_gen = 0
        self._play_gen = 0
        self._cols = 0
        self._seeking = False
        self._fullscreen = False
        self._current_view = None
        self._error_shown = False
        self._tick_job = None

        root.title(APP_TITLE)
        root.geometry("1180x760")
        root.minsize(720, 480)
        root.configure(bg=BG)
        root.report_callback_exception = self._report_exception
        root.protocol("WM_DELETE_WINDOW", self.close)

        _setup_style(root)
        self._build_top_bar()
        self._build_proxy_bar()
        self._build_status_bar()
        self.content = ttk.Frame(root, style="App.TFrame")
        self.content.pack(fill="both", expand=True)
        self._build_results_view()
        self._build_player_view()
        self._show_view("results")
        self._bind_keys()

        self.search_entry.focus_set()
        # Tell the user right away if VLC is missing (search still works).
        root.after(300, self._check_vlc)

    # ------------------------------------------------------------------ UI

    def _build_top_bar(self):
        bar = ttk.Frame(self.root, style="Bar.TFrame", padding=(12, 10))
        bar.pack(fill="x")
        self.top_bar = bar
        ttk.Label(bar, text="▶ Secure Viewer", style="Brand.TLabel").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(bar, textvariable=self.search_var,
                                      style="Search.TEntry", font=("TkDefaultFont", 12))
        self.search_entry.pack(side="left", fill="x", expand=True, padx=(16, 8), ipady=4)
        self.search_entry.bind("<Return>", lambda e: self.submit())
        self.search_var.trace_add("write", self._limit_query_length)
        ttk.Button(bar, text="Search", style="Accent.TButton",
                   command=self.submit).pack(side="left")
        self.proxy_button = ttk.Button(bar, text="Proxy: off", command=self._toggle_proxy_bar)
        self.proxy_button.pack(side="left", padx=(8, 0))

    def _build_proxy_bar(self):
        bar = ttk.Frame(self.root, style="Bar.TFrame", padding=(12, 0, 12, 10))
        self.proxy_bar = bar
        ttk.Label(bar, text="Proxy URL (kept in memory only):",
                  style="Bar.TLabel").pack(side="left")
        self.proxy_var = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.proxy_var, width=40)
        entry.pack(side="left", padx=8, ipady=2)
        entry.bind("<Return>", lambda e: self._apply_proxy())
        ttk.Button(bar, text="Apply", command=self._apply_proxy).pack(side="left")
        ttk.Button(bar, text="Clear", command=self._clear_proxy).pack(side="left", padx=(6, 0))
        ttk.Label(bar, text="e.g. socks5h://127.0.0.1:9050 (Tor) or http://127.0.0.1:8080",
                  style="Dim.Bar.TLabel").pack(side="left", padx=12)

    def _build_status_bar(self):
        self.status_var = tk.StringVar(value="Search YouTube, or paste a video link or ID.")
        self.status_bar = ttk.Label(self.root, textvariable=self.status_var,
                                    style="Status.TLabel", padding=(12, 4))
        self.status_bar.pack(side="bottom", fill="x")

    def _build_results_view(self):
        view = ttk.Frame(self.content, style="App.TFrame")
        self.results_view = view
        self.canvas = tk.Canvas(view, bg=BG, highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(view, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.grid_frame = tk.Frame(self.canvas, bg=BG)
        self._grid_window = self.canvas.create_window((0, 0), window=self.grid_frame,
                                                      anchor="nw")
        self.grid_frame.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        self.empty_label = tk.Label(
            self.canvas, bg=BG, fg=FG_DIM, font=("TkDefaultFont", 13),
            text="Search YouTube, or paste a link / 11-character video ID.\n\n"
                 "Nothing you do here is saved to disk.")
        self._empty_window = self.canvas.create_window(0, 0, window=self.empty_label)
        # Bound once; the handler checks the pointer is over the results.
        self.root.bind_all("<MouseWheel>", self._on_wheel)
        self.root.bind_all("<Button-4>", self._on_wheel)
        self.root.bind_all("<Button-5>", self._on_wheel)

    def _build_player_view(self):
        view = ttk.Frame(self.content, style="App.TFrame")
        self.player_view = view

        header = ttk.Frame(view, style="App.TFrame", padding=(12, 8))
        header.pack(fill="x")
        self.player_header = header
        ttk.Button(header, text="← Back to results", command=self.back_to_results).pack(side="left")
        self.title_var = tk.StringVar()
        ttk.Label(header, textvariable=self.title_var, style="Title.TLabel").pack(
            side="left", padx=12, fill="x", expand=True)

        self.video_frame = tk.Frame(view, bg="black", highlightthickness=0, bd=0,
                                    cursor="hand2")
        self.video_frame.pack(fill="both", expand=True)
        self.video_frame.bind("<Button-1>", lambda e: self.toggle_pause())
        self.video_frame.bind("<Double-Button-1>", lambda e: self.toggle_fullscreen())

        controls = ttk.Frame(view, style="Bar.TFrame", padding=(12, 8))
        controls.pack(fill="x")
        self.play_button = ttk.Button(controls, text="❚❚ Pause", width=9,
                                      style="Accent.TButton", command=self.toggle_pause)
        self.play_button.pack(side="left")
        self.time_var = tk.StringVar(value="0:00 / 0:00")
        ttk.Label(controls, textvariable=self.time_var, style="Bar.TLabel",
                  width=15, anchor="center").pack(side="left", padx=8)

        self.seek_var = tk.DoubleVar(value=0.0)
        self.seek = ttk.Scale(controls, from_=0, to=1000, orient="horizontal",
                              variable=self.seek_var, style="Seek.Horizontal.TScale")
        self.seek.pack(side="left", fill="x", expand=True, padx=8)
        self.seek.bind("<ButtonPress-1>", self._seek_press)
        self.seek.bind("<B1-Motion>", self._seek_drag)
        self.seek.bind("<ButtonRelease-1>", self._seek_release)

        ttk.Label(controls, text="🔊", style="Bar.TLabel").pack(side="left", padx=(8, 2))
        self.volume_var = tk.IntVar(value=80)
        ttk.Scale(controls, from_=0, to=100, orient="horizontal", length=110,
                  variable=self.volume_var, style="Seek.Horizontal.TScale",
                  command=lambda v: self._set_volume()).pack(side="left")
        self.fs_button = ttk.Button(controls, text="⛶ Fullscreen",
                                    command=self.toggle_fullscreen)
        self.fs_button.pack(side="left", padx=(12, 0))

    def _bind_keys(self):
        r = self.root
        r.bind("<Escape>", self._on_escape)
        r.bind("<F11>", lambda e: self.toggle_fullscreen())
        for key, action in (("<space>", self.toggle_pause),
                            ("<Left>", lambda: self._seek_by(-5000)),
                            ("<Right>", lambda: self._seek_by(5000)),
                            ("f", self.toggle_fullscreen)):
            r.bind(key, lambda e, a=action: self._player_key(e, a))

    def _player_key(self, event, action):
        if self._current_view != "player":
            return
        if isinstance(event.widget, (tk.Entry, ttk.Entry)):
            return  # typing in a text box
        action()
        return "break"

    def _show_view(self, name):
        if name == self._current_view:
            return
        (self.player_view if name == "results" else self.results_view).pack_forget()
        (self.results_view if name == "results" else self.player_view).pack(
            fill="both", expand=True)
        self._current_view = name

    # ------------------------------------------------------------ helpers

    def _report_exception(self, exc, val, tb):
        if getattr(self, "_reporting", False):
            return  # never stack up a pile of identical dialogs
        self._reporting = True
        try:
            messagebox.showerror(APP_TITLE, f"Unexpected error:\n\n{val}", parent=self.root)
        finally:
            self._reporting = False

    def _limit_query_length(self, *_):
        text = self.search_var.get()
        # URLs can be longer than a search query; the limit is enforced again
        # in youtube.parse_input(). Hard cap so nobody pastes a novel.
        if len(text) > 300:
            self.search_var.set(text[:300])

    def set_status(self, text, error=False):
        self.status_var.set(text)
        self.status_bar.configure(style="StatusError.TLabel" if error else "Status.TLabel")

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
            messagebox.showwarning("VLC is not installed", vlc_install_help(),
                                   parent=self.root)

    # -------------------------------------------------------------- proxy

    def _toggle_proxy_bar(self):
        if self.proxy_bar.winfo_ismapped():
            self.proxy_bar.pack_forget()
        else:
            self.proxy_bar.pack(fill="x", after=self.top_bar)

    def _apply_proxy(self):
        try:
            proxy = youtube.normalize_proxy(self.proxy_var.get())
        except youtube.InputError as exc:
            messagebox.showerror("Invalid proxy", str(exc), parent=self.root)
            return
        self._set_proxy(proxy)

    def _clear_proxy(self):
        self.proxy_var.set("")
        self._set_proxy(None)

    def _set_proxy(self, proxy):
        if proxy == self.proxy:
            return
        self.proxy = proxy
        self.proxy_button.configure(text="Proxy: ON" if proxy else "Proxy: off",
                                    style="Accent.TButton" if proxy else "TButton")
        if self._current_view == "player" and self.player:
            # The running stream was opened over the old route; stop it.
            self._stop_playback()
            self.back_to_results()
        self.set_status("Proxy enabled: all traffic now goes through it." if proxy
                        else "Proxy disabled: YouTube can see your IP address.")

    # ------------------------------------------------------------- search

    def submit(self):
        try:
            kind, value = youtube.parse_input(self.search_var.get())
        except youtube.InputError as exc:
            messagebox.showinfo(APP_TITLE, str(exc), parent=self.root)
            return
        if kind == "video":
            self.play(youtube.SearchResult(value, value, "", None))
        else:
            self.search(value)

    def search(self, query):
        self._search_gen += 1
        gen = self._search_gen
        self.worker.cancel_pending()
        if self._current_view == "player":
            self.back_to_results()
        self.set_status(f"Searching for “{query}”…")
        self.worker.submit(youtube.search, query, self.proxy,
                           on_ok=lambda res: self._on_results(gen, query, res),
                           on_err=lambda exc: self._on_search_error(gen, exc))

    def _on_search_error(self, gen, exc):
        if gen != self._search_gen:
            return
        self.set_status("Search failed.", error=True)
        messagebox.showerror("Search failed", str(exc), parent=self.root)

    def _on_results(self, gen, query, results):
        if gen != self._search_gen:
            return
        for card in self.cards:
            card.destroy()
        self.cards.clear()
        self.thumbs.clear()
        self.results = results
        self._cols = 0
        self.canvas.yview_moveto(0)
        if not results:
            self.empty_label.configure(text=f"No results for “{query}”.")
            self.canvas.itemconfigure(self._empty_window, state="normal")
            self.set_status("No results.")
            return
        self.canvas.itemconfigure(self._empty_window, state="hidden")
        for result in results:
            self.cards.append(self._make_card(result))
            self.worker.submit(self._load_thumb, result,
                               on_ok=lambda data, g=gen: self._on_thumb(g, data),
                               on_err=lambda exc: None)
        self._layout_cards()
        self.set_status(f"{len(results)} results for “{query}”.")

    def _load_thumb(self, result):
        image = youtube.fetch_thumbnail(self._session(), result, (THUMB_W, THUMB_H))
        return result.video_id, image

    def _on_thumb(self, gen, data):
        if gen != self._search_gen:
            return
        video_id, image = data
        try:
            from PIL import ImageTk
            photo = ImageTk.PhotoImage(image, master=self.root)  # memory only
        except Exception:
            return  # keep the black placeholder; a thumbnail isn't worth a dialog
        self.thumbs[video_id] = photo
        for card in self.cards:
            if card.video_id == video_id:
                card.thumb_label.configure(image=photo, width=THUMB_W, height=THUMB_H)

    def _make_card(self, result):
        card = tk.Frame(self.grid_frame, bg=SURFACE, cursor="hand2",
                        padx=8, pady=8, width=CARD_W)
        card.video_id = result.video_id
        thumb = tk.Label(card, bg="#000000", width=THUMB_W, height=THUMB_H,
                         image=_blank_image(self.root), bd=0)
        thumb.pack()
        card.thumb_label = thumb
        if result.duration:
            tk.Label(thumb, text=_fmt_time(result.duration), bg="#000000", fg=FG,
                     font=("TkDefaultFont", 9, "bold"), padx=4).place(
                relx=1.0, rely=1.0, x=-6, y=-6, anchor="se")
        title = tk.Label(card, text=_ellipsize(result.title, 90), bg=SURFACE, fg=FG,
                         font=("TkDefaultFont", 11, "bold"), wraplength=THUMB_W,
                         justify="left", anchor="w")
        title.pack(fill="x", pady=(8, 2))
        channel = tk.Label(card, text=result.channel, bg=SURFACE, fg=FG_DIM,
                           font=("TkDefaultFont", 10), anchor="w")
        channel.pack(fill="x")

        # Only recolor when the hover state really changes: reconfiguring a
        # Frame makes Tk re-run geometry, which emits fresh Enter/Leave events
        # and would otherwise loop forever.
        card.hover = False

        def set_hover(state):
            if card.hover == state:
                return
            card.hover = state
            for w in (card, title, channel):
                w.configure(bg=SURFACE_HOVER if state else SURFACE)

        def on_enter(_):
            set_hover(True)

        def on_leave(event):
            under = self.root.winfo_containing(event.x_root, event.y_root)
            if under is not None and str(under).startswith(str(card)):
                return  # moved between the card's own children
            set_hover(False)

        for w in (card, thumb, title, channel):
            w.bind("<Button-1>", lambda e, r=result: self.play(r))
            w.bind("<Enter>", on_enter, add="+")
            w.bind("<Leave>", on_leave, add="+")
        return card

    def _on_canvas_resize(self, event):
        self.canvas.itemconfigure(self._grid_window, width=event.width)
        self.canvas.coords(self._empty_window, event.width / 2, event.height / 2)
        self._layout_cards()

    def _layout_cards(self):
        width = max(self.canvas.winfo_width(), CARD_W)
        cols = max(1, width // (CARD_W + 2 * CARD_PAD))
        if cols == self._cols and self.cards and self.cards[0].winfo_manager():
            return
        self._cols = cols
        for c in range(cols + 1):
            self.grid_frame.grid_columnconfigure(c, weight=1 if c < cols else 0)
        for i, card in enumerate(self.cards):
            card.grid(row=i // cols, column=i % cols, padx=CARD_PAD, pady=CARD_PAD,
                      sticky="n")

    def _on_wheel(self, event):
        if self._current_view != "results":
            return
        widget = self.root.winfo_containing(event.x_root, event.y_root)
        if widget is None or not str(widget).startswith(str(self.canvas)):
            return
        if event.num in (4, 5):  # X11 wheel buttons
            self.canvas.yview_scroll(-3 if event.num == 4 else 3, "units")
            return
        # Windows reports multiples of 120 per notch, macOS small raw deltas.
        notches = event.delta / 120 if abs(event.delta) >= 120 else event.delta
        units = -int(notches * 3) or (-1 if event.delta > 0 else 1)
        self.canvas.yview_scroll(units, "units")

    # ------------------------------------------------------------ playback

    def play(self, result: youtube.SearchResult):
        if not youtube.is_video_id(result.video_id):
            return
        if not self._ensure_player():
            return
        self._play_gen += 1
        gen = self._play_gen
        self._stop_playback()
        self._show_view("player")
        self.title_var.set(result.title if result.title != result.video_id else "Loading…")
        self.seek_var.set(0)
        self.time_var.set("0:00 / 0:00")
        self.play_button.configure(text="❚❚ Pause")
        self.set_status("Getting the video stream…")
        proxy = self.proxy
        self.worker.submit(youtube.resolve_stream, result.video_id, proxy,
                           on_ok=lambda s: self._on_stream(gen, proxy, s),
                           on_err=lambda exc: self._on_stream_error(gen, exc))

    def _ensure_player(self) -> bool:
        if self.player is not None:
            return True
        self._show_view("player")
        self.root.update_idletasks()
        try:
            self.player = Player(self.video_frame)
        except VLCUnavailable:
            self._show_view("results")
            messagebox.showerror("VLC is not installed", vlc_install_help(),
                                 parent=self.root)
            return False
        return True

    def _on_stream(self, gen, proxy, stream: youtube.Stream):
        if gen != self._play_gen or self._current_view != "player":
            return
        if proxy != self.proxy:
            return  # proxy changed while resolving; playback was cancelled
        self.title_var.set(stream.title)
        if proxy:
            # VLC can't reliably use a proxy for https (see relay.py), so it
            # plays from a localhost relay that fetches through the proxy.
            self._relay_proxy = proxy
            url = self.relay.register(stream.url, stream.http_headers)
        else:
            self.relay.clear()
            url = stream.url
        self.player.set_volume(self.volume_var.get())
        self.player.play(url)
        self._error_shown = False
        self.set_status("Playing" + (" through proxy." if proxy else
                                     " (direct connection: YouTube sees your IP)."))
        self._schedule_tick()

    def _on_stream_error(self, gen, exc):
        if gen != self._play_gen:
            return
        self.set_status("Could not play this video.", error=True)
        messagebox.showerror("Could not play video", str(exc), parent=self.root)
        self.back_to_results()

    def _schedule_tick(self):
        if self._tick_job is None:
            self._tick_job = self.root.after(TICK_MS, self._tick)

    def _tick(self):
        self._tick_job = None
        if self.player is None or self._current_view != "player":
            return
        p = self.player
        length = p.length_ms()
        if not self._seeking:
            self.seek_var.set(p.position() * 1000)
            self.time_var.set(f"{_fmt_time(p.time_ms() // 1000)} / {_fmt_time(length // 1000)}")
        self.play_button.configure(text="❚❚ Pause" if p.is_playing() else "▶ Play")
        if p.is_error() and not self._error_shown:
            self._error_shown = True
            self.set_status("Playback failed.", error=True)
            messagebox.showerror(
                "Playback failed",
                "VLC could not play the stream. The link may have expired, or the "
                "connection / proxy was refused. Try opening the video again.",
                parent=self.root)
        if p.is_ended():
            self.set_status("Finished.")
        self._schedule_tick()

    def toggle_pause(self):
        if self.player and self._current_view == "player":
            self.player.toggle_pause()
            self._schedule_tick()

    def _set_volume(self):
        if self.player:
            self.player.set_volume(self.volume_var.get())

    def _seek_by(self, delta_ms):
        if self.player:
            self.player.seek_by(delta_ms)

    def _seek_fraction(self, event):
        width = max(1, self.seek.winfo_width())
        return min(max(event.x / width, 0.0), 1.0)

    def _seek_press(self, event):
        self._seeking = True
        self.seek_var.set(self._seek_fraction(event) * 1000)
        return "break"  # stop ttk's default "step towards click" behaviour

    def _seek_drag(self, event):
        frac = self._seek_fraction(event)
        self.seek_var.set(frac * 1000)
        if self.player:
            secs = int(frac * self.player.length_ms() / 1000)
            self.time_var.set(f"{_fmt_time(secs)} / "
                              f"{_fmt_time(self.player.length_ms() // 1000)}")
        return "break"

    def _seek_release(self, event):
        frac = self._seek_fraction(event)
        if self.player:
            self.player.set_position(frac)
        self._seeking = False
        return "break"

    def toggle_fullscreen(self):
        if self._current_view != "player" and not self._fullscreen:
            return
        self._fullscreen = not self._fullscreen
        self.root.attributes("-fullscreen", self._fullscreen)
        if self._fullscreen:
            self.top_bar.pack_forget()
            self.proxy_bar.pack_forget()
            self.status_bar.pack_forget()
            self.player_header.pack_forget()
            self.fs_button.configure(text="⛶ Exit fullscreen")
        else:
            self.status_bar.pack(side="bottom", fill="x", before=self.content)
            self.top_bar.pack(fill="x", before=self.content)
            self.player_header.pack(fill="x", before=self.video_frame)
            self.fs_button.configure(text="⛶ Fullscreen")

    def _on_escape(self, _event=None):
        if self._fullscreen:
            self.toggle_fullscreen()
        elif self._current_view == "player" and not isinstance(
                self.root.focus_get(), (tk.Entry, ttk.Entry)):
            self.back_to_results()

    def _stop_playback(self):
        if self.player:
            self.player.stop()
        self.relay.clear()

    def back_to_results(self):
        self._play_gen += 1  # cancel any stream that is still resolving
        if self._fullscreen:
            self.toggle_fullscreen()
        self._stop_playback()
        self._show_view("results")
        self.set_status("Ready.")

    # ------------------------------------------------------------- closing

    def close(self):
        self.worker.close()
        if self._tick_job:
            self.root.after_cancel(self._tick_job)
        if self.player:
            self.player.release()
            self.player = None
        self.relay.shutdown()
        self.thumbs.clear()
        self.proxy = None
        self.root.destroy()


# --------------------------------------------------------------------------
# Styling / small helpers
# --------------------------------------------------------------------------

def _setup_style(root):
    import tkinter.font as tkfont

    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
        try:
            tkfont.nametofont(name).configure(size=10)
        except tk.TclError:
            pass
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=BG, foreground=FG, fieldbackground=SURFACE,
                    bordercolor=SURFACE_HOVER, lightcolor=SURFACE, darkcolor=SURFACE,
                    troughcolor=SURFACE, focuscolor=ACCENT, insertcolor=FG,
                    selectbackground=ACCENT_DARK, selectforeground=FG)
    style.configure("App.TFrame", background=BG)
    style.configure("Bar.TFrame", background=SURFACE)
    style.configure("Bar.TLabel", background=SURFACE, foreground=FG)
    style.configure("Dim.Bar.TLabel", background=SURFACE, foreground=FG_DIM)
    style.configure("Brand.TLabel", background=SURFACE, foreground=ACCENT,
                    font=("TkDefaultFont", 13, "bold"))
    style.configure("Title.TLabel", background=BG, foreground=FG,
                    font=("TkDefaultFont", 12, "bold"))
    style.configure("Status.TLabel", background=SURFACE, foreground=FG_DIM)
    style.configure("StatusError.TLabel", background=SURFACE, foreground=ERROR)
    style.configure("TEntry", fieldbackground="#2b2b2b", foreground=FG, padding=6,
                    bordercolor="#3a3a3a")
    style.map("TEntry", bordercolor=[("focus", ACCENT)],
              lightcolor=[("focus", ACCENT)])
    style.configure("Search.TEntry", fieldbackground="#2b2b2b")
    style.configure("TButton", background="#2f2f2f", foreground=FG, padding=(12, 6),
                    bordercolor="#3a3a3a", focusthickness=0)
    style.map("TButton", background=[("pressed", "#444"), ("active", "#3a3a3a")])
    style.configure("Accent.TButton", background=ACCENT_DARK, foreground="#ffffff",
                    bordercolor=ACCENT_DARK)
    style.map("Accent.TButton", background=[("pressed", ACCENT_DARK), ("active", ACCENT)])
    style.configure("Vertical.TScrollbar", background="#2f2f2f", troughcolor=BG,
                    bordercolor=BG, arrowcolor=FG_DIM)
    style.configure("Seek.Horizontal.TScale", background=ACCENT, troughcolor="#3a3a3a",
                    bordercolor=SURFACE, lightcolor=ACCENT, darkcolor=ACCENT_DARK)


_BLANK = None


def _blank_image(root):
    global _BLANK
    if _BLANK is None:
        _BLANK = tk.PhotoImage(master=root, width=1, height=1)
    return _BLANK


def _fmt_time(seconds) -> str:
    seconds = int(max(0, seconds or 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _ellipsize(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
