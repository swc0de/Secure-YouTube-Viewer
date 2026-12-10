"""Player view: a large centred video stage with an overlaid control bar,
and the title / channel below it.

The control bar is one tk.Canvas drawn by hand, so it can fade: Tk widgets
can't be semi-transparent, so "fading" blends every colour towards the
video's black background over a few frames, then hides the bar.
"""

from __future__ import annotations

import time
import tkinter as tk
import tkinter.font as tkfont

from PIL import Image, ImageDraw

import theme

from . import icons
from .cards import fmt_time
from .ctk_setup import FONT_MEDIUM, ctk
from .widgets import Spinner, StateView, animate, ctk_font, ghost_button

HEADER_H = 52


def raise_widget(widget):
    """Stack a widget above its siblings (Canvas.lift() raises items, not the widget)."""
    widget.tk.call("raise", widget._w)
INFO_H = 128
CLICK_DELAY_MS = 230  # wait this long to tell a click from a double-click


class ControlBar(tk.Canvas):
    """Seek bar, play/pause, time, volume and fullscreen, all on one canvas."""

    def __init__(self, parent, on_toggle, on_seek, on_volume, on_fullscreen, on_preview):
        super().__init__(parent, height=theme.px(theme.CONTROL_H), bg=theme.VIDEO_BG,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.on_toggle, self.on_seek, self.on_volume = on_toggle, on_seek, on_volume
        self.on_fullscreen, self.on_preview = on_fullscreen, on_preview
        self.position = 0.0
        self.time_ms = 0
        self.length_ms = 0
        self.playing = False
        self.volume = 80
        self.fullscreen = False
        self.alpha = 1.0
        self.hover = None
        self.drag = None
        self.drag_value = 0.0
        self.font = tkfont.Font(font=theme.font(theme.FS_SM, "bold"))
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", self._motion)
        self.bind("<Enter>", self._motion)  # e.g. bar fades in under a still pointer
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)

    # -- geometry -----------------------------------------------------------

    def _geo(self):
        w = max(self.winfo_width(), 200)
        pad = theme.px(theme.SP_4)
        g = {
            "w": w, "pad": pad,
            "seek_y": theme.px(14), "seek_x0": pad, "seek_x1": w - pad,
            "row_y": theme.px(42),
            "play_x": pad + theme.px(16),
            "time_x": pad + theme.px(44),
            "fs_x": w - pad - theme.px(16),
            "hit": theme.px(18),
        }
        g["vol_x1"] = g["fs_x"] - theme.px(32)
        g["vol_x0"] = g["vol_x1"] - theme.px(theme.VOLUME_W)
        g["vol_icon_x"] = g["vol_x0"] - theme.px(22)
        return g

    def _region(self, x, y):
        g = self._geo()
        if abs(y - g["seek_y"]) <= theme.px(theme.SEEK_HIT_H) / 2 and \
                g["seek_x0"] - 6 <= x <= g["seek_x1"] + 6:
            return "seek"
        if abs(y - g["row_y"]) <= g["hit"]:
            if abs(x - g["play_x"]) <= g["hit"]:
                return "play"
            if abs(x - g["fs_x"]) <= g["hit"]:
                return "fullscreen"
            if abs(x - g["vol_icon_x"]) <= g["hit"]:
                return "volume_icon"
            if g["vol_x0"] - 6 <= x <= g["vol_x1"] + 6:
                return "volume"
        return None

    def _frac(self, x, x0, x1):
        return min(max((x - x0) / max(1, x1 - x0), 0.0), 1.0)

    # -- drawing ------------------------------------------------------------

    def _c(self, color):
        return theme.blend(theme.VIDEO_BG, color, self.alpha)

    def _icon(self, name):
        a = round(self.alpha * 8) / 8  # quantised so the icon cache stays small
        return icons.photo(name, theme.px(theme.ICON_MD), theme.blend(theme.VIDEO_BG,
                                                                      theme.CONTROL_ICON, a))

    def draw(self):
        self.delete("all")
        g = self._geo()
        w, h = g["w"], self.winfo_height()
        self.create_rectangle(0, 0, w, h, fill=self._c(theme.CONTROL_BG), width=0)

        # Seek bar
        seek_active = self.hover == "seek" or self.drag == "seek"
        th = theme.px(theme.SEEK_H_HOVER if seek_active else theme.SEEK_H)
        x0, x1, y = g["seek_x0"], g["seek_x1"], g["seek_y"]
        pos = self.drag_value if self.drag == "seek" else self.position
        self.create_line(x0, y, x1, y, width=th, capstyle="round", fill=self._c(theme.CONTROL_TRACK))
        if seek_active and self.hover_x is not None and self.drag != "seek":
            hx = min(max(self.hover_x, x0), x1)
            px_pos = x0 + (x1 - x0) * pos
            if hx > px_pos:
                self.create_line(px_pos, y, hx, y, width=th, capstyle="round",
                                 fill=self._c(theme.blend(theme.CONTROL_TRACK, theme.TEXT, 0.35)))
        fill_x = x0 + (x1 - x0) * pos
        if fill_x > x0:
            self.create_line(x0, y, fill_x, y, width=th, capstyle="round", fill=self._c(theme.ACCENT))
        if seek_active:
            r = theme.px(7)
            self.create_oval(fill_x - r, y - r, fill_x + r, y + r, width=0,
                             fill=self._c(theme.ACCENT_HOVER))

        # Hover halos behind icons
        ry = g["row_y"]
        hr = theme.px(18)
        for region, cx in (("play", g["play_x"]), ("fullscreen", g["fs_x"]),
                           ("volume_icon", g["vol_icon_x"])):
            if self.hover == region:
                self.create_oval(cx - hr, ry - hr, cx + hr, ry + hr, width=0,
                                 fill=self._c(theme.CONTROL_HOVER))

        self.create_image(g["play_x"], ry, image=self._icon("pause" if self.playing else "play"))
        text = f"{fmt_time(self.time_ms // 1000)}  /  {fmt_time(self.length_ms // 1000)}"
        if self.drag == "seek":
            text = f"{fmt_time(self.drag_value * self.length_ms / 1000)}  /  " \
                   f"{fmt_time(self.length_ms // 1000)}"
        self.create_text(g["time_x"], ry, text=text, anchor="w", font=self.font,
                         fill=self._c(theme.CONTROL_ICON))

        vol = self.drag_value if self.drag == "volume" else self.volume / 100
        vol_icon = "volume_mute" if vol <= 0 else ("volume_low" if vol < 0.5 else "volume")
        self.create_image(g["vol_icon_x"], ry, image=self._icon(vol_icon))
        vx0, vx1 = g["vol_x0"], g["vol_x1"]
        vt = theme.px(4)
        self.create_line(vx0, ry, vx1, ry, width=vt, capstyle="round",
                         fill=self._c(theme.CONTROL_TRACK))
        vx = vx0 + (vx1 - vx0) * vol
        if vx > vx0:
            self.create_line(vx0, ry, vx, ry, width=vt, capstyle="round",
                             fill=self._c(theme.CONTROL_ICON))
        kr = theme.px(6 if self.hover == "volume" or self.drag == "volume" else 5)
        self.create_oval(vx - kr, ry - kr, vx + kr, ry + kr, width=0, fill=self._c(theme.CONTROL_ICON))

        self.create_image(g["fs_x"], ry, image=self._icon(
            "fullscreen_exit" if self.fullscreen else "fullscreen"))

    hover_x = None

    # -- state --------------------------------------------------------------

    def set_state(self, position, time_ms, length_ms, playing):
        changed = (position, time_ms // 1000, length_ms, playing) != (
            self.position, self.time_ms // 1000, self.length_ms, self.playing)
        self.position, self.time_ms, self.length_ms, self.playing = (
            position, time_ms, length_ms, playing)
        if changed and self.drag is None:
            self.draw()

    def set_alpha(self, alpha):
        self.alpha = alpha
        self.draw()

    # -- events -------------------------------------------------------------

    def _motion(self, e):
        region = self._region(e.x, e.y)
        self.hover = region
        self.hover_x = e.x
        if region == "seek" or self.drag == "seek":
            g = self._geo()
            frac = self._frac(e.x, g["seek_x0"], g["seek_x1"])
            self.on_preview(frac, e.x)
        else:
            self.on_preview(None, 0)
        self.draw()

    def _leave(self, _e):
        if self.drag:
            return
        self.hover = None
        self.hover_x = None
        self.on_preview(None, 0)
        self.draw()

    def _press(self, e):
        g = self._geo()
        region = self._region(e.x, e.y)
        if region == "seek":
            self.drag = "seek"
            self.drag_value = self._frac(e.x, g["seek_x0"], g["seek_x1"])
        elif region == "volume":
            self.drag = "volume"
            self.drag_value = self._frac(e.x, g["vol_x0"], g["vol_x1"])
            self.on_volume(int(self.drag_value * 100))
        elif region == "play":
            self.on_toggle()
        elif region == "fullscreen":
            self.on_fullscreen()
        self.draw()
        return "break"

    def _drag(self, e):
        g = self._geo()
        if self.drag == "seek":
            self.drag_value = self._frac(e.x, g["seek_x0"], g["seek_x1"])
            self.hover_x = e.x
            self.on_preview(self.drag_value, e.x)
        elif self.drag == "volume":
            self.drag_value = self._frac(e.x, g["vol_x0"], g["vol_x1"])
            self.on_volume(int(self.drag_value * 100))
        self.draw()
        return "break"

    def _release(self, e):
        if self.drag == "seek":
            self.position = self.drag_value
            self.on_seek(self.drag_value)
        elif self.drag == "volume":
            self.volume = int(self.drag_value * 100)
            self.on_volume(self.volume)
        self.drag = None
        self.hover = self._region(e.x, e.y)
        if self.hover != "seek":
            self.on_preview(None, 0)
        self.draw()
        return "break"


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
    def __init__(self, parent, on_back, on_toggle, on_seek, on_volume, on_fullscreen):
        super().__init__(parent, fg_color=theme.BG, corner_radius=0)
        self.on_toggle, self.on_fullscreen = on_toggle, on_fullscreen
        self.fullscreen = False
        self.playing = False
        self._controls_visible = True
        self._fade = None
        self._last_pointer = None
        self._last_move = time.monotonic()
        self._watch_job = None
        self._click_job = None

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
        self.controls = ControlBar(self.stage, on_toggle=on_toggle, on_seek=on_seek,
                                   on_volume=on_volume, on_fullscreen=on_fullscreen,
                                   on_preview=self._preview)
        self.bubble = ctk.CTkLabel(self.stage, text="", fg_color=theme.TOOLTIP_BG,
                                   bg_color=theme.VIDEO_BG, corner_radius=theme.R_SM,
                                   text_color=theme.TEXT, font=ctk_font(theme.FS_SM, "bold"),
                                   height=28)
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

    def _place_controls(self):
        if self._controls_visible:
            self.controls.place(x=0, rely=1.0, relwidth=1, anchor="sw")
            raise_widget(self.controls)

    # -- content --------------------------------------------------------------

    def set_back_label(self, text):
        self.back_button.configure(text="  " + text)

    def set_loading(self, title, channel):
        self.hide_error()
        self.title.configure(text=title or "Loading…")
        self.set_channel(channel)
        self.route_chip.pack_forget()
        self.controls.set_state(0.0, 0, 0, False)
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
        self.error.set("alert", title, message, actions, tone="error")
        self.error.place(relx=0.5, rely=0.45, anchor="center")
        self.error.lift()

    def hide_error(self):
        self.error.place_forget()

    def update_state(self, position, time_ms, length_ms, playing, volume):
        self.playing = playing
        if self.controls.drag != "volume":
            self.controls.volume = volume
        self.controls.set_state(position, time_ms, length_ms, playing)

    def set_fullscreen(self, fullscreen):
        self.fullscreen = fullscreen
        self.controls.fullscreen = fullscreen
        self.layout()
        self.controls.draw()
        self.poke()

    # -- control bar auto-hide ----------------------------------------------

    def activate(self):
        """Called when the view is shown: start watching the pointer."""
        if self._watch_job is None:
            self._watch()

    def deactivate(self):
        if self._watch_job is not None:
            self.after_cancel(self._watch_job)
            self._watch_job = None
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
                and self.controls.drag is None):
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
        self.bubble.configure(text=f"  {fmt_time(frac * self.controls.length_ms / 1000)}  ")
        self.bubble.update_idletasks()
        bw = self.bubble.winfo_reqwidth()
        sw = self.stage.winfo_width()
        bx = int(min(max(x - bw / 2, theme.px(theme.SP_2)), sw - bw - theme.px(theme.SP_2)))
        by = self.stage.winfo_height() - self.controls.winfo_height() - theme.px(36)
        self.bubble.place(x=bx, y=by)
        self.bubble.lift()

    # -- clicks on the video -------------------------------------------------

    def _video_click(self, _e):
        self.poke()
        if self._click_job:
            self.after_cancel(self._click_job)
        self._click_job = self.after(CLICK_DELAY_MS, self._single_click)

    def _single_click(self):
        self._click_job = None
        self.on_toggle()

    def _video_double_click(self, _e):
        if self._click_job:
            self.after_cancel(self._click_job)
            self._click_job = None
        self.on_fullscreen()
