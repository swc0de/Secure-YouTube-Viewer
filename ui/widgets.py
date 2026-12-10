"""Reusable widgets and helpers: animation, buttons, toasts, empty/error
states and a loading spinner. All colours/sizes come from theme.py."""

from __future__ import annotations

import math
import tkinter as tk

from PIL import Image, ImageDraw

import theme

from . import icons
from .ctk_setup import ctk

# ------------------------------------------------------------------ fonts

_FONTS: dict = {}


def ctk_font(size: int, weight: str = "normal"):
    key = (size, weight)
    if key not in _FONTS:
        _FONTS[key] = ctk.CTkFont(family=theme.FONT_FAMILY, size=size, weight=weight)
    return _FONTS[key]


# -------------------------------------------------------------- animation

class Animation:
    """Calls step(t) with t eased from 0 to 1 over `duration` ms."""

    def __init__(self, widget, duration, step, done=None, easing=theme.ease_out):
        self.widget, self.duration, self.step = widget, max(1, duration), step
        self.done, self.easing = done, easing
        self._elapsed = 0
        self._job = None
        self._tick()

    def _tick(self):
        self._job = None
        t = min(1.0, self._elapsed / self.duration)
        try:
            self.step(self.easing(t))
        except tk.TclError:
            return  # widget destroyed mid-animation
        if t >= 1.0:
            if self.done:
                self.done()
            return
        self._elapsed += theme.FRAME_MS
        self._job = self.widget.after(theme.FRAME_MS, self._tick)

    def cancel(self):
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None


def animate(widget, duration, step, done=None, easing=theme.ease_out) -> Animation:
    return Animation(widget, duration, step, done, easing)


# ---------------------------------------------------------------- buttons

def primary_button(parent, text, command, icon=None, **kw):
    opts = dict(text=text, command=command, height=40, corner_radius=theme.R_MD,
                fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
                text_color=theme.TEXT_ON_ACCENT, font=ctk_font(theme.FS_MD, "bold"),
                image=icons.ctk_image(icon, theme.ICON_SM, theme.TEXT_ON_ACCENT) if icon else None,
                compound="left", cursor="hand2")
    opts.update(kw)
    return ctk.CTkButton(parent, **opts)


def secondary_button(parent, text, command, icon=None, **kw):
    opts = dict(text=text, command=command, height=40, corner_radius=theme.R_MD,
                fg_color=theme.SURFACE_3, hover_color=theme.SURFACE_4,
                border_width=1, border_color=theme.BORDER_STRONG,
                text_color=theme.TEXT, font=ctk_font(theme.FS_MD),
                image=icons.ctk_image(icon, theme.ICON_SM, theme.TEXT) if icon else None,
                compound="left", cursor="hand2")
    opts.update(kw)
    return ctk.CTkButton(parent, **opts)


def ghost_button(parent, text, command, icon=None, **kw):
    opts = dict(text=text, command=command, height=36, corner_radius=theme.R_MD,
                fg_color="transparent", hover_color=theme.SURFACE_3,
                text_color=theme.TEXT_2, font=ctk_font(theme.FS_MD),
                image=icons.ctk_image(icon, theme.ICON_SM, theme.TEXT_2) if icon else None,
                compound="left", cursor="hand2")
    opts.update(kw)
    return ctk.CTkButton(parent, **opts)


# ----------------------------------------------------------------- toasts

_TOAST_STYLE = {
    "info": ("info", theme.INFO),
    "success": ("check", theme.SUCCESS),
    "warning": ("warning", theme.WARNING),
    "error": ("alert", theme.ERROR),
}


class ToastManager:
    """Small notifications stacked in the bottom-right corner."""

    MAX = 4

    def __init__(self, root):
        self.root = root
        self.toasts: list[ctk.CTkFrame] = []

    def show(self, message: str, kind: str = "info", title: str | None = None):
        icon_name, color = _TOAST_STYLE.get(kind, _TOAST_STYLE["info"])
        toast = ctk.CTkFrame(self.root, width=theme.TOAST_W, corner_radius=theme.R_LG,
                             fg_color=theme.SURFACE_3, border_width=1,
                             border_color=theme.BORDER_STRONG, bg_color=theme.BG)
        bar = ctk.CTkFrame(toast, width=4, height=8, corner_radius=2, fg_color=color)
        bar.pack(side="left", fill="y", padx=(theme.SP_2, 0), pady=theme.SP_3)
        ctk.CTkLabel(toast, text="", image=icons.ctk_image(icon_name, theme.ICON_MD, color)
                     ).pack(side="left", anchor="n", padx=(theme.SP_3, theme.SP_2),
                            pady=theme.SP_3)
        body = ctk.CTkFrame(toast, fg_color="transparent")
        body.pack(side="left", fill="both", expand=True, pady=theme.SP_3)
        if title:
            ctk.CTkLabel(body, text=title, font=ctk_font(theme.FS_MD, "bold"),
                         text_color=theme.TEXT, anchor="w", justify="left").pack(fill="x")
        ctk.CTkLabel(body, text=message, font=ctk_font(theme.FS_SM), text_color=theme.TEXT_2,
                     anchor="w", justify="left",
                     wraplength=theme.TOAST_W - 110).pack(fill="x")
        close = ctk.CTkButton(toast, text="", width=28, height=28, corner_radius=theme.R_SM,
                              fg_color="transparent", hover_color=theme.SURFACE_4,
                              image=icons.ctk_image("close", 14, theme.TEXT_2),
                              command=lambda: self.dismiss(toast), cursor="hand2")
        close.pack(side="right", anchor="n", padx=theme.SP_2, pady=theme.SP_2)

        toast.slide = 1.0  # 1 = fully off to the right, 0 = in place
        self.toasts.append(toast)
        while len(self.toasts) > self.MAX:
            self.dismiss(self.toasts[0], animated=False)
        self._layout()

        def step(t):
            toast.slide = 1.0 - t
            self._layout()

        animate(toast, theme.TRANSITION_MS, step)
        ms = theme.TOAST_ERROR_MS if kind == "error" else theme.TOAST_MS
        toast.after(ms, lambda: self.dismiss(toast))
        return toast

    def dismiss(self, toast, animated=True):
        if toast not in self.toasts:
            return
        if not animated:
            self.toasts.remove(toast)
            toast.destroy()
            self._layout()
            return

        def step(t):
            toast.slide = t
            self._layout()

        def done():
            if toast in self.toasts:
                self.toasts.remove(toast)
            toast.destroy()
            self._layout()

        animate(toast, theme.TRANSITION_MS, step, done, easing=theme.ease_in_out)

    def _layout(self):
        margin = theme.px(theme.SP_5)
        y = margin
        for toast in reversed(self.toasts):
            try:
                toast.update_idletasks()
                h = toast.winfo_reqheight()
                w = theme.px(theme.TOAST_W)
                x = -margin + int(toast.slide * (w + margin))
                # tk.Misc.place_configure: CTk's place() refuses width=.
                tk.Place.place_configure(toast, relx=1.0, rely=1.0, x=x, y=-y, anchor="se", width=w)
                toast.lift()
                y += h + theme.px(theme.SP_2)
            except tk.TclError:
                pass


