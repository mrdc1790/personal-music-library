"""Preview recent releases already observed in saved Spotify placements."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import re
import sqlite3

import library
import track_metadata
from storage_paths import data_root


def precise_day(value):
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return value if parsed.isoformat() == value else None


def spotify_link(kind, identifier):
    if isinstance(identifier, str) and re.fullmatch(r"[A-Za-z0-9]{22}", identifier):
        return f"https://open.spotify.com/{kind}/{identifier}"
    return None


def followed_capture(db, account, capture):
    exists = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='artist_follow_captures'"
    ).fetchone()
    row = db.execute(
        "SELECT captured_at, raw_json FROM artist_follow_captures WHERE id=? AND account_id=? AND complete=1",
        (capture, account),
    ).fetchone() if exists else None
    if not row:
        raise ValueError("Choose a complete followed-artist capture for this catalog account.")
    at, raw = row
    return at, {item["spotify_id"] for item in json.loads(raw)["artists"]}


def report(db, sid, from_date, through, *, source_ids=(), follow_capture=None):
    if not precise_day(from_date) or not precise_day(through) or from_date > through:
        raise ValueError("Enter an inclusive ISO date range, with the earlier date first.")
    captured_at, status, account = db.execute(
        "SELECT created_at,status,account_id FROM snapshots WHERE id=?", (sid,),
    ).fetchone()
    source_filter = set(source_ids)
    sources = [source for source in library.sources(db, sid)
               if not source_filter or source["source"] in source_filter]
    if source_filter - {source["source"] for source in sources}:
        raise ValueError("At least one source is missing from the selected snapshot.")
    coverage = [dict(source=source["source"], exported=bool(source["exported"]),
                     observed_placements=source["occurrences"]) for source in sources]
    followed_at, followed_ids = followed_capture(db, account, follow_capture) if follow_capture is not None else (None, None)
    selection = json.dumps(sorted(source_filter)) if source_filter else None
    history = db.execute("""
        SELECT source, position, track_key, returned_id, is_local, missing, raw_json
        FROM items WHERE snapshot_id=? AND (? IS NULL OR source IN (SELECT value FROM json_each(?)))
        ORDER BY source,position
    """, (sid, selection, selection))
    exact_dates = defaultdict(set)
    releases = {}
    counts = Counter()
    for source, position, key, returned, local, missing, raw in history:
        counts["observed_placements"] += 1
        if local or missing:
            counts["local_or_missing"] += 1
            continue
        observed = track_metadata.observed(json.loads(raw))
        album, track = observed["album"], observed["track"]
        release = album.get("id")
        if not release:
            counts["missing_release_identity"] += 1
            continue
        day = precise_day(album.get("release_date"))
        if not day or album.get("release_date_precision") not in (None, "day"):
            counts["missing_or_imprecise_release_date"] += 1
            continue
        exact_dates[release].add(day)
        if not from_date <= day <= through:
            counts["outside_date_range"] += 1
            continue

        artists = {credit["id"] for credit in observed["artists"] if credit.get("id")}
        if followed_ids is not None and not artists & followed_ids:
            counts["no_followed_credit" if artists else "missing_artist_identity"] += 1
            continue
        item = releases.setdefault(release, dict(album_id=release, spotify_url=spotify_link("album", release),
                                                  title=album.get("name"),
                                                  release_date=day, album_type=album.get("album_type"), tracks={}))
        track_id = track.get("id") or returned
        row = item["tracks"].setdefault(track_id or key, dict(
            track_id=track_id, spotify_url=spotify_link("track", track_id),
            title=track.get("name"), artists=observed["artists"],
            disc=track.get("disc_number"), track_number=track.get("track_number"), placements=[],
        ))
        row["placements"].append(dict(source=source, position=position, stored_key=key))

    candidates, conflicts = [], []
    for album in releases.values():
        days = exact_dates[album["album_id"]]
        if len(days) > 1:
            conflicts.append(dict(album_id=album["album_id"], observed_days=sorted(days)))
            continue
        album["tracks"] = sorted(album["tracks"].values(), key=lambda track: (
            track["disc"] or 0, track["track_number"] or 0, track["track_id"] or "",
        ))
        candidates.append(album)
    candidates.sort(key=lambda item: (item["release_date"], item["album_id"]), reverse=True)
    counts["candidate_releases"] = len(candidates)
    counts["conflicting_release_dates"] = len(conflicts)
    return dict(
        format_version=1, snapshot=sid, snapshot_captured_at=captured_at, snapshot_status=status,
        date_range=dict(start=from_date, through=through, inclusive=True), sources=coverage,
        followed_capture=follow_capture, followed_captured_at=followed_at, counts=dict(counts),
        releases=candidates, conflicts=conflicts,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=data_root() / "catalog.sqlite")
    parser.add_argument("--snapshot", type=int)
    parser.add_argument("--source", action="append", default=[], help="Include an exact playlist ID or liked. Repeat for more.")
    parser.add_argument("--from-date", required=True)
    parser.add_argument("--through", required=True)
    parser.add_argument("--follow-capture", type=int, help="Restrict to track credits from this complete followed-artist capture")
    parser.add_argument("--output", type=Path, required=True, help="New private JSON report")
    args = parser.parse_args(argv)
    try:
        with closing(library.connect(args.db)) as db:
            db.execute("BEGIN")
            result = report(db, library.snapshot_id(db, args.snapshot), args.from_date, args.through,
                            source_ids=args.source, follow_capture=args.follow_capture)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Could not preview saved releases: {error}\n")
    print(f'Saved {result["counts"]["candidate_releases"]} release candidates from captured placements.')


if __name__ == "__main__":
    main()
