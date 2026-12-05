"""Preview a DJ crate by combining BPM, key, and genre from saved local tags."""

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
from xml.etree.ElementTree import ParseError
import re
import sqlite3

import local_inventory
import rekordbox_xml


CAMELOT_PITCHES = {
    "A": (8, 3, 10, 5, 0, 7, 2, 9, 4, 11, 6, 1),
    "B": (11, 6, 1, 8, 3, 10, 5, 0, 7, 2, 9, 4),
}
SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def camelot(value):
    value = value.strip().replace("♭", "b").replace("♯", "#")
    if re.fullmatch(r"(?:[1-9]|1[0-2])[AB]", value, re.I):
        return value.upper()
    name = re.fullmatch(r"([A-Ga-g])([#b]?)\s*(m|min|minor|maj|major)?", value, re.I)
    if not name:
        return None
    note, accidental, mode = name.groups()
    pitch = (SEMITONE[note.upper()] + {"#": 1, "b": -1, "": 0}[accidental.lower()]) % 12
    ring = "A" if mode and mode != "M" and mode.lower() in ("m", "min", "minor") else "B"
    return str(CAMELOT_PITCHES[ring].index(pitch) + 1) + ring


def compatible_keys(key):
    number, ring = int(key[:-1]), key[-1]
    return {key, f"{number}{'B' if ring == 'A' else 'A'}",
            f"{(number - 2) % 12 + 1}{ring}", f"{number % 12 + 1}{ring}"}


def positive_bpm(text):
    try:
        value = float(text.strip().replace(",", "."))
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def select_bpm(tagged_bpm, bpm_range, allow_fold):
    if tagged_bpm is None or bpm_range is None:
        return tagged_bpm
    factor_order = (1, 0.5, 2) if allow_fold else (1,)
    return next((tagged_bpm * factor for factor in factor_order
                 if bpm_range[0] <= tagged_bpm * factor <= bpm_range[1]), None)


