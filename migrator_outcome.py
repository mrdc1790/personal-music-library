"""Validate and retain browser-reported repair outcomes without changing membership."""

from datetime import datetime, timezone
import json
import re

from migrator_handoff import spotify_id


FORMAT = "spotify-migrator-outcome-1"
SCHEMA = """
CREATE TABLE IF NOT EXISTS migrator_outcomes (
 id TEXT PRIMARY KEY, finished_at TEXT NOT NULL, imported_at TEXT NOT NULL, payload TEXT NOT NULL);
"""
PHASES = {
    "stopped", "complete", "preflight-failed", "verification-unavailable",
    "add-failed", "verification-failed", "remove-partial", "liked-incomplete",
}
LIKED_PHASES = {
    "excluded", "unchecked", "not-affected", "preflight-failed",
    "prepare-failed", "prepared", "complete", "remove-failed",
}
TRACK_URI = re.compile(r"spotify:track:[A-Za-z0-9]{22}")
UUID = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}")


def fields(value, names):
    return isinstance(value, dict) and value.keys() == set(names.split())


def text(value):
    return isinstance(value, str) and bool(value.strip())


def time(value):
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("Invalid repair outcome timestamp.") from None
    if parsed.utcoffset() is None:
        raise ValueError("Repair outcome timestamps require a time zone.")
    return parsed.astimezone(timezone.utc)


def validate(receipt):
    if not fields(receipt, "format id account legacy_account started_at finished_at phase "
                  "mappings playlists liked_songs writes") or receipt["format"] != FORMAT:
        raise ValueError("Expected a version 1 browser repair outcome.")
    if (not text(receipt["id"]) or not UUID.fullmatch(receipt["id"]) or not text(receipt["account"])
            or (receipt["legacy_account"] is not None and not text(receipt["legacy_account"]))
            or not isinstance(receipt["phase"], str) or receipt["phase"] not in PHASES
            or not isinstance(receipt["liked_songs"], str) or receipt["liked_songs"] not in LIKED_PHASES):
        raise ValueError("Invalid repair outcome identity or phase.")
    started, finished = time(receipt["started_at"]), time(receipt["finished_at"])
    if started > finished:
        raise ValueError("Repair outcome finished before it started.")

    mappings = receipt["mappings"]
    if not isinstance(mappings, list) or not mappings:
        raise ValueError("A repair outcome requires reviewed mappings.")
    sources, destinations = set(), set()
    for pair in mappings:
        if not fields(pair, "source_uri destination_uri") or not all(
            text(uri) and TRACK_URI.fullmatch(uri) for uri in pair.values()
        ):
            raise ValueError("Invalid repair outcome mapping.")
        if pair["source_uri"] in sources or pair["destination_uri"] in destinations:
            raise ValueError("Repair outcome mappings must be unambiguous.")
        sources.add(pair["source_uri"])
        destinations.add(pair["destination_uri"])
    if sources & destinations:
        raise ValueError("A repair outcome mapping cannot remove its destination.")

    if not isinstance(receipt["playlists"], list) or not isinstance(receipt["writes"], list):
        raise ValueError("Expected repair playlist and write lists.")
    playlists = {}
    versions = ("preflight_version", "replacement_version", "final_version")
    for row in receipt["playlists"]:
        if not fields(row, "id preflight_version replacement_version final_version "
                      "replacement_verified final_verified") or not spotify_id(row["id"]) or row["id"] in playlists:
            raise ValueError("Invalid or repeated repair playlist.")
        if (any(row[key] is not None and not text(row[key]) for key in versions)
                or type(row["replacement_verified"]) is not bool or type(row["final_verified"]) is not bool
                or (row["replacement_verified"] and not (row["preflight_version"] and row["replacement_version"]))
                or (row["final_verified"] and not (row["replacement_verified"] and row["final_version"]))):
            raise ValueError("Conflicting repair verification evidence.")
        playlists[row["id"]] = row

    attempted = set()
    for row in receipt["writes"]:
        if not fields(row, "target method at http_status") or not text(row["target"]):
            raise ValueError("Invalid repair write evidence.")
        target, method, response = row["target"], row["method"], row["http_status"]
        methods = ("PUT", "DELETE") if target == "liked" else ("POST", "DELETE")
        if ((target not in playlists and target != "liked") or method not in methods
                or not started <= time(row["at"]) <= finished
                or (response is not None and (type(response) is not int or not 100 <= response <= 599))):
            raise ValueError("Invalid repair write target, time, or status.")
        attempted.add((target, method))
    liked = receipt["liked_songs"]
    liked_writes = any(target == "liked" for target, _ in attempted)
    replacement_verified = all(row["replacement_verified"] for row in playlists.values())
    final_verified = all(row["final_verified"] for row in playlists.values())
    if (liked_writes and liked in {"excluded", "unchecked", "not-affected", "preflight-failed"}
            or (("liked", "DELETE") in attempted and not final_verified)
            or (liked == "complete" and ("liked", "DELETE") not in attempted)
            or any(method == "DELETE" and target != "liked" for target, method in attempted) and not replacement_verified
            or any(row["final_verified"] and (key, "DELETE") not in attempted for key, row in playlists.items())
            or any(row["replacement_verified"] and (key, "POST") not in attempted for key, row in playlists.items())
            or (receipt["phase"] in {"preflight-failed", "verification-unavailable"} and attempted)
            or (receipt["phase"] == "complete" and (
                not final_verified or liked not in {"excluded", "not-affected", "complete"}
                or (not playlists and liked != "complete")
            ))):
        raise ValueError("Repair phase contradicts the recorded writes or verification.")
    return finished.isoformat()


def record(db, receipt):
    finished = validate(receipt)
    payload = json.dumps(receipt, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with db:
        db.execute("BEGIN IMMEDIATE")
        accounts = {row[0] for row in db.execute("SELECT DISTINCT account_id FROM snapshots")}
        if len(accounts) != 1 or not accounts.intersection((receipt["account"], receipt["legacy_account"])):
            raise ValueError("Repair outcome belongs to a different catalog account.")
        prior = db.execute("SELECT payload FROM migrator_outcomes WHERE id=?", (receipt["id"],)).fetchone()
        if prior:
            if prior[0] != payload:
                raise ValueError("This repair outcome ID already has different evidence.")
            return dict(id=receipt["id"], added=False)
        db.execute("INSERT INTO migrator_outcomes VALUES (?,?,?,?)", (
            receipt["id"], finished, datetime.now(timezone.utc).isoformat(), payload,
        ))
    return dict(id=receipt["id"], added=True)


def history(db, receipt_id=None):
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='migrator_outcomes'").fetchone()
    if receipt_id:
        row = db.execute("SELECT payload FROM migrator_outcomes WHERE id=?", (receipt_id,)).fetchone() if exists else None
        if not row:
            raise ValueError("Repair outcome not found.")
        return json.loads(row[0])
    if not exists:
        return []
    return [dict(row) for row in db.execute("""
        SELECT id, finished_at, imported_at, json_extract(payload, '$.phase') AS phase,
               json_array_length(payload, '$.playlists') AS playlists,
               json_array_length(payload, '$.writes') AS write_attempts
        FROM migrator_outcomes ORDER BY finished_at DESC, id
    """)]
