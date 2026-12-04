from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import dj_crate
import rekordbox_xml


class RekordboxXmlTests(unittest.TestCase):
    def test_rekordbox_paths_and_analysis_feed_the_crate(self):
        raw = b"""<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <COLLECTION Entries="4">
    <TRACK TrackID="1" Name="Test mix" Location="file://localhost/D:/Test%20Files/Mix%23One.mp3"
           AverageBpm="140.00" Tonality="Am" Genre="Dubstep" />
    <TRACK TrackID="2" Name="Reference" Location="file:///Volumes/Music/Two%20Mix.mp3"
           AverageBpm="75" Tonality="C" Genre="Dubstep" />
    <TRACK TrackID="3" Name="Remote" Location="file://host/share/Track.mp3"
           AverageBpm="150" Tonality="8A" Genre="Dubstep" />
    <TRACK TrackID="4" Name="Cloud track" Location="https://example.com/resource.mp3" />
  </COLLECTION>
</DJ_PLAYLISTS>"""
        with TemporaryDirectory() as directory:
            fixture = Path(directory) / "synthetic.xml"
            fixture.write_bytes(raw)
            parsed = rekordbox_xml.read_collection(fixture)
            report = dj_crate.report(parsed, bpm_range=[70, 80], key="8A", compatibility=True,
                                     fold_tempo=True, genres=["Dubstep"])
            self.assertEqual(report["source_kind"], "rekordbox_xml")
            self.assertEqual(report["inventory_status"], "incomplete")
            self.assertEqual(report["rekordbox_export"]["unresolved_locations"], 2)
            self.assertTrue(report["rekordbox_export"]["counts_agree"])
            self.assertEqual([row["path"] for row in report["matches"]],
                             ["D:/Test Files/Mix#One.mp3", "/Volumes/Music/Two Mix.mp3"])
            self.assertEqual([row["rekordbox_track_id"] for row in report["matches"]], ["1", "2"])
            self.assertTrue(all(row["sha256"] is None for row in report["matches"]))
            self.assertEqual(fixture.read_bytes(), raw)

    def test_rejects_nonlocal_and_unsafe_references(self):
        for bad in ["relative/path.mp3", "file:///bad%0Apath.mp3", "file:///path.mp3?token=1",
                    "file:///path%FF.mp3", "file://remote/share.mp3"]:
            self.assertIsNone(rekordbox_xml.local_path(bad))
