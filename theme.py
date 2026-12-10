"""Design tokens: every colour, font size, spacing step, radius and timing
used by the UI lives here. Nothing else in the app hard-codes a colour.

Sizes are logical pixels. Widgets from CustomTkinter scale them for HiDPI
screens automatically. Raw tk canvases use px() / font(), which apply the same
scale factor (set once at startup by configure_scaling()).
"""

from __future__ import annotations

import sys

# ---------------------------------------------------------------- colours
# Base layers: near-black canvas with progressively lighter surfaces.
BG = "#0f0f0f"              # window / page background
SURFACE_1 = "#151515"       # sidebar, top bar
SURFACE_2 = "#1c1c1c"       # cards, inputs, panels
SURFACE_3 = "#262626"       # hover state of surfaces
SURFACE_4 = "#303030"       # pressed state / raised chips
BORDER = "#2a2a2a"
BORDER_STRONG = "#3b3b3b"

# Text
TEXT = "#f1f1f1"
TEXT_2 = "#aaaaaa"          # secondary (channel names, captions)
TEXT_3 = "#6f6f6f"          # tertiary (placeholders, hints)
TEXT_ON_ACCENT = "#ffffff"

# Red accent: for highlights only, never large flat areas.
ACCENT = "#e50914"
ACCENT_HOVER = "#ff3b3b"
ACCENT_PRESSED = "#b0060f"
ACCENT_MUTED = "#2a1113"    # tinted background (active nav item)
ACCENT_GLOW = "#ff2a35"     # soft glow around hovered cards

# Status colours (toasts, chips)
SUCCESS = "#3ecf8e"
WARNING = "#f5a524"
ERROR = "#ff4d57"
INFO = "#8ab4f8"

# Loading skeletons
SKELETON = "#1c1c1c"
SKELETON_HI = "#2b2b2b"

# Video stage and its control bar
VIDEO_BG = "#000000"
CONTROL_BG = "#0d0d0d"
CONTROL_TRACK = "#3a3a3a"
CONTROL_ICON = "#f1f1f1"
CONTROL_HOVER = "#262626"
TOOLTIP_BG = "#262626"
CHAPTER_GAP_BG = "#0d0d0d"  # gaps between chapter segments on the seek bar
AB_REGION = "#ff3b3b"       # A-B repeat section on the seek bar
MENU_BG = "#1c1c1c"         # pop-up menus and the settings panel over the video
MENU_BORDER = "#303030"
OVERLAY_SCRIM = "#000000"

# ------------------------------------------------------------- typography
FONT_FAMILY = "Roboto"      # replaced by configure_fonts() if unavailable
FONT_FALLBACKS = {
    "win": ["Segoe UI", "Arial"],
    "darwin": ["SF Pro Text", "Helvetica Neue", "Helvetica"],
    "linux": ["Inter", "Noto Sans", "DejaVu Sans", "Liberation Sans"],
}

FS_XS = 11
FS_SM = 12
FS_MD = 14
FS_LG = 16
FS_XL = 20
FS_XXL = 26
FS_DISPLAY = 34

# ---------------------------------------------------------------- spacing
SP_1 = 4
SP_2 = 8
SP_3 = 12
SP_4 = 16
SP_5 = 24
SP_6 = 32
SP_7 = 48

# ---------------------------------------------------------------- radii
R_SM = 6
R_MD = 10
R_LG = 14
R_XL = 22

# ------------------------------------------------------------- dimensions
WINDOW_SIZE = (1280, 800)
WINDOW_MIN = (820, 560)
SIDEBAR_W = 232
SIDEBAR_W_COLLAPSED = 72
TOPBAR_H = 76
SEARCH_H = 46
NAV_ITEM_H = 44
ICON_SM = 18
ICON_MD = 22
ICON_LG = 28
ICON_XL = 64

CARD_MIN_W = 268            # cards stretch between these widths
CARD_GAP = 20
CARD_GLOW = 8               # margin around thumbnails for the hover glow
CARD_LIFT = 4               # px a card rises on hover
GRID_PAD = 28
HERO_WIDE_MIN_W = 860       # below this the featured video stacks vertically
HERO_THUMB_FRAC = 0.58      # share of the hero's width taken by its thumbnail
HERO_BUTTON_W = 132
CHIP_H = 34

CONTROL_H = 64
CONTROL_BTN = 36            # width of one icon button in the control bar
PILL_W = 58                 # speed / quality text buttons
MENU_W = 248
MENU_ITEM_H = 34
MENU_MAX_H = 380
PANEL_W = 340               # video settings panel
PIP_SIZE = (432, 243)       # mini player, 16:9
PIP_BAR_H = 40
SEEK_HIT_H = 18             # clickable height of the seek bar
SEEK_H = 4
SEEK_H_HOVER = 6
VOLUME_W = 92

TOAST_W = 360

# ---------------------------------------------------------------- timing (ms)
FRAME_MS = 16
TRANSITION_MS = 200
HOVER_MS = 120
SIDEBAR_ANIM_MS = 180
CONTROLS_HIDE_MS = 3000
CONTROLS_FADE_MS = 220
TOAST_MS = 4000
TOAST_ERROR_MS = 6500
SHIMMER_PERIOD_MS = 1400
TICK_MS = 250
TICK_AB_MS = 80             # faster polling while an A-B loop is active
UP_NEXT_S = 5               # autoplay countdown

# ----------------------------------------------------------------- scaling
SCALE = 1.0


def configure_scaling(scale: float):
    global SCALE
    SCALE = max(0.5, float(scale or 1.0))


def px(value: float) -> int:
    """Logical px -> screen px for raw tk widgets."""
    return int(round(value * SCALE))


def configure_fonts(available_families):
    """Pick the first installed family (Roboto is registered in memory at startup)."""
    global FONT_FAMILY
    families = set(available_families)
    if FONT_FAMILY in families:
        return FONT_FAMILY
    key = "win" if sys.platform.startswith("win") else (
        "darwin" if sys.platform == "darwin" else "linux")
    for name in FONT_FALLBACKS[key]:
        if name in families:
            FONT_FAMILY = name
            break
    else:
        FONT_FAMILY = "TkDefaultFont"
    return FONT_FAMILY


def font(size: int, weight: str = "normal"):
    """Font tuple for raw tk widgets (negative size = pixels)."""
    return (FONT_FAMILY, -px(size), weight)


# ----------------------------------------------------------- colour helpers

def hex_to_rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(rgb) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def blend(c1: str, c2: str, t: float) -> str:
    """Mix c1 -> c2 by t (0..1)."""
    t = max(0.0, min(1.0, t))
    a, b = hex_to_rgb(c1), hex_to_rgb(c2)
    return rgb_to_hex(a[i] + (b[i] - a[i]) * t for i in range(3))


def ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2
