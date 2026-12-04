from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import artist_history
import library
import release_inbox


def track(source, position, album_id, day, track_id, artist_id, precision="day"):
    raw = {"id": track_id, "name": "Observed track", "uri": "spotify:track:" + track_id,
           "album": {"id": album_id, "name": "Observed album", "release_date": day, "release_date_precision": precision},
           "artists": [{"id": artist_id, "name": "Artist"}]}
    return dict(source=source, position=position, returned_id=track_id, returned_uri=raw["uri"], raw={"item": raw})


class ReleaseInboxTests(unittest.TestCase):
    def test_keeps_source_placements_and_flags_imprecise_or_conflicting_releases(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.sqlite"
            artist = "A" * 22
            rows = [
                track("p", 0, "one", "2026-12-03", "t", artist),
                track("p", 1, "one", "2026-12-03", "t", artist),
                track("p", 2, "two", "2026-12", "u", artist, "month"),
                track("p", 3, "three", "2026-12-02", "v", artist),
                track("p", 4, "three", "2026-11-27", "v", artist),
                track("p", 5, "four", "2026-12-03", "w", "X" * 22),
                track("liked", 0, "one", "2026-12-03", "t", artist),
            ]
            with closing(library.connect(path, write=True)) as db:
                sid = library.import_snapshot(db, dict(account_id="account", status="partial",
                    occurrences=rows, liked_exported=False,
                    playlists=[dict(metadata=dict(id="p", name="One playlist"), exported=True)]), "Example")
                follow = artist_history.import_capture(db, dict(schema_version=1,
                    captured_at="2026-12-03T00:00:00Z", artists=[dict(spotify_id=artist, name="Artist")]),
                    "account", True)["capture_id"]
            before = path.read_bytes()
            with closing(library.connect(path)) as db:
                result = release_inbox.report(db, sid, "2026-12-01", "2026-12-03", follow_capture=follow)
                self.assertEqual(result["counts"]["candidate_releases"], 1)
                self.assertEqual(result["counts"]["no_followed_credit"], 1)
                self.assertEqual(result["counts"]["missing_or_imprecise_release_date"], 1)
                self.assertEqual(result["conflicts"][0]["observed_days"], ["2026-11-27", "2026-12-02"])
                self.assertEqual(len(result["releases"][0]["tracks"][0]["placements"]), 3)
                self.assertFalse(result["sources"][0]["exported"])
                scoped = release_inbox.report(db, sid, "2026-12-03", "2026-12-03", source_ids=["p"])
                self.assertEqual(scoped["counts"]["candidate_releases"], 2)
                with self.assertRaisesRegex(ValueError, "source is missing"):
                    release_inbox.report(db, sid, "2026-12-01", "2026-12-03", source_ids=["absent"])
            self.assertEqual(path.read_bytes(), before)
