"""Offline music catalog: import audit snapshots, query memberships, export and back up.

This module has no network or Spotify mutation code. It stores observed identities;
matching a URI is not a claim that two releases represent the same recording.
"""
import argparse
from storage_paths import data_root
from collections import Counter, defaultdict
from contextlib import closing
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import zipfile

import artist_history
import availability
import checkpoint_export
import logical_playlists
import migrator_handoff
import migrator_outcome
import playlist_capacity
import recording_review
import song_stats
import track_metadata
import stream_counts

SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS snapshots (
 id INTEGER PRIMARY KEY, sha256 TEXT UNIQUE NOT NULL, label TEXT NOT NULL,
 account_id TEXT NOT NULL, created_at TEXT, status TEXT NOT NULL, raw_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS playlists (
 snapshot_id INTEGER NOT NULL REFERENCES snapshots(id), source TEXT NOT NULL,
 name TEXT NOT NULL, exported INTEGER NOT NULL, metadata_json TEXT NOT NULL,
 PRIMARY KEY(snapshot_id,source));
CREATE TABLE IF NOT EXISTS items (
 snapshot_id INTEGER NOT NULL, source TEXT NOT NULL, position INTEGER NOT NULL,
 track_key TEXT NOT NULL, identity_basis TEXT NOT NULL, title TEXT, artists TEXT,
 returned_uri TEXT, returned_id TEXT, original_id TEXT, is_local INTEGER NOT NULL,
 missing INTEGER NOT NULL, playable INTEGER, album TEXT, duration_ms INTEGER,
 isrc TEXT, added_at TEXT, raw_json TEXT NOT NULL,
 PRIMARY KEY(snapshot_id,source,position),
 FOREIGN KEY(snapshot_id,source) REFERENCES playlists(snapshot_id,source));
CREATE INDEX IF NOT EXISTS item_lookup ON items(snapshot_id,track_key);
CREATE TABLE IF NOT EXISTS song_ratings (
 track_key TEXT PRIMARY KEY, rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5));
CREATE VIEW IF NOT EXISTS membership AS
 SELECT snapshot_id,track_key,source,COUNT(*) AS occurrence_count
 FROM items WHERE missing=0 GROUP BY snapshot_id,track_key,source;