# ----------------------------------------------------------- state panels

def _halo_icon(name, color):
    """Icon in a soft circular halo, for empty / error states."""
    size = theme.ICON_XL * 2
    ss = 4
    img = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((0, 0, size * ss - 1, size * ss - 1), fill=theme.hex_to_rgb(theme.SURFACE_2) + (255,),
              outline=theme.hex_to_rgb(theme.BORDER) + (255,), width=ss * 2)
    img = img.resize((size, size), Image.LANCZOS)
    ic = icons.image(name, size // 2, color)
    img.alpha_composite(ic, (size // 4, size // 4))
    return ctk.CTkImage(light_image=img, dark_image=img, size=(theme.ICON_XL + 24,) * 2)


class StateView(ctk.CTkFrame):
    """Friendly empty / error / info state: icon, title, message, actions."""

    def __init__(self, parent, **kw):
        super().__init__(parent, fg_color="transparent", **kw)
        self.icon = ctk.CTkLabel(self, text="")
        self.icon.pack(pady=(0, theme.SP_4))
        self.title = ctk.CTkLabel(self, text="", font=ctk_font(theme.FS_XL, "bold"),
                                  text_color=theme.TEXT)
        self.title.pack()
        self.message = ctk.CTkLabel(self, text="", font=ctk_font(theme.FS_MD),
                                    text_color=theme.TEXT_2, wraplength=440, justify="center")
        self.message.pack(pady=(theme.SP_2, 0))
        self.actions = ctk.CTkFrame(self, fg_color="transparent")
        self.actions.pack(pady=(theme.SP_5, 0))

    def set(self, icon, title, message="", actions=(), tone="neutral"):
        color = {"error": theme.ACCENT, "neutral": theme.TEXT_2}.get(tone, theme.TEXT_2)
        self.icon.configure(image=_halo_icon(icon, color))
        self.title.configure(text=title)
        self.message.configure(text=message)
        for child in self.actions.winfo_children():
            child.destroy()
        for i, (label, command, primary) in enumerate(actions):
            maker = primary_button if primary else secondary_button
            maker(self.actions, label, command, width=140).pack(
                side="left", padx=(0 if i == 0 else theme.SP_2, 0))
        return self


# ---------------------------------------------------------------- spinner

class Spinner(tk.Canvas):
    """A red arc rotating on a dark track."""

    def __init__(self, parent, size=48, bg=theme.VIDEO_BG):
        s = theme.px(size)
        super().__init__(parent, width=s, height=s, bg=bg, highlightthickness=0, bd=0)
        w = max(2, theme.px(4))
        pad = w + 1
        self._track = self.create_oval(pad, pad, s - pad, s - pad, outline=theme.SURFACE_3, width=w)
        self._arc = self.create_arc(pad, pad, s - pad, s - pad, start=90, extent=100,
                                    style="arc", outline=theme.ACCENT, width=w)
        self._angle = 0.0
        self._job = None

    def start(self):
        if self._job is None:
            self._spin()

    def stop(self):
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None

    def _spin(self):
        self._angle = (self._angle - 9) % 360
        extent = 70 + 50 * (1 + math.sin(math.radians(self._angle * 2))) / 2
        self.itemconfigure(self._arc, start=self._angle, extent=extent)
        self._job = self.after(theme.FRAME_MS * 2, self._spin)


def clamp_text(font_obj, text: str, max_width: int, max_lines: int) -> list[str]:
    """Word-wrap `text` to at most `max_lines`, ending with an ellipsis if cut."""
    words = text.split()
    lines: list[str] = []
    current = ""
    i = 0
    while i < len(words):
        trial = f"{current} {words[i]}".strip()
        if font_obj.measure(trial) <= max_width:
            current = trial
            i += 1
            continue
        if not current:  # a single word wider than the line: hard-cut it
            current = words[i]
            i += 1
        lines.append(current)
        current = ""
        if len(lines) == max_lines:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    if not lines:
        return [""]
    cut = i < len(words) or font_obj.measure(lines[-1]) > max_width
    if cut:
        last = lines[-1]
        while last and font_obj.measure(last + "…") > max_width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines
