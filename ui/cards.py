"""Video cards, skeleton placeholders and the responsive results grid.

Each card is a single tk.Canvas (cheap to create, no child widgets, so hover
never causes Enter/Leave storms). Thumbnails are composited in memory with
Pillow: rounded corners, duration badge, and a red ring + glow on hover.
"""

from __future__ import annotations

import math
import time
import tkinter as tk
import tkinter.font as tkfont

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageTk

import theme

from . import icons
from .ctk_setup import FONT_MEDIUM, ctk
from .widgets import StateView, animate, clamp_text, ctk_font

_SS = 3  # supersampling for masks


def fmt_time(seconds) -> str:
    seconds = int(max(0, seconds or 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_views(count) -> str:
    if count is None:
        return ""
    count = int(count)
    for div, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if count >= div:
            value = count / div
            text = f"{value:.1f}" if value < 10 else f"{value:.0f}"
            return f"{text.removesuffix('.0')}{suffix} views"
    return "1 view" if count == 1 else f"{count} views"


def fmt_age(timestamp, now=None) -> str:
    if not timestamp:
        return ""
    seconds = max(0, (now or time.time()) - timestamp)
    for unit, size in (("year", 365 * 86400), ("month", 30 * 86400), ("week", 7 * 86400),
                       ("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {unit}{'' if n == 1 else 's'} ago"
    return "just now"


def fmt_stats(result) -> str:
    """'1.2M views · 3 days ago', or whichever half is known."""
    if result is None:
        return ""
    parts = [fmt_views(getattr(result, "view_count", None)),
             fmt_age(getattr(result, "timestamp", None))]
    return " · ".join(p for p in parts if p)


# ------------------------------------------------------------ thumbnails

def _round_mask(w, h, r):
    big = Image.new("L", (w * _SS, h * _SS), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, w * _SS - 1, h * _SS - 1), radius=r * _SS, fill=255)
    return big.resize((w, h), Image.LANCZOS)


_BADGE_FONTS: dict = {}


def _badge_font(size):
    if size not in _BADGE_FONTS:
        try:
            _BADGE_FONTS[size] = ImageFont.truetype(FONT_MEDIUM, size)
        except OSError:
            _BADGE_FONTS[size] = ImageFont.load_default(size)
    return _BADGE_FONTS[size]


def _pill(body, text, x, y, fs, fill, anchor="se"):
    """Draw a small rounded label onto `body`. (x, y) is the anchor corner."""
    font = _badge_font(fs)
    d = ImageDraw.Draw(body)
    x0, y0, x1, y1 = d.textbbox((0, 0), text, font=font)
    pad_x, pad_y = round(fs * 0.55), round(fs * 0.28)
    bw, bh = (x1 - x0) + 2 * pad_x, (y1 - y0) + 2 * pad_y
    bx = x - bw if "e" in anchor else x
    by = y - bh if "s" in anchor else y
    layer = Image.new("RGBA", body.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle((bx, by, bx + bw, by + bh), radius=max(2, round(bh * 0.32)), fill=fill)
    ld.text((bx + pad_x - x0, by + pad_y - y0), text, font=font,
            fill=theme.hex_to_rgb(theme.TEXT_ON_ACCENT) + (255,))
    body.alpha_composite(layer)


def rank_fill(rank):
    """Top three get the red accent; the rest a dark glass pill."""
    if rank is not None and rank <= 3:
        return theme.hex_to_rgb(theme.ACCENT) + (235,)
    return (0, 0, 0, 190)


def render_thumb(src, tw, th, margin, hover=False, badge=None, placeholder=False, rank=None,
                 rank_fs=None):
    """RGBA image (tw+2m x th+2m): rounded thumbnail, optional duration badge,
    optional rank pill (top-left) and hover ring."""
    r = theme.px(theme.R_LG)
    out = Image.new("RGBA", (tw + 2 * margin, th + 2 * margin), (0, 0, 0, 0))
    if hover:
        glow = icons.soft_glow(out.size, r + margin // 2, theme.ACCENT_GLOW,
                               blur=max(2, margin // 2), ring=max(2, margin // 2))
        out.alpha_composite(glow)
    if placeholder or src is None:
        body = Image.new("RGBA", (tw, th), theme.hex_to_rgb(theme.SURFACE_2) + (255,))
        if src is None and not placeholder:  # thumbnail failed: show a video glyph
            ic = icons.image("video", theme.px(theme.ICON_LG), theme.TEXT_3)
            body.alpha_composite(ic, ((tw - ic.width) // 2, (th - ic.height) // 2))
    else:
        body = src.convert("RGB").resize((tw, th), Image.LANCZOS)
        if hover:
            body = ImageEnhance.Brightness(body).enhance(1.12)
        body = body.convert("RGBA")
    if badge and not placeholder:
        _pill(body, badge, tw - theme.px(8), th - theme.px(8), theme.px(theme.FS_XS),
              (0, 0, 0, 205))
    if rank is not None:
        _pill(body, f"#{rank}", theme.px(8), theme.px(8), rank_fs or theme.px(theme.FS_SM),
              rank_fill(rank), anchor="nw")
    body.putalpha(_round_mask(tw, th, r))
    out.alpha_composite(body, (margin, margin))
    if hover:
        ring = Image.new("RGBA", out.size, (0, 0, 0, 0))
        big = Image.new("RGBA", (out.width * _SS, out.height * _SS), (0, 0, 0, 0))
        w = theme.px(2) * _SS
        o = margin * _SS - w // 2
        ImageDraw.Draw(big).rounded_rectangle(
            (o, o, big.width - o - 1, big.height - o - 1), radius=(r + 1) * _SS,
            outline=theme.hex_to_rgb(theme.ACCENT) + (255,), width=w)
        ring = big.resize(out.size, Image.LANCZOS)
        out.alpha_composite(ring)
    return out


def _rounded_points(x0, y0, x1, y1, r):
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
            x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]


# ------------------------------------------------------------------ cards

class VideoCard(tk.Canvas):
    """One search result. `result=None` makes it a full skeleton card."""

    def __init__(self, parent, result, width, on_click=None, rank=None):
        super().__init__(parent, bg=theme.BG, highlightthickness=0, bd=0,
                         cursor="hand2" if result else "arrow")
        self.result = result
        self.rank = rank
        self.video_id = result.video_id if result else None
        self.on_click = on_click
        self.source = None            # PIL thumbnail (memory only)
        self.thumb_state = "loading"  # loading | ready | failed
        self.hovered = False
        self._lift = 0.0
        self._anim = None
        self._photos: dict = {}
        self._shimmer_items: list[int] = []
        self.title_font = tkfont.Font(font=theme.font(theme.FS_MD, "bold"))
        self.meta_font = tkfont.Font(font=theme.font(theme.FS_SM))
        self.set_width(width)
        if result:
            self.bind("<Enter>", lambda e: self._set_hover(True))
            self.bind("<Leave>", lambda e: self._set_hover(False))
            self.bind("<Button-1>", lambda e: self.on_click and self.on_click(self.result))

    # -- geometry ---------------------------------------------------------

    def set_width(self, width):
        self.w = int(width)
        self.m = theme.px(theme.CARD_GLOW)
        self.lift_px = theme.px(theme.CARD_LIFT)
        self.tw = max(40, self.w - 2 * self.m)
        self.th = int(round(self.tw * 9 / 16))
        line = self.title_font.metrics("linespace")
        meta = self.meta_font.metrics("linespace")
        self.text_y = self.lift_px + self.m + self.th + theme.px(theme.SP_2)
        # Two title lines, channel, then "views · age".
        self.h = self.text_y + 2 * line + theme.px(theme.SP_1) + 2 * meta + theme.px(theme.SP_2)
        self.configure(width=self.w, height=self.h)
        self._photos.clear()
        self.redraw()

    # -- drawing ----------------------------------------------------------

    def redraw(self):
        self.delete("all")
        self._shimmer_items = []
        x = self.m
        if self.thumb_state == "loading":
            r = theme.px(theme.R_LG)
            y0 = self.lift_px + self.m
            self._shimmer_items.append(self.create_polygon(
                _rounded_points(x, y0, x + self.tw, y0 + self.th, r), smooth=True,
                fill=theme.SKELETON, tags=("thumb",)))
        else:
            self._thumb_item = self.create_image(0, self._thumb_y(), anchor="nw",
                                                 image=self._thumb_photo(self.hovered),
                                                 tags=("thumb",))
        if self.result is None:
            line = self.title_font.metrics("linespace")
            bar = theme.px(11)
            for i, frac in enumerate((0.92, 0.6)):
                y = self.text_y + i * line + line / 2
                self._shimmer_items.append(self.create_line(
                    x + bar / 2, y, x + self.tw * frac, y, width=bar, capstyle="round",
                    fill=theme.SKELETON))
            y = self.text_y + 2 * line + theme.px(theme.SP_1) + self.meta_font.metrics("linespace") / 2
            for frac in (0.4, 0.28):
                self._shimmer_items.append(self.create_line(
                    x + bar / 2, y, x + self.tw * frac, y, width=theme.px(9), capstyle="round",
                    fill=theme.SKELETON))
                y += self.meta_font.metrics("linespace")
            return
        line = self.title_font.metrics("linespace")
        lines = clamp_text(self.title_font, self.result.title, self.tw - theme.px(2), 2)
        for i, text in enumerate(lines):
            self.create_text(x + 1, self.text_y + i * line, text=text, anchor="nw",
                             font=self.title_font, fill=theme.TEXT, tags=("title",))
        channel = clamp_text(self.meta_font, self.result.channel or "", self.tw, 1)[0]
        y = self.text_y + len(lines) * line + theme.px(theme.SP_1)
        self.create_text(x + 1, y, text=channel,
                         anchor="nw", font=self.meta_font,
                         fill=theme.TEXT if self.hovered else theme.TEXT_2, tags=("meta",))
        stats = fmt_stats(self.result)
        if stats:
            stats = clamp_text(self.meta_font, stats, self.tw, 1)[0]
            self.create_text(x + 1, y + self.meta_font.metrics("linespace"), text=stats,
                             anchor="nw", font=self.meta_font, fill=theme.TEXT_3,
                             tags=("stats",))

    def _thumb_y(self):
        return int(round(self.lift_px * (1 - self._lift)))

    def _thumb_photo(self, hover):
        key = ("hover" if hover else "normal", self.thumb_state)
        if key not in self._photos:
            badge = fmt_time(self.result.duration) if self.result and self.result.duration else None
            img = render_thumb(self.source, self.tw, self.th, self.m, hover=hover, badge=badge,
                               rank=self.rank)
            self._photos[key] = ImageTk.PhotoImage(img, master=self)
        return self._photos[key]

    def shimmer(self, color_at):
        for item in self._shimmer_items:
            try:
                x0, y0, *_ = self.coords(item)
                self.itemconfigure(item, fill=color_at(self.winfo_x() + x0, self.winfo_y() + y0))
            except (tk.TclError, ValueError):
                pass

    @property
    def needs_shimmer(self):
        return bool(self._shimmer_items)

    # -- thumbnail arrival --------------------------------------------------

    def set_thumbnail(self, image):
        """Fade the downloaded thumbnail in over the skeleton."""
        self.source = image
        self.thumb_state = "ready" if image is not None else "failed"
        self._photos.clear()
        start = render_thumb(None, self.tw, self.th, self.m, placeholder=True, rank=self.rank)
        end = render_thumb(image, self.tw, self.th, self.m, rank=self.rank,
                           badge=fmt_time(self.result.duration) if self.result.duration else None)
        self.redraw()
        steps = {}

        def step(t):
            q = round(t * 5) / 5  # 5 frames is plenty and keeps it cheap
            if q not in steps:
                steps[q] = ImageTk.PhotoImage(Image.blend(start, end, q), master=self)
            if not self.hovered:
                self.itemconfigure("thumb", image=steps[q])
            self._fade_ref = steps[q]

        def done():
            self._photos[("normal", self.thumb_state)] = ImageTk.PhotoImage(end, master=self)
            self.itemconfigure("thumb", image=self._thumb_photo(self.hovered))

        animate(self, theme.TRANSITION_MS, step, done)

    # -- hover --------------------------------------------------------------

    def _set_hover(self, state):
        if state == self.hovered:
            return
        self.hovered = state
        self.itemconfigure("meta", fill=theme.TEXT if state else theme.TEXT_2)
        if self.thumb_state == "loading":
            return
        self.itemconfigure("thumb", image=self._thumb_photo(state))
        if self._anim:
            self._anim.cancel()
        start, end = self._lift, 1.0 if state else 0.0

        def step(t):
            self._lift = start + (end - start) * t
            self.coords("thumb", 0, self._thumb_y())

        self._anim = animate(self, theme.HOVER_MS, step)


# -------------------------------------------------------------------- grid

class ResultsGrid(ctk.CTkFrame):
    """Scrollable, responsive grid of cards with a header and state overlay."""

    SKELETON_COUNT = 12

    def __init__(self, parent, on_card_click):
        super().__init__(parent, fg_color=theme.BG, corner_radius=0)
        self.on_card_click = on_card_click
        self.rank_start: int | None = None  # number the cards from here (home page)
        self.cards: list[VideoCard] = []
        self._cols = 0
        self._card_w = 0
        self._relayout_job = None
        self._shimmer_job = None

        self.canvas = tk.Canvas(self, bg=theme.BG, highlightthickness=0, bd=0,
                                yscrollincrement=theme.px(24))
        self.scrollbar = ctk.CTkScrollbar(self, command=self.canvas.yview, width=12,
                                          fg_color=theme.BG, button_color=theme.SURFACE_3,
                                          button_hover_color=theme.SURFACE_4)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y", padx=(0, theme.SP_1), pady=theme.SP_1)
        self.canvas.pack(side="left", fill="both", expand=True)

        self.inner = tk.Frame(self.canvas, bg=theme.BG)
        self._window = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_resize)

        pad = theme.px(theme.GRID_PAD)
        self.header = tk.Frame(self.inner, bg=theme.BG)
        self.header.pack(fill="x", padx=pad, pady=(theme.px(theme.SP_5), theme.px(theme.SP_4)))
        self.heading = ctk.CTkLabel(self.header, text="", font=ctk_font(theme.FS_XXL, "bold"),
                                    text_color=theme.TEXT, anchor="w")
        self.heading.pack(side="left")
        self.count_chip = ctk.CTkLabel(self.header, text="", font=ctk_font(theme.FS_SM),
                                       text_color=theme.TEXT_2, fg_color=theme.SURFACE_2,
                                       corner_radius=theme.R_MD, height=26)
        self.cards_frame = tk.Frame(self.inner, bg=theme.BG)
        self.cards_frame.pack(fill="x", padx=pad, pady=(0, pad))

        self.state = StateView(self)

    # -- public -----------------------------------------------------------

    def show_loading(self, query):
        self._set_header(f"Searching for “{query}”", None)
        self.hide_state()
        self._replace_cards([None] * self.SKELETON_COUNT)

    def show_results(self, query, results):
        self._set_header(f"Results for “{query}”", f"{len(results)} videos")
        self.hide_state()
        self._replace_cards(results)

    def show_state(self, icon, title, message="", actions=(), tone="neutral", header=None):
        self._replace_cards([])
        self._set_header(header or "", None)
        self.state.set(icon, title, message, actions, tone)
        self.state.place(relx=0.5, rely=0.5, anchor="center")
        self.state.lift()

    def hide_state(self):
        self.state.place_forget()

    def set_thumbnail(self, video_id, image):
        for card in self.cards:
            if card.video_id == video_id and card.thumb_state == "loading":
                card.set_thumbnail(image)

    def pending_thumbnails(self):
        """Results whose thumbnail hasn't arrived yet."""
        return [c.result for c in self.cards if c.result and c.thumb_state == "loading"]

    def contains(self, widget) -> bool:
        return widget is not None and str(widget).startswith(str(self.canvas))

    def scroll(self, units):
        self.canvas.yview_scroll(units, "units")

    # -- internals ----------------------------------------------------------

    def _set_header(self, text, chip):
        self.heading.configure(text=text)
        if chip:
            self.count_chip.configure(text=f"  {chip}  ")
            self.count_chip.pack(side="left", padx=theme.SP_3)
        else:
            self.count_chip.pack_forget()

    def _replace_cards(self, results):
        for card in self.cards:
            card.destroy()
        self.cards = []
        self.canvas.yview_moveto(0)
        self._compute_columns()
        for i, result in enumerate(results):
            rank = None if self.rank_start is None else self.rank_start + i
            self.cards.append(VideoCard(self.cards_frame, result, self._card_w,
                                        on_click=self.on_card_click, rank=rank))
        self._grid_cards()
        self._ensure_shimmer()

    def _on_resize(self, event):
        self.canvas.itemconfigure(self._window, width=event.width)
        if self._relayout_job:
            self.after_cancel(self._relayout_job)
        self._relayout_job = self.after(60, self._relayout)

    def _compute_columns(self):
        width = max(self.canvas.winfo_width(), theme.px(theme.CARD_MIN_W) + 2 * theme.px(theme.GRID_PAD))
        avail = width - 2 * theme.px(theme.GRID_PAD)
        gap = theme.px(theme.CARD_GAP) - 2 * theme.px(theme.CARD_GLOW)
        min_w = theme.px(theme.CARD_MIN_W)
        cols = max(1, (avail + gap) // (min_w + gap))
        card_w = (avail - (cols - 1) * gap) // cols
        changed = (cols, card_w) != (self._cols, self._card_w)
        self._cols, self._card_w, self._gap = cols, card_w, gap
        return changed

    def _relayout(self):
        self._relayout_job = None
        if self._compute_columns():
            for card in self.cards:
                card.set_width(self._card_w)
            self._grid_cards()
        self._after_relayout()

    def _after_relayout(self):
        """Hook for subclasses that lay out more than the card grid."""

    def _grid_cards(self):
        for c in range(max(self._cols, 1) + 8):
            self.cards_frame.grid_columnconfigure(c, weight=0, minsize=0)
        for i, card in enumerate(self.cards):
            row, col = divmod(i, self._cols)
            card.grid(row=row, column=col, sticky="nw",
                      padx=(0 if col == 0 else self._gap, 0), pady=(0, theme.px(theme.SP_3)))

    # -- shimmer ----------------------------------------------------------

    def _shimmer_targets(self):
        return self.cards

    def _ensure_shimmer(self):
        if self._shimmer_job is None:
            self._shimmer()

    def _shimmer(self):
        self._shimmer_job = None
        active = [c for c in self._shimmer_targets() if c.needs_shimmer]
        if not active:
            return
        now = time.monotonic() * 1000 / theme.SHIMMER_PERIOD_MS
        span = theme.px(900)

        def color_at(x, y):
            phase = (now - (x + y * 0.5) / span) * 2 * math.pi
            return theme.blend(theme.SKELETON, theme.SKELETON_HI, (1 + math.sin(phase)) / 2)

        for card in active:
            card.shimmer(color_at)
        self._shimmer_job = self.after(theme.FRAME_MS * 3, self._shimmer)
