"""Icons drawn with Pillow at startup. Nothing is downloaded, nothing is
loaded from disk, and everything lives in memory.

Each icon is drawn on a 24-unit grid at 4x resolution and downsampled for
smooth antialiased edges. Results are cached per (name, size, colour).
"""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter

import theme

_SS = 4  # supersampling factor


class _Pen:
    """Draws in 24-unit icon space onto a supersampled RGBA image."""

    def __init__(self, size: int, color: str, stroke: float = 2.0):
        self.n = size * _SS
        self.k = self.n / 24.0
        self.img = Image.new("RGBA", (self.n, self.n), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)
        self.rgb = theme.hex_to_rgb(color) + (255,)
        self.w = max(1, int(round(stroke * self.k)))

    def p(self, x, y):
        return (x * self.k, y * self.k)

    def line(self, *pts, width=None):
        w = self.w if width is None else max(1, int(round(width * self.k)))
        xy = [self.p(x, y) for x, y in pts]
        self.d.line(xy, fill=self.rgb, width=w, joint="curve")
        r = w / 2
        for x, y in (xy[0], xy[-1]):  # round caps
            self.d.ellipse((x - r, y - r, x + r, y + r), fill=self.rgb)

    def poly(self, *pts, fill=True):
        xy = [self.p(x, y) for x, y in pts]
        if fill:
            self.d.polygon(xy, fill=self.rgb)
        else:
            self.line(*(pts + (pts[0],)))

    def circle(self, cx, cy, r, fill=False, width=None):
        box = (*self.p(cx - r, cy - r), *self.p(cx + r, cy + r))
        if fill:
            self.d.ellipse(box, fill=self.rgb)
        else:
            w = self.w if width is None else max(1, int(round(width * self.k)))
            self.d.ellipse(box, outline=self.rgb, width=w)

    def arc(self, cx, cy, r, start, end):
        box = (*self.p(cx - r, cy - r), *self.p(cx + r, cy + r))
        self.d.arc(box, start, end, fill=self.rgb, width=self.w)

    def rrect(self, x0, y0, x1, y1, r, fill=False):
        box = (*self.p(x0, y0), *self.p(x1, y1))
        if fill:
            self.d.rounded_rectangle(box, radius=r * self.k, fill=self.rgb)
        else:
            self.d.rounded_rectangle(box, radius=r * self.k, outline=self.rgb, width=self.w)

    def text(self, cx, cy, text, size):
        """Centered text (e.g. the "10" in the skip icons), drawn with the UI font."""
        from PIL import ImageFont

        from .ctk_setup import FONT_MEDIUM
        try:
            font = ImageFont.truetype(FONT_MEDIUM, max(4, int(size * self.k)))
        except OSError:
            font = ImageFont.load_default()
        x0, y0, x1, y1 = self.d.textbbox((0, 0), text, font=font)
        x, y = self.p(cx, cy)
        self.d.text((x - (x1 - x0) / 2 - x0, y - (y1 - y0) / 2 - y0), text, font=font, fill=self.rgb)

    def done(self, size):
        return self.img.resize((size, size), Image.LANCZOS)


# --------------------------------------------------------------- drawings

def _play(p):
    p.poly((7.5, 4.5), (19.5, 12), (7.5, 19.5))


def _pause(p):
    p.rrect(6, 4.5, 10, 19.5, 1.2, fill=True)
    p.rrect(14, 4.5, 18, 19.5, 1.2, fill=True)


def _speaker(p):
    p.poly((3.5, 9), (7.5, 9), (12.5, 4.5), (12.5, 19.5), (7.5, 15), (3.5, 15))


def _volume(p):
    _speaker(p)
    p.arc(13, 12, 3.5, -50, 50)
    p.arc(13, 12, 7, -50, 50)


def _volume_low(p):
    _speaker(p)
    p.arc(13, 12, 3.5, -50, 50)


def _volume_mute(p):
    _speaker(p)
    p.line((15.5, 9), (21, 15))
    p.line((21, 9), (15.5, 15))


def _fullscreen(p):
    for (x, y, dx, dy) in ((4, 4, 1, 1), (20, 4, -1, 1), (4, 20, 1, -1), (20, 20, -1, -1)):
        p.line((x, y + 5 * dy), (x, y), (x + 5 * dx, y))


def _fullscreen_exit(p):
    for (x, y, dx, dy) in ((9, 9, -1, -1), (15, 9, 1, -1), (9, 15, -1, 1), (15, 15, 1, 1)):
        p.line((x + 5 * dx, y), (x, y), (x, y + 5 * dy))


