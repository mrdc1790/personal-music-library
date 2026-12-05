# Work status

## December 4, 2026 — genre exclusions in DJ crate previews

Use repeatable `--exclude-genre` rules with BPM, key, and allowed genre
filters. A saved tag that matches an exclusion vetoes the track. The manifest
counts exclusions and missing genre evidence separately.
[DJ crate examples](DJ_LIBRARY_WORKFLOW.md#preview-a-crate-from-saved-audio-tags).

## December 4, 2026 — stream checkpoints into the catalog

`library.py import-checkpoint` uses a read-only checkpoint transaction and preserves the same canonical snapshot checksum as JSON export/import. The catalog stores each original row separately and retains source coverage. This path supports large saved checkpoints without a large intermediate file.

The song-stats command now keeps only the requested number of enriched ranked rows in memory. It retains the total match count and existing sort rules.

The [audit change guide](AUDIT_CHANGE_GUIDE.md) covers the November 19–December 4
changes across both repositories and explains when earlier findings still apply.

## December 4, 2026 — reduce Spotify audit checkpoint memory

The resumable scanner now stores playlist details and page summaries in the
checkpoint. Ordered track placements and their raw item responses stay in the
occurrence table. The scanner reads older checkpoints one source at a time and
archives the original state and snapshot metadata before publishing the first
compact checkpoint. Resume with the existing run folder.
[Scan and resume](OPERATING_GUIDE.md#scan-and-resume).

All 143 offline tests passed, including bounded loading of a synthetic legacy
checkpoint, preserved offsets, and byte-for-byte archival. A read-only check
also loaded an existing large checkpoint. Peak RAM and system responsiveness
over a live resumed scan remain to be measured.

## December 3, 2026 — saved New Music Friday release preview

Use `release_inbox.py` to find release candidates by date in saved playlist
and Liked Songs observations. It preserves track placements, distinguishes
missing and conflicting release dates, and supports a saved follow capture.
The [curation guide](PLAYLIST_CURATION.md#preview-recent-releases-already-captured)
explains what the report covers. This is an offline workflow for review.

## December 3, 2026 — DJ crate preview from saved tags

The new `dj_crate.py` command combines BPM, harmonically related keys, and genre
from local inventory JSON, SQLite, or a rekordbox collection XML export. The manifest preserves source tags, exposes
missing fields and file conflicts, and includes a draft M3U. Audio analysis and
rekordbox/device round-trip verification remain separate. See the
[DJ crate example](DJ_LIBRARY_WORKFLOW.md#preview-a-crate-from-saved-audio-tags).

## December 3, 2026 — smaller handoffs for selected playlist repairs

Use the repeatable `--playlist` option on `library.py export-migrator` for
a small scope. Selected files carry only those playlists' historical rows
and mark Liked Songs as not requested. Full exports still work as before.
The browser reads the same versioned format and builds a current preview
before repair. See the [worked example](EXAMPLES.md#review-a-saved-track-pair-in-the-browser-migrator).

## December 3, 2026 — repair recovery boundary

The browser can recover locally saved unfinished repair evidence after a
reload. The catalog archives finished reports. The Python executor still uses
its own approval and journal. A CLI regression test confirms a plain `apply`
dry run creates neither a writer nor a journal.
All 135 catalog tests passed.

## December 3, 2026 — archive browser repair outcomes

The catalog imports private browser-reported repair outcomes into append-only
SQLite history. It checks account ownership, phase consistency, and evidence
for verified results. Identical imports are idempotent. The importer preserves
snapshot placement history. See [outcome archive](EXAMPLES.md#archive-a-browser-repair-outcome).
All 134 catalog tests passed. The synthetic Chrome export retained an
unconfirmed write response and the second CLI import left one history entry.

## December 3, 2026 — historical migrator handoff

Use `library.py export-migrator` to export an exact track pair and its saved
placement evidence from an imported snapshot. The browser checks the file
against the verified Spotify account and shows historical observations with
zero import requests. The [worked example](EXAMPLES.md#review-a-saved-track-pair-in-the-browser-migrator)
covers duplicate source placements, an existing destination, and Liked Songs.
All 133 catalog tests passed. The browser opened the generated fixture in
Chrome with zero additional requests.

## December 2, 2026 — publish resume order and checkpoint changes

The resumable audit now works through unfinished playlists before revalidating
completed ones. The manifest and playlist numbers retain discovery order.
Liked Songs still follows the playlist pass. This lets a resumed scan reach
unfinished work without first rechecking every completed playlist.

SQLite still commits captured rows and their checkpoint in one transaction.
Routine checkpoints no longer write the large `run-state.json` mirror, and
individual request attempts log activity without forcing a database save.
Existing runs resume from the same database. Explicit JSON exports remain
available. See [scan and resume](OPERATING_GUIDE.md#scan-and-resume).

Offline tests cover resume order and checkpoint writes. The live speedup was
not measured.

## December 2, 2026 — publish incremental Spotify audit refresh

`python audit.py --refresh-from RUN_FOLDER` creates a dated full-library
audit from a finished SQLite run. It rediscovers current playlists, reuses
complete same-version placements, fetches new or changed sources, and
captures Liked Songs again. The baseline stays read-only. Offline tests cover
request scope, retained duplicates and local entries, failed coverage,
account and app checks, and rollback and resume of a playlist copy.
See the [operating guide](OPERATING_GUIDE.md#refresh-a-finished-audit).

## November 27, 2026 — availability in saved comparisons

Filter a saved comparison for greyed-out or restricted placements, unknown
availability, or local references. Grouped song rows retain each position and
its own evidence. The synthetic fixture covers duplicate positions with
different availability states. The [worked examples](EXAMPLES.md) cover
availability review, logical playlists, recipe reuse, and rating round trips.
All 124 offline tests passed. An offline Chrome fixture verified the
availability filter, both duplicate positions, and reset behavior.

## November 27, 2026 — large saved explorer views

The catalog streams HTML placements to disk and loads one snapshot's
placements into the browser at a time. [Measurements](STORAGE_DECISION.md#explorer-generation-and-browser-memory)
show lower Python and Chrome heap allocations on a two-snapshot synthetic
history. Chrome verified snapshot switching, recipe files, and rating changes.

## November 26, 2026 — partial song-stats refresh

The private catalog imported a saved checkpoint and generated refreshed song
stats. Pending or failed sources remain incomplete. A comparable fresh
capture, the validated folder tree, an Extended Streaming History export,
and dated worldwide totals remain data follow-ups.

## November 27, 2026 — saved release comparison

[Compare two observed releases](RECORDING_CANDIDATES.md#compare-two-saved-releases)
using exact keys and recording metadata. The synthetic standard-to-deluxe
fixture covers resequencing, bonus tracks, conflicting metadata, duplicate
placements, and partial sources. Browse unobserved album tracks separately
when the saved source lacks them.

## November 27, 2026 — reusable set recipes

[Build a local set recipe](INTEGRATION_DESIGN.md#smart-collections-and-recipes)
in the explorer or CLI. Offline Chrome verified ordered sources, logical
playlist membership, partial-coverage errors, and loading and downloading a
recipe. The CLI verified the downloaded recipe and records its resolved
playlist members, coverage, and result order.

## November 26, 2026 — recording review history

The catalog can [save and revise an explicit pair decision](RECORDING_CANDIDATES.md#save-an-explicit-review).
The candidate report shows active reviews. Older decisions remain available
with their reasons. Synthetic coverage exercises reversed pair order,
idempotent retries, revisions, clearing, and preservation of placements.

## November 26, 2026 — owned-audio draft playlists

[Preview M3U text from saved playlists or collections](OWNED_AUDIO_PROJECTION.md)
using reviewed local file bytes. The draft retains repeated paths and member
order, lists unresolved placements, and records inventory and snapshot coverage.
Player imports and rekordbox preparation checks remain pilot work.

## November 26, 2026 — recording candidate review

[Compare an exact saved track or local reference](RECORDING_CANDIDATES.md)
with candidate Spotify tracks from a chosen snapshot. The report
shows release metadata, supporting and conflicting signals, and all observed
placements. It makes no provider requests. Live local removal and broader
release-family comparison remain open.

## November 26, 2026 — followed-artist history

Import [dated followed-artist captures](OPERATING_GUIDE.md#followed-artist-history)
and join exact artist IDs to saved library placements. Complete observations
establish follow, unfollow and refollow intervals. Partial captures preserve
what was seen. Synthetic tests exercise out-of-order imports, duplicate names,
featured credits, exact IDs, account validation and backup restoration. All
115 offline tests passed.

## November 26, 2026 — measured catalog queries

The [synthetic benchmark](STORAGE_DECISION.md#synthetic-query-benchmark) tested
two captures with 100,000 observed identities and up to 350,000 placements per
capture. Exact lookups use the identity index, and CLI search, set queries,
and comparisons materialize less data. Generate a single-snapshot explorer
with `view_catalog.py --snapshot ID`. All 113 offline tests passed.

## November 26, 2026 — logical playlist collections

The catalog groups split playlists by stable IDs with ordered members and an
optional active volume. [Browse, compare, or rank by collection](OPERATING_GUIDE.md#group-split-playlists)
using saved captures. The offline suite checks repeats across members, playlist
renames, missing and partial coverage, and collection reach. All 112 tests
passed. An offline Chrome fixture verified group order, totals, and active
volume labels.

## November 26, 2026 — manual song ratings

Edit or clear 1–5 ratings in the [catalog explorer](OPERATING_GUIDE.md#rate-songs),
then download and apply changes to SQLite. The explorer filters and sorts
ratings. Each exact identity shares its rating across snapshots. Tests verify
the CLI import, conflicting and invalid batches, and backup and restore. An
offline Chrome check exercised details, filtering, sorting, snapshot switching,
and the downloaded change file. All 111 offline tests passed.

## November 26, 2026 — catalog navigation and metadata visibility

Song details expose captured release, ISRC, genre, and album credit evidence
along with confirmed local file tags when supplied. The comparison can include
exact-identity placements from a broader same-account catalog snapshot. The
[catalog explorer](OPERATING_GUIDE.md#browse-the-saved-catalog) links songs and
playlists and can filter imported nested folders. The existing Spotifast
session had no account-scoped rootlist, so the real hierarchy still needs a
capture. See the [metadata guide](METADATA.md) for remaining audio enrichment.

## November 26, 2026 — metadata coverage and duration filters

The offline comparison supports numeric duration and playlist-count conditions,
sortable Album and Release date columns, and per-placement added dates. Existing
catalog snapshots support field coverage counts and a private metadata export.
Local inventory reads embedded MP3 DJ tags and WAV audio properties separately.
The [metadata guide](METADATA.md) covers current fields and the next audio
analysis and enrichment pilots.

## November 26, 2026 — recording genre enrichment

The separate [MusicBrainz pass](METADATA.md#musicbrainz-recording-genres)
reads imported captures, caches bounded recording genre lookups, and adds
source-dated evidence to the offline comparison. The live Spotify audit and
catalog are read-only inputs. Verified with 109 offline tests covering matching,
request budgets, resume, read-only cache use, and comparison rendering. Audio
analysis for BPM and key, rekordbox import, and artist and release tag
enrichment remain on the roadmap.

## November 26, 2026 — local file paths in playlist comparisons

Save dated filesystem inventories in a separate SQLite store and use a saved
scan to show candidate paths in the offline playlist comparison. Older audits
and inventory JSON remain usable. The preview shows incomplete folder coverage
and preserves all playlist placements. Basic MP3 tags can identify a candidate
whose filename differs from the title, and explicit file reviews carry across
scans by SHA-256. See the
[local inventory guide](LOCAL_INVENTORY.md#show-file-locations-in-a-saved-playlist-comparison).
The offline suite covers SQLite scan history, tag conflicts, confirmation
after a file move, and previews generated from saved evidence.

## November 26, 2026 — selected playlist capture and comparison

Pass a link, URI, or ID per `--playlist` to capture those playlists in a
resumable run. The run exports an importable snapshot, preserving Spotify's
local references, duplicate placements, and source coverage. Generate an
offline preview to compare in either direction, find shared tracks, or view
the union. This also works on a bounded selection from a full audit.
[Operating guide](OPERATING_GUIDE.md#capture-just-the-playlists-you-choose).

## November 26, 2026 — unavailable track and recovery report

`library.py availability` produces a private HTML report from an imported
capture. It lists unavailable placements, playable Spotify alternatives and
relinks, and local filename candidates when supplied with an inventory. The
report includes manual Spotify and SoundCloud searches for recovery leads.
See the [operating guide](OPERATING_GUIDE.md#unavailable-tracks-and-recovery).

Verified with 92 offline tests and a report from an existing catalog snapshot.
The catalog was opened read-only. A fresh Spotify capture and a personal local
inventory were outside this run.

## November 16, 2026 — offline checkpoint export and playlist capacity

`library.py export-checkpoint` exports committed rows and coverage from a
resumable audit without making Spotify requests. `library.py capacity` reports
historical playlist counts and estimated remaining slots, with an optional
comparison to an older capture. See the [operating guide](OPERATING_GUIDE.md#playlist-capacity).

Verified the bounded preview and exported a saved interrupted run into a
temporary copy of the historical catalog. The private baseline report contains
estimates and net changes where the evidence supports them. The original catalog
and checkpoint were unchanged. All 85 offline tests passed. No live Spotify
capture or account mutation was performed. The browser migrator's fresh
capacity preflight remains separate.

## November 16, 2026 — song scores and stream totals

[Song stats](OPERATING_GUIDE.md#song-stats) ranks observed songs by distinct
playlists and folder categories. It reports personal plays and dated worldwide
streams for Spotify and across imported services. The [worked example](EXAMPLES.md#rank-songs-and-import-stream-counts)
shows the scoring and stream fields. The [evidence model](EVIDENCE_AND_MODEL.md#evidence-behind-song-stats)
explains source coverage and the dates behind the join.

Validation covered 81 offline tests and a synthetic CLI run through the stream
importers, backup, restore, and reporting. A local report verified playlist
scoring against a saved partial audit. The implementation is complete. Refresh
the playlist and folder capture, import Extended Streaming History and available
dated worldwide totals, then check coverage on a small sample for a current
report.

## November 16, 2026 — original capacity handoff

**Initial task.** Use `Preview saved music.cmd` to check coverage in an existing
capture. The deliverable is a dated playlist capacity report from saved
evidence. If the existing capture is interrupted and cannot be imported, build
an offline checkpoint export first. The report should show playlist size,
coverage, and remaining slots where the recorded counts support an estimate.
This can start with the data already on disk.
[Implementation sequence and acceptance criteria](ROADMAP.md#next-work).

| Question | Current state |
|---|---|
| What happens at a rate limit? | The audit pauses and keeps committed pages in SQLite. The cooldown is saved. Resume the same run after it expires. The program requires a manual resume. |
| Does resume restart the scan? | Unchanged playlists reuse saved rows and continue at the last committed offset where applicable. Changed playlists are recaptured individually. Liked Songs requires rereading and validating the saved prefix, which uses requests. A mismatch restarts Liked Songs. Use a new audit for a separate dated capture. |
| Where do errors and progress go? | `RUN STATUS.txt` shows source progress, the latest failure, cooldown expiry, and resume instructions. `run.log.jsonl` keeps timestamped request, retry, failure, and checkpoint events. See the [operating guide](OPERATING_GUIDE.md#scan-and-resume). |
| Is there a diff between runs? | Import two captures and run `library.py compare` with their snapshot IDs. It reports placement and order changes, including how many copies remain when a track loses placements. Unread sources remain unknown. Comparison is a separate offline step. See the [comparison guide](OPERATING_GUIDE.md#catalog-queries-and-exports). |
| How do we investigate Liked Songs discrepancies? | Compare actual entries across the API, desktop, web, and phone where lists are available. Keep count-only evidence and device-specific gaps explicit. Use the read-only audio inventory for selected local folders. See [historical observations](HISTORICAL_OBSERVATIONS.md) and [local inventory](LOCAL_INVENTORY.md). |
| What can I visualize? | The read-only viewer supports search and playlist/snapshot selection. The bounded preview can browse completed sources from a saved run. Full-scale import and browsing, capacity, broader overlap views, and duplicate review remain work items. See [preview and folders](OPERATING_GUIDE.md#preview-and-folders). |
| How does Smarter Playlists fit? | Build and rerun union, intersection, and difference recipes in the saved explorer or CLI. See [integration design](INTEGRATION_DESIGN.md#smart-collections-and-recipes). |
| How does this help with DJing or a central hub? | The catalog retains duration and supplied source metadata. Local filename and optional WAV duration can help surface file candidates. Verified recording matches, BPM/key analysis, cues, rekordbox exports, and player integration are roadmap work. See the [DJ workflow](DJ_LIBRARY_WORKFLOW.md). |
| What can we do about Spotify's 10k limit? | Keep the larger collection in the catalog and curate numbered Spotify playlists within a folder. The per-playlist limit still applies. Automatic splitting and publishing are planned. See [playlist curation](PLAYLIST_CURATION.md). |

## November 6, 2026 — duplicate counts in snapshot comparisons

Offline snapshot comparisons show the remaining count for each observed track
key that lost placements. The catalog reports these counts for sources with
complete coverage and identified rows in both captures. The reference review
records the Spotify Dedup behavior observed in the hosted build and how it
differs from the public source. [Operating guide](OPERATING_GUIDE.md#catalog-queries-and-exports) · [Spotify Dedup review](REFERENCE_PROJECTS.md#spotify-dedup)

Validation covered 77 offline tests, including retained playlist copies,
removed Liked Songs membership, and unknown coverage. A synthetic CLI run
also verified the count reported by `library.py compare`.

## November 5, 2026 — playlist curation and catalog priorities

An initial owner-reported check found native folder shuffle working on mobile
and desktop. The [curation guide](PLAYLIST_CURATION.md) records the numbered
volume workflow and a pilot for nesting, local tracks, and larger collections.
Playback across deep trees and very large folders still needs device testing.

The personal SQLite catalog is the primary development track. The first milestone
is a capacity report grounded in saved evidence. The browser migrator stays
available for specific repairs, with the file bridge and automatic publishing
lower in the delivery order. This is a documentation update in both repositories.

Validation passed 77 catalog tests, 65 migrator tests, and a synthetic SQLite
import and reopen at [190,000 placements](PLAYLIST_CURATION.md#how-the-limits-apply).

## Continue here

1. Expand the saved capture and validate an account-matched folder tree.
   Refresh the song-stats inputs when the dated listening and worldwide totals
   are available.
2. Try a category with two direct sibling volumes in Spotify. Use the
   [capacity and volume guide](PLAYLIST_CURATION.md#one-category-playback-pilot)
   to check the desktop and phone separately.
3. Review one concrete local-track replacement or near-capacity repair using
   the [shared integration roadmap](CATALOG_MIGRATOR_ROADMAP.md). The browser
   checks selected playlist scope and fresh capacity before writes.
4. Use the [benchmarks](STORAGE_DECISION.md#synthetic-query-benchmark) to guide
   heavier import and report work. An owned-audio or rekordbox pilot can run
   independently once the sample and target device are selected.

## Current publication status

The [catalog's feature list](../README.md#what-works-today) covers the published
commands and explorer. The [shared delivery status](CATALOG_MIGRATOR_ROADMAP.md#catalog-delivery-status)
tracks catalog and migrator integration. The [song-stats inputs](OPERATING_GUIDE.md#song-stats)
still require a further data refresh after the saved checkpoint import.

## October 27, 2026 — DJ goal alignment and publication

The [DJ library workflow](DJ_LIBRARY_WORKFLOW.md) now records the shared goal:
a deeply organized, tagged library for DJing, probably through rekordbox.
README, roadmap, library-intelligence, integration, and shared coordination docs
link to its tagging, exact-version identity, preparation-preservation, and pilot
acceptance requirements. The sibling migrator's README, plan, context, and work
status retain its separate Spotify execution role and link to this design.

A small authorized local-audio pilot can progress independently of full Spotify
coverage or the bridge. Rekordbox adapters, analysis, tag writing, musical
recipes, and readiness tracking remain planned. Optional Obsidian use edits the
same Markdown or keeps private research separately; both repositories ignore
local `.obsidian/` settings. No vault or plugin was installed.

This follow-up changes documentation and ignore rules only. Publishing it does
not populate a database, import into rekordbox, or change Spotify. The earlier
preservation record below remains historical context.

Publication checks: 11 catalog tests and 65 sibling migrator tests passed;
added local/cross-repository links and anchors and Git whitespace checks passed.

## Preserved work

The local changes were uncommitted while main was one commit behind origin/main.
The missing upstream integration roadmap was incorporated before publishing the
local work. No evidence established why earlier work had been left uncommitted.

- Dated shadow-album navigation observation and private-context contributor guidance.
- Database-first library intelligence design, enrichment provenance, continuing
  refresh, multi-playlist exploration, DJ candidates, and artist/album placement.
- Capture SQLite versus historical catalog SQLite versus browser recovery storage.
- Versioned discovery handoff requirements retaining source coverage, negative
  observations, occurrence order, duplicates, identity uncertainty, and freshness.

This pass changes documentation only in this repository. Personal context,
credentials, captures, generated reports, and databases remain outside commits.

## Validation and linked impact

`python -m unittest test_library.py`: 11 tests passed on October 27.
The sibling migrator's `npm test`: 65/65 passed, covering persistent recovery and
failure gates with offline fixtures. No authenticated scan, database population,
Spotify mutation, or deployment was performed. The previously recorded October 22
browser smoke test was synthetic and was not rerun in this preservation pass.

Both repositories were reviewed. The migrator recovery is independent of catalog
completion; no catalog runtime/schema change or shared runtime is required.
