"""Settings page: the in-memory proxy setting and a summary of the privacy rules."""

from __future__ import annotations

import theme

from . import icons
from .ctk_setup import ctk
from .widgets import ctk_font, primary_button, secondary_button

EXAMPLES = (("Tor", "socks5h://127.0.0.1:9050"), ("HTTP proxy", "http://127.0.0.1:8080"))

PRIVACY_POINTS = (
    ("eye_off", "Nothing saved", "No history, settings, logs, cookies or cache are written to disk."),
    ("shield", "No tracking", "No browser, no Google scripts, no cookies, and one generic User-Agent."),
    ("globe", "Your IP", "Without a proxy, YouTube sees your IP address while searching and streaming."),
)


def _card(parent, title, subtitle):
    card = ctk.CTkFrame(parent, fg_color=theme.SURFACE_2, corner_radius=theme.R_LG,
                        border_width=1, border_color=theme.BORDER)
    ctk.CTkLabel(card, text=title, font=ctk_font(theme.FS_LG, "bold"), text_color=theme.TEXT,
                 anchor="w").pack(fill="x", padx=theme.SP_5, pady=(theme.SP_5, 0))
    ctk.CTkLabel(card, text=subtitle, font=ctk_font(theme.FS_SM), text_color=theme.TEXT_2,
                 anchor="w", justify="left", wraplength=640).pack(
        fill="x", padx=theme.SP_5, pady=(theme.SP_1, theme.SP_4))
    return card


class SettingsView(ctk.CTkScrollableFrame):
    def __init__(self, parent, on_apply, on_clear):
        super().__init__(parent, fg_color=theme.BG, corner_radius=0,
                         scrollbar_button_color=theme.SURFACE_3,
                         scrollbar_button_hover_color=theme.SURFACE_4)
        self.on_apply, self.on_clear = on_apply, on_clear
        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.pack(fill="x", padx=theme.GRID_PAD, pady=theme.SP_5)

        ctk.CTkLabel(wrap, text="Settings", font=ctk_font(theme.FS_XXL, "bold"),
                     text_color=theme.TEXT, anchor="w").pack(fill="x")
        ctk.CTkLabel(wrap, text="Everything here lives in memory and is forgotten when you close the app.",
                     font=ctk_font(theme.FS_MD), text_color=theme.TEXT_2, anchor="w").pack(
            fill="x", pady=(theme.SP_1, theme.SP_5))

        # Proxy card
        card = _card(wrap, "Proxy",
                     "Route search, thumbnails and the video stream through an HTTP or SOCKS proxy "
                     "(e.g. Tor or a VPN's proxy) so YouTube doesn't see your IP address.")
        card.pack(fill="x")
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=theme.SP_5)
        self.proxy_var = ctk.StringVar()
        self.entry = ctk.CTkEntry(row, textvariable=self.proxy_var, height=42,
                                  corner_radius=theme.R_MD, border_width=1,
                                  border_color=theme.BORDER_STRONG, fg_color=theme.SURFACE_1,
                                  text_color=theme.TEXT, font=ctk_font(theme.FS_MD),
                                  placeholder_text="socks5h://127.0.0.1:9050",
                                  placeholder_text_color=theme.TEXT_3)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda e: self.on_apply(self.proxy_var.get()))
        self.entry.bind("<FocusIn>", lambda e: self.entry.configure(border_color=theme.ACCENT))
        self.entry.bind("<FocusOut>", lambda e: self.entry.configure(border_color=theme.BORDER_STRONG))
        primary_button(row, "Apply", lambda: self.on_apply(self.proxy_var.get()),
                       icon="shield_check", width=110).pack(side="left", padx=(theme.SP_2, 0))
        secondary_button(row, "Clear", self._clear, width=90).pack(side="left", padx=(theme.SP_2, 0))

        self.error = ctk.CTkLabel(card, text="", font=ctk_font(theme.FS_SM), text_color=theme.ERROR,
                                  anchor="w")
        chips = ctk.CTkFrame(card, fg_color="transparent")
        chips.pack(fill="x", padx=theme.SP_5, pady=(theme.SP_3, 0))
        ctk.CTkLabel(chips, text="Examples:", font=ctk_font(theme.FS_SM),
                     text_color=theme.TEXT_3).pack(side="left", padx=(0, theme.SP_2))
        for label, value in EXAMPLES:
            ctk.CTkButton(chips, text=f"{label}  ·  {value}", height=28, corner_radius=14,
                          fg_color=theme.SURFACE_3, hover_color=theme.SURFACE_4,
                          text_color=theme.TEXT_2, font=ctk_font(theme.FS_SM),
                          command=lambda v=value: self.proxy_var.set(v), cursor="hand2").pack(
                side="left", padx=(0, theme.SP_2))
        self.status = ctk.CTkLabel(card, text="", font=ctk_font(theme.FS_SM), compound="left",
                                   anchor="w", text_color=theme.TEXT_2)
        self.status.pack(fill="x", padx=theme.SP_5, pady=(theme.SP_4, theme.SP_5))
        self._chips = chips
        self.set_proxy(None)

        # Privacy card
        card2 = _card(wrap, "Privacy", "What this app does, and what it can't do for you.")
        card2.pack(fill="x", pady=(theme.SP_5, 0))
        for icon, title, text in PRIVACY_POINTS:
            r = ctk.CTkFrame(card2, fg_color="transparent")
            r.pack(fill="x", padx=theme.SP_5, pady=(0, theme.SP_4))
            ctk.CTkLabel(r, text="", image=icons.ctk_image(icon, theme.ICON_MD, theme.ACCENT)
                         ).pack(side="left", anchor="n", padx=(0, theme.SP_3))
            col = ctk.CTkFrame(r, fg_color="transparent")
            col.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(col, text=title, font=ctk_font(theme.FS_MD, "bold"), text_color=theme.TEXT,
                         anchor="w").pack(fill="x")
            ctk.CTkLabel(col, text=text, font=ctk_font(theme.FS_SM), text_color=theme.TEXT_2,
                         anchor="w", justify="left", wraplength=620).pack(fill="x")

    def _clear(self):
        self.proxy_var.set("")
        self.show_error("")
        self.on_clear()

    def show_error(self, message):
        if message:
            self.error.configure(text=message)
            self.error.pack(fill="x", padx=theme.SP_5, pady=(theme.SP_2, 0), before=self._chips)
            self.entry.configure(border_color=theme.ERROR)
        else:
            self.error.pack_forget()
            self.entry.configure(border_color=theme.BORDER_STRONG)

    def set_proxy(self, proxy):
        if (proxy or "") != self.proxy_var.get().strip():
            self.proxy_var.set(proxy or "")
        if proxy:
            self.status.configure(text=f"  Active: {proxy}", text_color=theme.TEXT,
                                  image=icons.ctk_image("shield_check", theme.ICON_SM, theme.ACCENT))
        else:
            self.status.configure(text="  Not set: connecting directly", text_color=theme.TEXT_2,
                                  image=icons.ctk_image("globe", theme.ICON_SM, theme.TEXT_2))
