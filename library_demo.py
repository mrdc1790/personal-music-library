"""One-command, fully offline example of the personal music catalog."""
import argparse
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import secrets

import audit
import library


def sample_snapshots():
    def entry(source, pos, letter, title, local=False):
        uri = "spotify:local:Demo+Artist::Warehouse+Edit:180" if local else "spotify:track:" + letter * 22
        return audit.occurrence(source, source, pos, dict(added_at="2026-09-01T12:00:00Z", item=dict(
            id=None if local else letter * 22, uri=uri, name=title, is_local=local, duration_ms=180000,
            artists=[dict(id=None if local else "D" * 22, name="Demo Artist")],
            album=dict(id="E" * 22, name="Synthetic examples", release_date="2026-01-01"))))
    first = dict(account_id="SYNTHETIC-DEMO", client_id="0" * 32, api_mode="development",
        created_at="2026-09-01T12:00:00Z", status="completed synthetic example", errors=[],
        playlists=[dict(exported=True, metadata=dict(id=source, name=source, snapshot_id="demo-1"))
                   for source in ("Chill", "Festival", "AllLeaks")], occurrences=[])
    for source, tracks in (("Chill", [("A", "Moonrise"), ("B", "Harbor"), ("A", "Moonrise")]),
                           ("Festival", [("A", "Moonrise"), ("C", "Night Drive")]),
                           ("liked", [("A", "Moonrise"), ("B", "Harbor")])):
        first["occurrences"].extend(entry(source, i, letter, title) for i, (letter, title) in enumerate(tracks))
    first["occurrences"].append(entry("AllLeaks", 0, "L", "Warehouse Edit", True))
    second = deepcopy(first)
    second["created_at"] = "2026-09-16T12:00:00Z"
    second["occurrences"] = [r for r in second["occurrences"] if not (r["source"] == "Chill" and r["position"] == 2)]
    return first, second


def sample_migrator_snapshot():
    snapshot, _ = sample_snapshots()
    playlist_ids = {name: str(i) * 22 for i, name in enumerate(("Chill", "Festival", "AllLeaks"), 1)}
    snapshot["account_id"] = "synthetic-account"
    snapshot["api_mode"] = "development"
    for entry in snapshot["playlists"]:
        meta = entry["metadata"]
        meta["id"] = playlist_ids[meta["id"]]
    for row in snapshot["occurrences"]:
        row["source"] = playlist_ids.get(row["source"], row["source"])
    snapshot["liked_exported"] = True
    snapshot["checkpoint"] = dict(
        discovery_complete=True, discovery_total=3,
        sources={key: dict(status="complete", provider_total=total)
                 for key, total in zip([*playlist_ids.values(), "liked"], [3, 2, 1, 2])},
    )
    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--migrator-handoff", action="store_true", help="Also write a handoff for the migrator's synthetic browser")
    args = parser.parse_args()
    folder = args.output or Path("backups") / ("catalog-demo-" + secrets.token_hex(4))
    folder.mkdir(parents=True, exist_ok=False)
    first, second = sample_snapshots()
    audit.write_json(folder / "snapshot-before.json", first)
    audit.write_json(folder / "snapshot-after.json", second)
    with closing(library.connect(folder / "catalog.sqlite", write=True)) as db:
        a = library.import_snapshot(db, first, "Demo before")
        b = library.import_snapshot(db, second, "Demo after")
        shared = library.set_query(db, a, "intersection", ["Chill", "Festival"])
        unique = library.set_query(db, a, "difference", ["Chill", "Festival"])
        library.export(db, a, folder / "csv")
        library.backup(db, folder / "catalog-backup.zip")
        changes = library.compare(db, a, b)
    library.restore(folder / "catalog-backup.zip", folder / "restored-catalog.sqlite")
    if args.migrator_handoff:
        from migrator_handoff import export

        with closing(library.connect(folder / "migrator-catalog.sqlite", write=True)) as db:
            sid = library.import_snapshot(db, sample_migrator_snapshot(), "Synthetic migrator demo")
            document = export(db, sid, "A" * 22, "B" * 22)
        audit.write_json(folder / "migrator-handoff.json", document)
        print("Browser handoff fixture:", (folder / "migrator-handoff.json").resolve())
    print("OFFLINE DEMO - synthetic music, not your Spotify account")
    print("Chill AND Festival:", ", ".join(r["title"] for r in shared))
    print("Chill NOT Festival:", ", ".join(r["title"] for r in unique))
    print("Snapshot change: removed one duplicate Moonrise from Chill.")
    print("CSV files, database, and tested backup/restore:", folder.resolve())
    audit.write_json(folder / "comparison.json", changes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
