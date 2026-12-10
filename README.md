# Secure YouTube Viewer

A small privacy-focused desktop YouTube player in Python (tkinter / CustomTkinter
+ yt-dlp + VLC), with a modern dark interface and red accents.
It opens on a Home page with the top 25 videos right now. Search YouTube or paste a
link / 11-character video ID, and watch the video inside the app. No browser, no Google JavaScript, no cookies, no account, and nothing
saved to disk.

| File | What it does |
|---|---|
| `main.pyw` | Entry point. `.pyw` runs with `pythonw` on Windows, so no console window. |
| `theme.py` | Design tokens: every colour, font size, spacing step, radius and animation timing. |
| `ui/app.py` | Main window: wires the sidebar, top bar, views, worker threads, player and proxy together. |
| `ui/sidebar.py` | Collapsible left navigation (Home, Search, Settings & Proxy) with privacy status. |
| `ui/topbar.py` | Top bar with the large rounded search field and proxy status chip. |
| `ui/cards.py` | Video cards, shimmering skeleton loaders and the responsive results grid. |
| `ui/player_view.py` | Video stage with the auto-hiding control bar, menus, settings panel and overlays. |
| `ui/playback.py` | Playback controller: quality, subtitles, speed, volume, loop, A-B, chapters, autoplay, mini player. All settings in memory. |
| `ui/controlbar.py` | The control bar: red seek bar with chapter segments and A-B markers, buttons, volume. |
| `ui/player_panels.py` | Pop-up menus, the slide-out video settings panel, the shortcuts overlay and the "Up next" card. |
| `ui/pip.py` | The always-on-top mini player window. |
| `ui/home_view.py` | Home page: category chips, the featured #1 video and the ranked #2–#25 grid. |
| `ui/settings_view.py` | Settings (proxy) page. |
| `ui/widgets.py` | Shared pieces: buttons, toasts, empty/error states, spinner, animation. |
| `ui/icons.py` | Icons drawn with Pillow at startup (nothing downloaded or loaded from files). |
| `ui/worker.py` | Background threads; results are handed back to Tk with `root.after()`. |
| `ui/ctk_setup.py` | Imports CustomTkinter without letting it write fonts to disk (see Privacy). |
| `youtube.py` | Input validation, yt-dlp search, the Home page's top-videos sources, format / subtitle / chapter lookup, in-memory thumbnails. |
| `tests/` | Offline unit tests for the Home page's fallback chain and the format / subtitle / chapter parsing (`python -m unittest discover -s tests`). |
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

### Using it

- **Home** (opens at launch): the top 25 videos right now. #1 is featured at the
  top with a Play button; #2–#25 follow in a ranked grid with view counts and upload
  age. Chips switch between **All**, **Music**, **Gaming** and **Movies & Trailers**.
  Each list is fetched once and kept in memory for the session; **Refresh** fetches
  it again. See "Where the Home page list comes from" below.
- **Sidebar:** Home, Search, and Settings & Proxy. Click ☰ to collapse it to icons.
- **Search bar:** type a query, or paste a YouTube link or an 11-character video ID,
  then press Enter.
- **Player:** click the video to play/pause, double-click for fullscreen. Hover
  the red seek bar to preview a time (and the chapter name), and click or drag to
  jump. The controls fade out after 3 seconds without mouse movement and come back
  when you move the mouse. Everything below also works in fullscreen.
- **Back** in the player returns to the page you opened the video from (Home or
  the search results).

### Player controls

The control bar, from left to right: play/pause, back 10 s, forward 10 s, next
video, mute, volume (hover it to see the %), time and current chapter; then loop,
A-B repeat, chapters, subtitles, speed, quality, the settings gear, mini player and
fullscreen. On a narrow window the less important buttons are hidden; their
keyboard shortcuts and the settings panel still work.

- **Quality:** Auto (up to 1080p), 2160p, 1440p, 1080p, 720p, 480p, 360p or Audio
  only. The menu lists only what the video actually offers. Up to 360p (sometimes
  720p) YouTube serves one file with sound; above that video and audio are separate
  streams, and VLC plays the audio as an *input slave* next to the video, in sync.
  No ffmpeg, no merging, no temporary files. Changing quality keeps your position
  (and keeps it paused if it was paused).
- **Speed:** 0.25× to 2× from the speed menu, or `<` / `>`.
- **Volume:** mute button and slider. Turn on **Volume boost** in the settings panel
  to go up to 200 % (the part above 100 % is drawn red).
- **Loop** repeats the whole video. **A-B repeat** loops a section: press `B` (or the
  A-B button) once to mark the start, again to mark the end, and a third time to
  turn it off. The section shows on the seek bar.
- **Chapters:** when the uploader added chapters, the seek bar is split into
  segments, the current chapter is shown next to the time, and the chapters button
  lists them all; click one to jump to it.
- **Subtitles / CC:** the CC menu lists the uploader's subtitles, YouTube's
  auto-generated captions in the original language, and auto-translations. `C`
  switches the last-used language on and off. Subtitles are SRT, loaded by VLC
  straight from YouTube (or through the relay with a proxy); nothing is saved.
- **Autoplay next:** when a video ends, the next one from the list you picked it
  from (Home or the search results) starts after a 5-second "Up next" countdown.
  Turn it off in the settings panel. `N` skips to the next video at any time.
- **Mini player:** the mini player button (or `P`) moves the video into a small
  window that stays on top of other windows and keeps playing while you browse.
  Click it to pause, double-click it or press "Bring it back" to return.
- **Video settings panel** (gear, or `S`) slides out over the video:
  brightness, contrast, saturation, hue and gamma (with Reset); aspect ratio / zoom
  (Fit, Fill, 16:9, 4:3, 21:9); audio delay and subtitle delay; the audio track when
  a video has dubbed tracks; and switches for loop, autoplay and volume boost.
