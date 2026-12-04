# Storage decision: SQLite for the local catalog

Reviewed on 2026-09-30 against the “Compare database options” discussion and current source. Decision: retain SQLite as the primary local catalog and resumable-capture store. Alternatives have been considered at the architecture level; this is not a benchmark of every engine or a claim that future workloads have already been tested.

## Why it fits

The current workload is one account's local historical metadata: snapshots, sources, ordered occurrences, memberships, and coverage evidence. Relational constraints and transactions fit those relationships. Python's standard-library `sqlite3` keeps installation simple without a database service. A larger track count alone is not a reason to replace the engine; measure actual history size, latency, memory use, and write contention.

`library.py` currently has schema version 1, foreign-key enforcement, an indexed item lookup, transactional imports, read-only query connections, and consistent backup/restore with checksums and integrity checks. The operational scan database and historical catalog are separate formats; they are not interchangeable. Raw JSON remains source evidence/interchange, CSV remains a report format, and migration journals remain separate evidence. A SQLite commit cannot make Spotify writes transactional.

SQLite's [deployment guidance](https://www.sqlite.org/whentouse.html) supports device-local application storage and notes one writer per database at a time. Remote clients can still use an application API with SQLite local to that server. Multiple jobs can serialize short writes; mobile access, hosting, or multiple users alone do not mandate an engine change. They do require explicit authentication, isolation, availability, and sync design, which this project does not currently implement.

## Song stats storage — November 16, 2026

