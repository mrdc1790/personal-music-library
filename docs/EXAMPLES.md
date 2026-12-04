# Worked examples

All names, IDs and dates here are synthetic. These examples do not describe your real Spotify account.

## What is in the example?

| Source ID | First snapshot, in order |
|---|---|
| `Chill` | Moonrise, Harbor, Moonrise |
| `Festival` | Moonrise, Night Drive |
| `AllLeaks` | Warehouse Edit (a local-track reference) |
| `liked` | Moonrise, Harbor |

Eight occurrences, four observed identities, four sources. Moonrise appears twice in Chill, once in Festival, and once in Liked Songs.

The second snapshot removes only the second Moonrise from Chill. Everything else stays the same. These files are checked in under `examples/` so the examples remain reproducible.

## Simplest route

Double-click `Try offline demo.cmd`, or run:

```powershell
python library_demo.py
```

Expected output:

```text
OFFLINE DEMO - synthetic music, not your Spotify account
Chill AND Festival: Moonrise
Chill NOT Festival: Harbor
Snapshot change: removed one duplicate Moonrise from Chill.
CSV files, database, and tested backup/restore: <a new folder under backups>
```

Open `csv/songs_with_playlists.csv` inside the printed folder to see the reverse membership list. Open `csv/duplicate_occurrences.csv` to see Moonrise twice in Chill. `catalog-backup.zip` and `restored-catalog.sqlite` demonstrate a completed local restore.

## Review a saved track pair in the browser migrator

```powershell
python library.py snapshots
python library.py export-migrator SOURCE_TRACK_ID DESTINATION_TRACK_ID --snapshot 1 --output "$env:TEMP\track-handoff.json"
```

Use your selected snapshot number, two different 22-character track IDs, and a
new destination filename. In the connected migrator, expand **Review a saved
catalog handoff** and select the JSON. It shows the capture date, historical
matches and positions, and incomplete sources. Keep the file private because
it contains the account reference and playlist and track evidence. Build a
fresh preview separately when you want to review a current repair.

For a one-playlist repair, add `--playlist PLAYLIST_ID` to include only
that playlist's observed rows. Repeat the flag for several playlists.
The browser labels discovery as selected and Liked Songs as not requested.
Choose the same playlist in the browser when building a current preview.

For a fully offline walkthrough, run `python library_demo.py --migrator-handoff`.
In the migrator checkout, run `npm run test:browser` and open the printed localhost
URL. Choose the demo's printed `migrator-handoff.json` file. Expect two source
occurrences at positions 1 and 3 in **Chill**, plus an existing destination at
position 2. **AllLeaks** has a local reference and zero matching tracks. **Liked
Songs** appears with its own historical membership. Import leaves the synthetic
fixture's request count unchanged.

## Archive a browser repair outcome

After a confirmed attempt in the migrator, choose **Download private repair
outcome**. Use a catalog containing snapshots for the same account.

```powershell
python library.py import-migrator-outcome "$env:USERPROFILE\Downloads\spotify-migration-outcome.json"
python library.py migrator-outcomes
python library.py migrator-outcomes --id REPAIR_ID
```

The list shows the recorded phase, playlist count, and write attempts. Use the
ID to inspect exact mappings, response codes, and version/readback evidence.
Repeating the same import returns `"added": false`. An attempt with no observed
HTTP response still appears in history. The archive contains account and track
identifiers and belongs with your private catalog backups.
The browser's separate progress download is for an unfinished run. Use it to
check current Spotify state, then keep it privately if you need that evidence.

## Step through it yourself

Run from the project directory. Use this dedicated example database, not your real catalog:

```powershell
python library.py --db data/example.sqlite import examples/snapshot-before.json --label 'Example before'
python library.py --db data/example.sqlite import examples/snapshot-after.json --label 'Example after'
python library.py --db data/example.sqlite snapshots
```

In a new example database, the IDs are 1 and 2. Re-importing the same files does not add duplicates.

