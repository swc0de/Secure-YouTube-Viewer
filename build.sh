#!/usr/bin/env bash
# Build a standalone, windowed binary with PyInstaller (Linux / macOS).
# For a Windows .exe run build.bat on Windows: PyInstaller can't cross-compile.
# VLC is not bundled; the binary uses the system's VLC / libvlc.
set -euo pipefail
cd "$(dirname "$0")"

python3 -m pip install --upgrade -r requirements.txt

python3 -m PyInstaller --noconfirm --clean \
  --onefile --windowed \
  --name SecureYouTubeViewer \
  --hidden-import vlc \
  --hidden-import PIL._tkinter_finder \
  --collect-submodules yt_dlp \
  --collect-all yt_dlp_ejs \
  --collect-all customtkinter \
  --hidden-import socks \
  main.pyw

echo "Built dist/SecureYouTubeViewer"
