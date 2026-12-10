"""Picture-in-picture style mini player: a small always-on-top window that
keeps playing while you browse the main window.

VLC's video output is moved into this window (see Player.move_to), so
playback carries on without reloading the stream.
"""

from __future__ import annotations

import tkinter as tk

import theme

from . import icons


class MiniPlayer(tk.Toplevel):
    def __init__(self, root, title, on_toggle, on_restore, on_close, icon_photo=None):
        super().__init__(root, bg=theme.VIDEO_BG)
        self.on_toggle, self.on_restore, self.on_close = on_toggle, on_restore, on_close
        self.playing = True
        self.title(f"Mini player · {title}")
        if icon_photo is not None:
            self.iconphoto(False, icon_photo)
        w, h = (theme.px(v) for v in theme.PIP_SIZE)
        bar = theme.px(theme.PIP_BAR_H)
        margin = theme.px(theme.SP_6)
        x = self.winfo_screenwidth() - w - margin
        y = self.winfo_screenheight() - h - bar - margin * 2
        self.geometry(f"{w}x{h + bar}+{max(0, x)}+{max(0, y)}")
        self.minsize(theme.px(240), theme.px(135) + bar)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.video_frame = tk.Frame(self, bg=theme.VIDEO_BG, highlightthickness=0, bd=0,
                                    cursor="hand2")
        self.video_frame.pack(fill="both", expand=True)
        self.video_frame.bind("<Button-1>", lambda e: self.on_toggle())
        self.video_frame.bind("<Double-Button-1>", lambda e: self.on_restore())

        self.bar = tk.Canvas(self, height=bar, bg=theme.CONTROL_BG, highlightthickness=0, bd=0,
                             cursor="hand2")
        self.bar.pack(fill="x")
        self.bar.bind("<Configure>", lambda e: self.draw())
        self.bar.bind("<Motion>", self._motion)
        self.bar.bind("<Leave>", lambda e: self._set_hover(None))
        self.bar.bind("<ButtonRelease-1>", self._click)
        self.position = 0.0
        self.hover = None

    def _buttons(self):
        w = max(self.bar.winfo_width(), 120)
        size = theme.px(theme.CONTROL_BTN)
        pad = theme.px(theme.SP_2)
        return {"play": pad + size / 2, "restore": w - pad - size * 1.5, "close": w - pad - size / 2}

    def draw(self):
        c = self.bar
        c.delete("all")
        w, h = max(c.winfo_width(), 120), max(c.winfo_height(), 20)
        c.create_line(0, 1, w * self.position, 1, width=theme.px(3), fill=theme.ACCENT)
        cy = h / 2 + 1
        r = theme.px(15)
        for key, cx in self._buttons().items():
            if key == self.hover:
                c.create_oval(cx - r, cy - r, cx + r, cy + r, width=0, fill=theme.CONTROL_HOVER)
            name = {"play": "pause" if self.playing else "play", "restore": "fullscreen",
                    "close": "close"}[key]
            c.create_image(cx, cy, image=icons.photo(name, theme.px(theme.ICON_SM), theme.CONTROL_ICON))

    def _hit(self, x):
        half = theme.px(theme.CONTROL_BTN) / 2
        for key, cx in self._buttons().items():
            if abs(x - cx) <= half:
                return key
        return None

    def _motion(self, e):
        self._set_hover(self._hit(e.x))

    def _set_hover(self, key):
        if key != self.hover:
            self.hover = key
            self.draw()

    def _click(self, e):
        key = self._hit(e.x)
        if key == "play":
            self.on_toggle()
        elif key == "restore":
            self.on_restore()
        elif key == "close":
            self.on_close()

    def set_state(self, position, playing):
        if (round(position, 3), playing) != (round(self.position, 3), self.playing):
            self.position, self.playing = position, playing
            self.draw()