def _search(p):
    p.circle(10.5, 10.5, 6)
    p.line((15, 15), (20, 20), width=2.4)


def _home(p):
    p.line((3.5, 11), (12, 4), (20.5, 11))
    p.line((6, 9.5), (6, 19.5), (18, 19.5), (18, 9.5))
    p.line((10, 19.5), (10, 14.5), (14, 14.5), (14, 19.5))


def _settings(p):
    cx = cy = 12
    pts = []
    teeth = 8
    for i in range(teeth * 2):
        ang = math.pi * 2 * i / (teeth * 2)
        for j, r in enumerate((9.5, 9.5) if i % 2 == 0 else (7.2, 7.2)):
            a = ang + (j - 0.5) * (math.pi / teeth) * 0.55
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    p.poly(*pts, fill=False)
    p.circle(cx, cy, 3)


def _shield(p):
    p.poly((12, 3), (19.5, 6), (19.5, 11.5), (17.5, 16.5), (12, 21), (6.5, 16.5),
           (4.5, 11.5), (4.5, 6), fill=False)


def _shield_check(p):
    _shield(p)
    p.line((8.8, 12), (11, 14.2), (15.5, 9.5))


def _menu(p):
    for y in (6.5, 12, 17.5):
        p.line((4, y), (20, y))


def _back(p):
    p.line((19.5, 12), (4.5, 12))
    p.line((10.5, 6), (4.5, 12), (10.5, 18))


def _close(p):
    p.line((6, 6), (18, 18))
    p.line((18, 6), (6, 18))


def _info(p):
    p.circle(12, 12, 9)
    p.line((12, 11), (12, 16.5))
    p.circle(12, 7.8, 1.3, fill=True)


def _alert(p):
    p.circle(12, 12, 9)
    p.line((12, 7), (12, 13))
    p.circle(12, 16.5, 1.3, fill=True)


def _check(p):
    p.circle(12, 12, 9)
    p.line((7.8, 12.3), (10.8, 15.2), (16.4, 9))


def _warning(p):
    p.poly((12, 3.5), (21.5, 20), (2.5, 20), fill=False)
    p.line((12, 9.5), (12, 14))
    p.circle(12, 17, 1.2, fill=True)


def _video(p):
    p.rrect(2.5, 5, 21.5, 19, 3)
    p.poly((10, 9), (15.5, 12), (10, 15))


def _wifi_off(p):
    p.arc(12, 17, 8, 220, 320)
    p.arc(12, 17, 4.5, 220, 320)
    p.circle(12, 17.5, 1.3, fill=True)
    p.line((4, 4), (20, 20))


def _globe(p):
    p.circle(12, 12, 9)
    p.line((3, 12), (21, 12), width=1.6)
    p.d.ellipse((*p.p(8, 3), *p.p(16, 21)), outline=p.rgb, width=max(1, int(1.6 * p.k)))


def _eye_off(p):
    p.arc(12, 14, 9, 200, 340)
    p.arc(12, 10, 9, 20, 160)
    p.circle(12, 12, 3)
    p.line((4, 4), (20, 20))


def _refresh(p):
    p.arc(12, 12, 7.5, 35, 292)
    p.poly((19.2, 7.4), (16.9, 2.4), (13.9, 8.2))


def _trending(p):
    p.line((3.5, 17.5), (9.5, 11.5), (13, 15), (20, 8))
    p.line((15, 7.5), (20.5, 7.5), (20.5, 13))


def _skip_back(p):
    p.arc(12, 12.5, 8, 270, 560)
    p.poly((8.2, 4.5), (12.6, 1.4), (12.6, 7.6))
    p.text(12, 13.2, "10", 7.5)


def _skip_fwd(p):
    p.arc(12, 12.5, 8, 340, 630)
    p.poly((15.8, 4.5), (11.4, 1.4), (11.4, 7.6))
    p.text(12, 13.2, "10", 7.5)


def _captions(p):
    p.rrect(3, 5.5, 21, 18.5, 2.5)
    p.text(12, 12.2, "CC", 7.5)


def _loop(p):
    p.line((5, 11), (5, 8.5), (17.5, 8.5))
    p.poly((16.5, 5.5), (20.5, 8.5), (16.5, 11.5))
    p.line((19, 13), (19, 15.5), (6.5, 15.5))
    p.poly((7.5, 12.5), (3.5, 15.5), (7.5, 18.5))


def _ab(p):
    p.text(6.5, 12.2, "A", 9)
    p.line((10.5, 12), (13.5, 12), width=1.6)
    p.text(17.5, 12.2, "B", 9)


