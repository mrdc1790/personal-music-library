# Catalog and browser migrator integration roadmap

Updated December 3, 2026. The [catalog roadmap](ROADMAP.md#next-work) owns the offline
checkpoint export and the capacity report backed by saved playlist evidence.

## Catalog delivery status

The catalog supports offline checkpoint export, historical capacity reports,
selected playlist captures, saved previews, snapshot imports, and
[song stats](OPERATING_GUIDE.md#song-stats).
Refreshing song stats with current coverage is a separate data task. The
browser supports one-playlist repairs and fresh capacity preflight, with
offline coverage for near-capacity cases. The historical track-pair handoff now
works through the catalog CLI and browser review. [Try the synthetic walkthrough](EXAMPLES.md#review-a-saved-track-pair-in-the-browser-migrator).

## Current priority

Continue manual New Music Friday curation with
[Spotify folder playback and playlist volumes](PLAYLIST_CURATION.md). The
separate migrator remains useful for reviewed track and release repairs.
Use historical placement review for a concrete repair, then measure how much it
helps before using imported rows to reduce fresh Spotify reads.

## Implementation checkpoint — October 27, 2026

The browser now implements IndexedDB preview checkpoints, account-scoped resume,
stop controls, progress counters, and bounded rereads of changing playlists.
This recovery works independently of the catalog and is covered by 65 offline
tests. It is not a catalog bridge, recording resolver, or durable mutation journal.
The catalog runtime/schema were unchanged; its 11 catalog tests pass.
Authenticated acceptance and useful real capture/import coverage remain pending.

The ordered phases below remain the shared integration sequence. Measure local
exact-instance queries during the manual trial, before implementing the contract.
The [discovery handoff](INTEGRATION_DESIGN.md#catalog-to-migrator-discovery-handoff)
keeps imported review separate from fresh browser discovery. Reuse requires
the later coverage-aware validation phase.
Outcome export/import remains a separate planned phase, not browser rollback.

See [work status](WORK_STATUS.md) for this preservation pass and next actions.

## Decision and ownership

Measure a representative manual repair before expanding to current-preview reuse.

- **Personal Music Library:** discovery, capture provenance, coverage, historical
  snapshots, reviewed identity evidence, and long-term outcome history.
- **[Spotify Playlist Migrator](https://github.com/mrdc1790/spotify-shadow-release-migrator):**
  preferred future interface for reviewed execution against current Spotify state.
- **Current Python migration engine:** remains available under its existing
  restrictions, approval gates, offline-test status, and journal/rollback rules.
  The browser is not its frontend. Do not remove or relax those restrictions.
  Decide whether to retire its execution path only after the browser workflow
  proves the required capability and recovery coverage.

Keep each repository independently runnable. No shared credentials, runtime
storage, cross-repository imports, or combined application are needed for the
first bridge. Discovery evidence travels by export/import, with result exchange
tracked as a separate phase.

## Ordered work and acceptance

1. **Align documentation — completed by this documentation update.**
   Both READMEs link here and distinguish current behavior from intended
   ownership. The catalog's existing migration commands remain documented.
2. **Validate a manual repair workflow when needed.** A one-playlist Spotify
   track repair has been piloted. Local-file replacements and near-capacity
   live acceptance still need separate cases.
   Start with useful saved coverage from the catalog's capacity milestone.
   Respect cooldowns and retain partial coverage as unknown.
   Identify a candidate from saved evidence, manually enter source/destination
   into the browser, review the preview, and retain the outcome.
   Start with synthetic/offline checks. Any live mutation requires explicit
   authorization, initially on a disposable playlist with verified capacity.
   Record manual friction, coverage, request counts, pages, retries, cooldown
   time, lookup latency, imported rows, and memory.
3. **Version historical discovery evidence — implemented.** The v1 file holds
   an exact track pair, account and capture provenance, source versions, coverage,
   and every observed placement. It preserves failed and empty sources and omits credentials.
4. **Review an export locally in the browser — implemented.** The importer checks
   account, version, counts, positions, and coverage before showing historical
   source and destination occurrences. Import makes zero requests. Build a
   current preview separately and explicitly confirm any execution.
5. **Return execution evidence — planned.**
   Browser exports actual outcomes; catalog imports them as append-only history.
   Preserve proposal/mapping IDs, attempted actions, verification outcomes,
   affected collections, timestamps, and available pre/post version evidence.
   Distinguish proposed, attempted, verified, failed, and unknown outcomes,
   including partial writes. A browser session checkpoint is not a durable
   mutation journal. Test a synthetic round trip, interrupted runs, duplicate
   result imports, and contradictory or incomplete outcomes. Do not present
   history import as rollback or proof of device synchronization.
6. **Consider incremental preview and engine consolidation — later.**
   Only after measuring the basic workflow, design coverage-aware reuse:
   refresh the editable-playlist manifest, check fresh versions for previously
   covered playlists, and read changed/new/unread sources. Unchanged complete
   negatives matter as well as positive matches. Recheck selected Liked Songs
   separately; historical absence cannot establish current absence.
   Retain fresh execution preflight and replacement verification.
   Use the existing exact-identity index for narrow SQL lookups before making
   scale promises. Compare the two executors' capabilities and recovery
   guarantees before deciding whether to deprecate Python execution.
   A local API or shared runtime is a separate future decision.

## Invariants

- Preserve duplicate source occurrences plus pre-existing destination occurrences.
  Migration, recording grouping, preferred-release selection, and deduplication
  are separate decisions.
- Unreadable, partial, stale, or conflicting evidence is not an empty collection,
  a removal signal, or permission to proceed.
- Imported captures cannot bypass current coverage, identity, confirmation,
  add-before-remove, or verification gates. Each engine retains its own rules.
- The browser's capacity preflight checks fresh total items plus every temporary
  addition in each target before starting any writes. If room is unknown or
  insufficient, stop with the source occurrences intact. Preserve the
  add-and-verify-before-remove order. [Spotify save-limit FAQ](https://community.spotify.com/forum/en/kb/articles/792-is-there-a-save-limit-on-spotify).
- Metadata similarity and album positions do not prove identical recordings.
  Keep remixes, live versions, clean/explicit editions, edits, and remasters
  distinct unless deliberately reviewed as substitutions.
- Spotify has no cross-playlist transaction. Record partial outcomes honestly;
  neither a handoff nor an HTTP success guarantees rollback or final correctness.
- Full endpoint traversal is endpoint-scoped evidence, not a filesystem inventory,
  phone-download verification, or universal client reconciliation.
- Development apps owned by one developer share quota; separate Client IDs
  are not an independent quota workaround. No guaranteed scan-time improvement
  or concurrency increase is assumed.

## Related plans

The [DJ library workflow](DJ_LIBRARY_WORKFLOW.md) records the shared long-term
goal of a deeply organized, tagged library, with rekordbox as the leading target.
Local-audio tagging and preparation can be piloted independently of this bridge.
Spotify instance replacements do not move audio, prove equivalent edits, or
authorize changing file tags, cues, grids, or rekordbox state. Obsidian remains
an optional documentation/notes surface, not another integration dependency.

The [catalog roadmap](ROADMAP.md) owns the broader catalog, resolver, local-file,
and music-hub priorities. This integration track does not move those features
ahead of useful coverage and browsing.

The browser's [current recovery plan and historical performance/design note](https://github.com/mrdc1790/spotify-shadow-release-migrator/blob/main/UPDATED_PLAN.md)
retains its benchmark corrections and technical research. Use this roadmap for
shared phase ordering and that plan for browser acceptance details; historical
links are not live validation.
The [Python migration guide](MIGRATION.md) remains authoritative for that engine's
current commands and restrictions.
