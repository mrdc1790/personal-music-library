import unittest

import dj_crate


def entry(name, **tags):
    return dict(path=f"C:/Synthetic/{name}.mp3", status="complete", sha256=name, tags=tags)


class DjCrateTests(unittest.TestCase):
    def test_note_names_and_ring_neighbors(self):
        self.assertEqual(dj_crate.camelot("B♭ minor"), "3A")
        self.assertEqual(dj_crate.camelot("C#M"), "3B")
        self.assertEqual(dj_crate.camelot("Db major"), "3B")
        self.assertEqual(dj_crate.camelot("c# min"), "12A")
        self.assertIsNone(dj_crate.camelot("13A"))
        self.assertEqual(dj_crate.compatible_keys("12A"), {"12A", "12B", "11A", "1A"})

    def test_combined_filters_keep_metadata_and_skip_ambiguous_files(self):
        first = entry("one", bpm="140", initial_key="A minor", genre="Dubstep; Experimental")
        conflicting = entry("changed", bpm="140", initial_key="C major", genre="Dubstep")
        data = dict(version=1, status="incomplete", entries=[
            first, first,
            entry("wrong-genre", bpm="75", initial_key="8A", genre="House"),
            entry("no-key", bpm="72", genre="Experimental"),
            entry("wrong-key", bpm="72", initial_key="6A", genre="Experimental"),
            entry("other", bpm="75", initial_key="C major", genre="Experimental"),
            conflicting, {**conflicting, "sha256": "other"},
        ])
        result = dj_crate.report(data, bpm_range=(70, 80), key="8A", compatibility=True,
                                 genres=("dubstep", "experimental"), fold_tempo=True)
        self.assertEqual(result["inventory_status"], "incomplete")
        self.assertEqual(result["distinct_paths"], 6)
        self.assertEqual([row["matched_bpm"] for row in result["matches"]], [70, 75])
        self.assertEqual(result["matches"][0]["tagged_bpm"], 140)
        self.assertEqual(result["counts"]["missing_key"], 1)
        self.assertEqual(result["counts"]["outside_filters"], 2)
        self.assertEqual(result["counts"]["conflicting_file_observations"], 1)
        self.assertIn("C:/Synthetic/one.mp3", result["m3u_preview"])

    def test_excluded_genre_overrides_inclusion_and_missing_genre_is_unknown(self):
        inventory = dict(version=1, entries=[
            entry("keep", genre="Dubstep; Experimental"),
            entry("exclude", genre="Dubstep; House"),
            entry("unclassified", genre=""),
            entry("other", genre="Breakbeat"),
        ])
        result = dj_crate.report(inventory, genres=("Dubstep",), excluded_genres=(" house ",))
        self.assertEqual([match["path"] for match in result["matches"]], ["C:/Synthetic/keep.mp3"])
        self.assertEqual(result["counts"]["excluded_genre"], 1)
        self.assertEqual(result["counts"]["missing_genre"], 1)
        self.assertEqual(result["counts"]["outside_filters"], 1)
        self.assertEqual(result["filters"]["excluded_genres"], ["house"])
        exclusion_only = dj_crate.report(inventory, excluded_genres=("Dubstep",))
        self.assertEqual([match["path"] for match in exclusion_only["matches"]], ["C:/Synthetic/other.mp3"])
