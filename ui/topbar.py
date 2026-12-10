"""Top bar with the large rounded search field."""

from __future__ import annotations

import theme

from . import icons
from .ctk_setup import ctk
from .widgets import ctk_font

MAX_INPUT = 300  # hard cap; parse_input() enforces the real limits


class TopBar(ctk.CTkFrame):
    def __init__(self, parent, on_submit, on_proxy_click):
        super().__init__(parent, height=theme.TOPBAR_H, corner_radius=0, fg_color=theme.BG)
        self.grid_propagate(False)
        self.pack_propagate(False)
        self.on_submit = on_submit
        self.query = ctk.StringVar()
        self.query.trace_add("write", self._limit)

        self.field = ctk.CTkFrame(self, height=theme.SEARCH_H, corner_radius=theme.SEARCH_H // 2,
                                  fg_color=theme.SURFACE_2, border_width=1,
                                  border_color=theme.BORDER)
        self.field.pack(side="left", fill="x", expand=True, padx=(theme.SP_5, theme.SP_4),
                        pady=(theme.TOPBAR_H - theme.SEARCH_H) // 2)
        self.field.pack_propagate(False)
        ctk.CTkLabel(self.field, text="", image=icons.ctk_image("search", theme.ICON_SM,
                                                                theme.TEXT_3)
                     ).pack(side="left", padx=(theme.SP_4, theme.SP_1))
        self.entry = ctk.CTkEntry(
            self.field, textvariable=self.query, border_width=0, fg_color="transparent",
            text_color=theme.TEXT, font=ctk_font(theme.FS_LG),
            placeholder_text="Search YouTube, or paste a link / video ID",
            placeholder_text_color=theme.TEXT_3, height=theme.SEARCH_H - 8)
        self.entry.pack(side="left", fill="both", expand=True, padx=(0, theme.SP_1), pady=3)
        self.entry.bind("<Return>", lambda e: self.submit())
        self.entry.bind("<FocusIn>", lambda e: self._focus(True))
        self.entry.bind("<FocusOut>", lambda e: self._focus(False))
        self.clear_btn = ctk.CTkButton(
            self.field, text="", width=30, height=30, corner_radius=15,
            fg_color="transparent", hover_color=theme.SURFACE_3,
            image=icons.ctk_image("close", 14, theme.TEXT_2), command=self.clear,
            cursor="hand2")
        self.search_btn = ctk.CTkButton(
            self.field, text="", width=theme.SEARCH_H + 10, height=theme.SEARCH_H - 10,
            corner_radius=(theme.SEARCH_H - 10) // 2, fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            image=icons.ctk_image("search", theme.ICON_SM, theme.TEXT_ON_ACCENT),
            command=self.submit, cursor="hand2")
        self.search_btn.pack(side="right", padx=5)

        self.proxy_chip = ctk.CTkButton(
            self, text="", height=36, corner_radius=18, fg_color=theme.SURFACE_2,
            hover_color=theme.SURFACE_3, border_width=1, border_color=theme.BORDER,
            text_color=theme.TEXT_2, font=ctk_font(theme.FS_SM), command=on_proxy_click,
            cursor="hand2")
        self.proxy_chip.pack(side="right", padx=(0, theme.SP_5))
        self.set_proxy(None)

    def submit(self):
        self.on_submit(self.query.get())

    def clear(self):
        self.query.set("")
        self.entry.focus_set()

    def focus(self):
        self.entry.focus_set()

    def set_proxy(self, proxy):
        on = bool(proxy)
        self.proxy_chip.configure(
            text=" Proxy on" if on else " Direct",
            image=icons.ctk_image("shield_check" if on else "globe", theme.ICON_SM,
                                  theme.ACCENT if on else theme.TEXT_2),
            border_color=theme.ACCENT_PRESSED if on else theme.BORDER,
            text_color=theme.TEXT if on else theme.TEXT_2)

    def _focus(self, focused):
        self.field.configure(border_color=theme.ACCENT if focused else theme.BORDER,
                             border_width=2 if focused else 1)

    def _limit(self, *_):
        text = self.query.get()
        if len(text) > MAX_INPUT:
            self.query.set(text[:MAX_INPUT])
        if text:
            if not self.clear_btn.winfo_ismapped():
                self.clear_btn.pack(side="right", after=self.search_btn)
        else:
            self.clear_btn.pack_forget()
