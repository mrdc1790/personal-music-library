"""Read or export committed audit evidence from one read-only transaction."""
from collections import Counter
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3

from audit_checkpoint import read_state


def metadata(db, state):
    manifest = {meta["id"]: meta for meta in state["manifest"]}
    if len(manifest) != len(state["manifest"]) or "liked" in manifest:
        raise ValueError("Invalid checkpoint playlist list.")
    sources = state["sources"]
    if sources.keys() - manifest.keys() - {"liked"}:
        raise ValueError("Checkpoint source is absent from the playlist list.")
    counts = {}
    for source, count, first, last in db.execute(
        "SELECT source,COUNT(*),MIN(position),MAX(position) FROM occurrences GROUP BY source"
    ):
        if source not in sources or first != 0 or last != count - 1:
            raise ValueError("Checkpoint occurrence source or position does not match.")
        counts[source] = count

    selected = state.get("selected_playlists")
    coverage, playlists = {}, []
    for key in [*manifest, "liked"]:
        source = sources.get(key, {})
        status = source.get("status", "not_requested" if key == "liked" and selected else "pending")
        count, total = counts.get(key, 0), source.get("total")
        complete = status == "complete"
        if source.get("count", 0) != count or (complete and (type(total) is not int or total != count)):
            raise ValueError("Checkpoint rows do not match saved source coverage.")
        coverage[key] = dict(
            status=status, provider_total=total,
            completed_at=source.get("completed_at"),
            validated_at=source.get("validated_at"), error=source.get("error"),
        )
        if source.get("reused_from_created_at"):
            coverage[key]["reused_from_created_at"] = source["reused_from_created_at"]
        if key != "liked":
            playlists.append(dict(metadata=source.get("metadata") or manifest[key], exported=complete))
    result = dict(
        created_at=state["created_at"], account_id=state["account_id"], status=state["status"],
        liked_exported=coverage["liked"]["status"] == "complete", playlists=playlists,
        checkpoint=dict(saved_at=state.get("updated_at"), discovery_complete=state["discovery_complete"],
                        discovery_total=state.get("discovery_total"), last_error=state.get("last_error"),
                        sources=coverage),
    )
    if selected:
        result["selected_playlists"] = selected
    return result


def occurrences(db, sources):
    counts = Counter()
    for source, position, raw in db.execute("SELECT source,position,data FROM occurrences ORDER BY source,position"):
        row = json.loads(raw)
        if (source not in sources or position != counts[source]
                or row["source"] != source or row["position"] != position):
            raise ValueError("Checkpoint occurrence source or position does not match.")
        counts[source] += 1
        yield row


@contextmanager
def open_snapshot(database):
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        state, _ = read_state(db)
        if not state or state.get("version") != 1 or not state.get("account_id"):
            raise ValueError("Expected an identified version 1 audit checkpoint.")
        yield metadata(db, state), lambda: occurrences(db, state["sources"])


def snapshot(database):
    with open_snapshot(database) as (header, rows):
        return dict(header, occurrences=list(rows()))


def checksum(header, rows):
    """Hash the same canonical JSON used by the ordinary snapshot importer."""
    encode = json.JSONEncoder(ensure_ascii=False, sort_keys=True).encode
    digest = hashlib.sha256(b"{")
    for index, key in enumerate(sorted(header.keys() | {"occurrences"})):
        if index:
            digest.update(b", ")
        digest.update(encode(key).encode("utf-8") + b": ")
        if key == "occurrences":
            digest.update(b"[")
            for position, row in enumerate(rows()):
                if position:
                    digest.update(b", ")
                digest.update(encode(row).encode("utf-8"))
            digest.update(b"]")
        else:
            digest.update(encode(header[key]).encode("utf-8"))
    digest.update(b"}")
    return digest.hexdigest()
