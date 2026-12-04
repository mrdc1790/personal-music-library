# What changed for existing audits and Spotify repairs

This guide covers the November 19–December 4, 2026 changes in the catalog and browser migrator.
For the exact patches and commit messages, see the
[catalog comparison](https://github.com/mrdc1790/personal-music-library/compare/2b1d6fda...43c4b3f)
and [migrator comparison](https://github.com/mrdc1790/spotify-shadow-release-migrator/compare/fdc23b5d...8d1050e).

## Three files can describe three different points in time

| What you want to know | Where to look | How to read it |
| --- | --- | --- |
| How far the scanner got | The run folder's `library.sqlite` and `RUN STATUS.txt` | SQLite holds the last committed placements and checkpoint. The status file is a human-readable summary. The older `run-state.json` mirror can lag indefinitely on the new scanner. |
| What your explorer or song-stats report actually includes | `python library.py snapshots`, then the snapshot and coverage shown by the report | A catalog snapshot is the evidence at import time. Even two exports from the same run can have different coverage. Generated HTML and CSV describe the inputs used when they were built. |
| Whether a particular Spotify repair worked | The browser's final readback and private repair outcome | The outcome applies to the listed targets and observed versions. It records an attempt separately from playlist verification. Archiving it adds history alongside the catalog's saved placements. |

## Which findings carry forward?

| Earlier finding | What the new code means for it |
| --- | --- |
| A playlist contained two copies at specific positions | Both saved placements remain evidence for that capture. Logical groups and the explorer keep their source and position. A newer version or an actual edit can change current positions. |
| A song was greyed out, relinked, or shown differently across clients | Keep the dated observation and its source. The availability filters expose differences between saved placements. A matching playlist version can confirm stable membership for reuse, while saved playability and relinking evidence still date to the original item read. Check current item metadata for a current availability question and check the relevant client for a device question. |
| A local track had no candidate in a partial snapshot | The result covers observed placements. Retry the same exact reference against the newer imported snapshot and compare coverage. A candidate is a lead for review. Check the actual local file and recording version before considering a replacement. |
| A count differed between Spotify, the run, the catalog, and song stats | Compare the scope, capture or import date, complete and unresolved sources, and whether the figure counts unique identities or placements. A resumed run can advance while the old report keeps its original figures. |
| A preview timed out or an edit appeared to stop after a write | Retain that observation. New diagnostics describe new preview attempts. A missing write response leaves the Spotify result uncertain. Open saved repair evidence, inspect current membership, and build a new preview before deciding whether another write is needed. |

## Choose the next operation

1. **Finish the same capture.** Resume from the existing run folder.
   The new scanner handles unfinished playlists before revalidating completed
   ones. Per-source estimates describe the current playlist. Launch the updated
   scanner with the same run folder. On the first save of a checkpoint with
   embedded track pages, the scanner archives the original metadata and writes
   a compact checkpoint. [Scan and resume](OPERATING_GUIDE.md#scan-and-resume).
2. **Use the evidence already committed.** Export the run to a new JSON file, then
   import it under a label that describes its coverage. Regenerate a report using
   the new snapshot ID. Failed sources and pending Liked Songs remain unresolved.
   [Checkpoint export and import](OPERATING_GUIDE.md#export-a-committed-checkpoint).
3. **Start the next dated capture.** Use `audit.py --refresh-from` after a
   full-library run finishes discovery and Liked Songs. Failed playlists may
   remain in the baseline and are eligible for recapture. The new run freshly
   discovers sources and reads Liked Songs. It reuses complete playlists with
   matching versions. Start a full capture when you need fresh item metadata on
   unchanged playlists. [Refresh a finished audit](OPERATING_GUIDE.md#refresh-a-finished-audit).
4. **Review a Spotify replacement.** Export an exact pair from a saved snapshot,
   review historical positions in the browser, and build a fresh preview with
   your intended scope. A selected playlist excludes Liked Songs. Keep the
   resulting outcome as a separate record if you confirm a repair.
   [Handoff and outcome examples](EXAMPLES.md#review-a-saved-track-pair-in-the-browser-migrator).

## Published changes by workflow

| Workflow | What landed | Commits |
| --- | --- | --- |
| Operate and inspect the catalog | Literal HTML values, publication handoff, offline demo, selected-playlist capture and coverage, and the merge documenting audit workflows | `0c47d32`, `d525e67`, `a52b781`, `156d45f`, `ec58cf6` |
| Navigate and organize saved music | Reviewed local paths, column filters and sorting, metadata and duration filters, links across song and playlist views, reset controls, duplicate guidance, ratings, and ordered playlist groups | `31a4632`, `815f844`, `8963f87`, `6ef95ff`, `7b07514`, `132de88`, `3cacbf9`, `327d07c` |
| Add and review saved evidence | Cached MusicBrainz genres, dated followed-artist history, recording candidates and reviews, release-edition comparison, and ordered M3U drafts from reviewed local audio | `df9ece0`, `8d357a6`, `9fc6ed5`, `4ec5245`, `cd5aa2b`, `7e78665` |
| Compare and browse larger snapshots | Query benchmark and history scan changes, CLI and explorer recipes, streamed explorer output, consolidated roadmap, and per-placement availability | `50d7031`, `8a53e4e`, `5687380`, `be10937`, `3573e32`, `601b91d` |
| Resume and refresh Spotify captures | Unfinished playlists first, less checkpoint overhead, and incremental refresh of a finished audit | `9860bfb`, `153a546` |
| Reduce audit checkpoint memory | Store capture state without embedded track pages and preserve legacy checkpoint metadata on first save | [December 4 work status](WORK_STATUS.md#december-4-2026--reduce-spotify-audit-checkpoint-memory) |
| Use the migrator for a bounded repair | Local server checks, updated recovery docs, scoped preview and confirmation, fresh headroom checks, and a synthetic walkthrough | `17a0a6f`, `e947909`, `daafc79`, `8408dc9`, `c0ae884`, `7f15f0f` |
| Exchange evidence and recover repair progress | Catalog export and browser review, downloadable diagnostics, stronger final verification, outcome export and archive, saved browser progress, and a Python dry-run regression check | Catalog `21517b0`, `da870f7`, `43c4b3f`. Migrator `fee6dd0`, `9a778b5`, `dbac6fe`, `8d1050e`. |

The explorer benchmark measures a synthetic data set. Live quota, scan time,
device playback, local-file replacement, near-capacity writes, and rekordbox
behavior require their own observations.