def report(inventory, *, bpm_range=None, key=None, compatibility=False, genres=(),
           excluded_genres=(), fold_tempo=False):
    if not isinstance(inventory, dict) or inventory.get("version") != 1 or not isinstance(inventory.get("entries"), list):
        raise ValueError("Expected a version 1 local inventory report.")
    if compatibility and not key:
        raise ValueError("Compatible key filtering requires a starting key.")
    if fold_tempo and not bpm_range:
        raise ValueError("Half/double-tempo matching requires a BPM range.")
    if bpm_range and not (0 < bpm_range[0] <= bpm_range[1] < math.inf):
        raise ValueError("Enter a positive, finite BPM range with low before high.")
    target = camelot(key) if key else None
    if key and not target:
        raise ValueError("Use a musical key such as C# minor or a Camelot key such as 12A.")
    keys = compatible_keys(target) if compatibility else {target} if target else set()
    genre_filter = {genre.strip().casefold() for genre in genres if genre.strip()}
    genre_exclusions = {genre.strip().casefold() for genre in excluded_genres if genre.strip()}
    if genres and not genre_filter:
        raise ValueError("Enter at least one nonblank genre.")
    if excluded_genres and not genre_exclusions:
        raise ValueError("Enter at least one nonblank excluded genre.")

    source_kind = inventory.get("source_kind", "file_inventory")
    exported = source_kind == "rekordbox_xml"
    paths = {}
    for entry in inventory["entries"]:
        path = entry["path"]
        windows_path = PureWindowsPath(path)
        path_key = windows_path.as_posix().casefold() if windows_path.drive else os.path.normcase(path)
        paths.setdefault(path_key, []).append(entry)

    matches = []
    counts = Counter()
    tag_coverage = Counter({"bpm": 0, "key": 0, "genre": 0})
    for observations in paths.values():
        trusted = [entry for entry in observations
                   if entry["status"] == "complete" and (exported or entry.get("sha256"))]
        if not trusted:
            counts["unreadable_file"] += 1
            continue
        identities = {tuple(sorted(entry["tags"].items())) if exported else entry["sha256"] for entry in trusted}
        if len(identities) > 1:
            counts["conflicting_file_observations"] += 1
            continue
        entry = trusted[0]
        path = entry["path"]
        if not (PurePosixPath(path).is_absolute() or PureWindowsPath(path).is_absolute()) or any(c in path for c in "\r\n\0"):
            counts["unsupported_path"] += 1
            continue
        tags = entry.get("tags") or {}
        tagged_bpm = positive_bpm(tags.get("bpm", ""))
        chosen_bpm = select_bpm(tagged_bpm, bpm_range, fold_tempo)
        observed_key = camelot(tags.get("initial_key", ""))
        observed_genres = {genre.strip().casefold() for genre in re.split(r"[,;|]", tags.get("genre", "")) if genre.strip()}

        tag_coverage["bpm"] += tagged_bpm is not None
        tag_coverage["key"] += observed_key is not None
        tag_coverage["genre"] += bool(observed_genres)
        missing = []
        if bpm_range and tagged_bpm is None:
            missing.append("bpm")
        if keys and observed_key is None:
            missing.append("key")
        if (genre_filter or genre_exclusions) and not observed_genres:
            missing.append("genre")
        if missing:
            counts["missing_requested_tags"] += 1
            counts.update(f"missing_{field}" for field in missing)
            continue
        if genre_exclusions & observed_genres:
            counts["excluded_genre"] += 1
            continue
        if (bpm_range and chosen_bpm is None) or (keys and observed_key not in keys) \
                or (genre_filter and not genre_filter & observed_genres):
            counts["outside_filters"] += 1
            continue
        matches.append(dict(path=path, sha256=entry.get("sha256"), rekordbox_track_id=entry.get("track_id"), tags=tags,
                            camelot=observed_key, tagged_bpm=tagged_bpm, matched_bpm=chosen_bpm))
    matches.sort(key=lambda match: (match["matched_bpm"] is None, match["matched_bpm"] or 0, match["path"].casefold()))
    counts["matched"] = len(matches)
    return dict(
        format_version=1,
        source_kind=source_kind,
        rekordbox_export=inventory.get("export"),
        inventory_finished_at=inventory.get("finished_at"),
        inventory_status=inventory.get("status"),
        inventory_scan=inventory.get("scan_id"),
        filters=dict(bpm_range=bpm_range, camelot_keys=sorted(keys), genres=sorted(genre_filter),
                     excluded_genres=sorted(genre_exclusions),
                     allow_half_double_tempo=fold_tempo),
        distinct_paths=len(paths),
        counts=dict(counts),
        usable_tags=dict(tag_coverage),
        matches=matches,
        m3u_preview="\n".join(["#EXTM3U", *(row["path"] for row in matches), ""]),
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--inventory", type=Path, help="Existing local inventory JSON")
    source.add_argument("--inventory-db", type=Path, help="Existing local inventory SQLite")
    source.add_argument("--rekordbox-xml", type=Path, help="Exported rekordbox collection XML")
    parser.add_argument("--inventory-scan", type=int)
    parser.add_argument("--output", type=Path, required=True, help="New private JSON report")
    parser.add_argument("--bpm", metavar=("LOW", "HIGH"), type=float, nargs=2)
    parser.add_argument("--half-double", action="store_true", help="Also match half/double BPM")
    parser.add_argument("--key")
    parser.add_argument("--compatible", action="store_true", help="Also match adjacent and relative Camelot keys")
    parser.add_argument("--genre", action="append", default=[], help="Repeat to match any of several tag values")
    parser.add_argument("--exclude-genre", action="append", default=[],
                        help="Repeat to exclude any of several tag values")
    args = parser.parse_args(argv)
    if args.inventory_scan is not None and not args.inventory_db:
        parser.error("--inventory-scan requires --inventory-db")
    if not (args.bpm or args.key or args.genre or args.exclude_genre):
        parser.error("Choose at least one BPM, key, or genre filter.")
    try:
        if args.rekordbox_xml:
            inventory = rekordbox_xml.read_collection(args.rekordbox_xml)
        elif args.inventory:
            inventory = json.loads(args.inventory.read_text(encoding="utf-8-sig"))
        else:
            inventory = local_inventory.load_inventory(args.inventory_db, args.inventory_scan)
        result = report(inventory, bpm_range=args.bpm, key=args.key, compatibility=args.compatible,
                        genres=args.genre, excluded_genres=args.exclude_genre, fold_tempo=args.half_double)
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(result, output, ensure_ascii=False, indent=2)
            output.write("\n")
    except (OSError, KeyError, TypeError, ValueError, ParseError, sqlite3.Error) as exc:
        parser.exit(1, f"Could not preview DJ crate: {exc}\n")
    print(f'Saved {len(result["matches"])} matches from {result["distinct_paths"]} observed paths.')


if __name__ == "__main__":
    main()
