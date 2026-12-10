"""Home page. For now a welcome screen; the full homepage comes later."""

from __future__ import annotations

import theme

from . import icons
from .ctk_setup import ctk
from .widgets import ctk_font, secondary_button

TIPS = (
    ("search", "Search", "Type anything in the bar above."),
    ("video", "Paste a link", "youtube.com, youtu.be and Shorts links, or an 11-character ID."),
    ("shield_check", "Go private", "Route everything through Tor or a proxy in Settings."),
)


class HomeView(ctk.CTkFrame):
    def __init__(self, parent, on_focus_search, on_open_settings):
        super().__init__(parent, fg_color=theme.BG, corner_radius=0)
        box = ctk.CTkFrame(self, fg_color="transparent")
        box.place(relx=0.5, rely=0.42, anchor="center")

        ctk.CTkLabel(box, text="", image=icons.ctk_image("logo", 72)).pack()
        ctk.CTkLabel(box, text="Watch YouTube, privately.", font=ctk_font(theme.FS_DISPLAY, "bold"),
                     text_color=theme.TEXT).pack(pady=(theme.SP_4, theme.SP_1))
        ctk.CTkLabel(box, text="No browser. No cookies. No history. Nothing left on your machine.",
                     font=ctk_font(theme.FS_LG), text_color=theme.TEXT_2).pack()

        tips = ctk.CTkFrame(box, fg_color="transparent")
        tips.pack(pady=(theme.SP_6, theme.SP_5))
        for i, (icon, title, text) in enumerate(TIPS):
            card = ctk.CTkFrame(tips, width=230, height=128, fg_color=theme.SURFACE_2,
                                corner_radius=theme.R_LG, border_width=1, border_color=theme.BORDER)
            card.grid(row=0, column=i, padx=theme.SP_2)
            card.pack_propagate(False)
            ctk.CTkLabel(card, text="", image=icons.ctk_image(icon, theme.ICON_MD, theme.ACCENT),
                         anchor="w").pack(fill="x", padx=theme.SP_4, pady=(theme.SP_4, theme.SP_2))
            ctk.CTkLabel(card, text=title, font=ctk_font(theme.FS_MD, "bold"), text_color=theme.TEXT,
                         anchor="w").pack(fill="x", padx=theme.SP_4)
            ctk.CTkLabel(card, text=text, font=ctk_font(theme.FS_SM), text_color=theme.TEXT_2,
                         anchor="w", justify="left", wraplength=196).pack(fill="x", padx=theme.SP_4)

        actions = ctk.CTkFrame(box, fg_color="transparent")
        actions.pack()
        secondary_button(actions, "  Start searching", on_focus_search, icon="search").pack(
            side="left", padx=theme.SP_1)
        secondary_button(actions, "  Proxy settings", on_open_settings, icon="settings").pack(
            side="left", padx=theme.SP_1)
