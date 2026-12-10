"""Player view: a large centred video stage with an overlaid control bar
(ui/controlbar.py), and the title / channel below it.

Menus, the video settings panel, the shortcuts list and the "Up next" card
open over the video (ui/player_panels.py). While any of them is open the
control bar stays visible instead of fading out.
"""

from __future__ import annotations

import time
import tkinter as tk

from PIL import Image, ImageDraw

import theme

from . import icons
from .cards import fmt_time
from .controlbar import ControlBar
from .ctk_setup import FONT_MEDIUM, ctk
from .player_panels import PopupMenu, SettingsPanel, ShortcutsOverlay, UpNextCard
from .widgets import Spinner, StateView, animate, ctk_font, ghost_button

HEADER_H = 52


def raise_widget(widget):
    """Stack a widget above its siblings (Canvas.lift() raises items, not the widget)."""
    widget.tk.call("raise", widget._w)
INFO_H = 128
CLICK_DELAY_MS = 230  # wait this long to tell a click from a double-click


def _avatar(name: str, size: int):
    """Round channel avatar with the channel's initial (drawn locally)."""
    ss = 4
    n = size * ss
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((0, 0, n - 1, n - 1), fill=theme.hex_to_rgb(theme.ACCENT_MUTED) + (255,),
              outline=theme.hex_to_rgb(theme.ACCENT_PRESSED) + (255,), width=ss * 2)
    letter = (name.strip()[:1] or "?").upper()
    try:
        from PIL import ImageFont
        font = ImageFont.truetype(FONT_MEDIUM, int(n * 0.45))
        x0, y0, x1, y1 = d.textbbox((0, 0), letter, font=font)
        d.text(((n - (x1 - x0)) / 2 - x0, (n - (y1 - y0)) / 2 - y0), letter, font=font,
               fill=theme.hex_to_rgb(theme.ACCENT_HOVER) + (255,))
    except OSError:
        pass
    img = img.resize((size * 2, size * 2), Image.LANCZOS)
    return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))


