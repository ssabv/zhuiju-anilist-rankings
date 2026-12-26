import datetime as dt
import unittest
from collections import Counter
from unittest.mock import patch

from scripts import update_anilist


class UpcomingRankingTest(unittest.TestCase):
    def test_upcoming_items_drops_adult_rows_even_when_the_query_returns_one(self):
        response = {
            "data": {
                "Page": {
                    "pageInfo": {"hasNextPage": False},
                    "media": [
                        {
                            "id": 1,
                            "format": "TV",
                            "status": "NOT_YET_RELEASED",
                            "isAdult": True,
                            "title": {"userPreferred": "Adult title", "native": ""},
                            "startDate": {"year": 2027, "month": 1, "day": 1},
                            "popularity": 999,
                        },
                        {
                            "id": 2,
                            "format": "TV",
                            "status": "NOT_YET_RELEASED",
                            "isAdult": False,
                            "title": {"userPreferred": "Public title", "native": ""},
                            "startDate": {"year": 2027, "month": 1, "day": 2},
                            "popularity": 10,
                        },
                    ],
                },
            },
        }
        with patch.object(update_anilist, "request_json", return_value=response) as request:
            rows = update_anilist.upcoming_items(2027, "winter", False, {2: {("tv", 20)}})

        self.assertEqual([row["anilistId"] for row in rows], [2])
        query = request.call_args.args[1]["query"]
        self.assertIn("isAdult: false", query)

    def test_ranks_by_season_then_chinese_title_and_popularity(self):
        def item(anilist_id, tmdb_id, year, season, popularity, kind="tv"):
            return {
                "anilistId": anilist_id,
                "tmdbId": tmdb_id,
                "mediaType": kind,
                "title": f"AniList title {anilist_id}",
                "season": season,
                "seasonYear": year,
                "popularity": popularity,
            }

        windows = [
            [item(10, 100, 2026, "fall", 100)],
            [
                item(20, 200, 2027, "winter", 900),
                item(21, 201, 2027, "winter", 10),
                item(23, 203, 2027, "winter", 20),
                item(22, 202, 2027, "winter", 20, "movie"),
                item(24, 202, 2027, "winter", 50),
            ],
            [item(30, 100, 2027, "spring", 1000), item(31, 301, 2027, "spring", 1000)],
            [item(40, 401, 2027, "summer", 750)],
            [item(50, 501, 2027, "fall", 800)],
        ]
        chinese_keys = {("tv", 201), ("movie", 202), ("tv", 203), ("tv", 301)}
        with (
            patch.object(update_anilist, "upcoming_items", side_effect=windows) as upcoming,
            patch.object(update_anilist, "tmdb_has_chinese_title", side_effect=lambda *key: key in chinese_keys) as lookup,
        ):
            items, metadata = update_anilist.build_upcoming(dt.date(2026, 12, 26), {})

        self.assertEqual(metadata["seasons"], ["2026-fall", "2027-winter", "2027-spring", "2027-summer", "2027-fall"])
        self.assertEqual([call.kwargs["only_unaired"] for call in upcoming.call_args_list], [True, False, False, False, False])
        self.assertEqual([item["anilistId"] for item in items], [10, 22, 23, 21, 20, 24, 31, 40, 50])
        self.assertEqual(Counter(call.args for call in lookup.call_args_list)[("tv", 100)], 1)
        for entry in items:
            self.assertEqual(entry["title"], f'AniList title {entry["anilistId"]}')
            self.assertNotIn("tmdbTitle", entry)

    def test_detects_localized_chinese_titles_and_skips_japanese_fallback(self):
        japanese = {
            "name": "呪術廻戦",
            "original_name": "呪術廻戦",
            "original_language": "ja",
            "translations": {"translations": [
                {"iso_639_1": "ja", "data": {"name": "呪術廻戦"}},
                {"iso_639_1": "zh", "data": {"name": ""}},
            ]},
        }
        movie = {
            "title": "A Movie",
            "original_title": "A Movie",
            "original_language": "ja",
            "translations": {"translations": [{"iso_639_1": "zh", "data": {"title": "電影譯名"}}]},
        }
        original_chinese = {"name": "番剧", "original_name": "番剧", "original_language": "zh"}
        with patch.object(update_anilist, "request_json", side_effect=[japanese, movie, original_chinese]):
            self.assertFalse(update_anilist.tmdb_has_chinese_title("tv", 1))
            self.assertTrue(update_anilist.tmdb_has_chinese_title("movie", 2))
            self.assertTrue(update_anilist.tmdb_has_chinese_title("tv", 3))

    def test_failed_lookup_uses_previously_published_flag(self):
        items = [{"mediaType": "tv", "tmdbId": 1}, {"mediaType": "tv", "tmdbId": 2}]
        previous = [{"mediaType": "tv", "tmdbId": 1, "hasChineseTitle": True}]
        with (
            patch.object(update_anilist, "tmdb_has_chinese_title", side_effect=OSError("relay unavailable")),
            patch("sys.stderr"),
        ):
            update_anilist.add_tmdb_title_flags(items, previous)

        self.assertEqual([item["hasChineseTitle"] for item in items], [True, False])


if __name__ == "__main__":
    unittest.main()