### Where is Moonrise?

```powershell
python library.py --db data/example.sqlite find Moonrise --snapshot 1
```

Four results: Chill at positions 0 and 2, Festival at position 0, and liked at position 0. Positions are zero-based: position 0 means the first song.

### What is shared by two playlists?

```powershell
python library.py --db data/example.sqlite query intersection Chill Festival --snapshot 1
```

One result: Moonrise. Its duplicate in Chill does not create a second set result.

### Combine the playlists, once per identity

```powershell
python library.py --db data/example.sqlite query union Chill Festival --snapshot 1
```

Three results: Moonrise, Harbor, Night Drive. Results are sorted by identity key, not a promised playback sequence. Creating a Spotify playlist from these results is not implemented.

### What is in Chill but not Festival?

```powershell
python library.py --db data/example.sqlite query difference Chill Festival --snapshot 1
```

One result: Harbor. Reversing the inputs returns Night Drive.

### Compare two playlists with a local track

```powershell
python library.py --db data/example.sqlite query union Chill AllLeaks --snapshot 1
python library.py --db data/example.sqlite query difference AllLeaks Chill --snapshot 1
```

The union contains Moonrise, Harbor, and the local track Warehouse Edit.
The difference contains just Warehouse Edit. The catalog uses the local URI
as its identity and preserves the playlist positions in the snapshot.

### Group two playlists and reuse a recipe

```powershell
python library.py --db data/example.sqlite save-collection demo-volumes 'Demo volumes' Festival Chill --active Chill
python library.py --db data/example.sqlite collections --snapshot 1
python playlist_recipe.py save data/demo-recipe.json 'Outside Festival' difference collection:demo-volumes Festival
python playlist_recipe.py --db data/example.sqlite preview data/demo-recipe.json data/demo-result.json --snapshot 1
python view_catalog.py data/example.sqlite
```

The collection lists Festival first and Chill second. It has five placements
and three distinct identities. The recipe returns Harbor. In the explorer,
choose snapshot 1, open **Compare playlists and collections**, and load
`data/demo-recipe.json`. Preview returns the same result. Click Harbor to see
its placements, including Liked Songs. For another run, choose a new result
filename. The CLI requires complete coverage of every selected member.

### Rate a song and verify it after reopening

In the same explorer, search for Moonrise and open its song details. Set **Your
rating** to **5/5** and filter on rating **5**. Snapshot 1 shows four matching
placements and snapshot 2 shows three. Download the changes before closing.

```powershell
python library.py --db data/example.sqlite import-ratings "$env:USERPROFILE\Downloads\catalog-rating-changes.json"
python view_catalog.py data/example.sqlite
```

Use the actual downloaded filename if the browser added a suffix. The saved
5/5 rating follows the identity across both snapshots. Select **Unrated** in
the song details and download and apply a new change file to clear it.

### Review greyed-out tracks in a saved playlist

This example uses a playlist already exported in a resumable audit. The JSON
examples above exercise the catalog commands. Use the audit folder itself for
the comparison launcher.

```powershell
python preview_audit.py --run 'C:\private\saved-audit' --playlist SAVED_PLAYLIST_ID --output 'C:\private\availability-preview.html' --open
```

1. Select the playlist in **Playlist A** and choose **Browse A**.
2. Set **Availability** to **Greyed out or restricted**. The result count shows
   both distinct rows and matching placements. A song with one unavailable
   copy and one playable copy appears once with one matching placement.
3. Open the song to see each saved position and its own availability label.
   Try **Unknown** for missing playability evidence or **Local files** for local
   references. **Clear all filters** resets availability and search while
   keeping the selected playlist and operation.

