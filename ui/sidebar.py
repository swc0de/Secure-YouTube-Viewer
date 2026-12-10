"""Left navigation sidebar: logo, nav items and privacy status. Collapses to
icons with an animated width transition."""

from __future__ import annotations

import theme

from . import icons
from .ctk_setup import ctk
from .widgets import animate, ctk_font

APP_NAME = "SecureView"


class NavItem(ctk.CTkFrame):
    def __init__(self, parent, key, label, icon, command):
        super().__init__(parent, fg_color="transparent", corner_radius=theme.R_MD,
                         height=theme.NAV_ITEM_H)
        self.key, self.label, self.icon_name = key, label, icon
        self.active = False
        self.indicator = ctk.CTkFrame(self, width=3, height=20, corner_radius=2,
                                      fg_color="transparent")
        self.indicator.place(x=0, rely=0.5, anchor="w")
        self.button = ctk.CTkButton(
            self, text=f"  {label}", anchor="w", height=theme.NAV_ITEM_H,
            corner_radius=theme.R_MD, fg_color="transparent", hover_color=theme.SURFACE_3,
            text_color=theme.TEXT_2, font=ctk_font(theme.FS_MD),
            image=icons.ctk_image(icon, theme.ICON_MD, theme.TEXT_2), command=command,
            cursor="hand2")
        self.button.pack(fill="x", padx=(theme.SP_2, 0))

    def set_active(self, active):
        self.active = active
        color = theme.TEXT if active else theme.TEXT_2
        self.button.configure(
            fg_color=theme.ACCENT_MUTED if active else "transparent",
            hover_color=theme.ACCENT_MUTED if active else theme.SURFACE_3,
            text_color=color, font=ctk_font(theme.FS_MD, "bold" if active else "normal"),
            image=icons.ctk_image(self.icon_name, theme.ICON_MD,
                                  theme.ACCENT if active else theme.TEXT_2))
        self.indicator.configure(fg_color=theme.ACCENT if active else "transparent")

    def set_collapsed(self, collapsed):
        self.button.configure(text="" if collapsed else f"  {self.label}",
                              anchor="center" if collapsed else "w")


class Sidebar(ctk.CTkFrame):
    NAV = (("home", "Home", "home"), ("search", "Search", "search"),
           ("settings", "Settings & Proxy", "settings"))

    def __init__(self, parent, on_navigate):
        super().__init__(parent, width=theme.SIDEBAR_W, corner_radius=0,
                         fg_color=theme.SURFACE_1)
        self.pack_propagate(False)
        self.grid_propagate(False)
        self.collapsed = False
        self._width = float(theme.SIDEBAR_W)
        self._anim = None

        brand = ctk.CTkFrame(self, fg_color="transparent", height=theme.TOPBAR_H)
        brand.pack(fill="x")
        brand.pack_propagate(False)
        self.menu_button = ctk.CTkButton(
            brand, text="", width=40, height=40, corner_radius=theme.R_MD,
            fg_color="transparent", hover_color=theme.SURFACE_3,
            image=icons.ctk_image("menu", theme.ICON_MD, theme.TEXT_2),
            command=self.toggle, cursor="hand2")
        self.menu_button.pack(side="left", padx=(theme.SP_4, theme.SP_2))
        self.logo = ctk.CTkLabel(brand, text="", image=icons.ctk_image("logo", theme.ICON_LG))
        self.logo.pack(side="left")
        self.name = ctk.CTkLabel(brand, text=f" {APP_NAME}", font=ctk_font(theme.FS_LG, "bold"),
                                 text_color=theme.TEXT)
        self.name.pack(side="left")

        self.items: dict[str, NavItem] = {}
        nav = ctk.CTkFrame(self, fg_color="transparent")
        nav.pack(fill="x", padx=(0, theme.SP_3), pady=(theme.SP_2, 0))
        for key, label, icon in self.NAV:
            item = NavItem(nav, key, label, icon, lambda k=key: on_navigate(k))
            item.pack(fill="x", pady=2)
            self.items[key] = item

        # Privacy status at the bottom.
        self.status = ctk.CTkFrame(self, fg_color=theme.SURFACE_2, corner_radius=theme.R_LG,
                                   border_width=1, border_color=theme.BORDER)
        self.status.pack(side="bottom", fill="x", padx=theme.SP_3, pady=theme.SP_4)
        self.status_icon = ctk.CTkLabel(self.status, text="")
        self.status_icon.pack(side="left", padx=(theme.SP_3, theme.SP_2), pady=theme.SP_3)
        self.status_text = ctk.CTkLabel(self.status, text="", justify="left", anchor="w",
                                        font=ctk_font(theme.FS_XS), text_color=theme.TEXT_2)
        self.status_text.pack(side="left", fill="x", expand=True)
        self.status_icon.bind("<Button-1>", lambda e: on_navigate("settings"))
        self.status_text.bind("<Button-1>", lambda e: on_navigate("settings"))
        self.set_proxy(None)

    def set_active(self, key):
        for k, item in self.items.items():
            item.set_active(k == key)

    def set_proxy(self, proxy):
        on = bool(proxy)
        self.status_icon.configure(image=icons.ctk_image(
            "shield_check" if on else "shield", theme.ICON_MD,
            theme.ACCENT if on else theme.TEXT_3))
        self.status_text.configure(
            text="Proxy on\nTraffic is routed" if on else "Proxy off\nYouTube sees your IP")
        self.status.configure(border_color=theme.ACCENT_PRESSED if on else theme.BORDER)

    def toggle(self):
        self.set_collapsed(not self.collapsed)

    def set_collapsed(self, collapsed, animated=True):
        if collapsed == self.collapsed:
            return
        self.collapsed = collapsed
        if self._anim:
            self._anim.cancel()
        start = self._width
        end = theme.SIDEBAR_W_COLLAPSED if collapsed else theme.SIDEBAR_W
        if collapsed:  # hide labels first so they don't squash while shrinking
            self._apply_labels(True)

        def step(t):
            self._width = start + (end - start) * t
            self.configure(width=int(self._width))

        def done():
            if not collapsed:
                self._apply_labels(False)

        if animated:
            self._anim = animate(self, theme.SIDEBAR_ANIM_MS, step, done)
        else:
            step(1.0)
            done()

    def _apply_labels(self, collapsed):
        for item in self.items.values():
            item.set_collapsed(collapsed)
        if collapsed:
            self.logo.pack_forget()
            self.name.pack_forget()
            self.status_text.pack_forget()
            self.menu_button.pack_configure(padx=(theme.SP_4, 0))
        else:
            self.logo.pack(side="left")
            self.name.pack(side="left")
            self.status_text.pack(side="left", fill="x", expand=True)
            self.menu_button.pack_configure(padx=(theme.SP_4, theme.SP_2))
