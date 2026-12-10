"""The player's control bar: one hand-drawn tk.Canvas.

Row 1 is the seek bar (red progress, chapter segments, A-B section, hover
preview). Row 2 holds the buttons:

    play  -10  +10  next  volume [slider]  time · chapter  ...  loop  A-B
    chapters  CC  speed  quality  settings  mini-player  fullscreen

When the bar is too narrow, the least important buttons are dropped (their
functions stay reachable from the settings panel and the keyboard).

Being a single canvas lets the bar "fade": Tk widgets can't be
semi-transparent, so every colour is blended towards the video's black.
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

import theme

from . import icons
from .cards import fmt_time

# Dropped first when space runs out (see _layout_buttons).
_DROP_ORDER = ("ab", "loop", "pip", "chapters", "next", "skip_fwd", "skip_back")
_PILLS = ("speed", "quality")


class ControlBar(tk.Canvas):
    def __init__(self, parent, on_action):
        super().__init__(parent, height=theme.px(theme.CONTROL_H), bg=theme.VIDEO_BG,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.on_action = on_action
        # Playback state (set by update()).
        self.position = 0.0
        self.time_ms = 0
        self.length_ms = 0
        self.playing = False
        self.volume = 80
        self.max_volume = 100
        self.muted = False
        self.fullscreen = False
        # Feature state.
        self.chapters: list = []          # youtube.Chapter
        self.chapter_title = ""
        self.ab = (None, None)            # seconds
        self.loop = False
        self.captions = False
        self.has_captions = False
        self.rate = 1.0
        self.quality_text = ""
        self.has_next = False
        # Interaction.
        self.alpha = 1.0
        self.hover = None
        self.hover_x = None
        self.drag = None
        self.drag_value = 0.0
        self._boxes: dict[str, tuple] = {}
        self.font = tkfont.Font(font=theme.font(theme.FS_SM, "bold"))
        self.small_font = tkfont.Font(font=theme.font(theme.FS_SM))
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
        return {"w": w, "pad": pad, "seek_y": theme.px(14), "seek_x0": pad, "seek_x1": w - pad,
                "row_y": theme.px(42), "btn": theme.px(theme.CONTROL_BTN),
                "pill": theme.px(theme.PILL_W)}

    def _layout_buttons(self, g):
        """Place every button; returns {key: (x0, x1)} and the time text's x."""
        btn, pill, pad, w = g["btn"], g["pill"], g["pad"], g["w"]
        left = ["play", "skip_back", "skip_fwd"] + (["next"] if self.has_next else []) + ["mute"]
        right = ["fullscreen", "pip", "settings", "quality", "speed"]
        if self.has_captions:
            right.append("captions")
        if self.chapters:
            right.append("chapters")
        right += ["ab", "loop"]
        vol_w = theme.px(theme.VOLUME_W)
        time_min = self.font.measure("0:00:00 / 0:00:00") + theme.px(theme.SP_3)

        def width(keys):
            return sum(pill if k in _PILLS else btn for k in keys)

        dropped = set()
        for key in _DROP_ORDER:
            need = 2 * pad + width(left) + vol_w + theme.px(theme.SP_3) + time_min + width(right)
            if need <= w:
                break
            dropped.add(key)
            left = [k for k in left if k != key]
            right = [k for k in right if k != key]
        boxes = {}
        x = pad - theme.px(4)
        for key in left:
            boxes[key] = (x, x + btn)
            x += btn
        boxes["volume"] = (x + theme.px(4), x + theme.px(4) + vol_w)
        time_x = x + vol_w + theme.px(theme.SP_4)
        x = w - pad + theme.px(4)
        for key in right:
            bw = pill if key in _PILLS else btn
            boxes[key] = (x - bw, x)
            x -= bw
        return boxes, time_x, x

    def _region(self, x, y):
        g = self._geo()
        if abs(y - g["seek_y"]) <= theme.px(theme.SEEK_HIT_H) / 2 and \
                g["seek_x0"] - 6 <= x <= g["seek_x1"] + 6:
            return "seek"
        if abs(y - g["row_y"]) <= theme.px(18):
            for key, (x0, x1) in self._boxes.items():
                lo, hi = (x0 - 6, x1 + 6) if key == "volume" else (x0, x1)
                if lo <= x <= hi:
                    return key
        return None

    @staticmethod
    def _frac(x, x0, x1):
        return min(max((x - x0) / max(1, x1 - x0), 0.0), 1.0)

    def button_center(self, key) -> int:
        x0, x1 = self._boxes.get(key, (0, 0))
        return int((x0 + x1) / 2)

    # -- drawing ------------------------------------------------------------

    def _c(self, color):
        return theme.blend(theme.VIDEO_BG, color, self.alpha)

    def _icon(self, name, color=theme.CONTROL_ICON):
        a = round(self.alpha * 8) / 8  # quantised so the icon cache stays small
        return icons.photo(name, theme.px(theme.ICON_MD), theme.blend(theme.VIDEO_BG, color, a))

    def draw(self):
        self.delete("all")
        g = self._geo()
        w, h = g["w"], self.winfo_height()
        self.create_rectangle(0, 0, w, h, fill=self._c(theme.CONTROL_BG), width=0)
        self._boxes, time_x, right_edge = self._layout_buttons(g)
        self._draw_seek(g)
        ry = g["row_y"]

        # Hover halos behind icon buttons.
        hr = theme.px(17)
        for key, (x0, x1) in self._boxes.items():
            if key != "volume" and self.hover == key:
                cx = (x0 + x1) / 2
                if key in _PILLS:
                    self.create_polygon(_pill_points(x0 + 2, ry - hr, x1 - 2, ry + hr, hr),
                                        smooth=True, fill=self._c(theme.CONTROL_HOVER))
                else:
                    self.create_oval(cx - hr, ry - hr, cx + hr, ry + hr, width=0,
                                     fill=self._c(theme.CONTROL_HOVER))

        for key, (x0, x1) in self._boxes.items():
            cx = (x0 + x1) / 2
            if key == "volume":
                self._draw_volume(x0, x1, ry)
            elif key in _PILLS:
                self._draw_pill(key, cx, ry)
            else:
                self._draw_icon_button(key, cx, ry)

        # Time and current chapter.
        if self.drag == "seek":
            shown = self.drag_value * self.length_ms / 1000
        else:
            shown = self.time_ms / 1000
        text = f"{fmt_time(shown)} / {fmt_time(self.length_ms / 1000)}"
        self.create_text(time_x, ry, text=text, anchor="w", font=self.font,
                         fill=self._c(theme.CONTROL_ICON))
        if self.chapter_title:
            tx = time_x + self.font.measure(text) + theme.px(theme.SP_2)
            room = right_edge - tx - theme.px(theme.SP_2)
            label = _fit(self.small_font, "·  " + self.chapter_title, room)
            if label:
                self.create_text(tx, ry, text=label, anchor="w", font=self.small_font,
                                 fill=self._c(theme.TEXT_2))

    def _draw_seek(self, g):
        active = self.hover == "seek" or self.drag == "seek"
        th = theme.px(theme.SEEK_H_HOVER if active else theme.SEEK_H)
        x0, x1, y = g["seek_x0"], g["seek_x1"], g["seek_y"]
        span = x1 - x0
        pos = self.drag_value if self.drag == "seek" else self.position
        length_s = self.length_ms / 1000 if self.length_ms else 0
        track = self._c(theme.CONTROL_TRACK)
        hover_fill = self._c(theme.blend(theme.CONTROL_TRACK, theme.TEXT, 0.35))
        fill_x = x0 + span * pos
        hx = min(max(self.hover_x, x0), x1) if active and self.hover_x is not None else None
        # Chapter segments (YouTube style: small gaps at chapter starts).
        cuts = []
        if self.chapters and length_s:
            cuts = [x0 + span * min(c.start / length_s, 1) for c in self.chapters[1:]]
        bounds = [x0] + cuts + [x1]
        gap = theme.px(2) if cuts else 0
        for a, b in zip(bounds, bounds[1:]):
            a2, b2 = a + (gap / 2 if a > x0 else 0), b - (gap / 2 if b < x1 else 0)
            if b2 <= a2:
                continue
            self.create_line(a2, y, b2, y, width=th, fill=track)
            if hx is not None and hx > fill_x and self.drag != "seek":
                lo, hi = max(a2, fill_x), min(b2, hx)
                if hi > lo:
                    self.create_line(lo, y, hi, y, width=th, fill=hover_fill)
            if fill_x > a2:
                self.create_line(a2, y, min(b2, fill_x), y, width=th, fill=self._c(theme.ACCENT))
        # A-B section.
        a_s, b_s = self.ab
        if a_s is not None and length_s:
            ax = x0 + span * min(a_s / length_s, 1)
            bx = x0 + span * min(b_s / length_s, 1) if b_s is not None else ax
            if b_s is not None:
                self.create_line(ax, y - th, bx, y - th, width=theme.px(2),
                                 fill=self._c(theme.AB_REGION))
            for mx, label in ((ax, "A"), (bx, "B") if b_s is not None else (None, None)):
                if mx is None:
                    continue
                self.create_line(mx, y - theme.px(7), mx, y + theme.px(4), width=theme.px(2),
                                 fill=self._c(theme.AB_REGION))
                self.create_text(mx, y - theme.px(8), text=label, anchor="s",
                                 font=self.small_font, fill=self._c(theme.AB_REGION))
        if active:
            r = theme.px(7)
            self.create_oval(fill_x - r, y - r, fill_x + r, y + r, width=0,
                             fill=self._c(theme.ACCENT_HOVER))

    def _draw_icon_button(self, key, cx, ry):
        name, color = key, theme.CONTROL_ICON
        if key == "play":
            name = "pause" if self.playing else "play"
        elif key == "mute":
            frac = 0 if self.muted else self.volume / 100
            name = "volume_mute" if frac <= 0 else ("volume_low" if frac < 0.5 else "volume")
        elif key == "fullscreen":
            name = "fullscreen_exit" if self.fullscreen else "fullscreen"
        elif key == "next":
            name = "skip_next"
        elif key == "loop" and self.loop:
            color = theme.ACCENT_HOVER
        elif key == "ab" and self.ab[0] is not None:
            color = theme.ACCENT_HOVER if self.ab[1] is not None else theme.TEXT_2
        self.create_image(cx, ry, image=self._icon(name, color))
        if key == "captions" and self.captions:  # red underline when on
            half = theme.px(8)
            self.create_line(cx - half, ry + theme.px(13), cx + half, ry + theme.px(13),
                             width=theme.px(3), capstyle="round", fill=self._c(theme.ACCENT))
        if key in ("loop",) and self.loop:
            self.create_oval(cx - 2, ry + theme.px(13) - 2, cx + 2, ry + theme.px(13) + 2,
                             width=0, fill=self._c(theme.ACCENT))

    def _draw_pill(self, key, cx, ry):
        if key == "speed":
            text = f"{self.rate:g}×"
            color = theme.ACCENT_HOVER if abs(self.rate - 1) > 1e-6 else theme.CONTROL_ICON
        else:
            text = self.quality_text or "Auto"
            color = theme.CONTROL_ICON
        self.create_text(cx, ry, text=text, font=self.font, fill=self._c(color))

    def _draw_volume(self, x0, x1, ry):
        if self.drag == "volume":
            vol = self.drag_value * self.max_volume
        else:
            vol = 0 if self.muted else self.volume
        frac = min(vol / self.max_volume, 1.0)
        vt = theme.px(4)
        self.create_line(x0, ry, x1, ry, width=vt, capstyle="round", fill=self._c(theme.CONTROL_TRACK))
        vx = x0 + (x1 - x0) * frac
        normal_end = x0 + (x1 - x0) * min(1.0, 100 / self.max_volume)
        if vx > x0:
            self.create_line(x0, ry, min(vx, normal_end), ry, width=vt, capstyle="round",
                             fill=self._c(theme.CONTROL_ICON))
        if vx > normal_end:  # boost above 100 % shows in red
            self.create_line(normal_end, ry, vx, ry, width=vt, capstyle="round",
                             fill=self._c(theme.ACCENT))
        if self.max_volume > 100:
            self.create_line(normal_end, ry - theme.px(6), normal_end, ry + theme.px(6),
                             width=1, fill=self._c(theme.TEXT_3))
        kr = theme.px(6 if self.hover == "volume" or self.drag == "volume" else 5)
        self.create_oval(vx - kr, ry - kr, vx + kr, ry + kr, width=0,
                         fill=self._c(theme.ACCENT if vol > 100 else theme.CONTROL_ICON))

    # -- state --------------------------------------------------------------

    def set_state(self, **state):
        """Set any of the public attributes above; redraws only on change.
        (Not called update(): that would hide Tk's own update().)"""
        changed = False
        for key, value in state.items():
            if key == "time_ms":
                if int(value) // 1000 != self.time_ms // 1000:
                    changed = True
                self.time_ms = int(value)
                continue
            if getattr(self, key) != value:
                setattr(self, key, value)
                changed = True
        if changed and self.drag is None:
            self.draw()

    def set_alpha(self, alpha):
        self.alpha = alpha
        self.draw()

    # -- events -------------------------------------------------------------

    def _tip_for(self, region, x):
        g = self._geo()
        if region == "seek" or self.drag == "seek":
            frac = self.drag_value if self.drag == "seek" else self._frac(x, g["seek_x0"], g["seek_x1"])
            self.on_action("preview", frac, x)
        elif region == "volume" or self.drag == "volume":
            vol = (self.drag_value * self.max_volume if self.drag == "volume"
                   else (0 if self.muted else self.volume))
            x0, x1 = self._boxes["volume"]
            self.on_action("tip", f"Volume {int(round(vol))}%", (x0 + x1) / 2)
        else:
            self.on_action("preview", None, 0)

    def _motion(self, e):
        self.hover = self._region(e.x, e.y)
        self.hover_x = e.x
        self._tip_for(self.hover, e.x)
        self.draw()

    def _leave(self, _e):
        if self.drag:
            return
        self.hover = None
        self.hover_x = None
        self.on_action("preview", None, 0)
        self.draw()

    def _press(self, e):
        g = self._geo()
        region = self._region(e.x, e.y)
        if region == "seek":
            self.drag = "seek"
            self.drag_value = self._frac(e.x, g["seek_x0"], g["seek_x1"])
        elif region == "volume":
            self.drag = "volume"
            x0, x1 = self._boxes["volume"]
            self.drag_value = self._frac(e.x, x0, x1)
            self.on_action("volume", int(round(self.drag_value * self.max_volume)))
        elif region is not None:
            self.on_action(region, self.button_center(region))
        self._tip_for(region, e.x)
        self.draw()
        return "break"

    def _drag(self, e):
        g = self._geo()
        if self.drag == "seek":
            self.drag_value = self._frac(e.x, g["seek_x0"], g["seek_x1"])
            self.hover_x = e.x
        elif self.drag == "volume":
            x0, x1 = self._boxes["volume"]
            self.drag_value = self._frac(e.x, x0, x1)
            self.on_action("volume", int(round(self.drag_value * self.max_volume)))
        self._tip_for(self.drag, e.x)
        self.draw()
        return "break"

    def _release(self, e):
        if self.drag == "seek":
            self.position = self.drag_value
            self.on_action("seek", self.drag_value)
        elif self.drag == "volume":
            self.volume = int(round(self.drag_value * self.max_volume))
            self.muted = False
            self.on_action("volume", self.volume)
        self.drag = None
        self.hover = self._region(e.x, e.y)
        self._tip_for(self.hover, e.x)
        self.draw()
        return "break"


def _pill_points(x0, y0, x1, y1, r):
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y0]


def _fit(font, text, width):
    if width <= font.measure("…") * 2:
        return ""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"
