#!/usr/bin/env python3
"""Publish seasonal archives and an upcoming chart linked to TMDB via Fribb."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

ANILIST_URL = "https://graphql.anilist.co"
ARCHIVE_URL = "https://github.com/manami-project/anime-offline-database/releases/download/latest/anime-offline-database-minified.json"
MAPPING_URL = "https://raw.githubusercontent.com/Fribb/anime-lists/master/anime-list-mini.json"
TMDB_URL = "https://proxy.942695.xyz/tmdb"
USER_AGENT = "zhuiju-anilist-rankings/1.0"
SEASONS = ("winter", "spring", "summer", "fall")
ANILIST_LINK = re.compile(r"https://anilist\.co/anime/([1-9][0-9]*)/?")
HAN_CHARACTER = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U000323af]")
DATA_LICENSE = "ODbL-1.0"
MATCHED_BY = "Fribb/anime-lists"
Mapping = dict[int, set[tuple[str, int]]]


def request_json(url: str, payload: dict | None = None, *, timeout: int = 90, attempts: int = 4):
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, headers=headers)
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code not in {429, 500, 502, 503, 504} or attempt == attempts - 1:
                raise
            retry_after = error.headers.get("Retry-After", "")
            delay = 60 if error.code == 429 else 3 * 2**attempt
            time.sleep(int(retry_after) if retry_after.isdecimal() else delay)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            if attempt == attempts - 1:
                raise
            time.sleep(3 * 2**attempt)


def positive_int(value: object) -> int | None:
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    return value if type(value) is int and value > 0 else None


def build_mapping(rows: list[dict]) -> Mapping:
    mapping: Mapping = defaultdict(set)
    for row in rows:
        anilist_id = positive_int(row.get("anilist_id"))
        if anilist_id is None:
            continue
        tmdb = row.get("themoviedb_id") or {}
        tv_id = positive_int(tmdb.get("tv"))
        if tv_id is not None:
            mapping[anilist_id].add(("tv", tv_id))
        for value in tmdb.get("movie") or []:
            movie_id = positive_int(value)
            if movie_id is not None:
                mapping[anilist_id].add(("movie", movie_id))
    if not mapping:
        raise ValueError("Fribb returned no TMDB mappings")
    return mapping


def matched_item(anilist_id: int, title: str, anime_format: str | None, mapping: Mapping) -> dict | None:
    targets = mapping.get(anilist_id)
    if not targets or not title:
        return None
    preferred = "movie" if anime_format == "MOVIE" else "tv"
    kind, tmdb_id = min(targets, key=lambda target: (target[0] != preferred, target[1], target[0]))
    return {"anilistId": anilist_id, "tmdbId": tmdb_id, "mediaType": kind, "title": title}


def archive_charts(rows: list[dict], mapping: Mapping) -> dict[tuple[int, str], list[dict]]:
    charts: dict[tuple[int, str], dict[int, dict]] = defaultdict(dict)
    for anime in rows:
        season_info = anime.get("animeSeason") or {}
        year = positive_int(season_info.get("year"))
        season = str(season_info.get("season", "")).lower()
        if year is None or season not in SEASONS:
            continue
        for url in anime["sources"]:
            link = ANILIST_LINK.fullmatch(url)
            if not link:
                continue
            anilist_id = int(link[1])
            item = matched_item(anilist_id, anime["title"], anime.get("type"), mapping)
            if item is None:
                continue
            score = (anime.get("score") or {}).get("arithmeticGeometricMean")
            if score is not None:
                item["rating"] = round(score, 2)
            charts[(year, season)][anilist_id] = item
    if not charts:
        raise ValueError("The archive contains no seasonal AniList entries mapped to TMDB")
    return {
        season: sorted(items.values(), key=lambda item: (-item.get("rating", 0), item["anilistId"]))
        for season, items in charts.items()
    }


def date_string(parts: dict) -> str | None:
    try:
        return dt.date(parts.get("year"), parts.get("month"), parts.get("day")).isoformat()
    except (TypeError, ValueError):
        return None


def upcoming_items(year: int, season: str, only_unaired: bool, mapping: Mapping) -> list[dict]:
    status_filter = "status: NOT_YET_RELEASED" if only_unaired else "status_not: CANCELLED"
    query = """
      query UpcomingAnime($season: MediaSeason!, $year: Int!, $page: Int!) {
        Page(page: $page, perPage: 50) {
          pageInfo { hasNextPage }
          media(type: ANIME, season: $season, seasonYear: $year, STATUS_FILTER,
                isAdult: false, sort: [POPULARITY_DESC, ID]) {
            id
            format
            status
            title { userPreferred native }
            description(asHtml: false)
            startDate { year month day }
            popularity
          }
        }
      }
    """.replace("STATUS_FILTER", status_filter)
    items = []
    for page in count(1):
        root = request_json(ANILIST_URL, {
            "query": query,
            "variables": {"season": season.upper(), "year": year, "page": page},
        })
        if root.get("errors"):
            raise ValueError(f"AniList GraphQL errors: {root['errors']}")
        page_data = root["data"]["Page"]
        for anime in page_data["media"]:
            title = anime["title"].get("userPreferred") or anime["title"].get("native") or ""
            item = matched_item(anime["id"], title, anime.get("format"), mapping)
            if item is not None:
                items.append({
                    **item,
                    "status": anime["status"],
                    "description": re.sub(r"<[^>]+>", "", anime.get("description") or "").strip(),
                    "firstAirDate": date_string(anime.get("startDate") or {}),
                    "season": season,
                    "seasonYear": year,
                    "popularity": anime.get("popularity") or 0,
                })
        if not page_data["pageInfo"]["hasNextPage"]:
            return items
        time.sleep(2.1)


def tmdb_has_chinese_title(kind: str, tmdb_id: int) -> bool:
    details = request_json(
        f"{TMDB_URL}/{kind}/{tmdb_id}?language=zh-CN&append_to_response=translations",
        timeout=10,
        attempts=1,
    )
    title_field = "title" if kind == "movie" else "name"
    original_title = details.get(f"original_{title_field}") or ""
    if not details.get(title_field) and not original_title:
        raise ValueError(f"TMDB returned no titles for {kind}/{tmdb_id}")
    if details.get("original_language") == "zh" and HAN_CHARACTER.search(original_title):
        return True

    translations = (details.get("translations") or {}).get("translations") or []
    # TMDB can return a Japanese name when zh-CN has no translation. Check the
    # translation language, since Chinese and Japanese both use Han characters.
    return any(
        translation.get("iso_639_1") == "zh"
        and HAN_CHARACTER.search((translation.get("data") or {}).get(title_field) or "")
        for translation in translations
    )


def tmdb_is_adult(kind: str, tmdb_id: int) -> bool:
    details = request_json(
        f"{TMDB_URL}/{kind}/{tmdb_id}?language=en-US",
        timeout=10,
        attempts=4,
    )
    return details.get("adult") is True


def tmdb_key(item: dict) -> tuple[str, int]:
    return item["mediaType"], item["tmdbId"]


def add_tmdb_title_flags(items: list[dict], previous_items: list[dict]) -> None:
    previous = {
        tmdb_key(item): item["hasChineseTitle"]
        for item in previous_items
        if isinstance(item.get("hasChineseTitle"), bool)
    }

    def fetch(key: tuple[str, int]) -> bool:
        try:
            return tmdb_has_chinese_title(*key)
        except (OSError, ValueError, KeyError) as error:
            print(f"TMDB {key[0]}/{key[1]} title lookup failed: {error}", file=sys.stderr)
            return previous.get(key, False)

    keys = dict.fromkeys(map(tmdb_key, items))
    with ThreadPoolExecutor(max_workers=6) as executor:
        flags = dict(zip(keys, executor.map(fetch, keys)))
    for item in items:
        item["hasChineseTitle"] = flags[tmdb_key(item)]


def remove_adult_items(items: list[dict]) -> list[dict]:
    keys = dict.fromkeys(map(tmdb_key, items))
    with ThreadPoolExecutor(max_workers=6) as executor:
        adult_flags = dict(zip(keys, executor.map(lambda key: tmdb_is_adult(*key), keys)))
    return [item for item in items if not adult_flags[tmdb_key(item)]]


def build_upcoming(today: dt.date, mapping: Mapping, previous_items: list[dict] | None = None) -> tuple[list[dict], dict]:
    index = (today.month - 1) // 3
    season_windows = []
    for offset in range(5):
        absolute_index = index + offset
        season_windows.append((
            today.year + absolute_index // 4,
            SEASONS[absolute_index % 4],
            offset == 0,
        ))

    items = []
    for year, season, only_unaired in season_windows:
        items.extend(upcoming_items(year, season, only_unaired=only_unaired, mapping=mapping))

    add_tmdb_title_flags(items, previous_items or [])
    ordered = sorted(items, key=lambda item: (
        item["seasonYear"],
        SEASONS.index(item["season"]),
        not item["hasChineseTitle"],
        -item["popularity"],
        item["anilistId"],
    ))
    unique = {}
    for item in ordered:
        # Fribb may map separate AniList seasons to the same TMDB series.
        unique.setdefault(tmdb_key(item), item)
    return list(unique.values()), {
        "source": "AniList",
        "seasons": [f"{year}-{season}" for year, season, _ in season_windows],
        "currentSeason": f"{season_windows[0][0]}-{season_windows[0][1]}",
        "nextSeason": f"{season_windows[1][0]}-{season_windows[1][1]}",
    }


def write_chart(path: Path, items: list[dict], metadata: dict) -> None:
    payload = {
        **metadata,
        "matchedBy": MATCHED_BY,
        "license": DATA_LICENSE,
        "items": [{"rank": rank, **item} for rank, item in enumerate(items, start=1)],
    }
    if path.exists():
        previous = json.loads(path.read_text(encoding="utf-8"))
        previous.pop("updatedAt", None)
        if previous == payload:
            return
    payload["updatedAt"] = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--archive-only", action="store_true")
    mode.add_argument("--upcoming-only", action="store_true")
    parser.add_argument("--start-year", type=int, help="First archive year, default is earliest available")
    parser.add_argument("--end-year", type=int, help="Last archive year, default includes next year")
    parser.add_argument("--output-dir", type=Path, default=Path("data"))
    args = parser.parse_args()
    for year in (args.start_year, args.end_year):
        if year is not None and not 1 <= year <= 9999:
            parser.error("year must be between 1 and 9999")
    if args.upcoming_only and (args.start_year is not None or args.end_year is not None):
        parser.error("year bounds apply to the archive")

    today = dt.datetime.now(dt.timezone.utc).date()
    mapping = build_mapping(request_json(MAPPING_URL))
    if not args.upcoming_only:
        archive = request_json(ARCHIVE_URL)
        charts = archive_charts(archive["data"], mapping)
        start = args.start_year or min(year for year, _ in charts)
        end = args.end_year or max(today.year + 1, max(year for year, _ in charts))
        if start > end:
            parser.error("start year must be <= end year")
        total = 0
        for year in range(start, end + 1):
            for season in SEASONS:
                rows = charts.get((year, season), [])
                write_chart(args.output_dir / str(year) / f"{season}.json", rows, {
                    "year": year,
                    "season": season,
                    "source": "manami-project/anime-offline-database",
                    "rankedBy": "aggregate community score",
                })
                total += len(rows)
        print(f"Archive {start}–{end}: {(end - start + 1) * 4} seasons, {total} mapped entries")
    if not args.archive_only:
        path = args.output_dir / "anilist-upcoming.json"
        previous_items = json.loads(path.read_text(encoding="utf-8"))["items"] if path.exists() else []
        items, metadata = build_upcoming(today, mapping, previous_items)
        write_chart(path, items, metadata)
        safe_items = remove_adult_items(items)
        safe_path = args.output_dir / "anilist-upcoming-safe.json"
        write_chart(safe_path, safe_items, {**metadata, "adultFiltered": True})
        print(
            f"Upcoming {', '.join(metadata['seasons'])}: {len(items)} mapped entries, "
            f"{len(safe_items)} safe entries"
        )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(1) from error
