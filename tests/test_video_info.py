"""Offline tests for format / subtitle / chapter parsing (milestone 3).

Run with:  python -m unittest discover -s tests
No network access: the inputs are small hand-written yt_dlp info dicts.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import youtube  # noqa: E402

G = "https://rr1---sn-test.googlevideo.com/videoplayback?id="
T = "https://www.youtube.com/api/timedtext?v=abcdefghijk&lang="


def fmt(fid, vcodec="none", acodec="none", height=None, fps=None, tbr=None, lang=None,
        note="", protocol="https", url=None, ext="mp4"):
    return {"format_id": fid, "url": url or G + fid, "ext": ext, "vcodec": vcodec,
            "acodec": acodec, "height": height, "width": height and height * 16 // 9,
            "fps": fps, "tbr": tbr, "language": lang, "format_note": note,
            "protocol": protocol, "http_headers": {"User-Agent": "yt-dlp", "Cookie": "x=y",
                                                   "Accept": "*/*"}}


def info(**extra):
    base = {
        "id": "abcdefghijk", "title": "A title", "channel": "A channel", "duration": 300,
        "formats": [
            fmt("sb0", ext="mhtml", protocol="mhtml"),                       # storyboard
            fmt("18", "avc1.42001E", "mp4a.40.2", 360, 30, 500, note="360p"),
            fmt("134", "avc1.4d401e", height=360, fps=30, tbr=300, note="360p"),
            fmt("136", "avc1.4d401f", height=720, fps=30, tbr=1500, note="720p"),
            fmt("247", "vp9", height=720, fps=30, tbr=1400, note="720p"),
            fmt("137", "avc1.640028", height=1080, fps=30, tbr=4000, note="1080p"),
            fmt("299", "avc1.64002a", height=1080, fps=60, tbr=6000, note="1080p60"),
            fmt("401", "av01.0.12M.08", height=2160, fps=30, tbr=18000, note="2160p"),
            fmt("hls", "avc1", "mp4a", 1080, protocol="m3u8_native"),          # manifest: skip
            fmt("140", acodec="mp4a.40.2", tbr=129, lang="en", note="English original, medium"),
            fmt("251", acodec="opus", tbr=140, lang="en", note="English original, medium",
                ext="webm"),
            fmt("140-drc", acodec="mp4a.40.2", tbr=129, lang="en", note="English original, DRC"),
            fmt("140-es", acodec="mp4a.40.2", tbr=129, lang="es", note="Spanish, medium"),
        ],
        "subtitles": {
            "en": [{"ext": "vtt", "url": T + "en&fmt=vtt", "name": "English"},
                   {"ext": "srt", "url": T + "en&fmt=srt", "name": "English"}],
            "live_chat": [{"ext": "json", "url": T + "chat"}],
            "de": [{"ext": "srt", "url": "https://evil.example/sub.srt", "name": "German"}],
        },
        "automatic_captions": {
            "en-orig": [{"ext": "srt", "url": T + "en-orig", "name": "English (Original)"}],
            "fr": [{"ext": "srt", "url": T + "fr", "name": "French"}],
            "en": [{"ext": "srt", "url": T + "en-auto", "name": "English"}],
        },
        "chapters": [{"start_time": 0, "end_time": 60, "title": "Intro"},
                     {"start_time": 60, "end_time": 200, "title": " Main "},
                     {"start_time": 200, "end_time": 300, "title": ""}],
    }
    base.update(extra)
    return youtube.parse_video_info(base)


class FormatTests(unittest.TestCase):
    def test_skips_storyboards_and_manifests(self):
        ids = {f.format_id for f in info().formats}
        self.assertNotIn("sb0", ids)
        self.assertNotIn("hls", ids)

    def test_headers_fixed_user_agent_and_no_cookie(self):
        headers = info().http_headers
        self.assertEqual(headers["User-Agent"], youtube.USER_AGENT)
        self.assertNotIn("cookie", {k.lower() for k in headers})

    def test_rejects_non_https_urls(self):
        v = info(formats=[fmt("18", "avc1", "mp4a", 360, url="http://insecure.example/x")])
        self.assertEqual(v.formats, [])

    def test_quality_menu_lists_only_offered_heights(self):
        self.assertEqual(info().qualities(), ["auto", "2160", "1080", "720", "360", "audio"])

    def test_auto_is_1080_avc_with_separate_audio(self):
        sel = info().select(youtube.AUTO)
        self.assertEqual(sel.video.format_id, "299")       # 1080p, prefer avc1, higher fps
        self.assertEqual(sel.audio.format_id, "140")       # mp4a, not DRC, original language
        self.assertIs(sel.audio_slave, sel.audio)
        self.assertEqual(sel.label, "1080p")

    def test_360_uses_the_muxed_stream(self):
        sel = info().select("360")
        self.assertEqual(sel.main.format_id, "18")
        self.assertIsNone(sel.audio_slave)

    def test_missing_height_falls_back_lower(self):
        sel = info().select("1440")
        self.assertEqual(sel.height, 1080)

    def test_2160_av1(self):
        self.assertEqual(info().select("2160").video.format_id, "401")

    def test_audio_only(self):
        sel = info().select(youtube.AUDIO_ONLY)
        self.assertIsNone(sel.video)
        self.assertEqual(sel.main.format_id, "140")
        self.assertIsNone(sel.audio_slave)

    def test_audio_tracks_and_dub_choice(self):
        v = info()
        self.assertEqual(sorted(t.lang for t in v.audio_tracks()), ["en", "es"])
        sel = v.select("360", audio_lang="es")
        # The muxed 360p stream has English audio, so Spanish needs video + slave.
        self.assertEqual(sel.video.format_id, "134")
        self.assertEqual(sel.audio.format_id, "140-es")


class SubtitleTests(unittest.TestCase):
    def test_order_and_names(self):
        subs = info().subtitles
        self.assertEqual([(s.lang, s.name, s.auto) for s in subs], [
            ("en", "English", False),
            ("en", "English (auto-generated)", True),
            ("fr", "French (auto-translated)", True),
        ])

    def test_prefers_srt_and_only_youtube_hosts(self):
        subs = info().subtitles
        self.assertTrue(subs[0].url.endswith("fmt=srt"))
        self.assertTrue(all(s.url.startswith("https://www.youtube.com/") for s in subs))


class ChapterTests(unittest.TestCase):
    def test_chapters(self):
        v = info()
        self.assertEqual([c.title for c in v.chapters], ["Intro", "Main", "Chapter"])
        self.assertEqual(v.chapter_at(75).title, "Main")
        self.assertIsNone(v.chapter_at(301))

    def test_single_chapter_is_ignored(self):
        v = info(chapters=[{"start_time": 0, "end_time": 300, "title": "All"}])
        self.assertEqual(v.chapters, [])


class ValidationTests(unittest.TestCase):
    def test_bad_video_id_rejected(self):
        with self.assertRaises(youtube.YouTubeError):
            info(id="../../etc")


if __name__ == "__main__":
    unittest.main()
