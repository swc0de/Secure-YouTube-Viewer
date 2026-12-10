# Secure YouTube Viewer

A small privacy-focused desktop YouTube player in Python (tkinter + yt-dlp + VLC).
Search YouTube or paste a link / 11-character video ID, and watch the video inside
the app. No browser, no Google JavaScript, no cookies, no account, and nothing
saved to disk.

| File | What it does |
|---|---|
| `main.pyw` | Entry point. `.pyw` runs with `pythonw` on Windows, so no console window. |
| `ui.py` | tkinter window: search bar, results grid, embedded player and controls. |
| `youtube.py` | Input validation, yt-dlp search and stream lookup, in-memory thumbnails. |
| `player.py` | python-vlc wrapper that draws the video inside the Tk window. |
| `relay.py` | Local stream relay used when a proxy is set (see "Proxy / Tor"). |
| `build.bat` / `build.sh` | PyInstaller build of a single, console-less executable. |

## Setup

1. **Install Python 3.10+** with tkinter (the python.org installer includes it;
   on Debian/Ubuntu also run `sudo apt install python3-tk`).
2. **Install VLC media player.** Video is played by libVLC, which comes with VLC:
   - Windows / macOS: <https://www.videolan.org/vlc/>. On Windows, install the
     **64-bit** VLC if your Python is 64-bit; the two must match.
   - Linux: `sudo apt install vlc` (or `dnf`, `pacman`, ...).

   If VLC is missing, the app still starts and shows a message explaining how to install it.
3. **Install the Python packages:**
   ```bash
   pip install -r requirements.txt
   ```
4. **Recommended: install [Deno](https://deno.com/).** YouTube now requires a
   JavaScript runtime to unlock most video streams. yt-dlp runs that JavaScript
   locally in Deno (Node.js, Bun and QuickJS also work if already installed).
   The JavaScript never runs in a browser and has no access to your machine.
5. **Run it:** double-click `main.pyw` on Windows, or run:
   ```bash
   pythonw main.pyw
   ```
   On Linux and macOS, use `python3 main.pyw`.

### Keyboard / mouse

Space: play/pause · ←/→: seek 5 s · F or F11 or double-click the video: fullscreen ·
Esc: leave fullscreen, then back to results · click or drag the seek bar to jump.

## Keeping yt-dlp up to date

YouTube changes often, and old yt-dlp versions stop working. When search or
playback starts failing, update first:

```bash
pip install -U "yt-dlp[default]"
```

If you use the built `.exe`, update yt-dlp and then run `build.bat` again.

## Building a standalone executable

```bat
build.bat
```

This produces `dist\SecureYouTubeViewer.exe`, a single file built with PyInstaller
`--onefile --windowed` (no console). It includes python-vlc, yt-dlp (with its JS
challenge solver), Pillow and requests. **VLC itself is not bundled**: the .exe
uses the VLC installed on the PC. Linux/macOS: `./build.sh`. PyInstaller only
builds for the OS it runs on, so build the .exe on Windows.

## Privacy: what the app does

- **Talks only to YouTube**: search pages and the player page (www.youtube.com),
  thumbnails (i.ytimg.com) and the video stream (*.googlevideo.com). No Google
  scripts are run in a browser, and there is no ad or analytics traffic.
- **Saves nothing to disk.** No history, settings, logs or cookies. yt-dlp runs
  with `cachedir=False` and a logger that discards everything. Thumbnails exist
  only in memory, Python bytecode caching is turned off, and VLC is started with
  `--ignore-config --no-media-library --no-stats --no-metadata-network-access
  --no-lua ...` so it neither saves nor looks anything up. On Linux, the Mesa
  shader cache is turned off too. The app needs no temporary files.
  The PyInstaller one-file .exe unpacks itself to a temp folder, which
  PyInstaller deletes when the app exits.
- **No cookies, ever.** No cookie file, no browser cookies, and cookies sent by
  servers are refused.
- **One fixed, generic desktop User-Agent** for every request, including VLC's.
- **Input is validated.** Video IDs must match `^[A-Za-z0-9_-]{11}$`, links are
  accepted only from YouTube hosts, and search queries are limited to 100 characters.
- **No console window**, no `print()`. Errors appear in message boxes.

### Proxy / VPN / Tor

Click **Proxy** in the toolbar and enter for example:

- Tor: `socks5h://127.0.0.1:9050` (the `h` makes the proxy resolve hostnames, so
  DNS lookups don't leak either)
- An HTTP proxy: `http://127.0.0.1:8080`

The setting exists **only in memory** and is gone when you close the app. It
applies to yt-dlp (`proxy` option), to thumbnail downloads (requests), and to the
video stream.

About VLC and proxies: VLC 3's `--http-proxy` option only applies to plain
`http://` URLs. YouTube streams are `https://`, and VLC's HTTPS code ignores that
option and can't use SOCKS at all. In testing, VLC 3.0.20 sent an `https://` request
nowhere near the configured proxy. So when a proxy is set, VLC plays from
a relay on `127.0.0.1` inside the app, and the relay fetches the stream through
your proxy. In that mode VLC makes no internet connections at all, and seeking
still works because Range requests are passed through.

## Privacy limits (please read)

- **Without a proxy, YouTube sees your IP address.** It sees it on every
  search and thumbnail, and above all while the video streams from Google's
  servers. Use a VPN, or Tor via the proxy setting, if that matters to you.
- YouTube can still recognise a single session by its own means (IP, timing,
  the videos requested). The app avoids cookies and accounts, but it can't make
  you anonymous by itself.
- YouTube sometimes answers datacenter, VPN and Tor IPs with "Sign in to
  confirm you're not a bot". This app never signs in or sends cookies, so on
  such connections a video may refuse to play. Try again later or use a
  different exit.
- Your operating system may record things outside the app's control, such as
  the DNS cache, GPU driver shader caches on Windows, or swap/pagefile memory.
- Search results are whatever YouTube returns. The app adds no filtering.
