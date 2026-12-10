"""Things that open over the video: pop-up menus (quality, speed, subtitles,
chapters), the video settings panel, the keyboard-shortcuts overlay and the
autoplay "Up next" card.

They are ordinary widgets placed above the VLC video frame, so they work the
same in fullscreen. Nothing here stores anything: every value comes from and
goes back to the in-memory playback settings.
"""

from __future__ import annotations

import tkinter as tk

import theme
from player import ADJUST_RANGES

from . import icons
from .ctk_setup import ctk
from .widgets import ctk_font, ghost_button, primary_button, secondary_button

# ---------------------------------------------------------------- pop-up menu


class PopupMenu(tk.Frame):
    """A list of choices; the selected one is marked with a red check.

    items: [(label, value, selected, sublabel)]
    """

    def __init__(self, parent, title, items, on_pick, on_close):
        super().__init__(parent, bg=theme.MENU_BORDER, highlightthickness=0, bd=0)
        self.on_pick, self.on_close = on_pick, on_close
        inner = tk.Frame(self, bg=theme.MENU_BG)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        head = tk.Frame(inner, bg=theme.MENU_BG)
        head.pack(fill="x", padx=theme.px(theme.SP_3), pady=(theme.px(theme.SP_2), theme.px(theme.SP_1)))
        ctk.CTkLabel(head, text=title, font=ctk_font(theme.FS_SM, "bold"), text_color=theme.TEXT_2,
                     fg_color=theme.MENU_BG, anchor="w").pack(side="left")
        ctk.CTkButton(head, text="", width=26, height=26, corner_radius=13, fg_color=theme.MENU_BG,
                      hover_color=theme.SURFACE_3, cursor="hand2", command=on_close,
                      image=icons.ctk_image("close", 14, theme.TEXT_2)).pack(side="right")
        row_h = theme.MENU_ITEM_H
        visible = min(len(items), max(3, (theme.MENU_MAX_H - 40) // row_h))
        if len(items) > visible:
            body = ctk.CTkScrollableFrame(inner, fg_color=theme.MENU_BG, width=theme.MENU_W - 24,
                                          height=visible * row_h, corner_radius=0,
                                          scrollbar_button_color=theme.SURFACE_3,
                                          scrollbar_button_hover_color=theme.SURFACE_4)
            self.scroller = body
        else:
            body = ctk.CTkFrame(inner, fg_color=theme.MENU_BG, corner_radius=0)
            self.scroller = None
        body.pack(fill="both", expand=True, padx=theme.px(theme.SP_1), pady=(0, theme.px(theme.SP_2)))
        check = icons.ctk_image("check", 16, theme.ACCENT)
        blank = icons.ctk_image("check", 16, theme.MENU_BG)
        self.selected_button = None
        for label, value, selected, sub in items:
            text = f"  {label}" + (f"   {sub}" if sub else "")
            button = ctk.CTkButton(
                body, text=text, anchor="w", height=row_h, width=theme.MENU_W - 28,
                corner_radius=theme.R_SM, fg_color=theme.MENU_BG, hover_color=theme.SURFACE_3,
                text_color=theme.TEXT if selected else theme.TEXT_2,
                font=ctk_font(theme.FS_MD, "bold" if selected else "normal"),
                image=check if selected else blank, compound="left", cursor="hand2",
                command=lambda v=value: self.on_pick(v))
            button.pack(fill="x")
            if selected:
                self.selected_button = button

    def scroll_to_selected(self):
        """Bring the selected entry into view (long subtitle / chapter lists)."""
        if self.scroller is None or self.selected_button is None:
            return
        self.update_idletasks()
        canvas = self.scroller._parent_canvas
        total = max(1, self.scroller.winfo_reqheight())
        y = self.selected_button.winfo_y()
        canvas.yview_moveto(max(0.0, (y - theme.MENU_ITEM_H * 2) / total))


# ------------------------------------------------------------ settings panel


def _section(parent, title, icon=None):
    row = ctk.CTkFrame(parent, fg_color="transparent")
    row.pack(fill="x", pady=(theme.SP_4, theme.SP_2))
    if icon:
        ctk.CTkLabel(row, text="", image=icons.ctk_image(icon, theme.ICON_SM, theme.ACCENT)).pack(
            side="left", padx=(0, theme.SP_2))
    ctk.CTkLabel(row, text=title, font=ctk_font(theme.FS_MD, "bold"), text_color=theme.TEXT).pack(side="left")
    return row


def _slider(parent, lo, hi, steps, command):
    return ctk.CTkSlider(parent, from_=lo, to=hi, number_of_steps=steps, command=command,
                         height=16, fg_color=theme.CONTROL_TRACK, progress_color=theme.ACCENT,
                         button_color=theme.TEXT, button_hover_color=theme.ACCENT_HOVER)


def _switch(parent, text, command):
    return ctk.CTkSwitch(parent, text=text, command=command, font=ctk_font(theme.FS_SM),
                         text_color=theme.TEXT, progress_color=theme.ACCENT,
                         button_color=theme.TEXT, button_hover_color=theme.ACCENT_HOVER,
                         fg_color=theme.CONTROL_TRACK)


ADJUST_LABELS = (("brightness", "Brightness"), ("contrast", "Contrast"),
                 ("saturation", "Saturation"), ("hue", "Hue"), ("gamma", "Gamma"))
ASPECT_LABELS = (("fit", "Fit"), ("fill", "Fill"), ("16:9", "16:9"), ("4:3", "4:3"),
                 ("21:9", "21:9"))


class SettingsPanel(tk.Frame):
    """Slides in from the right over the video. on_change(key, value)."""

    def __init__(self, parent, on_change, on_close):
        super().__init__(parent, bg=theme.MENU_BORDER, highlightthickness=0, bd=0,
                         width=theme.px(theme.PANEL_W))
        self.on_change = on_change
        self._quiet = False          # True while set_state() fills the widgets in
        inner = tk.Frame(self, bg=theme.MENU_BG)
        inner.place(x=1, y=0, relwidth=1, relheight=1, width=-1)
        head = tk.Frame(inner, bg=theme.MENU_BG)
        head.pack(fill="x", padx=theme.px(theme.SP_4), pady=(theme.px(theme.SP_3), 0))
        ctk.CTkLabel(head, text="", image=icons.ctk_image("settings", theme.ICON_SM, theme.ACCENT)).pack(side="left")
        ctk.CTkLabel(head, text="  Video settings", font=ctk_font(theme.FS_LG, "bold"),
                     text_color=theme.TEXT).pack(side="left")
        ctk.CTkButton(head, text="", width=30, height=30, corner_radius=15, fg_color=theme.MENU_BG,
                      hover_color=theme.SURFACE_3, cursor="hand2", command=on_close,
                      image=icons.ctk_image("close", 16, theme.TEXT_2)).pack(side="right")
        ctk.CTkLabel(inner, text="Kept in memory only · reset when the app closes",
                     font=ctk_font(theme.FS_XS), text_color=theme.TEXT_3, anchor="w").pack(
            fill="x", padx=theme.px(theme.SP_4))
        body = ctk.CTkScrollableFrame(inner, fg_color=theme.MENU_BG, corner_radius=0,
                                      scrollbar_button_color=theme.SURFACE_3,
                                      scrollbar_button_hover_color=theme.SURFACE_4)
        body.pack(fill="both", expand=True, padx=theme.px(theme.SP_2), pady=(0, theme.px(theme.SP_2)))
        self.body = body
        pad = dict(padx=theme.SP_2)

        # Picture
        row = _section(body, "Picture", "tune")
        ghost_button(row, "Reset", lambda: self._emit("adjust_reset", None), height=26, width=60,
                     font=ctk_font(theme.FS_SM)).pack(side="right")
        self.adjust: dict[str, tuple] = {}
        for key, label in ADJUST_LABELS:
            lo, hi, _default = ADJUST_RANGES[key]
            line = ctk.CTkFrame(body, fg_color="transparent")
            line.pack(fill="x", **pad)
            ctk.CTkLabel(line, text=label, font=ctk_font(theme.FS_SM), text_color=theme.TEXT_2,
                         width=84, anchor="w").pack(side="left")
            value = ctk.CTkLabel(line, text="", font=ctk_font(theme.FS_SM, "bold"),
                                 text_color=theme.TEXT, width=46, anchor="e")
            value.pack(side="right")
            steps = 72 if key == "hue" else 58
            slider = _slider(line, lo, hi, steps, lambda v, k=key: self._emit("adjust", (k, v)))
            slider.pack(side="left", fill="x", expand=True, padx=(theme.SP_1, theme.SP_2))
            self.adjust[key] = (slider, value)

        # Aspect ratio
        _section(body, "Aspect ratio / zoom", "fullscreen")
        self.aspect = ctk.CTkSegmentedButton(
            body, values=[label for _k, label in ASPECT_LABELS], font=ctk_font(theme.FS_SM, "bold"),
            selected_color=theme.ACCENT, selected_hover_color=theme.ACCENT_HOVER,
            unselected_color=theme.SURFACE_2, unselected_hover_color=theme.SURFACE_3,
            fg_color=theme.SURFACE_2, text_color=theme.TEXT,
            command=lambda label: self._emit("aspect", dict((v, k) for k, v in ASPECT_LABELS)[label]))
        self.aspect.pack(fill="x", **pad)

        # Sync
        row = _section(body, "Sync", "captions")
        ghost_button(row, "Reset", lambda: self._emit("delay_reset", None), height=26, width=60,
                     font=ctk_font(theme.FS_SM)).pack(side="right")
        self.delays = {}
        for key, label, lo, hi, steps in (("audio_delay", "Audio delay", -3000, 3000, 120),
                                          ("subtitle_delay", "Subtitle delay", -10000, 10000, 200)):
            line = ctk.CTkFrame(body, fg_color="transparent")
            line.pack(fill="x", **pad)
            ctk.CTkLabel(line, text=label, font=ctk_font(theme.FS_SM), text_color=theme.TEXT_2,
                         width=84, anchor="w").pack(side="left")
            value = ctk.CTkLabel(line, text="", font=ctk_font(theme.FS_SM, "bold"),
                                 text_color=theme.TEXT, width=62, anchor="e")
            value.pack(side="right")
            slider = _slider(line, lo, hi, steps, lambda v, k=key: self._emit(k, int(round(v))))
            slider.pack(side="left", fill="x", expand=True, padx=(theme.SP_1, theme.SP_2))
            self.delays[key] = (slider, value)

        # Audio track (only when the video has dubbed tracks)
        self.audio_section = ctk.CTkFrame(body, fg_color="transparent")
        _section(self.audio_section, "Audio track", "volume")
        self.audio_menu = ctk.CTkOptionMenu(
            self.audio_section, values=[""], font=ctk_font(theme.FS_SM),
            fg_color=theme.SURFACE_2, button_color=theme.SURFACE_3,
            button_hover_color=theme.ACCENT, text_color=theme.TEXT,
            dropdown_fg_color=theme.SURFACE_2, dropdown_hover_color=theme.SURFACE_3,
            dropdown_text_color=theme.TEXT, command=self._audio_picked)
        self.audio_menu.pack(fill="x", **pad)
        self._audio_by_name: dict[str, str] = {}

        # Playback
        _section(body, "Playback", "play")
        self.switches = {}
        for key, text in (("loop", "Loop video"), ("autoplay", "Autoplay next video"),
                          ("boost", "Volume boost (up to 200%)")):
            sw = _switch(body, text, lambda k=key: self._emit(k, bool(self.switches[k].get())))
            sw.pack(fill="x", pady=(0, theme.SP_2), **pad)
            self.switches[key] = sw
        ab = ctk.CTkFrame(body, fg_color="transparent")
        ab.pack(fill="x", pady=(theme.SP_1, 0), **pad)
        ctk.CTkLabel(ab, text="A-B repeat", font=ctk_font(theme.FS_SM), text_color=theme.TEXT_2,
                     anchor="w").pack(side="left")
        self.ab_status = ctk.CTkLabel(ab, text="Off", font=ctk_font(theme.FS_SM, "bold"),
                                      text_color=theme.TEXT, anchor="e")
        self.ab_status.pack(side="right")
        ab_btns = ctk.CTkFrame(body, fg_color="transparent")
        ab_btns.pack(fill="x", pady=(theme.SP_1, theme.SP_2), **pad)
        for i, (text, key) in enumerate((("Set A", "ab_a"), ("Set B", "ab_b"), ("Clear", "ab_clear"))):
            secondary_button(ab_btns, text, lambda k=key: self._emit(k, None), height=30, width=88,
                             font=ctk_font(theme.FS_SM)).pack(side="left", padx=(0 if i == 0 else theme.SP_1, 0))

        tools = ctk.CTkFrame(body, fg_color="transparent")
        tools.pack(fill="x", pady=(theme.SP_3, theme.SP_4), **pad)
        self.chapters_btn = secondary_button(tools, "  Chapters", lambda: self._emit("chapters", None),
                                             icon="chapters", height=34, font=ctk_font(theme.FS_SM))
        secondary_button(tools, "  Mini player", lambda: self._emit("pip", None), icon="pip",
                         height=34, font=ctk_font(theme.FS_SM)).pack(fill="x", pady=(0, theme.SP_1))
        secondary_button(tools, "  Keyboard shortcuts", lambda: self._emit("shortcuts", None),
                         icon="keyboard", height=34, font=ctk_font(theme.FS_SM)).pack(fill="x")
        self.tools = tools

    # -- state --------------------------------------------------------------

    def _emit(self, key, value):
        if not self._quiet:
            self.on_change(key, value)

    def _audio_picked(self, name):
        lang = self._audio_by_name.get(name)
        if lang is not None:
            self._emit("audio_track", lang)

    def set_state(self, settings, audio_tracks=(), audio_lang=None, ab=(None, None),
                  has_chapters=False):
        self._quiet = True
        try:
            for key, (slider, label) in self.adjust.items():
                v = settings.adjust[key]
                slider.set(v)
                label.configure(text=f"{v:+.0f}°" if key == "hue" else f"{v:.2f}")
            label_for = dict(ASPECT_LABELS)
            self.aspect.set(label_for.get(settings.aspect, "Fit"))
            for key, (slider, label) in self.delays.items():
                ms = getattr(settings, key)
                slider.set(ms)
                label.configure(text=f"{ms:+d} ms")
            for key, sw in self.switches.items():
                (sw.select if getattr(settings, key) else sw.deselect)()
            if len(audio_tracks) > 1:
                self._audio_by_name = {t.name: t.lang for t in audio_tracks}
                self.audio_menu.configure(values=[t.name for t in audio_tracks])
                current = next((t.name for t in audio_tracks if t.lang == audio_lang),
                               audio_tracks[0].name)
                self.audio_menu.set(current)
                if not self.audio_section.winfo_manager():
                    self.audio_section.pack(fill="x", before=self._playback_anchor())
            else:
                self.audio_section.pack_forget()
            a, b = ab
            self.ab_status.configure(
                text="Off" if a is None else (f"A {_mmss(a)} → B {_mmss(b)}" if b is not None
                                              else f"A {_mmss(a)} → set B"),
                text_color=theme.ACCENT_HOVER if a is not None else theme.TEXT)
            if has_chapters and not self.chapters_btn.winfo_manager():
                self.chapters_btn.pack(fill="x", pady=(0, theme.SP_1), before=self.tools.winfo_children()[1])
            elif not has_chapters:
                self.chapters_btn.pack_forget()
        finally:
            self._quiet = False

    def _playback_anchor(self):
        # The "Playback" section header follows the audio section.
        children = self.body.winfo_children()
        idx = children.index(self.audio_section)
        return children[idx + 1]


def _mmss(seconds):
    seconds = int(seconds or 0)
    return f"{seconds // 60}:{seconds % 60:02d}"


# ------------------------------------------------------- keyboard shortcuts

SHORTCUTS = (
    ("Space / K", "Play / pause"),
    ("← / →", "Back / forward 5 s"),
    ("Shift + ← / →", "Back / forward 10 s"),
    ("↑ / ↓", "Volume up / down 5%"),
    ("M", "Mute / unmute"),
    ("0 – 9", "Jump to 0% – 90%"),
    ("< / >", "Slower / faster"),
    (", / .", "Previous / next frame (paused)"),
    ("L", "Loop video"),
    ("B", "A-B repeat: set A, set B, clear"),
    ("C", "Captions on / off"),
    ("N", "Next video"),
    ("P", "Mini player"),
    ("S", "Video settings panel"),
    ("F / F11", "Fullscreen"),
    ("?", "Show / hide this list"),
    ("Esc", "Close menu · leave fullscreen · back"),
)


class ShortcutsOverlay(tk.Frame):
    def __init__(self, parent, on_close):
        super().__init__(parent, bg=theme.MENU_BORDER, highlightthickness=0, bd=0)
        inner = tk.Frame(self, bg=theme.MENU_BG)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        head = tk.Frame(inner, bg=theme.MENU_BG)
        head.pack(fill="x", padx=theme.px(theme.SP_5), pady=(theme.px(theme.SP_4), theme.px(theme.SP_3)))
        ctk.CTkLabel(head, text="", image=icons.ctk_image("keyboard", theme.ICON_MD, theme.ACCENT)).pack(side="left")
        ctk.CTkLabel(head, text="  Keyboard shortcuts", font=ctk_font(theme.FS_XL, "bold"),
                     text_color=theme.TEXT).pack(side="left")
        ctk.CTkButton(head, text="", width=30, height=30, corner_radius=15, fg_color=theme.MENU_BG,
                      hover_color=theme.SURFACE_3, cursor="hand2", command=on_close,
                      image=icons.ctk_image("close", 16, theme.TEXT_2)).pack(side="right")
        grid = tk.Frame(inner, bg=theme.MENU_BG)
        grid.pack(padx=theme.px(theme.SP_5), pady=(0, theme.px(theme.SP_5)))
        half = (len(SHORTCUTS) + 1) // 2
        for i, (keys, text) in enumerate(SHORTCUTS):
            col, row = divmod(i, half)
            ctk.CTkLabel(grid, text=f" {keys} ", font=ctk_font(theme.FS_SM, "bold"),
                         fg_color=theme.SURFACE_3, corner_radius=theme.R_SM, text_color=theme.TEXT,
                         height=24).grid(row=row, column=col * 2, sticky="e",
                                         padx=(theme.SP_5 if col else 0, theme.SP_3), pady=3)
            ctk.CTkLabel(grid, text=text, font=ctk_font(theme.FS_SM), text_color=theme.TEXT_2,
                         anchor="w").grid(row=row, column=col * 2 + 1, sticky="w", pady=3)


# ----------------------------------------------------------------- up next


class UpNextCard(tk.Frame):
    """"Up next in 5…" with Play now / Cancel. Counts down by itself."""

    def __init__(self, parent, title, seconds, on_play, on_cancel):
        super().__init__(parent, bg=theme.MENU_BORDER, highlightthickness=0, bd=0)
        self.on_play, self.on_cancel = on_play, on_cancel
        self.left = seconds
        inner = tk.Frame(self, bg=theme.MENU_BG)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        self.label = ctk.CTkLabel(inner, text="", font=ctk_font(theme.FS_SM, "bold"),
                                  text_color=theme.ACCENT_HOVER, anchor="w")
        self.label.pack(fill="x", padx=theme.px(theme.SP_4), pady=(theme.px(theme.SP_3), 0))
        ctk.CTkLabel(inner, text=title, font=ctk_font(theme.FS_MD, "bold"), text_color=theme.TEXT,
                     anchor="w", justify="left", wraplength=280).pack(
            fill="x", padx=theme.px(theme.SP_4), pady=(theme.px(theme.SP_1), theme.px(theme.SP_3)))
        row = tk.Frame(inner, bg=theme.MENU_BG)
        row.pack(fill="x", padx=theme.px(theme.SP_4), pady=(0, theme.px(theme.SP_3)))
        primary_button(row, "  Play now", self._play, icon="skip_next", height=32, width=120).pack(side="left")
        secondary_button(row, "Cancel", self._cancel, height=32, width=90).pack(
            side="left", padx=(theme.SP_2, 0))
        self._job = None
        self._tick()

    def _tick(self):
        self.label.configure(text=f"UP NEXT IN {self.left}")
        if self.left <= 0:
            self._job = None
            self.on_play()
            return
        self.left -= 1
        self._job = self.after(1000, self._tick)

    def stop(self):
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None

    def _play(self):
        self.stop()
        self.on_play()

    def _cancel(self):
        self.stop()
        self.on_cancel()
