"""Export historical exact-track placement evidence for the browser migrator."""

from datetime import datetime, timezone
import json
import re

from playlist_capacity import provider_total


FORMAT = "spotify-migrator-discovery-1"
SPOTIFY_ID = re.compile(r"[A-Za-z0-9]{22}")
ITEM_URI = re.compile(r"spotify:(?:track|episode):[A-Za-z0-9]{22}")


def spotify_id(value):
    return value if isinstance(value, str) and SPOTIFY_ID.fullmatch(value) else None


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None
    return parsed.astimezone(timezone.utc).isoformat() if parsed.tzinfo is not None else None


def failure(error):
    if not isinstance(error, str) or not error:
        return None
    match = re.search(r"\bHTTP (\d{3})\b", error)
    return {"http_status": int(match[1]) if match else None}


def occurrence(row):
    local, missing = bool(row["is_local"]), bool(row["missing"])
    returned_uri = row["returned_uri"] or ""
    original_id = returned_id = None
    if missing:
        returned_uri = None
    elif local:
        returned_uri = returned_uri if returned_uri.startswith("spotify:local:") else None
    else:
        returned_uri = returned_uri if ITEM_URI.fullmatch(returned_uri) else None
        original_id = spotify_id(row["original_id"])
        returned_id = spotify_id(row["returned_id"])

    if local and returned_uri:
        basis = "local_metadata_reference"
    elif original_id:
        basis = "original_id_evidence"
    elif returned_uri:
        basis = "returned_uri_only"
    elif returned_id:
        basis = "returned_id_only"
    else:
        basis = "unidentified"
    return dict(position=row["position"], identity_basis=basis, original_id=original_id,
                returned_id=returned_id, returned_uri=returned_uri, local=local, missing=missing)


def export(db, sid, source_id, destination_id):
    if not spotify_id(source_id) or not spotify_id(destination_id) or source_id == destination_id:
        raise ValueError("Enter two different 22-character Spotify track IDs.")
    saved = db.execute("""
        SELECT sha256, account_id, created_at, json_extract(raw_json, '$.checkpoint') AS checkpoint,
               json_extract(raw_json, '$.selected_playlists') AS selection,
               json_extract(raw_json, '$.api_mode') AS api_mode,
               json_extract(raw_json, '$.errors[0]') AS first_error
        FROM snapshots WHERE id=?
    """, (sid,)).fetchone()
    if not saved["account_id"].strip():
        raise ValueError("An identified catalog snapshot is required.")
    checkpoint = json.loads(saved["checkpoint"] or "{}")
    sources = {}
    for row in db.execute("""
        SELECT source, name, exported, metadata_json FROM playlists WHERE snapshot_id=? ORDER BY source
    """, (sid,)):
        key = row["source"]
        if key != "liked" and not spotify_id(key):
            raise ValueError("The snapshot contains a source without a valid Spotify playlist ID.")
        meta = json.loads(row["metadata_json"])
        evidence = checkpoint.get("sources", {}).get(key, {})
        version = meta.get("snapshot_id")
        sources[key] = dict(
            id=key, name=row["name"], version=version if isinstance(version, str) and version else None,
            coverage="complete" if row["exported"] else "unresolved",
            provider_total=provider_total(meta, evidence),
            completed_at=timestamp(evidence.get("completed_at")),
            validated_at=timestamp(evidence.get("validated_at")),
            failure=failure(evidence.get("error")), occurrences=[],
        )
        if not row["exported"] and evidence.get("status") in ("pending", "capturing", "failed", "not_requested"):
            sources[key]["coverage"] = evidence["status"]
        if key == "liked":
            sources[key]["version"] = None

    for row in db.execute("""
        SELECT source, position, returned_uri, returned_id, original_id, is_local, missing
        FROM items WHERE snapshot_id=? ORDER BY source,position
    """, (sid,)):
        sources[row["source"]]["occurrences"].append(occurrence(row))
    for source in sources.values():
        source["observed_count"] = len(source["occurrences"])
        if source["coverage"] == "complete" and (
            source["provider_total"] not in (None, source["observed_count"]) or source["failure"] is not None
        ):
            source["coverage"] = "unresolved"

    playlist_count = len(sources) - 1
    selected = json.loads(saved["selection"] or "null")
    discovery_total = checkpoint.get("discovery_total")
    if selected:
        discovery = "selected"
        discovery_total = None
    elif checkpoint.get("discovery_complete") is True and discovery_total == playlist_count:
        discovery = "complete"
    elif checkpoint.get("discovery_complete") in (True, False):
        discovery = "incomplete"
    else:
        discovery = "unknown"
    return dict(
        format=FORMAT,
        producer="personal-music-library",
        exported_at=datetime.now(timezone.utc).isoformat(),
        snapshot=dict(id=sid, checksum=saved["sha256"], account=saved["account_id"],
                      captured_at=timestamp(saved["created_at"]), checkpoint_at=timestamp(checkpoint.get("saved_at")),
                      api_mode=saved["api_mode"] if saved["api_mode"] in ("development", "extended") else None,
                      market=None),
        discovery=dict(coverage=discovery, observed_playlists=playlist_count, provider_total=discovery_total,
                       failure=failure(checkpoint.get("last_error") or saved["first_error"])),
        pair=dict(source_id=source_id, destination_id=destination_id),
        sources=list(sources.values()),
    )
