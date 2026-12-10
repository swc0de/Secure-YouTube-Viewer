"""Home page: the top 25 videos right now.

Layout (top to bottom, all inside one scrollable canvas inherited from
ResultsGrid): a header with the source and a Refresh button, category
chips, a large "featured" hero for #1, then a ranked, responsive grid of
#2-#25. Skeletons show immediately and are filled in as the list and the
thumbnails arrive.
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageTk

import theme

from . import icons
from .cards import ResultsGrid, _rounded_points, fmt_stats, fmt_time, render_thumb
from .ctk_setup import ctk
from .widgets import animate, clamp_text, ctk_font, secondary_button

_SS = 3


def _panel_image(w, h, source, radius):
    """Rounded hero backdrop: the thumbnail, blurred and darkened, or a flat surface."""
    w, h = max(1, w), max(1, h)
    surface = Image.new("RGB", (w, h), theme.hex_to_rgb(theme.SURFACE_1))
    if source is not None:
        cover = ImageOps.fit(source.convert("RGB"), (max(8, w // 4), max(8, h // 4)), Image.BILINEAR)
        cover = cover.filter(ImageFilter.GaussianBlur(6)).resize((w, h), Image.BILINEAR)
        surface = Image.blend(cover, surface, 0.8)
    big = Image.new("L", (w * _SS, h * _SS), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, w * _SS - 1, h * _SS - 1),
                                          radius=radius * _SS, fill=255)
    out = surface.convert("RGBA")
    out.putalpha(big.resize((w, h), Image.LANCZOS))
    ring = Image.new("RGBA", (w * _SS, h * _SS), (0, 0, 0, 0))
    ImageDraw.Draw(ring).rounded_rectangle((0, 0, w * _SS - 1, h * _SS - 1), radius=radius * _SS,
                                           outline=theme.hex_to_rgb(theme.BORDER) + (255,),
                                           width=_SS)
    out.alpha_composite(ring.resize((w, h), Image.LANCZOS))
    return out


class FeaturedCard(tk.Canvas):
    """The #1 video: big thumbnail on a blurred backdrop, title, stats, Play."""

    def __init__(self, parent, on_play):
        super().__init__(parent, bg=theme.BG, highlightthickness=0, bd=0)
        self.on_play = on_play
        self.result = None
        self.kicker = ""
        self.source = None             # hi-res PIL thumbnail (memory only)
        self.thumb_state = "loading"   # loading | ready | failed
        self.w = 0
        self._hover = None             # None | "thumb" | "button"
        self._pressed = False
        self._photos: dict = {}
        self._shimmer_items: list[int] = []
        self.kicker_font = tkfont.Font(font=theme.font(theme.FS_SM, "bold"))
        self.channel_font = tkfont.Font(font=theme.font(theme.FS_LG, "bold"))
        self.meta_font = tkfont.Font(font=theme.font(theme.FS_MD))
        self.button_font = tkfont.Font(font=theme.font(theme.FS_MD, "bold"))
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)

    # -- public -----------------------------------------------------------

    def set_result(self, result, kicker=""):
        self.result = result
        self.kicker = kicker
        self.source = None
        self.thumb_state = "loading"
        self._hover = None
        self.configure(cursor="arrow")
        self._layout_and_draw()

    def set_width(self, width):
        if int(width) != self.w:
            self.w = int(width)
            self._layout_and_draw()

    def set_thumbnail(self, image):
        self.source = image
        self.thumb_state = "ready" if image is not None else "failed"
        self._photos.clear()
        self._layout_and_draw()
        start = render_thumb(None, self.tw, self.th, self.m, placeholder=True, rank=1,
                             rank_fs=theme.px(theme.FS_MD))
        end = self._thumb_image(False)
        frames = {}

        def step(t):
            q = round(t * 5) / 5
            if q not in frames:
                frames[q] = ImageTk.PhotoImage(Image.blend(start, end, q), master=self)
            if self._hover != "thumb":
                self.itemconfigure("thumb", image=frames[q])
            self._fade_ref = frames[q]

        def done():
            self.itemconfigure("thumb", image=self._thumb_photo(self._hover == "thumb"))

        animate(self, theme.TRANSITION_MS, step, done)

    @property
    def needs_shimmer(self):
        return bool(self._shimmer_items)

    def shimmer(self, color_at):
        for item in self._shimmer_items:
            try:
                x0, y0, *_ = self.coords(item)
                self.itemconfigure(item, fill=color_at(self.winfo_x() + x0, self.winfo_y() + y0))
            except (tk.TclError, ValueError):
                pass

    # -- geometry -----------------------------------------------------------

    def _layout(self):
        w = max(self.w, theme.px(320))
        self.m = m = theme.px(theme.CARD_GLOW)
        self.pad = pad = theme.px(theme.SP_5)
        self.wide = w >= theme.px(theme.HERO_WIDE_MIN_W)
        inner = w - 2 * m - 2 * pad
        self.tw = int(inner * theme.HERO_THUMB_FRAC) if self.wide else inner
        self.th = int(round(self.tw * 9 / 16))
        self.title_font = tkfont.Font(font=theme.font(
            theme.FS_XXL if self.wide else theme.FS_XL, "bold"))
        if self.wide:
            self.tx = m + pad + self.tw + theme.px(theme.SP_6)
            self.text_w = w - m - pad - self.tx
        else:
            self.tx = m + pad
            self.text_w = inner
        title = self.result.title if self.result else ""
        self.title_lines = clamp_text(self.title_font, title, self.text_w, 3 if self.wide else 2)
        line = self.title_font.metrics("linespace")
        self.btn_w, self.btn_h = theme.px(theme.HERO_BUTTON_W), theme.px(theme.SEARCH_H)
        n_title = len(self.title_lines) if self.result else 2
        self.text_h = (self.kicker_font.metrics("linespace") + theme.px(theme.SP_2)
                       + n_title * line + theme.px(theme.SP_3)
                       + self.channel_font.metrics("linespace") + theme.px(theme.SP_1)
                       + self.meta_font.metrics("linespace") + theme.px(theme.SP_5)
                       + self.btn_h)
        if self.wide:
            body = max(self.th, self.text_h)
            self.ty = m + pad + max(0, (body - self.text_h) // 2)
            self.thumb_xy = (pad, pad + max(0, (body - self.th) // 2))
            self.h = 2 * m + 2 * pad + body
        else:
            self.thumb_xy = (pad, pad)
            self.ty = m + pad + self.th + theme.px(theme.SP_5)
            self.h = self.ty + self.text_h + pad + m
        self.w_eff = w

    # -- drawing ----------------------------------------------------------

    def _layout_and_draw(self):
        if self.w <= 1:
            return
        self._layout()
        self.configure(width=self.w_eff, height=self.h)
        self._photos.clear()
        self.redraw()

    def _thumb_image(self, hover):
        badge = fmt_time(self.result.duration) if self.result and self.result.duration else None
        return render_thumb(self.source, self.tw, self.th, self.m, hover=hover, badge=badge,
                            rank=1, rank_fs=theme.px(theme.FS_MD))

    def _thumb_photo(self, hover):
        key = ("thumb", hover, self.thumb_state)
        if key not in self._photos:
            self._photos[key] = ImageTk.PhotoImage(self._thumb_image(hover), master=self)
        return self._photos[key]

    def _panel_photo(self):
        key = ("panel", self.thumb_state)
        if key not in self._photos:
            img = _panel_image(self.w_eff - 2 * self.m, self.h - 2 * self.m, self.source,
                               theme.px(theme.R_XL))
            self._photos[key] = ImageTk.PhotoImage(img, master=self)
        return self._photos[key]

    def redraw(self):
        self.delete("all")
        self._shimmer_items = []
        m = self.m
        self.create_image(m, m, anchor="nw", image=self._panel_photo())
        tx0, ty0 = self.thumb_xy
        if self.thumb_state == "loading":
            r = theme.px(theme.R_LG)
            x0, y0 = tx0 + m, ty0 + m
            self._shimmer_items.append(self.create_polygon(
                _rounded_points(x0, y0, x0 + self.tw, y0 + self.th, r), smooth=True,
                fill=theme.SKELETON, tags=("thumb",)))
        else:
            self.create_image(tx0, ty0, anchor="nw", tags=("thumb",),
                              image=self._thumb_photo(self._hover == "thumb"))
        x, y = self.tx, self.ty
        kline = self.kicker_font.metrics("linespace")
        line = self.title_font.metrics("linespace")
        if self.result is None:
            for frac, height, step in ((0.3, kline, kline + theme.px(theme.SP_2)),
                                       (0.95, line, line), (0.7, line, line + theme.px(theme.SP_3)),
                                       (0.35, self.channel_font.metrics("linespace"),
                                        self.channel_font.metrics("linespace") + theme.px(theme.SP_1)),
                                       (0.45, self.meta_font.metrics("linespace"),
                                        self.meta_font.metrics("linespace") + theme.px(theme.SP_5))):
                bar = max(theme.px(8), int(height * 0.6))
                cy = y + height / 2
                self._shimmer_items.append(self.create_line(
                    x + bar / 2, cy, x + self.text_w * frac, cy, width=bar, capstyle="round",
                    fill=theme.SKELETON))
                y += step
            self._shimmer_items.append(self.create_polygon(
                _rounded_points(x, y, x + self.btn_w, y + self.btn_h, theme.px(theme.R_MD)),
                smooth=True, fill=theme.SKELETON))
            return
        # Kicker: trending icon + "#1 RIGHT NOW"
        ic = icons.photo("trending", theme.px(theme.ICON_SM), theme.ACCENT)
        self.create_image(x, y + kline / 2, anchor="w", image=ic)
        self.create_text(x + theme.px(theme.ICON_SM) + theme.px(theme.SP_2), y, anchor="nw",
                         text=self.kicker.upper(), font=self.kicker_font, fill=theme.ACCENT)
        y += kline + theme.px(theme.SP_2)
        for text in self.title_lines:
            self.create_text(x, y, anchor="nw", text=text, font=self.title_font, fill=theme.TEXT,
                             tags=("title",))
            y += line
        y += theme.px(theme.SP_3)
        channel = clamp_text(self.channel_font, self.result.channel or "", self.text_w, 1)[0]
        self.create_text(x, y, anchor="nw", text=channel, font=self.channel_font, fill=theme.TEXT_2)
        y += self.channel_font.metrics("linespace") + theme.px(theme.SP_1)
        stats = fmt_stats(self.result)
        if stats:
            self.create_text(x, y, anchor="nw", text=stats, font=self.meta_font, fill=theme.TEXT_3)
        y += self.meta_font.metrics("linespace") + theme.px(theme.SP_5)
        self.btn_box = (x, y, x + self.btn_w, y + self.btn_h)
        self.create_polygon(_rounded_points(*self.btn_box, theme.px(theme.R_MD)), smooth=True,
                            fill=self._button_color(), tags=("button",))
        icon_size = theme.px(theme.ICON_SM)
        label_w = self.button_font.measure("Play")
        gap = theme.px(theme.SP_2)
        start = x + (self.btn_w - icon_size - gap - label_w) / 2
        self.create_image(start, y + self.btn_h / 2, anchor="w",
                          image=icons.photo("play", icon_size, theme.TEXT_ON_ACCENT))
        self.create_text(start + icon_size + gap, y + self.btn_h / 2, anchor="w", text="Play",
                         font=self.button_font, fill=theme.TEXT_ON_ACCENT)

    def _button_color(self):
        if self._hover == "button":
            return theme.ACCENT_PRESSED if self._pressed else theme.ACCENT_HOVER
        return theme.ACCENT

    # -- interaction --------------------------------------------------------

    def _region(self, x, y):
        if self.result is None:
            return None
        bx0, by0, bx1, by1 = getattr(self, "btn_box", (0, 0, 0, 0))
        if bx0 <= x <= bx1 and by0 <= y <= by1:
            return "button"
        tx, ty = self.thumb_xy[0] + self.m, self.thumb_xy[1] + self.m
        if tx <= x <= tx + self.tw and ty <= y <= ty + self.th:
            return "thumb"
        title_h = len(self.title_lines) * self.title_font.metrics("linespace")
        title_y = self.ty + self.kicker_font.metrics("linespace") + theme.px(theme.SP_2)
        if self.tx <= x <= self.tx + self.text_w and title_y <= y <= title_y + title_h:
            return "thumb"  # the title behaves like the thumbnail
        return None

    def _motion(self, e):
        self._set_hover(self._region(e.x, e.y))

    def _set_hover(self, region):
        if region == self._hover:
            return
        old, self._hover = self._hover, region
        if region is None:
            self._pressed = False
        self.configure(cursor="hand2" if region else "arrow")
        if self.result is None:
            return
        self.itemconfigure("button", fill=self._button_color())
        self.itemconfigure("title", fill=theme.ACCENT_HOVER if region == "thumb" else theme.TEXT)
        if "thumb" in (old, region) and self.thumb_state != "loading":
            self.itemconfigure("thumb", image=self._thumb_photo(region == "thumb"))

    def _press(self, e):
        if self._region(e.x, e.y):
            self._pressed = True
            self.itemconfigure("button", fill=self._button_color())

    def _release(self, e):
        was = self._pressed
        self._pressed = False
        region = self._region(e.x, e.y)
        self.itemconfigure("button", fill=self._button_color())
        if was and region and self.result is not None:
            self.on_play(self.result)


class HomeView(ResultsGrid):
    """Featured #1 plus a ranked grid of #2-#25, with category chips."""

    SKELETON_COUNT = 24

    def __init__(self, parent, categories, on_play, on_category, on_refresh):
        super().__init__(parent, on_card_click=on_play)
        self.rank_start = 2
        self.on_category = on_category
        self.categories = categories          # [(key, label)]
        self.labels = dict(categories)
        self.active = categories[0][0]
        pad = theme.px(theme.GRID_PAD)

        # Header: title on the left, source + Refresh on the right.
        self.heading.configure(text="Top 25 right now")
        self.refresh_btn = secondary_button(self.header, "  Refresh", on_refresh, icon="refresh",
                                            height=36, width=116)
        self.refresh_btn.pack(side="right")
        self.source_label = ctk.CTkLabel(self.header, text="", font=ctk_font(theme.FS_SM),
                                         text_color=theme.TEXT_3, anchor="e")
        self.source_label.pack(side="right", padx=(0, theme.SP_3))

        # Category chips.
        self.chips_row = tk.Frame(self.inner, bg=theme.BG)
        self.chips_row.pack(fill="x", padx=pad, pady=(0, theme.px(theme.SP_4)),
                            before=self.cards_frame)
        self.chips: dict[str, ctk.CTkButton] = {}
        for key, label in categories:
            chip = ctk.CTkButton(self.chips_row, text=label, height=theme.CHIP_H,
                                 width=0, corner_radius=theme.CHIP_H // 2, border_width=1,
                                 font=ctk_font(theme.FS_SM, "bold"), cursor="hand2",
                                 command=lambda k=key: self.on_category(k))
            chip.pack(side="left", padx=(0, theme.SP_2))
            self.chips[key] = chip
        self.set_active(self.active)

        # Featured #1 and the "#2-#25" section title.
        # (Like the cards, the hero keeps a glow margin inside its own width,
        # so both line up.)
        self.hero = FeaturedCard(self.inner, on_play=on_play)
        self.section = tk.Frame(self.inner, bg=theme.BG)
        self._body_pack = (
            (self.hero, dict(anchor="w", padx=pad)),
            (self.section, dict(fill="x", padx=pad,
                                pady=(theme.px(theme.SP_5), theme.px(theme.SP_3)))),
        )
        ctk.CTkLabel(self.section, text="", image=icons.ctk_image("trending", theme.ICON_MD,
                                                               theme.ACCENT)).pack(side="left")
        self.section_title = ctk.CTkLabel(self.section, text="Also trending",
                                          font=ctk_font(theme.FS_XL, "bold"),
                                          text_color=theme.TEXT)
        self.section_title.pack(side="left", padx=(theme.SP_2, 0))
        self._show_body(True)
        self.after_idle(self._after_relayout)

    # -- public -----------------------------------------------------------

    def set_active(self, key):
        self.active = key
        for k, chip in self.chips.items():
            if k == key:
                chip.configure(fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
                               text_color=theme.TEXT_ON_ACCENT, border_color=theme.ACCENT)
            else:
                chip.configure(fg_color=theme.SURFACE_2, hover_color=theme.SURFACE_3,
                               text_color=theme.TEXT, border_color=theme.BORDER)

    def show_loading(self, key):
        self.set_active(key)
        self.hide_state()
        self.source_label.configure(text="Loading…")
        self.refresh_btn.configure(state="disabled")
        self._show_body(True)
        self.hero.set_result(None)
        self._replace_cards([None] * self.SKELETON_COUNT)

    def show_feed(self, feed):
        self.set_active(feed.category)
        self.hide_state()
        self.refresh_btn.configure(state="normal")
        self.source_label.configure(text="Source: " + " + ".join(feed.sources))
        self._show_body(True)
        label = self.labels.get(feed.category, "")
        kicker = "#1 right now" if feed.category == "all" else f"#1 in {label}"
        self.hero.set_result(feed.videos[0], kicker)
        self._replace_cards(feed.videos[1:])

    def show_error(self, key, message, on_retry):
        self.set_active(key)
        self.refresh_btn.configure(state="normal")
        self.source_label.configure(text="")
        self._show_body(False)
        self._replace_cards([])
        self.state.set("wifi_off", "Couldn't load top videos", message,
                       actions=[("Retry", on_retry, True)], tone="error")
        self.state.place(relx=0.5, rely=0.55, anchor="center")
        self.state.lift()

    def set_hero_thumbnail(self, video_id, image):
        if self.hero.result and self.hero.result.video_id == video_id \
                and self.hero.thumb_state == "loading":
            self.hero.set_thumbnail(image)

    def hero_pending(self):
        if self.hero.result and self.hero.thumb_state == "loading":
            return self.hero.result
        return None

    # -- internals ----------------------------------------------------------

    def _show_body(self, visible):
        for widget, opts in self._body_pack:
            if visible:
                if not widget.winfo_manager():
                    widget.pack(before=self.cards_frame, **opts)
            else:
                widget.pack_forget()

    def _after_relayout(self):
        width = self.canvas.winfo_width()
        if width > 1:
            pad = theme.px(theme.GRID_PAD)
            self.hero.set_width(width - 2 * pad)

    def _shimmer_targets(self):
        return [self.hero, *self.cards]