def _chapters(p):
    for y in (6.5, 12, 17.5):
        p.circle(5, y, 1.3, fill=True)
        p.line((9, y), (20, y))


def _pip(p):
    p.rrect(2.5, 4.5, 21.5, 19.5, 2)
    p.rrect(11.5, 11.5, 19, 17, 1, fill=True)


def _keyboard(p):
    p.rrect(2.5, 6, 21.5, 18, 2)
    for x in (6.5, 10, 13.5, 17):
        p.circle(x, 10, 0.9, fill=True)
    p.line((7.5, 14.5), (16.5, 14.5), width=1.6)


def _music(p):
    p.line((9.5, 17), (9.5, 5), (19, 3.5), (19, 15))
    p.circle(7, 17, 2.6, fill=True)
    p.circle(16.5, 15, 2.6, fill=True)


def _tune(p):
    for y, x in ((7, 15), (12, 8), (17, 13)):
        p.line((4, y), (20, y), width=1.6)
        p.circle(x, y, 2.2, fill=True)


def _skip_next(p):
    p.poly((5, 5), (15, 12), (5, 19))
    p.rrect(16.5, 5, 19, 19, 0.8, fill=True)


def _logo(p):
    # The app mark: a red shield with a white play triangle.
    p.rgb = theme.hex_to_rgb(theme.ACCENT) + (255,)
    p.poly((12, 1.5), (21, 5), (21, 11.5), (18.6, 17.4), (12, 22.5), (5.4, 17.4),
           (3, 11.5), (3, 5))
    p.rgb = theme.hex_to_rgb(theme.TEXT_ON_ACCENT) + (255,)
    p.poly((9.6, 7.6), (16.2, 11.6), (9.6, 15.6))


_DRAW = {
    "play": _play, "pause": _pause, "volume": _volume, "volume_low": _volume_low,
    "volume_mute": _volume_mute, "fullscreen": _fullscreen,
    "fullscreen_exit": _fullscreen_exit, "search": _search, "home": _home,
    "settings": _settings, "shield": _shield, "shield_check": _shield_check,
    "menu": _menu, "back": _back, "close": _close, "info": _info, "alert": _alert,
    "check": _check, "warning": _warning, "video": _video, "wifi_off": _wifi_off,
    "globe": _globe, "eye_off": _eye_off, "logo": _logo, "refresh": _refresh,
    "trending": _trending, "skip_back": _skip_back, "skip_fwd": _skip_fwd,
    "captions": _captions, "loop": _loop, "ab": _ab, "chapters": _chapters, "pip": _pip,
    "keyboard": _keyboard, "music": _music, "tune": _tune, "skip_next": _skip_next,
}


@lru_cache(maxsize=512)
def image(name: str, size: int, color: str = theme.TEXT, stroke: float = 2.0) -> Image.Image:
    """An RGBA PIL image of icon `name`, `size` px square."""
    pen = _Pen(size, color, stroke)
    _DRAW[name](pen)
    return pen.done(size)


_PHOTO_CACHE: dict = {}


def photo(name: str, size: int, color: str = theme.TEXT, stroke: float = 2.0):
    """A Tk PhotoImage for raw tk widgets (cached; Tk needs us to keep a ref)."""
    from PIL import ImageTk

    key = (name, size, color, stroke)
    if key not in _PHOTO_CACHE:
        _PHOTO_CACHE[key] = ImageTk.PhotoImage(image(name, size, color, stroke))
    return _PHOTO_CACHE[key]


_CTK_CACHE: dict = {}


def ctk_image(name: str, size: int, color: str = theme.TEXT, stroke: float = 2.0):
    """A CTkImage (rendered at 2x so it stays crisp when CTk scales it)."""
    from .ctk_setup import ctk

    key = (name, size, color, stroke)
    if key not in _CTK_CACHE:
        img = image(name, size * 2, color, stroke)
        _CTK_CACHE[key] = ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
    return _CTK_CACHE[key]


def window_icon(size: int = 64) -> Image.Image:
    return image("logo", size)


def soft_glow(size_wh, radius, color, blur, ring=3) -> Image.Image:
    """A blurred rounded-rectangle ring, used behind hovered thumbnails."""
    w, h = size_wh
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = blur * 2
    d.rounded_rectangle((pad, pad, w - pad - 1, h - pad - 1), radius=radius,
                        outline=theme.hex_to_rgb(color) + (200,), width=ring)
    return img.filter(ImageFilter.GaussianBlur(blur))