""" + logical_playlists.SCHEMA + artist_history.SCHEMA + recording_review.SCHEMA + migrator_outcome.SCHEMA


def connect(path, write=False):
    path = Path(path).resolve()
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
    else:
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    if write:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables and "catalog_meta" not in tables:
            db.close()
            raise ValueError("Use a new catalog filename; this is another database (possibly the per-scan audit DB).")
        db.executescript(SCHEMA)
        db.execute("INSERT OR IGNORE INTO catalog_meta VALUES ('schema_version','1')")
        db.commit()
    version = db.execute("SELECT value FROM catalog_meta WHERE key='schema_version'").fetchone()
    if not version or version[0] != "1":
        db.close()
        raise ValueError("Unsupported catalog schema.")
    return db


def identity(row, snapshot_hash):
    if row.get("missing"):
        return f"unknown:{snapshot_hash}:{row['source']}:{row['position']}", "unidentified"
    if row.get("is_local"):
        uri = row.get("returned_uri")
        if uri:
            return uri, "local_metadata_reference"
        return f"unknown:{snapshot_hash}:{row['source']}:{row['position']}", "unidentified"
    if row.get("original_id"):
        return "spotify:track:" + row["original_id"], "original_id_evidence"
    if row.get("returned_uri"):
        return row["returned_uri"], "returned_uri_only"
    if row.get("returned_id"):
        return "spotify:track:" + row["returned_id"], "returned_id_only"
    return f"unknown:{snapshot_hash}:{row['source']}:{row['position']}", "unidentified"


def import_snapshot(db, snapshot, label):
    if not isinstance(snapshot.get("occurrences"), list):
        raise ValueError("Expected an audit snapshot with account_id and occurrences.")
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True)
    checksum = hashlib.sha256(raw.encode()).hexdigest()
    return insert_snapshot(db, snapshot, label, raw, checksum, iter(snapshot["occurrences"]))


def import_checkpoint(db, run_database, label):
    with checkpoint_export.open_snapshot(run_database) as (header, rows):
        checksum = checkpoint_export.checksum(header, rows)
        # Items retain their original row JSON. Store only the snapshot envelope here.
        envelope = json.dumps(header, ensure_ascii=False, sort_keys=True)
        return insert_snapshot(db, header, label, envelope, checksum, rows())


def insert_snapshot(db, snapshot, label, raw, checksum, rows):
    with db:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT id FROM snapshots WHERE sha256=?", (checksum,)).fetchone()
        if previous:
            return previous[0]
        account = snapshot.get("account_id")
        if not account:
            raise ValueError("Expected an audit snapshot with account_id and occurrences.")
        accounts = {r[0] for r in db.execute("SELECT DISTINCT account_id FROM snapshots")}
        if accounts and accounts != {account}:
            raise ValueError("Use a separate catalog for a different account (including synthetic examples).")
        sid = db.execute("INSERT INTO snapshots(sha256,label,account_id,created_at,status,raw_json) VALUES (?,?,?,?,?,?)",
            (checksum, label, account, snapshot.get("created_at"), snapshot.get("status", "unknown"), raw)).lastrowid
        # New audits explicitly report source coverage; older partial scans reached likes first.
        legacy_liked_complete = snapshot.get("status", "") == "partial" or snapshot.get("status", "").startswith("completed")
        liked_complete = snapshot.get("liked_exported", legacy_liked_complete)
        sources = {"liked": ("Liked Songs", int(liked_complete), {})}
        for p in snapshot.get("playlists", []):
            meta = p["metadata"]
            source = meta["id"]
            if source in sources:
                raise ValueError("Duplicate source in snapshot.")
            sources[source] = (meta.get("name", source), int(bool(p.get("exported"))), meta)
        for source, (name, exported, meta) in sources.items():
            db.execute("INSERT INTO playlists VALUES (?,?,?,?,?)", (sid, source, name, exported, json.dumps(meta)))
        for row in rows:
            source, pos = row["source"], row["position"]
            if source not in sources:
                raise ValueError("Occurrence refers to a playlist absent from snapshot metadata.")
            if type(pos) is not int or pos < 0:
                raise ValueError("Positions must be nonnegative integers.")
            key, basis = identity(row, checksum)
            entry = row.get("raw") or {}
            track = (entry.get("item") if "item" in entry else entry.get("track")) or {}
            album = (track.get("album") or {}).get("name")
            db.execute("INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                sid, source, pos, key, basis, row.get("title"), json.dumps(row.get("artists") or [], ensure_ascii=False),
                row.get("returned_uri"), row.get("returned_id"), row.get("original_id"),
                int(bool(row.get("is_local"))), int(bool(row.get("missing"))), row.get("is_playable"),
                album, row.get("duration_ms"), row.get("isrc"), row.get("added_at"), json.dumps(row, ensure_ascii=False)))
        gap = db.execute("""
            SELECT source FROM items WHERE snapshot_id=? GROUP BY source
            HAVING MIN(position) != 0 OR MAX(position) != COUNT(*) - 1 LIMIT 1
        """, (sid,)).fetchone()
        if gap:
            raise ValueError(f"Non-contiguous positions in {gap[0]}; import rolled back.")
    return sid


def snapshot_id(db, sid=None):
    if sid is None:
        row = db.execute("SELECT MAX(id) FROM snapshots").fetchone()
        sid = row[0]
    if not sid or not db.execute("SELECT 1 FROM snapshots WHERE id=?", (sid,)).fetchone():
        raise ValueError("Snapshot not found; import a snapshot first.")
    return sid


def sources(db, sid):
    return [dict(r) for r in db.execute("SELECT p.source,p.name,p.exported,COUNT(i.position) AS occurrences "
        "FROM playlists p LEFT JOIN items i USING(snapshot_id,source) WHERE p.snapshot_id=? "
        "GROUP BY p.source,p.name,p.exported ORDER BY p.source", (sid,))]


def rows(db, sid):
    return [dict(r) for r in db.execute("SELECT * FROM items WHERE snapshot_id=? ORDER BY source,position", (sid,))]


def song_ratings(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='song_ratings'").fetchone():
        return {}
    return dict(db.execute("SELECT track_key,rating FROM song_ratings"))


def import_ratings(db, document):
    if (not isinstance(document, dict) or document.get("format") != "personal-music-library-ratings-1"
            or not isinstance(document.get("account"), str)
            or not isinstance(document.get("changes"), list) or not document["changes"]):
        raise ValueError("Expected a downloaded catalog rating changes file.")
    keys = set()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if {r[0] for r in db.execute("SELECT DISTINCT account_id FROM snapshots")} != {document.get("account")}:
            raise ValueError("Rating changes belong to a different catalog account.")
        ratings = song_ratings(db)
        updated = 0
        for change in document["changes"]:
            if not isinstance(change, dict) or set(change) != {"track_key", "before", "rating"}:
                raise ValueError("Invalid rating change.")
            key, before, rating = change["track_key"], change["before"], change["rating"]
            if not isinstance(key, str) or key in keys or any(
                    value is not None and (type(value) is not int or not 1 <= value <= 5)
                    for value in (before, rating)):
                raise ValueError("Invalid or duplicate rating change.")
            keys.add(key)
            if not db.execute("SELECT 1 FROM items WHERE snapshot_id IN (SELECT id FROM snapshots) "
                              "AND track_key=? AND identity_basis!='unidentified' LIMIT 1", (key,)).fetchone():
                raise ValueError("A rating refers to an unobserved or unidentified track.")
            current = ratings.get(key)
            if current == rating:
                continue
            if current != before:
                raise ValueError("A saved rating changed since this view was generated. Reload the catalog and retry.")
            if rating is None:
                db.execute("DELETE FROM song_ratings WHERE track_key=?", (key,))
            else:
                db.execute("INSERT INTO song_ratings VALUES (?,?) "
                           "ON CONFLICT(track_key) DO UPDATE SET rating=excluded.rating", (key, rating))
            updated += 1
    return dict(updated_ratings=updated)


def lookup_identity(db, sid, key):
    # Keep the exact lookup on the identity index even when source order is requested.
    return [dict(row) for row in db.execute(
        "SELECT i.*,p.name AS playlist_name FROM items i INDEXED BY item_lookup "
        "JOIN playlists p USING(snapshot_id,source) "
        "WHERE i.snapshot_id=? AND i.track_key=? AND i.identity_basis!='unidentified' "
        "ORDER BY i.source,i.position", (sid, key))]


def lookup(db, sid, term):
    term = term.casefold()
    candidates = db.execute("SELECT i.*,p.name AS playlist_name FROM items i JOIN playlists p USING(snapshot_id,source) "
                            "WHERE i.snapshot_id=? ORDER BY i.source,i.position", (sid,))
    return [dict(r) for r in candidates if term in " ".join(str(r[k] or "") for k in
            ("track_key", "title", "artists", "returned_id", "original_id")).casefold()]


def query_sources(db, sid, selected):
    if len(selected) < 2 or len(set(selected)) != len(selected):
        raise ValueError("Provide at least two distinct playlist/source IDs.")
    coverage = dict(db.execute("SELECT source,exported FROM playlists WHERE snapshot_id=?", (sid,)))
    groups = {}
    if any(source.startswith('collection:') for source in selected):
        account = db.execute("SELECT account_id FROM snapshots WHERE id=?", (sid,)).fetchone()[0]
        groups = logical_playlists.definitions(db, account)
    members = {}
    for source in selected:
        if source.startswith('collection:'):
            group = groups.get(source.removeprefix('collection:'))
            if group is None:
                raise ValueError('A requested collection does not exist. Use collections to list collection IDs.')
            members[source] = group['members']
        else:
            members[source] = [source]
    if any(not coverage.get(playlist) for group in members.values() for playlist in group):
        raise ValueError("A requested playlist was not exported or does not exist. Use playlists to inspect coverage.")
    return members


def set_query(db, sid, operation, selected):
    members = query_sources(db, sid, selected)
    selections = defaultdict(list)
    for source, group in members.items():
        for playlist in group:
            selections[playlist].append(source)
    sets, details = {source: set() for source in selected}, {}
    for playlist in sorted(selections):
        for key, title, artists in db.execute(
                "SELECT track_key,title,artists FROM items WHERE snapshot_id=? AND source=? "
                "AND identity_basis!='unidentified' ORDER BY position", (sid, playlist)):
            for source in selections[playlist]:
                sets[source].add(key)
            details.setdefault(key, (title, artists))
    first, *rest = [sets[s] for s in selected]
    if operation == "union":
        result = first.union(*rest)
    elif operation == "intersection":
        result = first.intersection(*rest)
    elif operation == "difference":
        result = first.difference(*rest)
    else:
        raise ValueError("Unknown set operation.")
    return [dict(track_key=key, title=details[key][0], artists=details[key][1],
                 source_count=sum(key in values for values in sets.values())) for key in sorted(result)]


def compare(db, before, after):
    result = []
    left, right = ({row["source"]: row for row in db.execute(
        "SELECT source,name,exported FROM playlists WHERE snapshot_id=?", (sid,))} for sid in (before, after))
    for source in sorted(set(left) | set(right)):
        if source not in left or source not in right or not left[source]["exported"] or not right[source]["exported"]:
            result.append(dict(source=source, status="coverage_changed_or_unknown", note="Not evidence of song deletion."))
            continue
        old, new = ([row[0] for row in db.execute(
            "SELECT CASE WHEN identity_basis='unidentified' THEN NULL ELSE track_key END "
            "FROM items WHERE snapshot_id=? AND source=? ORDER BY position", (sid, source))]
            for sid in (before, after))
        if None in old or None in new:
            result.append(dict(source=source, status="unidentified_items", note="Exact identity comparison unavailable."))
            continue
        old_counts, new_counts = Counter(old), Counter(new)
        removed = old_counts - new_counts
        result.append(dict(source=source, status="changed" if old != new or left[source]["name"] != right[source]["name"] else "unchanged",
            added_occurrences=dict(new_counts - old_counts), removed_occurrences=dict(removed),
            remaining_occurrences_for_removed_keys={key: new_counts[key] for key in removed},
            sequence_changed=old != new, name_before=left[source]["name"], name_after=right[source]["name"]))
    return result


def csv_value(value):
    value = "" if value is None else str(value)
    # Spreadsheet-facing exports; exact originals remain in SQLite/raw JSON.
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def write_csv(path, columns, records):
    with Path(path).open("x", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows({key: csv_value(row.get(key)) for key in columns} for row in records)


def artist_summary(items):
    grouped = {}
    for row in items:
        original = json.loads(row["raw_json"])
        names, ids = original.get("artists") or [], original.get("artist_ids") or []
        seen = set()
        for index, name in enumerate(names):
            artist_id = ids[index] if index < len(ids) else None
            # Never merge text-only local artists into Spotify artists with the same name.
            key = "spotify:artist:" + artist_id if artist_id else "unmatched-name:" + str(name)
            if key in seen:
                continue
            seen.add(key)
            pair = (key, row["source"])
            value = grouped.setdefault(pair, dict(artist_key=key, artist_name=name, source=row["source"],
                placements_all_credits=0, placements_primary=0, tracks=set()))
            value["placements_all_credits"] += 1
            value["placements_primary"] += index == 0
            value["tracks"].add(row["track_key"])
    return [dict(artist_key=v["artist_key"], artist_name=v["artist_name"], source=v["source"],
        placements_all_credits=v["placements_all_credits"], placements_primary=v["placements_primary"],
        distinct_observed_tracks=len(v["tracks"])) for _, v in sorted(grouped.items())]


def export(db, sid, destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    items, playlists = rows(db, sid), sources(db, sid)
    by_source = defaultdict(list)
    for row in items:
        by_source[row["source"]].append(row)
        raw = json.loads(row["raw_json"])
        entry = raw.get("raw") or {}
        track = (entry.get("item") if "item" in entry else entry.get("track")) or {}
        album = track.get("album") or {}
        row.update(explicit=raw.get("explicit"), artist_ids=json.dumps(raw.get("artist_ids") or []),
                   album_id=album.get("id"), release_date=album.get("release_date"), added_by=json.dumps(raw.get("added_by")))
    write_csv(destination / "playlists.csv", ["source", "name", "exported", "occurrences"], playlists)
    columns = ["source", "position", "track_key", "identity_basis", "title", "artists", "album", "duration_ms",
               "isrc", "is_local", "missing", "playable", "added_at", "returned_uri", "returned_id", "original_id",
               "artist_ids", "album_id", "release_date", "explicit", "added_by"]
    write_csv(destination / "playlist_items.csv", columns, items)
    names = {p["source"]: p["name"] for p in playlists}
    grouped = defaultdict(list)
    for row in items:
        grouped[row["track_key"]].append(row)
    tracks, memberships = [], []
    for key, occurrences in sorted(grouped.items()):
        source_counts = Counter(r["source"] for r in occurrences)
        tracks.append(dict(occurrences[0], source_count=len(source_counts), occurrence_count=len(occurrences),
                           playlist_names=json.dumps([names[s] for s in sorted(source_counts)], ensure_ascii=False)))
        for source, count in sorted(source_counts.items()):
            memberships.append(dict(track_key=key, source=source, playlist_name=names[source], occurrence_count=count))
    write_csv(destination / "tracks.csv", ["track_key", "title", "artists", "album", "isrc", "identity_basis"], tracks)
    write_csv(destination / "songs_with_playlists.csv", ["track_key", "title", "artists", "source_count", "occurrence_count", "playlist_names"], tracks)
    write_csv(destination / "song_playlist_membership.csv", ["track_key", "source", "playlist_name", "occurrence_count"], memberships)
    write_csv(destination / "artist_playlist_summary.csv", ["artist_key", "artist_name", "source",
        "placements_all_credits", "placements_primary", "distinct_observed_tracks"], artist_summary(items))
    write_csv(destination / "duplicate_occurrences.csv", ["track_key", "source", "playlist_name", "occurrence_count"],
              [r for r in memberships if r["occurrence_count"] > 1 and not r["track_key"].startswith("unknown:")])
    per_playlist = destination / "playlists"
    per_playlist.mkdir()
    file_map = []
    for p in playlists:
        filename = hashlib.sha256(p["source"].encode()).hexdigest()[:20] + ".csv"
        write_csv(per_playlist / filename, columns, by_source[p["source"]])
        file_map.append(dict(source=p["source"], name=p["name"], file="playlists/" + filename, exported=p["exported"]))
    metadata = dict(db.execute("SELECT id,label,account_id,created_at,status,sha256 FROM snapshots WHERE id=?", (sid,)).fetchone())
    (destination / "manifest.json").write_text(json.dumps(dict(snapshot=metadata, playlist_files=file_map,
        notes=["Observed identity only, not canonical recordings.", "Positions are zero-based; duplicates retained.",
               "Dangerous CSV formula prefixes are escaped with an apostrophe; SQLite preserves exact text.",
               "An unexported playlist is unknown, not empty."]), indent=2), encoding="utf-8")


def backup(db, destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "catalog.sqlite"
        with closing(sqlite3.connect(copy)) as target:
            db.backup(target)
            if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Backup integrity check failed.")
        content = copy.read_bytes()
        manifest = dict(format=1, created_at=datetime.now(timezone.utc).isoformat(),
                        sha256=hashlib.sha256(content).hexdigest(),
                        includes="Catalog, raw snapshots, ratings, local reviews, collections, artist history, stream evidence, and repair outcomes")
        with zipfile.ZipFile(destination, "x", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("catalog.sqlite", content)
            archive.writestr("manifest.json", json.dumps(manifest, indent=2))


def restore(archive_path, destination):
    destination = Path(destination)
    if destination.exists():
        raise ValueError("Restore destination already exists; choose a new filename.")
    with zipfile.ZipFile(archive_path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        content = archive.read("catalog.sqlite")
    if manifest.get("format") != 1 or hashlib.sha256(content).hexdigest() != manifest.get("sha256"):
        raise ValueError("Backup checksum or format is invalid.")
    with tempfile.TemporaryDirectory() as folder:
        check = Path(folder) / "check.sqlite"
        check.write_bytes(content)
        with closing(connect(check)) as db:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Restored database integrity check failed.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as stream:
        stream.write(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=data_root() / "catalog.sqlite")
    sub = parser.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import", help="Add an audit snapshot without replacing history")
    imp.add_argument("snapshot", type=Path)
    imp.add_argument("--label", default="Imported audit")
    checkpoint = sub.add_parser("export-checkpoint", help="Export saved audit evidence without resuming Spotify")
    checkpoint.add_argument("run", type=Path, help="Folder containing the resumable audit's library.sqlite")
    checkpoint.add_argument("output", type=Path, help="New private snapshot JSON file")
    checkpoint_import = sub.add_parser("import-checkpoint", help="Stream a saved audit checkpoint into the local catalog")
    checkpoint_import.add_argument("run", type=Path, help="Folder containing the resumable audit's library.sqlite")
    checkpoint_import.add_argument("--label", default="Saved audit checkpoint")
    handoff = sub.add_parser("export-migrator", help="Export private historical evidence for a track pair")
    handoff.add_argument("source_id", help="22-character source Spotify track ID")
    handoff.add_argument("destination_id", help="22-character destination Spotify track ID")
    handoff.add_argument("--snapshot", type=int, required=True, help="Previously imported catalog snapshot")
    handoff.add_argument("--playlist", action="append", default=[], metavar="PLAYLIST_ID",
                         help="Export only this playlist; repeat to select more. Excludes Liked Songs.")
    handoff.add_argument("--output", type=Path, required=True, help="New private discovery JSON file")
    sub.add_parser("import-migrator-outcome", help="Archive a downloaded browser repair outcome").add_argument("input", type=Path)
    outcomes = sub.add_parser("migrator-outcomes", help="List saved browser repair outcomes")
    outcomes.add_argument("--id", help="Show full private evidence for one repair")
    capacity = sub.add_parser("capacity", help="Save historical playlist capacity estimates")
    capacity.add_argument("--snapshot", type=int)
    capacity.add_argument("--before", type=int, help="Older snapshot to compare")
    capacity.add_argument("--output", type=Path, required=True, help="New private JSON report")
    unavailable = sub.add_parser("availability", help="Report unavailable Spotify tracks and recovery leads")
    unavailable.add_argument("--snapshot", type=int, help="Use this capture instead of the latest one")
    unavailable.add_argument("--inventory", type=Path, help="Existing local_inventory.py JSON report")
    unavailable.add_argument("--output", type=Path, help="New private HTML report")
    metadata = sub.add_parser("metadata", help="Count or export track, artist, and release observations")
    metadata.add_argument("--snapshot", type=int)
    metadata.add_argument("--output", type=Path, help="New private JSON file with per-placement metadata")
    follows = sub.add_parser("artist-follow-history", help="Compare saved follows and join catalog placement evidence")
    follows.add_argument("--snapshot", type=int)
    follows.add_argument("--term", default="", help="Filter by artist name or exact Spotify artist ID")
    follows.add_argument("--output", type=Path, help="Save a private JSON report to a new file")
    follow_import = sub.add_parser("import-followed-artists", help="Import a version 1 followed-artist JSON capture")
    follow_import.add_argument("input", type=Path)
    follow_import.add_argument("--account", required=True, help="Catalog account that supplied the export")
    follow_import.add_argument("--coverage", required=True, choices=("complete", "partial"))
    review = sub.add_parser("review-recording", help="Save a pairwise recording review in the local catalog")
    review.add_argument("first_key")
    review.add_argument("second_key")
    review.add_argument("--decision", required=True, choices=recording_review.DECISIONS)
    review.add_argument("--reason", required=True)
    reviews = sub.add_parser("recording-reviews", help="List reviewed recording pairs")
    reviews.add_argument("--key", help="Choose one exact observed track identity")
    reviews.add_argument("--history", action="store_true", help="Include superseded and cleared decisions")
    sub.add_parser("snapshots")
    save_collection = sub.add_parser("save-collection", help="Save ordered members of a local playlist collection")
    save_collection.add_argument("collection_id")
    save_collection.add_argument("name")
    save_collection.add_argument("playlists", nargs="+")
    save_collection.add_argument("--active", help="Member playlist ID receiving new additions")
    collections = sub.add_parser("collections", help="Show saved playlist groups and their snapshot coverage")
    collections.add_argument("--snapshot", type=int)
    for command in ("playlists", "find", "query", "export", "song-stats"):
        p = sub.add_parser(command)
        p.add_argument("--snapshot", type=int)
        if command == "find":
            p.add_argument("term")
            p.add_argument("--exact-key", action="store_true", help="Look up the full observed identity with the catalog index")
        elif command == "query":
            p.add_argument("operation", choices=["union", "intersection", "difference"])
            p.add_argument("sources", nargs="+")
        elif command == "export":
            p.add_argument("output", type=Path)
        elif command == "song-stats":
            p.add_argument("--hierarchy", type=Path, default=data_root() / "hierarchy.sqlite")
            p.add_argument("--folder-depth", type=int, default=1)
            p.add_argument("--term", default="", help="Filter by song, artist, or exact track key")
            p.add_argument("--sort", choices=song_stats.SORT_FIELDS, default="playlist")
            p.add_argument("--limit", type=int, default=50)
            p.add_argument("--output", type=Path, help="Save a private JSON report to a new file")
    stream_imports = {
        "import-spotify-history": (stream_counts.import_spotify_history, "Import a Spotify Extended Streaming History ZIP"),
        "import-personal-plays": (stream_counts.import_personal_plays, "Import a reviewed non-Spotify personal plays CSV"),
        "import-worldwide-streams": (stream_counts.import_worldwide_streams, "Import dated, worldwide all-time stream totals from CSV"),
    }
    for command, (_, help_text) in stream_imports.items():
        sub.add_parser(command, help=help_text).add_argument("input", type=Path)
    sub.add_parser("import-ratings", help="Apply changes downloaded from the catalog view").add_argument("input", type=Path)
    diff = sub.add_parser("compare")
    diff.add_argument("before", type=int)
    diff.add_argument("after", type=int)
    back = sub.add_parser("backup")
    back.add_argument("output", type=Path)
    recover = sub.add_parser("restore")
    recover.add_argument("archive", type=Path)
    recover.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "export-checkpoint":
            result = checkpoint_export.snapshot(args.run / "library.sqlite")
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(result, stream, ensure_ascii=False)
            print("Offline checkpoint exported.")
            return 0
        if args.command == "restore":
            restore(args.archive, args.output)
            print("Restored catalog to", args.output)
            return 0
        catalog_edits = ("import-ratings", "save-collection", "import-followed-artists", "review-recording",
                         "import-migrator-outcome")
        if args.command in catalog_edits and not args.db.is_file():
            raise ValueError("Import an audit snapshot before editing the catalog.")
        write = args.command in ("import", "import-checkpoint") or args.command in catalog_edits or args.command in stream_imports
        with closing(connect(args.db, write=write)) as db:
            if args.command == "import":
                result = dict(snapshot_id=import_snapshot(db, json.loads(args.snapshot.read_text(encoding="utf-8-sig")), args.label))
            elif args.command == "import-checkpoint":
                result = dict(snapshot_id=import_checkpoint(db, args.run / "library.sqlite", args.label))
            elif args.command == "import-ratings":
                result = import_ratings(db, json.loads(args.input.read_text(encoding="utf-8-sig")))
            elif args.command == "import-migrator-outcome":
                result = migrator_outcome.record(db, json.loads(args.input.read_text(encoding="utf-8-sig")))
            elif args.command == "migrator-outcomes":
                result = migrator_outcome.history(db, args.id)
            elif args.command == "import-followed-artists":
                result = artist_history.import_capture(db, json.loads(args.input.read_text(encoding="utf-8-sig")),
                                                       args.account, args.coverage == "complete")
            elif args.command == "review-recording":
                result = recording_review.save(db, args.first_key, args.second_key, args.decision, args.reason)
            elif args.command == "recording-reviews":
                result = recording_review.reviews(db, args.key, args.history)
            elif args.command == "save-collection":
                result = logical_playlists.save(db, args.collection_id, args.name, args.playlists, args.active)
            elif args.command in stream_imports:
                importer, _ = stream_imports[args.command]
                result = importer(db, args.input)
            elif args.command == "snapshots":
                result = [dict(r) for r in db.execute("SELECT id,label,created_at,status FROM snapshots ORDER BY id")]
            elif args.command == "compare":
                result = compare(db, snapshot_id(db, args.before), snapshot_id(db, args.after))
            elif args.command == "backup":
                backup(db, args.output)
                result = dict(backup=str(args.output), uploaded=False)
            else:
                if args.command in ("song-stats", "capacity", "availability", "metadata", "collections", "query", "export-migrator",
                                    "artist-follow-history"):
                    db.execute("BEGIN")
                sid = snapshot_id(db, args.snapshot)
                if args.command == "playlists":
                    result = sources(db, sid)
                elif args.command == "export-migrator":
                    document = migrator_handoff.export(
                        db, sid, args.source_id, args.destination_id, playlist_ids=args.playlist,
                    )
                    with args.output.open("x", encoding="utf-8") as stream:
                        json.dump(document, stream, ensure_ascii=False, separators=(",", ":"))
                    result = dict(report=str(args.output.resolve()), snapshot=sid, sources=len(document["sources"]))
                elif args.command == "collections":
                    account = db.execute("SELECT account_id FROM snapshots WHERE id=?", (sid,)).fetchone()[0]
                    groups = logical_playlists.definitions(db, account)
                    result = logical_playlists.reports(db, sid, groups, sources(db, sid))
                elif args.command == "artist-follow-history":
                    result = artist_history.report(db, sid, args.term)
                    if args.output:
                        with args.output.open("x", encoding="utf-8") as stream:
                            json.dump(result, stream, ensure_ascii=False, indent=2)
                        result = dict(report=str(args.output.resolve()), artists=len(result["artists"]))
                elif args.command == "find":
                    finder = lookup_identity if args.exact_key else lookup
                    result = finder(db, sid, args.term)
                    result = [{k: r[k] for k in ("source", "playlist_name", "position", "track_key", "title", "artists", "identity_basis")} for r in result]
                elif args.command == "query":
                    result = set_query(db, sid, args.operation, args.sources)
                elif args.command == "metadata":
                    result = track_metadata.report(db, sid, placements=args.output is not None)
                    if args.output is not None:
                        with args.output.open("x", encoding="utf-8") as stream:
                            json.dump(result, stream, ensure_ascii=False, indent=2)
                        del result["placements"]
                        result["report"] = str(args.output.resolve())
                elif args.command == "capacity":
                    before = snapshot_id(db, args.before) if args.before is not None else None
                    result = playlist_capacity.report(db, sid, before)
                    with args.output.open("x", encoding="utf-8") as stream:
                        json.dump(result, stream, ensure_ascii=False, indent=2)
                    result = dict(report_written=True)
                elif args.command == "availability":
                    inventory = json.loads(args.inventory.read_text(encoding="utf-8-sig")) if args.inventory else None
                    report = availability.report(db, sid, inventory)
                    output = args.output
                    if output is None:
                        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                        output = data_root() / "availability" / f"{stamp}.html"
                        output.parent.mkdir(parents=True, exist_ok=True)
                    with output.open("x", encoding="utf-8") as stream:
                        availability.write_html(stream, report)
                    result = dict(report=str(output.resolve()), snapshot=sid,
                                  placements={status: len(rows) for status, rows in report["groups"].items()})
                elif args.command == "song-stats":
                    result = song_stats.report(db, sid, args.hierarchy, args.folder_depth, args.term, args.sort, args.limit)
                    if args.output:
                        with args.output.open("x", encoding="utf-8") as stream:
                            json.dump(result, stream, ensure_ascii=False, indent=2)
                        result = dict(report=str(args.output), songs=len(result["songs"]))
                else:
                    export(db, sid, args.output)
                    result = dict(export=str(args.output))
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, sqlite3.Error, csv.Error, zipfile.BadZipFile) as error:
        print("Stopped:", error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