class PlayerView(ctk.CTkFrame):
    """on_action(name, *args) receives every control: "toggle", "seek",
    "volume", "mute", "skip_back", "skip_fwd", "next", "loop", "ab",
    "captions", "speed", "quality", "chapters", "settings", "pip",
    "fullscreen" (menu buttons also get the button's x position)."""

    def __init__(self, parent, on_back, on_action):
        super().__init__(parent, fg_color=theme.BG, corner_radius=0)
        self.on_action = on_action
        self.fullscreen = False
        self.playing = False
        self._controls_visible = True
        self._fade = None
        self._last_pointer = None
        self._last_move = time.monotonic()
        self._watch_job = None
        self._click_job = None
        self.menu: PopupMenu | None = None
        self.menu_kind = None
        self.panel_open = False
        self._panel_anim = None
        self.shortcuts: ShortcutsOverlay | None = None
        self.up_next: UpNextCard | None = None

        # Header (back button)
        # Plain tk frames: CustomTkinter refuses width/height in place().
        self.header = tk.Frame(self, bg=theme.BG, highlightthickness=0, bd=0)
        self.back_button = ghost_button(self.header, "  Back to results", on_back, icon="back")
        self.back_button.pack(side="left", pady=theme.SP_2)

        # Video stage
        self.stage = tk.Frame(self, bg=theme.VIDEO_BG, highlightthickness=0, bd=0)
        self.video_frame = tk.Frame(self.stage, bg=theme.VIDEO_BG, highlightthickness=0, bd=0,
                                    cursor="hand2")
        self.video_frame.place(x=0, y=0, relwidth=1, relheight=1)
        self.spinner = Spinner(self.stage, size=56)
        self.error = StateView(self.stage)
        self.notice = StateView(self.stage)        # "Audio only" / "Playing in mini player"
        self.controls = ControlBar(self.stage, on_action=self._bar_action)
        self.bubble = ctk.CTkLabel(self.stage, text="", fg_color=theme.TOOLTIP_BG,
                                   bg_color=theme.VIDEO_BG, corner_radius=theme.R_SM,
                                   text_color=theme.TEXT, font=ctk_font(theme.FS_SM, "bold"),
                                   height=28)
        self.panel = SettingsPanel(self.stage, on_change=lambda k, v: self.on_action("panel", k, v),
                                   on_close=self.close_panel)
        for w in (self.video_frame, self.stage):
            w.bind("<Button-1>", self._video_click)
            w.bind("<Double-Button-1>", self._video_double_click)
            w.bind("<Motion>", lambda e: self.poke())

        # Info below the video
        self.info = tk.Frame(self, bg=theme.BG, highlightthickness=0, bd=0)
        self.title = ctk.CTkLabel(self.info, text="", font=ctk_font(theme.FS_XL, "bold"),
                                  text_color=theme.TEXT, anchor="w", justify="left")
        self.title.pack(fill="x", pady=(0, theme.SP_3))
        row = ctk.CTkFrame(self.info, fg_color="transparent")
        row.pack(fill="x")
        self.avatar = ctk.CTkLabel(row, text="")
        self.avatar.pack(side="left")
        self.channel = ctk.CTkLabel(row, text="", font=ctk_font(theme.FS_MD, "bold"),
                                    text_color=theme.TEXT)
        self.channel.pack(side="left", padx=theme.SP_3)
        self.route_chip = ctk.CTkLabel(row, text="", height=30, corner_radius=15,
                                       fg_color=theme.SURFACE_2, text_color=theme.TEXT_2,
                                       font=ctk_font(theme.FS_SM), compound="left")
        self.route_chip.pack(side="right")
        self.stream_chip = ctk.CTkLabel(row, text="", height=30, corner_radius=15,
                                        fg_color=theme.SURFACE_2, text_color=theme.TEXT_2,
                                        font=ctk_font(theme.FS_SM))

        self.on_stage_resized = None   # set by the playback controller
        self.bind("<Configure>", lambda e: self.layout())

    # -- layout ---------------------------------------------------------------

    def layout(self):
        W, H = self.winfo_width(), self.winfo_height()
        if W < 10 or H < 10:
            return
        if self.fullscreen:
            self.header.place_forget()
            self.info.place_forget()
            self.stage.place(x=0, y=0, relwidth=1, relheight=1, width=0, height=0)
        else:
            pad = theme.px(theme.SP_6)
            header_h, info_h = theme.px(HEADER_H), theme.px(INFO_H)
            avail_w = W - 2 * pad
            avail_h = H - header_h - info_h - theme.px(theme.SP_3)
            vw = int(max(160, min(avail_w, avail_h * 16 / 9)))
            vh = int(vw * 9 / 16)
            x = (W - vw) // 2
            self.header.place(x=x, y=0, width=vw, height=header_h)
            self.stage.place(x=x, y=header_h, width=vw, height=vh, relwidth=0, relheight=0)
            self.info.place(x=x, y=header_h + vh + theme.px(theme.SP_4), width=vw)
            self.title.configure(wraplength=max(200, vw / theme.SCALE - 8))
        self._place_controls()
        if self.on_stage_resized is not None:
            self.after_idle(self.on_stage_resized)
        if self.panel_open and self._panel_anim is None:
            self._place_panel(1.0)
        if self.menu is not None:
            self._place_menu()

    def _place_controls(self):
        if self._controls_visible:
            self.controls.place(x=0, rely=1.0, relwidth=1, anchor="sw")
            raise_widget(self.controls)

    def stage_size(self):
        return max(1, self.stage.winfo_width()), max(1, self.stage.winfo_height())

    # -- content --------------------------------------------------------------

    def set_back_label(self, text):
        self.back_button.configure(text="  " + text)

    def set_loading(self, title, channel):
        self.hide_error()
        self.hide_notice()
        self.hide_up_next()
        self.close_menu()
        self.title.configure(text=title or "Loading…")
        self.set_channel(channel)
        self.route_chip.pack_forget()
        self.stream_chip.pack_forget()
        self.controls.set_state(position=0.0, time_ms=0, length_ms=0, playing=False,
                                chapters=[], chapter_title="", ab=(None, None))
        self.set_busy(True)
        self.show_controls()

    def set_channel(self, channel):
        if channel:
            self.avatar.configure(image=_avatar(channel, 36))
            self.avatar.pack(side="left", before=self.channel)
            self.channel.configure(text=channel)
        else:
            self.avatar.pack_forget()
            self.channel.configure(text="")

    def set_route(self, proxied: bool):
        self.route_chip.pack(side="right")
        self.route_chip.configure(
            text="  Routed through your proxy   " if proxied
            else "  Direct connection · YouTube sees your IP   ",
            image=icons.ctk_image("shield_check" if proxied else "globe", theme.ICON_SM,
                                  theme.ACCENT if proxied else theme.TEXT_2))

    def set_stream_info(self, text):
        """Small chip next to the route, e.g. "1080p · video + audio"."""
        if text:
            self.stream_chip.configure(text=f"   {text}   ")
            self.stream_chip.pack(side="right", padx=(0, theme.SP_2))
        else:
            self.stream_chip.pack_forget()

    def set_busy(self, busy):
        if busy:
            self.spinner.place(relx=0.5, rely=0.5, anchor="center")
            raise_widget(self.spinner)
            self.spinner.start()
        else:
            self.spinner.stop()
            self.spinner.place_forget()

    def show_error(self, title, message, actions):
        self.set_busy(False)
        self.hide_notice()
        self.error.set("alert", title, message, actions, tone="error")
        self.error.place(relx=0.5, rely=0.45, anchor="center")
        self.error.lift()

    def hide_error(self):
        self.error.place_forget()

    def show_notice(self, icon, title, message="", actions=()):
        """A calm message over the video (audio-only mode, mini player)."""
        self.notice.set(icon, title, message, actions)
        self.notice.place(relx=0.5, rely=0.42, anchor="center")
        raise_widget(self.notice)

    def hide_notice(self):
        self.notice.place_forget()

    def update_state(self, **state):
        self.playing = state.get("playing", self.playing)
        if self.controls.drag == "volume":
            state.pop("volume", None)
            state.pop("muted", None)
        self.controls.set_state(**state)

    def set_fullscreen(self, fullscreen):
        self.fullscreen = fullscreen
        self.controls.fullscreen = fullscreen
        self.layout()
        self.controls.draw()
        self.poke()

    # -- control bar actions --------------------------------------------------

    def _bar_action(self, name, *args):
        self.poke()
        if name == "preview":
            self._preview(*args)
        elif name == "tip":
            self._tip(*args)
        else:
            self.on_action(name, *args)

    # -- pop-up menus -----------------------------------------------------------

    def show_menu(self, kind, title, items, on_pick, anchor_x):
        """Open (or, if the same one is open, close) a menu above the control bar."""
        if self.menu is not None and self.menu_kind == kind:
            self.close_menu()
            return
        self.close_menu()
        self.close_shortcuts()

        def pick(value):
            self.close_menu()
            on_pick(value)

        self.menu = PopupMenu(self.stage, title, items, pick, self.close_menu)
        self.menu_kind = kind
        self._menu_anchor = anchor_x
        self._place_menu()
        self.menu.scroll_to_selected()
        self.show_controls()

    def _place_menu(self):
        if self.menu is None:
            return
        self.menu.update_idletasks()
        sw, sh = self.stage_size()
        mw = self.menu.winfo_reqwidth()
        mh = self.menu.winfo_reqheight()
        x = int(min(max(self._menu_anchor - mw / 2, theme.px(theme.SP_2)), sw - mw - theme.px(theme.SP_2)))
        bottom = sh - self.controls.winfo_reqheight() - theme.px(theme.SP_2)
        y = max(theme.px(theme.SP_2), bottom - mh)
        self.menu.place(x=x, y=y)
        raise_widget(self.menu)

    def close_menu(self):
        if self.menu is not None:
            self.menu.destroy()
            self.menu = None
            self.menu_kind = None

    # -- settings panel ---------------------------------------------------------

    def toggle_panel(self):
        (self.close_panel if self.panel_open else self.open_panel)()

    def open_panel(self):
        if self.panel_open:
            return
        self.close_menu()
        self.close_shortcuts()
        self.panel_open = True
        self._slide_panel(0.0, 1.0)
        self.show_controls()

    def close_panel(self):
        if not self.panel_open:
            return
        self.panel_open = False
        self._slide_panel(1.0, 0.0)

    def _place_panel(self, t):
        sw, sh = self.stage_size()
        pw = min(theme.px(theme.PANEL_W), sw - theme.px(theme.SP_4))
        bottom = sh - (self.controls.winfo_reqheight() if self._controls_visible else 0)
        x = int(sw - pw * t)
        self.panel.place(x=x, y=0, width=pw, height=max(80, bottom))
        raise_widget(self.panel)

    def _slide_panel(self, start, end):
        if self._panel_anim:
            self._panel_anim.cancel()

        def step(t):
            self._place_panel(start + (end - start) * t)

        def done():
            self._panel_anim = None
            if not self.panel_open:
                self.panel.place_forget()

        self._panel_anim = animate(self, theme.TRANSITION_MS, step, done)

    # -- shortcuts overlay --------------------------------------------------------

    def toggle_shortcuts(self):
        if self.shortcuts is not None:
            self.close_shortcuts()
            return
        self.close_menu()
        self.shortcuts = ShortcutsOverlay(self, on_close=self.close_shortcuts)
        self.shortcuts.place(relx=0.5, rely=0.5, anchor="center")
        raise_widget(self.shortcuts)

    def close_shortcuts(self):
        if self.shortcuts is not None:
            self.shortcuts.destroy()
            self.shortcuts = None

    # -- up next -------------------------------------------------------------------

    def show_up_next(self, title, seconds, on_play, on_cancel):
        self.hide_up_next()

        def play():
            self.hide_up_next()
            on_play()

        def cancel():
            self.hide_up_next()
            on_cancel()

        self.up_next = UpNextCard(self.stage, title, seconds, play, cancel)
        self.up_next.place(relx=1.0, x=-theme.px(theme.SP_4), rely=1.0,
                           y=-(self.controls.winfo_reqheight() + theme.px(theme.SP_4)), anchor="se")
        raise_widget(self.up_next)
        self.show_controls()

    def hide_up_next(self):
        if self.up_next is not None:
            self.up_next.stop()
            self.up_next.destroy()
            self.up_next = None

    def close_overlays(self) -> bool:
        """Esc: close the topmost overlay. Returns False if nothing was open."""
        if self.shortcuts is not None:
            self.close_shortcuts()
        elif self.menu is not None:
            self.close_menu()
        elif self.panel_open:
            self.close_panel()
        else:
            return False
        return True

    @property
    def overlay_open(self) -> bool:
        return (self.menu is not None or self.panel_open or self.shortcuts is not None
                or self.up_next is not None)

    # -- control bar auto-hide ----------------------------------------------

    def activate(self):
        """Called when the view is shown: start watching the pointer."""
        if self._watch_job is None:
            self._watch()

    def deactivate(self):
        if self._watch_job is not None:
            self.after_cancel(self._watch_job)
            self._watch_job = None
        self.close_menu()
        self.close_shortcuts()
        self.show_controls(animated=False)

    def poke(self):
        """User activity: show the controls and restart the hide timer."""
        self._last_move = time.monotonic()
        self.show_controls()

    def _watch(self):
        self._watch_job = None
        try:
            pointer = self.winfo_pointerxy()
        except tk.TclError:
            return
        if pointer != self._last_pointer:
            self._last_pointer = pointer
            if self._pointer_in_stage(pointer):
                self.poke()
        idle = (time.monotonic() - self._last_move) * 1000
        over_controls = self._pointer_over(self.controls, pointer)
        if (idle > theme.CONTROLS_HIDE_MS and self.playing and not over_controls
                and self.controls.drag is None and not self.overlay_open):
            self.hide_controls()
        self._watch_job = self.after(150, self._watch)

    def _pointer_in_stage(self, pointer):
        return self._pointer_over(self.stage, pointer)

    @staticmethod
    def _pointer_over(widget, pointer):
        try:
            if not widget.winfo_ismapped():
                return False
            x, y = widget.winfo_rootx(), widget.winfo_rooty()
            return x <= pointer[0] < x + widget.winfo_width() and \
                y <= pointer[1] < y + widget.winfo_height()
        except tk.TclError:
            return False

    def show_controls(self, animated=True):
        cursor = "hand2"
        self.video_frame.configure(cursor=cursor)
        self.stage.configure(cursor=cursor)
        if self._controls_visible and (self._fade is None):
            return
        if self._fade:
            self._fade.cancel()
            self._fade = None
        self._controls_visible = True
        self._place_controls()
        start = self.controls.alpha
        if not animated:
            self.controls.set_alpha(1.0)
            return

        def step(t):
            self.controls.set_alpha(start + (1 - start) * t)

        def done():
            self._fade = None

        self._fade = animate(self, theme.CONTROLS_FADE_MS, step, done)

    def hide_controls(self):
        if not self._controls_visible or self._fade is not None:
            return
        start = self.controls.alpha
        self.bubble.place_forget()

        def step(t):
            self.controls.set_alpha(start * (1 - t))

        def done():
            self._fade = None
            self._controls_visible = False
            self.controls.place_forget()
            self.video_frame.configure(cursor="none")
            self.stage.configure(cursor="none")

        self._fade = animate(self, theme.CONTROLS_FADE_MS, step, done, easing=theme.ease_in_out)

    def _preview(self, frac, x):
        if frac is None or not self.controls.length_ms:
            self.bubble.place_forget()
            return
        seconds = frac * self.controls.length_ms / 1000
        text = fmt_time(seconds)
        chapter = next((c for c in self.controls.chapters if c.start <= seconds < c.end), None)
        if chapter is not None:
            title = chapter.title if len(chapter.title) <= 40 else chapter.title[:39] + "…"
            text = f"{text}  ·  {title}"
        self._tip(text, x, above=theme.px(36))

    def _tip(self, text, x, above=None):
        if not text:
            self.bubble.place_forget()
            return
        self.bubble.configure(text=f"  {text}  ")
        self.bubble.update_idletasks()
        bw = self.bubble.winfo_reqwidth()
        sw = self.stage.winfo_width()
        bx = int(min(max(x - bw / 2, theme.px(theme.SP_2)), sw - bw - theme.px(theme.SP_2)))
        by = self.stage.winfo_height() - self.controls.winfo_height() - (above or theme.px(12)) \
            - (0 if above else theme.px(20))
        self.bubble.place(x=bx, y=by)
        raise_widget(self.bubble)

    # -- clicks on the video -------------------------------------------------

    def _video_click(self, _e):
        self.poke()
        if self.close_overlays_on_click():
            return
        if self._click_job:
            self.after_cancel(self._click_job)
        self._click_job = self.after(CLICK_DELAY_MS, self._single_click)

    def close_overlays_on_click(self) -> bool:
        """A click on the video first closes an open menu / panel."""
        if self.menu is not None or self.panel_open:
            self.close_menu()
            self.close_panel()
            return True
        return False

    def _single_click(self):
        self._click_job = None
        self.on_action("toggle")

    def _video_double_click(self, _e):
        if self._click_job:
            self.after_cancel(self._click_job)
            self._click_job = None
        self.on_action("fullscreen")