Existing version 1 catalogs remain readable. The [stream import commands](OPERATING_GUIDE.md#song-stats)
create optional `listening_events` and `worldwide_streams` tables when first
used. Imports commit atomically and retain earlier observations. Personal
events are keyed by service and event identity. Worldwide counts are keyed by
service, observed track key, and as-of date. Reimporting identical observations
is idempotent. A conflicting CSV event or same-date total rolls back its import.

The report calculates scores and sums on demand. The track list comes from a
membership snapshot, and the separate hierarchy database contributes the
account-matched category evidence. Keep hierarchy backups alongside the catalog
archive. The archive includes the optional stream tables. Spotify export ZIPs,
IP addresses, and other unused personal fields are outside these tables.
Generated JSON reports are private outputs.

## Alternatives and their place

| Approach | Decision for this project | Revisit when |
|---|---|---|
| SQLite | Selected operational catalog; retain relational evidence and occurrence ordering | Measured contention, deployment, or dataset requirements exceed the local design |
| PostgreSQL | Leading candidate for a future shared server database, not a current dependency | Concurrent writes cannot practically queue, several app servers need shared state, or central administration/isolation is required |
| MySQL/MariaDB | Viable server alternatives; no current project requirement favors them over the local engine | Deployment or team requirements favor their ecosystem; compare then rather than assuming inferiority |
| Supabase | Hosted PostgreSQL/service option, not a separate database model | Authorized cloud deployment needs its API/auth/operations features; review privacy, cost, access, and backup responsibilities |
| DuckDB | Optional downstream analytics engine, not a planned replacement for catalog state | Large listening-history or analytical exports justify it through measured queries |
| JSON files | Retain raw snapshots and versioned interchange; not the only membership/history query store | New source adapters need faithful raw evidence |
| CSV / Parquet | CSV exists for inspection/export; Parquet could support analytical datasets | Typed columnar exports materially help larger analytics and an approved dependency is justified |
| MongoDB | Document storage is possible, but incoming Spotify JSON alone does not justify it | A distinct document-centric workload outweighs occurrence joins, constraints, and server operations |
| Redis | Potential cache, not the authoritative historical catalog | A measured cache need appears; define invalidation and persistence requirements separately |
| IndexedDB | Potential browser cache/offline state, not the current historical catalog | A browser client needs structured persistence; define export, eviction, recovery, and sync explicitly |
| LMDB / RocksDB | Embedded key/value alternatives, with no present advantage established | A measured key/value workload warrants rebuilding relational indexes and integrity logic |

[DuckDB's documentation](https://duckdb.org/docs/stable/connect/concurrency) describes an analytical concurrency model; do not simplify that into “it cannot do transactions.” [PostgreSQL's concurrency documentation](https://www.postgresql.org/docs/current/mvcc.html) is a starting point for a server evaluation. No alternative service or package was installed or configured by this review.

## Cross-project storage status — October 27, 2026

The October 22 browser recovery implementation did not extend or populate this
Python database, change its schema, or optimize its query paths. The October 27
refresh updates plans/docs only. Keep these stores and their guarantees distinct:

| Store | Implemented role | Boundary |
|---|---|---|
| Per-run capture SQLite | Committed source rows and resumable capture state | Operational run format; not interchangeable with the historical catalog |
| Historical catalog SQLite | Imported immutable snapshot history and local queries | Existing schema/query implementation; useful real coverage and scale validation remain work |
| Browser IndexedDB | Persisted ordered URI/version/page checkpoints and selected-input draft | Recoverable preview cache; site data can be evicted or cleared; never execution authority |
| Browser session storage / memory | Explicit fallback when IndexedDB is unavailable | Weaker recovery, reported in the UI; not a durable backup |
| Browser local storage | Client-scoped cooldown state and existing browser auth configuration | Separate from preview contents and from Python storage; changing origin does not transfer it |
| Migration journals | Existing guarded Python executor journal | Browser equivalent and catalog journal interchange are not implemented |

The [catalog delivery order](ROADMAP.md#next-work) starts with saved evidence,
historical import, and playlist capacity reporting. Measure report and
exact-instance query cost before expanding browsing. The current
lookup/set/compare paths materialize snapshot rows despite the existing
exact-instance index. Use the historical catalog for these queries and keep
browser recovery and any later repair handoff separate.

## Spotify audit checkpoint memory

SQLite commits each occurrence page and its resume state together. Playlist
details, page totals, and pagination state stay in the checkpoint. Raw captured
item responses live in ordered occurrence rows. Excluding embedded track pages
from playlist metadata keeps routine checkpoint writes smaller.

The legacy reader decodes one playlist source at a time. The first compact
save archives the previous state and snapshot metadata beside the run database.
The synthetic regression verifies bounded loading and byte-for-byte archival.
Live process memory across resume, subsequent checkpoints, and optional export
needs a separate measurement. [Scan and resume](OPERATING_GUIDE.md#scan-and-resume).

## Work before changing engines

- Repeat the benchmark when storage or query behavior changes. Measure raw
  import and report costs before considering a change of database engine.
- Keep the evidence model explicit: recordings, releases, provider instances, owned files, occurrences, and candidate/review decisions remain separate. A relationship graph can be represented with relational tables; the term “graph” does not itself require a graph database. Changing engines cannot fix identity or incomplete-coverage mistakes.
- Add schema migrations only when needed, with version checks, a verified backup, preservation of older evidence, and synthetic upgrade/restore tests. A PostgreSQL move would need explicit type, constraint, SQL, ID, transaction, and backup conversion checks; it is not an automatic file conversion.
- Keep active databases on supported local storage through `storage_paths.py`. Use consistent verified archives for transfer/backup, not simultaneous edits to a cloud-synced or network-shared live file. [WAL](https://www.sqlite.org/wal.html) may improve reader/writer coexistence but still has one writer and extra files/checkpoint considerations; it is not enabled by this decision or a multi-machine sync mechanism.

## Synthetic query benchmark

The benchmark creates two temporary snapshots with repeated placements, local
references and an unread source. Run it with Python 3.11 or newer. The memory
pass reports peak traced Python allocations, excluding SQLite's native memory
and the OS cache. Reported timings are individual local runs on Windows/Python
3.13, with fixture creation included in each import measurement.

```powershell
python benchmark_catalog.py
python benchmark_catalog.py --trace-memory
python benchmark_catalog.py --repeats 250000
```

At 100,000 identities and 190,000 placements per snapshot, the database occupied
284 MiB. Compare the prior code at commit `327d07c` with the indexed exact lookup,
streaming substring scan, projected set query and per-source comparison.

| Operation | Before | Updated |
|---|---:|---:|
| Exact observed key | 2.01 s via substring search | 0.0003 s via identity index |
| Substring search | 1.98 s | 1.32 s |
| Two-volume intersection | 1.80 s | 0.064 s |
| Snapshot comparison | 3.78 s | 0.83 s |
| Song stats | 1.71 s | 1.87 s |

The traced comparison peak fell from 472 to about 25 MiB. The traced
intersection fell from 232 to about 6 MiB. The import still took about 5–6
seconds per snapshot with a traced peak of about 196 MiB. With 350,000
placements per snapshot, imports took roughly 8 seconds, the comparison 1.64
seconds, and the database occupied 524 MiB.

### Explorer generation and browser memory

The explorer writes placements one at a time and embeds a separate JSON block
for each snapshot. The browser parses placements for the selected snapshot.
The full-history file still contains all snapshots. Use `view_catalog.py
--snapshot ID` to generate a smaller file with one capture.

On one Windows run with two synthetic snapshots of 110,001 placements each,
the full-history file occupied about 51 MiB. The comparison used the same
SQLite file before and after the change. Python data excludes native SQLite
allocations. Chrome heap data is V8 heap after garbage collection, excluding
other browser memory and the on-disk HTML.

| Measurement | Before | Updated |
|---|---:|---:|
| Full-history Python allocation peak | 552.6 MiB | 0.17 MiB |
| Full-history generation with allocation tracing | 28.45 s | 29.62 s |
| Full-history Chrome V8 heap | 48.0 MiB | 24.3 MiB |
| Full-history Chrome DOM ready | 0.535 s | 0.441 s |
| Single-snapshot file size | 25.65 MiB | 25.54 MiB |

Reproduce HTML generation measurements with
`python benchmark_catalog.py --repeats 10001 --explorer --trace-memory`.

The browser keeps preview checkpoints in IndexedDB and saves repair evidence
in account-scoped browser storage. The catalog uses SQLite for historical
snapshots and archived repair outcomes. The apps exchange versioned JSON files
through the [integration workflow](INTEGRATION_DESIGN.md#catalog-to-migrator-discovery-handoff).
