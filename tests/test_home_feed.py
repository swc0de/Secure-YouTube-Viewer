"""Offline tests for the home page's source fallback chain.

Run with:  python -m unittest discover -s tests
No network access: every source is replaced by a fake loader.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import youtube  # noqa: E402


def videos(prefix, n):
    # 11-character IDs, unique per prefix.
    return [youtube.SearchResult(prefix[:3].ljust(3, "x") + f"{i:08d}", f"{prefix} {i}", "ch", 100,
                                 view_count=1000 - i)
            for i in range(n)]


class FakeSources:
    """Per-source behaviour by position in the chain: a count or an exception."""

    def __init__(self, category, plan):
        self.sources = youtube.home_category(category).sources
        self.plan = plan
        self.calls = []

    def __call__(self, source, proxy, count):
        i = self.sources.index(source)
        self.calls.append(i)
        outcome = self.plan[i]
        if isinstance(outcome, Exception):
            raise outcome
        return videos(f"s{i}", outcome)


class FallbackChainTests(unittest.TestCase):
    def test_every_category_has_a_fallback(self):
        for category in youtube.HOME_CATEGORIES:
            self.assertGreaterEqual(len(category.sources), 2, category.key)

    def test_first_source_is_enough(self):
        fake = FakeSources("music", {0: 30, 1: 30, 2: 30})
        feed = youtube.fetch_top("music", None, fetch=fake)
        self.assertEqual(fake.calls, [0])
        self.assertEqual(len(feed.videos), 25)
        self.assertFalse(feed.used_fallback)

    def test_first_source_fails(self):
        fake = FakeSources("music", {0: youtube.YouTubeError("boom"), 1: 30, 2: 30})
        feed = youtube.fetch_top("music", None, fetch=fake)
        self.assertEqual(fake.calls, [0, 1])
        self.assertEqual(len(feed.videos), 25)
        self.assertTrue(all(v.video_id.startswith("s1") for v in feed.videos))
        self.assertEqual(feed.sources, [fake.sources[1].label])
        self.assertEqual(feed.failed[0][0], fake.sources[0].label)
        self.assertTrue(feed.used_fallback)

    def test_short_source_is_topped_up_in_order(self):
        fake = FakeSources("all", {0: 10, 1: 30, 2: 30})
        feed = youtube.fetch_top("all", None, fetch=fake)
        self.assertEqual(fake.calls, [0, 1])
        self.assertEqual(len(feed.videos), 25)
        self.assertTrue(all(v.video_id.startswith("s0") for v in feed.videos[:10]))
        self.assertTrue(all(v.video_id.startswith("s1") for v in feed.videos[10:]))

    def test_duplicates_are_not_counted_twice(self):
        sources = youtube.home_category("gaming").sources
        same = videos("dup", 20)

        def fetch(source, proxy, count):
            return same if source is sources[0] else same + videos("new", 10)

        feed = youtube.fetch_top("gaming", None, fetch=fetch)
        ids = [v.video_id for v in feed.videos]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 25)

    def test_all_sources_fail_raises_friendly_error(self):
        fake = FakeSources("movies", {0: RuntimeError("down"), 1: youtube.YouTubeError("blocked")})
        with self.assertRaises(youtube.YouTubeError) as ctx:
            youtube.fetch_top("movies", None, fetch=fake)
        self.assertIn("None of the 2 sources", str(ctx.exception))

    def test_partial_results_when_every_source_is_short(self):
        fake = FakeSources("gaming", {0: 5, 1: 7})
        feed = youtube.fetch_top("gaming", None, fetch=fake)
        self.assertEqual(len(feed.videos), 12)

    def test_unknown_category_is_rejected(self):
        with self.assertRaises(youtube.InputError):
            youtube.fetch_top("../etc", None, fetch=lambda *a: [])


class EntryParsingTests(unittest.TestCase):
    def test_shorts_live_and_bad_ids_are_dropped(self):
        info = {"entries": [
            {"id": "aaaaaaaaaaa", "title": "ok", "duration": 100, "view_count": 5,
             "timestamp": 1700000000, "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa"},
            {"id": "bbbbbbbbbbb", "title": "short", "duration": 30,
             "url": "https://www.youtube.com/shorts/bbbbbbbbbbb"},
            {"id": "ccccccccccc", "title": "live", "duration": None, "live_status": "is_live"},
            {"id": "not-an-id", "title": "bad", "duration": 100},
            {"id": "aaaaaaaaaaa", "title": "dup", "duration": 100},
        ]}
        out = youtube._entries_to_results(info, videos_only=True)
        self.assertEqual([v.video_id for v in out], ["aaaaaaaaaaa"])
        self.assertEqual(out[0].view_count, 5)
        self.assertEqual(out[0].timestamp, 1700000000)


if __name__ == "__main__":
    unittest.main()