For separate workflows, see the [release comparison](RECORDING_CANDIDATES.md#compare-two-saved-releases),
[followed-artist report](OPERATING_GUIDE.md#followed-artist-history),
[MusicBrainz pass](METADATA.md#musicbrainz-recording-genres), and
[owned-audio draft](OWNED_AUDIO_PROJECTION.md) walkthroughs.

### What changed?

```powershell
python library.py --db data/example.sqlite compare 1 2
```

Chill shows one removed occurrence of the URI ending in 22 `A` characters and `sequence_changed: true`. The other sources are unchanged. This correctly records the removal of one duplicate, rather than saying Moonrise disappeared entirely.

### Rank songs and import stream counts

```powershell
python library.py --db data/example.sqlite song-stats --snapshot 1 --term Moonrise
```

Moonrise scores 2 before folder evidence is available. Chill and Festival
each contribute one point. The second occurrence in Chill and the entry
in Liked Songs contribute zero points. If Chill and Festival had the same
folder category, the score would be 3. With two distinct folder categories,
it would be 4. The synthetic snapshot uses short playlist IDs, so these
folder cases are demonstrated by the folder-scoring tests.

To try the two CSV import paths, add one synthetic personal event and two
dated worldwide counts for Moonrise:

```powershell
@(
    'service,event_id,track_key,ended_at,played_ms'
    'apple-music,example-play,spotify:track:AAAAAAAAAAAAAAAAAAAAAA,2026-10-01T12:00:00Z,45000'
) | Set-Content -Encoding utf8 data/example-personal.csv
@(
    'service,track_key,as_of,streams,source'
    'spotify,spotify:track:AAAAAAAAAAAAAAAAAAAAAA,2026-10-01,200,Example dashboard'
    'apple-music,spotify:track:AAAAAAAAAAAAAAAAAAAAAA,2026-10-03,50,Example distributor'
) | Set-Content -Encoding utf8 data/example-worldwide.csv
python library.py --db data/example.sqlite import-personal-plays data/example-personal.csv
python library.py --db data/example.sqlite import-worldwide-streams data/example-worldwide.csv
python library.py --db data/example.sqlite song-stats --snapshot 1 --term Moonrise
```

The report shows one personal play across the imported services and
`null` for personal Spotify plays. It shows 200 worldwide Spotify streams
and a worldwide sum of 250 across the two imported services. See the
[operating guide](OPERATING_GUIDE.md#song-stats) to import a real Spotify
Extended Streaming History ZIP or check the report's data coverage.

### Export readable tables

```powershell
python library.py --db data/example.sqlite export exports/example-before --snapshot 1
```

The output folder must not already exist. Use another name when repeating this step.

| Track | Sources | Occurrences |
|---|---:|---:|
| Moonrise | 3 | 4 |
| Harbor | 2 | 2 |
| Night Drive | 1 | 1 |
| Warehouse Edit | 1 | 1 |

“Sources” includes Liked Songs. `manifest.json` maps the safe, ID-derived per-playlist filenames to their original names and IDs. The local Warehouse Edit artist remains an unmatched name rather than being merged with the Spotify artist of the same name.

### Make and restore a backup

```powershell
python library.py --db data/example.sqlite backup backups/example.zip
python library.py restore backups/example.zip data/example-restored.sqlite
python library.py --db data/example-restored.sqlite snapshots
```

The restored catalog contains both snapshots. These commands do not upload anything.

## What these examples deliberately do not claim

For a practical, copy/paste-friendly guide to giving someone MP3s for use in Spotify playlists, see [Sharing local files](SHARE_LOCAL_FILES.md). That setup is outside this synthetic catalog example.

- A local reference does not prove an MP3 exists on disk or is playable on your phone.
- A track found in three playlists may still be absent from an inaccessible fourth playlist.
- Two Spotify IDs with the same title are still separate identities here.
- A single and album version with different IDs are also separate here, even when they may be the same recording; the demo is not a test of recording-level deduplication.
- A local reference in a demo playlist does not represent a complete desktop Local Files inventory or Liked Songs/local overlap.
- Stored dates are observed metadata; the catalog does not manufacture original artist-follow dates.
- A synthetic test is not a successful live Spotify migration.