- **Frame by frame:** when paused, `.` shows the next frame exactly. `,` goes back
  one frame, but VLC 3 can only step forwards precisely, so going back shows the
  nearest frame VLC can decode there, which may be a little earlier.

Every one of these settings is kept **in memory only** and resets when you close
the app. Nothing is written to a settings file, and there are no screenshots.

### Keyboard shortcuts

Shortcuts work in the player (and in the mini player window). They are ignored
while you are typing in the search box. Press `?` in the player to see this list.

| Key | Action |
|---|---|
| Space or K | Play / pause |
| ← / → | Back / forward 5 s |
| Shift + ← / → | Back / forward 10 s |
| ↑ / ↓ | Volume up / down 5 % |
| M | Mute / unmute |
| 0 – 9 | Jump to 0 % – 90 % of the video |
| < / > | Slower / faster (0.25× – 2×) |
| , / . | Previous / next frame (while paused) |
| L | Loop on / off |
| B | A-B repeat: set A, set B, clear |
| C | Captions on / off |
| N | Next video |
| P | Mini player on / off |
| S | Video settings panel |
| F or F11 | Fullscreen |
| ? | Show / hide the shortcuts list |
| Esc | Close a menu or panel, then leave fullscreen, then go back |

### Where the Home page list comes from

YouTube removed its Trending page (`youtube.com/feed/trending`) in July 2025, and
there is no longer one official "top videos" list for all of YouTube. The YouTube
Charts website (charts.youtube.com) still exists, but its data API refuses requests
that don't come from its own web page, so the app doesn't use it. The Gaming
Explore page still exists too, but yt-dlp can't read any videos from it. So each
category uses what yt-dlp can still read, with no cookies or account, in this order:

| Category | 1st choice | Fallbacks |
|---|---|---|
| All | Most viewed uploads of the past week* | Past month* → YouTube Charts "Top Music Videos (Global, weekly)" |
| Music | YouTube Charts "Daily Top Music Videos – Global" playlist | Charts weekly Top 100 Music Videos (Global) → most viewed music videos this week* |
| Gaming | Most viewed gaming videos this week* | Same for the past month* |
| Movies & Trailers | Most viewed trailers this week* | Same for the past month* |

\* A few YouTube searches filtered to "uploaded this week/month", "videos only" and
"sort by view count", merged and ranked by view count. Shorts, live streams and
premieres are left out.

The YouTube Charts lists are the official, ranked playlists that YouTube's
"YouTube Music Global Charts" channel publishes and updates daily. If a source
fails or returns fewer than 25 videos, the next one fills the list, and a
notification says when a backup source was used. The source in use is shown next
to the Refresh button. If every source fails, the page explains why and shows a
**Retry** button. All of these requests follow the same rules as search: the fixed
User-Agent, no cookies, no cache, and your proxy if one is set. The lists and their
thumbnails are kept only in memory.

Search results reflect the region of your IP address (or your proxy's exit), so the
weekly lists differ by country. The YouTube Charts lists are global.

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
challenge solver), CustomTkinter (with its theme and font files), Pillow and requests. **VLC itself is not bundled**: the .exe
uses the VLC installed on the PC. Linux/macOS: `./build.sh`. PyInstaller only
builds for the OS it runs on, so build the .exe on Windows.

## Privacy: what the app does

- **Talks only to YouTube**: search pages, chart playlists and the player page (www.youtube.com),
  thumbnails (i.ytimg.com), the video and audio streams (*.googlevideo.com) and
  subtitles (www.youtube.com). No Google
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
- **The UI writes nothing either.** On Linux, CustomTkinter normally copies its
  fonts into `~/.fonts` at import. The app blocks that copy and registers the same
  fonts in memory with fontconfig instead (on Windows CustomTkinter already loads
  them privately). Icons, the logo, thumbnails, avatars and badges are all drawn
  with Pillow in memory. The theme is fixed to dark, so the OS is never queried
  for its theme.
- **One fixed, generic desktop User-Agent** for every request, including VLC's
  (for the video, the separate audio track and subtitles alike).
- **Input is validated.** Video IDs must match `^[A-Za-z0-9_-]{11}$`, links are
  accepted only from YouTube hosts, and search queries are limited to 100 characters.
- **No console window**, no `print()`. Errors appear as in-app notifications and
  error panels. Only fatal problems (such as VLC missing) use a message box.

### Proxy / VPN / Tor

Open **Settings & Proxy** in the sidebar (or click the Direct / Proxy chip in the
top bar) and enter for example:

- Tor: `socks5h://127.0.0.1:9050` (the `h` makes the proxy resolve hostnames, so
  DNS lookups don't leak either)
- An HTTP proxy: `http://127.0.0.1:8080`

The setting exists **only in memory** and is gone when you close the app. It
applies to yt-dlp (`proxy` option), to thumbnail downloads (requests), and to
everything VLC plays: the video, the separate audio track and subtitles.

About VLC and proxies: VLC 3's `--http-proxy` option only applies to plain
`http://` URLs. YouTube streams are `https://`, and VLC's HTTPS code ignores that
option and can't use SOCKS at all. In testing, VLC 3.0.20 sent an `https://` request
nowhere near the configured proxy. So when a proxy is set, VLC plays from
a relay on `127.0.0.1` inside the app, and the relay fetches the stream through
your proxy. Every stream VLC opens goes through it: above 720p the video, the
separate audio stream and the subtitle file each get their own relay address. In
that mode VLC makes no internet connections at all, and seeking still works
because Range requests are passed through.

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
