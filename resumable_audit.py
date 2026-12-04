"""Durable read-only audit. Source checkpoints and rows commit together in SQLite."""
import argparse
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import audit
from audit_checkpoint import archive_embedded_pages, playlist_metadata, read_state
from storage_paths import data_root
from spotify_config import spotify_client_id


def playlist_id(value):
    candidate = value.strip().removeprefix('spotify:playlist:')
    parsed = urlsplit(candidate)
    if parsed.scheme == 'https' and parsed.netloc.lower() == 'open.spotify.com':
        match = re.fullmatch(r'/(?:intl-[a-zA-Z-]+/)?playlist/([a-zA-Z0-9]{22})/?', parsed.path)
        if match:
            candidate = match[1]
    if re.fullmatch(r'[a-zA-Z0-9]{22}', candidate):
        return candidate
    raise argparse.ArgumentTypeError('Expected a Spotify playlist link, URI, or ID.')


def utc():
    return datetime.now(timezone.utc).isoformat()


def signature(entry):
    track = (entry.get('item') if 'item' in entry else entry.get('track')) or {}
    return [track.get('id'), track.get('uri'), (track.get('linked_from') or {}).get('id'),
            entry.get('added_at'), entry.get('is_local', track.get('is_local', False))]


@contextmanager
def run_lock(folder):
    handle = (folder / 'run.lock').open('a+b')
    try:
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            if os.fstat(handle.fileno()).st_size == 0:
                handle.write(b'0'); handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise RuntimeError('This run is already open in another process.') from None
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        handle.close()  # OS releases the lock, including after a crash.


@contextmanager
def open_refresh_baseline(folder):
    database = Path(folder) / 'library.sqlite'
    if not database.is_file():
        raise ValueError('Refresh baseline must be a resumable audit folder containing library.sqlite.')
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        revision = db.execute('PRAGMA data_version').fetchone()[0]
        try:
            state, _ = read_state(db)
        except sqlite3.OperationalError as error:
            if 'no such table' not in str(error):
                raise
            state = None
        state = state or {}
        status = state.get('status', '')
        if (state.get('version') != 1 or not state.get('created_at')
                or not state.get('account_id') or state.get('selected_playlists')
                or not state.get('discovery_complete')
                or state.get('sources', {}).get('liked', {}).get('status') != 'complete'
                or (status != 'partial' and not status.startswith('completed'))):
            raise ValueError('Refresh baseline must be a finished full-library audit. Resume unfinished audits first.')
        # Keep only the evidence needed for reuse while the new audit runs.
        candidates = {}
        for key, source in state['sources'].items():
            count = source.get('count')
            metadata = source.get('metadata', {})
            if (key != 'liked' and source.get('status') == 'complete' and not source.get('next')
                    and source.get('completed_at') and metadata.get('snapshot_id')
                    and type(count) is int and count >= 0 and count == source.get('total')):
                candidates[key] = dict(count=count, completed_at=source['completed_at'],
                                       snapshot_id=metadata['snapshot_id'], name=metadata.get('name'))
        baseline = {key: state[key] for key in ('account_id', 'client_id', 'created_at')}
        baseline['sources'] = candidates
        del state
        yield db, baseline, revision


class Run:
    def __init__(self, folder, client_id=None, selected_playlists=None, refresh_from=None):
        self.folder = Path(folder).resolve()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.rows = audit.DiskRows(self.folder / 'library.sqlite')
        self.db = sqlite3.connect(self.rows.path)
        self.db.execute('CREATE TABLE IF NOT EXISTS run_state (id INTEGER PRIMARY KEY, data TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, data TEXT)')
        self.state, self.legacy_embedded = read_state(self.db)
        if self.state is not None:
            if self.state.get('version') != 1:
                raise RuntimeError('Unsupported run checkpoint version.')
        else:
            if not client_id or len(self.rows):
                raise RuntimeError('Not a resumable run. Legacy backups remain untouched; create a new run.')
            self.state = dict(version=1, client_id=client_id, created_at=utc(), status='ready',
                              sources={}, manifest=[], discovery_complete=False, discovery_next='me/playlists?limit=50',
                              discovery_total=None, discovery_seen=[], cooldown_until=0, account_id=None)
            if selected_playlists:
                self.state.update(selected_playlists=list(selected_playlists),
                                  manifest=[dict(id=key) for key in selected_playlists], discovery_next=None)
            if refresh_from is not None:
                self.state['refresh_from'] = str(refresh_from)
            self.save()
        self.write_status()

    def close(self):
        self.db.close()

    def save(self):
        if self.legacy_embedded:
            archive = archive_embedded_pages(self.db, self.folder)
            self.legacy_embedded = False
            print(f'Archived previous checkpoint metadata: {archive.name}', flush=True)
        self.state['updated_at'] = utc()
        self.db.execute('INSERT OR REPLACE INTO run_state VALUES(1,?)', (json.dumps(self.state),))
        self.db.execute('INSERT OR REPLACE INTO metadata VALUES(?,?)', ('snapshot', json.dumps(self.snapshot(False))))
        self.db.commit()

    def snapshot(self, include_rows=True):
        s = self.state
        result = dict(created_at=s['created_at'], status=s['status'], account_id=s.get('account_id'),
                      client_id=s['client_id'], api_mode='development', errors=[], track_checks={},
                      liked_exported=s['sources'].get('liked', {}).get('status') == 'complete', playlists=[])
        if s.get('selected_playlists'):
            result['selected_playlists'] = s['selected_playlists']
        for meta in s['manifest']:
            source = s['sources'].get(meta['id'], {})
            playlist = dict(metadata=source.get('metadata', meta), exported=source.get('status') == 'complete')
            if source.get('reused_from_created_at'):
                playlist.update(reused_from_created_at=source['reused_from_created_at'],
                                completed_at=source['completed_at'], validated_at=source['validated_at'])
            result['playlists'].append(playlist)
            if source.get('error'):
                result['errors'].append(meta.get('name', meta['id']) + ': ' + source['error'])
        if s.get('last_error') and s['status'] != 'completed API export; hidden original IDs remain unknown':
            result['errors'].append(s['last_error'])
        if include_rows:
            result['occurrences'] = self.rows
        return result

    def export_json(self):
        path = self.folder / 'snapshot.json'
        if self.state.get('selected_playlists'):
            audit.write_json(path, self.snapshot())
        else:
            audit.export_report(self.folder, self.snapshot())
        print('Catalog snapshot:', path, flush=True)

    def event(self, kind, **fields):
        record = dict(time=utc(), event=kind, **fields)
        with (self.folder / 'run.log.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + '\n')

    def write_status(self):
        s = self.state
        lines = ['Personal Music Library — resumable audit', 'Status: ' + s['status'],
                 'Updated: ' + s.get('updated_at', ''), 'Folder: ' + str(self.folder),
                 'Request at last checkpoint: ' + s.get('current_request', 'none'),
                 'Last failure: ' + (s.get('last_error') or 'none')]
        if s.get('cooldown_until', 0) > time.time():
            lines.append('Do not resume before: ' + datetime.fromtimestamp(s['cooldown_until'], timezone.utc).astimezone().isoformat())
        lines += ['Resume: double-click Resume this audit.cmd in this folder.',
                  'No automatic retry after exit. Close/reopen or Ctrl+C preserves committed pages.',
                  'Counts are placements, not unique recordings. Incomplete sources are not complete backups.']
        manifest = s['manifest']
        if s.get('selected_playlists'):
            lines.append('Scope: only the selected playlists.')
        else:
            lines.append('Liked Songs has no version token; prefix revalidation is required on resume.')
            manifest = manifest + [dict(id='liked', name='Liked Songs')]
        if s.get('refresh_from'):
            reused = sum(item.get('status') == 'complete' and bool(item.get('reused_from_created_at'))
                         for item in s['sources'].values())
            lines.append(f'Refresh baseline: {s["refresh_from"]}')
            lines.append(f'Playlists reused from baseline: {reused}')
        lines += ['', 'Sources:']
        for meta in manifest:
            item = s['sources'].get(meta['id'], {})
            name = item.get('metadata', {}).get('name') or meta.get('name', meta['id'])
            lines.append(f"{item.get('status', 'pending')} | {name} | "
                         f"{item.get('count', 0)}/{item.get('total', '?')} | {item.get('error', '')}")
        audit.write_json(self.folder / 'status-summary.json', dict(
            status=s['status'], completed=sum(x.get('status') == 'complete' for x in s['sources'].values()),
            known_sources=len(manifest), discovery_complete=s['discovery_complete']))
        (self.folder / 'RUN STATUS.txt').write_text('\n'.join(lines), encoding='utf-8')

    def checkpoint(self, event, **fields):
        self.save()
        self.event(event, **fields)
        self.write_status()

    def clear_source(self, key, meta=None):
        # Clearing old rows and resetting progress are one transaction.
        self.db.execute('DELETE FROM occurrences WHERE source=?', (key,))
        self.state['sources'][key] = dict(status='pending', count=0, total=None, seen=[],
            next=('me/tracks?limit=50&market=from_token' if key == 'liked' else f'playlists/{key}/items?limit=50&market=from_token'),
            metadata=meta or {}, started_at=utc())
        self.checkpoint('source_reset', source=key)

    def request(self, api, path):
        # Log endpoint + pagination only, never Authorization, OAuth URLs, or tokens.
        parsed = urlsplit(path)
        query = parse_qs(parsed.query)
        location = parsed.path + ' ' + urlencode({k: query[k][0] for k in ('offset', 'limit') if k in query})
        self.state['current_request'] = location
        self.event('request', endpoint=location)
        try:
            value = api.get(path)
        except BaseException as error:
            self.event('request_failed', endpoint=location, error=str(error) or type(error).__name__)
            raise
        self.event('request_succeeded', endpoint=location)
        return value

    def discover(self, api):
        s = self.state
        while not s['discovery_complete']:
            path = s['discovery_next']
            if path in s['discovery_seen']:
                raise RuntimeError('Playlist discovery repeated a page; start a fresh run for changed membership.')
            page = self.request(api, path)
            items = page.get('items')
            if not isinstance(items, list):
                raise RuntimeError('Playlist discovery omitted items.')
            if s['discovery_total'] is not None and page.get('total') != s['discovery_total']:
                raise RuntimeError('Playlist list changed during discovery. Start a fresh run; this run is retained.')
            s['discovery_total'] = page.get('total')
            ids = {p['id'] for p in s['manifest']}
            if any(not p.get('id') or p['id'] in ids for p in items) or len({p['id'] for p in items}) != len(items):
                raise RuntimeError('Duplicate/missing playlist ID during discovery; cannot trust this page.')
            s['manifest'].extend(playlist_metadata(item) for item in items)
            s['discovery_seen'].append(path)
            s['discovery_next'] = page.get('next')
            s['discovery_complete'] = not s['discovery_next']
            if s['discovery_complete'] and s['discovery_total'] != len(s['manifest']):
                raise RuntimeError('Playlist discovery count mismatch.')
            self.checkpoint('discovery_page', count=len(s['manifest']))

    def collect(self, api, key, name, label, session_started):
        source = self.state['sources'][key]
        started = time.monotonic()
        initial_count = source['count']
        while source['next']:
            path = source['next']
            if path in source['seen']:
                raise RuntimeError('Repeated source page; source remains incomplete.')
            try:
                page = self.request(api, path)
            except audit.SpotifyServerError:
                parsed = urlsplit(path); query = parse_qs(parsed.query)
                if int(query.get('limit', ['0'])[0]) <= 10:
                    raise
                query['limit'] = ['10']
                source['next'] = parsed._replace(query=urlencode(query, doseq=True)).geturl()
                self.checkpoint('smaller_page', source=key)
                continue
            items = page.get('items')
            if not isinstance(items, list):
                raise RuntimeError('Missing items; source remains incomplete.')
            if source['total'] is not None and source['total'] != page.get('total'):
                self.clear_source(key, source['metadata'])
                raise RuntimeError('Source total changed; source reset. Resume when edits have stopped.')
            total = page.get('total')
            count = source['count'] + len(items)
            if not isinstance(total, int) or count > total or (not page.get('next') and count != total):
                raise RuntimeError('Page count mismatch; invalid page not committed.')
            for i, entry in enumerate(items, source['count']):
                row = audit.occurrence(key, name, i, entry)
                self.db.execute('INSERT INTO occurrences VALUES(?,?,?,?,?)',
                    (key, i, row['returned_id'], row['original_id'], json.dumps(row, ensure_ascii=False)))
            source.update(count=count, total=total, next=page.get('next'), status='capturing')
            source['seen'].append(path)
            self.checkpoint('page_saved', source=key, count=count, total=total)
            now = time.monotonic()
            elapsed = timedelta(seconds=int(now - session_started))
            progress = f'{count:,}/{total:,} placements checkpointed'
            estimated = ''
            if count > initial_count and count < total:
                remaining = (now - started) * (total - count) / (count - initial_count)
                estimated = f' | ~{timedelta(seconds=round(remaining))} left in source'
            print(f'[{label} | session {elapsed}] {name}: {progress}{estimated}', flush=True)

    def validate_liked_prefix(self, api):
        source = self.state['sources']['liked']
        count = source['count']
        if not count:
            return True
        print(f'Revalidating {count:,} saved Liked Songs entries before resuming...', flush=True)
        path = 'me/tracks?limit=50&market=from_token'
        position = 0
        seen = set()
        while position < count:
            if not path or path in seen:
                return False
            seen.add(path)
            page = self.request(api, path)
            if page.get('total') != source['total'] or not isinstance(page.get('items'), list) or not page['items']:
                return False
            for entry in page['items']:
                if position == count:
                    break
                saved = self.db.execute('SELECT data FROM occurrences WHERE source=? AND position=?', ('liked', position)).fetchone()
                if not saved or signature(json.loads(saved[0])['raw']) != signature(entry):
                    return False
                position += 1
            path = page.get('next')
            self.event('liked_prefix_validated', count=position, total=count)
            print(f'Liked Songs prefix checked: {position:,}/{count:,}', flush=True)
        source['prefix_validated_at'] = utc()
        self.checkpoint('liked_prefix_matches', count=count)
        return True

    def reuse_playlist(self, baseline, key, current, name):
        db, state, revision = baseline
        source = state['sources'].get(key, {})
        count = source.get('count')
        metadata_total = (current.get('items') or current.get('tracks') or {}).get('total')
        if (source.get('snapshot_id') != current['snapshot_id']
                or (metadata_total is not None and metadata_total != count)):
            return False
        shape = db.execute(
            'SELECT COUNT(*), MIN(position), MAX(position) FROM occurrences WHERE source=?',
            (key,)).fetchone()
        expected = (count, 0, count - 1) if count else (0, None, None)
        if shape != expected:
            return False
        query = (
            'SELECT source, position, returned_id, original_id, data FROM occurrences '
            'WHERE source=? ORDER BY position')
        self.db.execute('DELETE FROM occurrences WHERE source=?', (key,))
        with closing(db.execute(query, (key,))) as rows:
            if source['name'] == name:
                self.db.executemany('INSERT INTO occurrences VALUES(?,?,?,?,?)', rows)
            else:
                for row in rows:
                    data = json.loads(row[-1])
                    data['source_name'] = name
                    self.db.execute('INSERT INTO occurrences VALUES(?,?,?,?,?)',
                                    (*row[:-1], json.dumps(data, ensure_ascii=False)))
        # A concurrent update to a partial baseline invalidates the cached source metadata.
        if db.execute('PRAGMA data_version').fetchone()[0] != revision:
            raise ValueError('The refresh baseline changed while open. Resume the new audit to recheck it.')
        self.state['sources'][key] = dict(
            status='complete', count=count, total=count, next=None, seen=[],
            metadata=current, completed_at=source['completed_at'], validated_at=utc(),
            reused_from_created_at=state['created_at'])
        self.checkpoint('playlist_reused_from_baseline', source=key, count=count,
                        baseline_created_at=state['created_at'])
        print(f'Unchanged; reusing from prior audit: {name} ({count:,} placements)', flush=True)
        return True

    def execute(self, api, baseline=None):
        session_started = time.monotonic()
        s = self.state
        if s.get('cooldown_until', 0) > time.time():
            raise RuntimeError('Cooldown has not expired. See RUN STATUS.txt; no API request made.')
        if getattr(api, 'client_id', s['client_id']) != s['client_id']:
            raise RuntimeError('Client ID differs from this run.')
        api.audit_event = self.event
        me = self.request(api, 'me')
        account = me.get('account_id', me.get('id'))
        if not account or (s.get('account_id') and s['account_id'] != account):
            raise RuntimeError('Account mismatch; no source data changed.')
        if baseline and baseline[1]['account_id'] != account:
            raise RuntimeError('Account differs from the refresh baseline; no source data changed.')
        s.update(account_id=account, status='running', last_error=None, cooldown_until=0)
        self.checkpoint('session_started')
        try:
            selected = s.get('selected_playlists')
            if not selected:
                self.discover(api)
            playlist_total = len(s['manifest'])
            # Keep discovery order in the manifest and within each work group.
            work = sorted(enumerate(s['manifest'], 1),
                          key=lambda item: s['sources'].get(item[1]['id'], {}).get('status') == 'complete')
            for index, meta in work:
                label = f'Playlist {index:,}/{playlist_total:,}'
                key, name = meta['id'], meta.get('name', meta['id'])
                source = s['sources'].get(key, {})
                try:
                    current = playlist_metadata(self.request(api, f'playlists/{key}'))
                    name = current.get('name') or name
                    version = current.get('snapshot_id')
                    if not version:
                        raise RuntimeError('No playlist snapshot ID; cannot safely resume this source.')
                    if 'next' not in source or source.get('metadata', {}).get('snapshot_id') != version:
                        if baseline and self.reuse_playlist(baseline, key, current, name):
                            continue
                        self.clear_source(key, current)
                        source = s['sources'][key]
                    source['validated_at'] = utc()
                    source['metadata'] = current
                    if source.get('status') == 'complete':
                        self.checkpoint('playlist_unchanged', source=key)
                        print(f'Unchanged; reusing: {name}', flush=True)
                        continue
                    # An inaccessible source keeps its checkpoint but loses trusted coverage.
                    source.pop('error', None)
                    self.collect(api, key, name, label, session_started)
                    after = playlist_metadata(self.request(api, f'playlists/{key}'))
                    if after.get('snapshot_id') != version:
                        self.clear_source(key, after)
                        raise RuntimeError('Playlist changed during capture; checkpoint reset for next resume.')
                    source.update(status='complete', completed_at=source.get('completed_at') or utc(), metadata=after)
                    self.checkpoint('source_complete', source=key)
                except audit.SpotifyRateLimit:
                    raise
                except RuntimeError as error:
                    source = s['sources'].setdefault(key, dict(count=0, metadata=meta))
                    source.update(status='failed', error=str(error))
                    self.checkpoint('source_failed', source=key, error=str(error))
                    print(f'Not exported: {name}: {error}', flush=True)
            if not selected:
                if 'liked' not in s['sources']:
                    self.clear_source('liked')
                liked = s['sources']['liked']
                if not self.validate_liked_prefix(api):
                    self.clear_source('liked')
                    liked = s['sources']['liked']
                    print('Liked Songs changed: recapturing likes only. Playlist checkpoints retained.', flush=True)
                label = f'After {playlist_total:,} playlists'
                self.collect(api, 'liked', 'Liked Songs', label, session_started)
                liked.update(status='complete', completed_at=utc())
            failed = any(x.get('status') != 'complete' for x in s['sources'].values())
            s['status'] = 'partial' if failed else 'completed API export; hidden original IDs remain unknown'
            self.checkpoint('session_finished')
        except BaseException as error:
            current_request = self.state.get('current_request', 'none')
            self.db.rollback()
            # Reload committed state in case an interruption happened mid-page.
            self.state, legacy_embedded = read_state(self.db)
            self.legacy_embedded |= legacy_embedded
            self.state.update(status='paused', last_error=str(error) or type(error).__name__,
                              current_request=current_request)
            if isinstance(error, audit.SpotifyRateLimit):
                self.state['cooldown_until'] = getattr(error, 'retry_at', time.time() + 60)
            self.checkpoint('session_paused', error=self.state['last_error'])
            raise


def cooldown_path(client_id):
    return data_root() / ('cooldown-' + hashlib.sha256(client_id.encode()).hexdigest()[:16] + '.json')


def check_cooldown(client_id, until=0):
    path = cooldown_path(client_id)
    if path.exists():
        until = max(until, json.loads(path.read_text())['retry_at'])
    if until > time.time():
        expiry = datetime.fromtimestamp(until, timezone.utc).astimezone().isoformat()
        raise RuntimeError('Spotify cooldown active until ' + expiry + '. No sign-in or scan started.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client-id')
    parser.add_argument('--output', type=Path, default=data_root() / 'backups')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--resume', type=Path)
    source.add_argument('--refresh-from', type=Path, metavar='RUN_FOLDER',
                        help='Start a dated full-library audit, reusing unchanged playlists from this finished audit')
    source.add_argument('--playlist', action='append', type=playlist_id, metavar='LINK_OR_ID',
                        help='Capture only this playlist; repeat for more playlists')
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--export-json', action='store_true', help='Optional large legacy JSON/report export after scanning')
    args = parser.parse_args(argv)
    if args.playlist and len(args.playlist) != len(set(args.playlist)):
        parser.error('Repeat --playlist with distinct playlists.')
    run = None
    try:
        if args.resume:
            folder = args.resume.resolve()
            if not (folder / 'library.sqlite').exists():
                raise RuntimeError('Resume folder does not contain a run database.')
            client_id = None
        else:
            client_id = spotify_client_id(args.client_id)
            check_cooldown(client_id)
            folder = args.output.resolve() / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(3))
            folder.mkdir(parents=True, exist_ok=False)
        with run_lock(folder):
            run = Run(folder, client_id, args.playlist,
                      refresh_from=args.refresh_from.resolve() if args.refresh_from else None)
            launcher = f'@echo off\r\ncd /d "{Path(__file__).resolve().parent}"\r\npython resumable_audit.py --resume "{folder}"\r\npause\r\n'
            (folder / 'Resume this audit.cmd').write_text(launcher, encoding='utf-8')
            print('Run folder:', folder, flush=True)
            print('Status and resume instructions:', folder / 'RUN STATUS.txt', flush=True)
            if args.prepare_only or args.status:
                print((folder / 'RUN STATUS.txt').read_text(encoding='utf-8'))
                return 0
            selected = run.state.get('selected_playlists')
            export_json = args.export_json or selected
            if run.state['status'].startswith('completed'):
                if export_json:
                    run.export_json()
                    return 0
                raise RuntimeError('This run is complete. Use --refresh-from with this folder for another dated audit.')
            check_cooldown(run.state['client_id'], run.state.get('cooldown_until', 0))
            try:
                baseline_path = run.state.get('refresh_from')
                context = open_refresh_baseline(baseline_path) if baseline_path else nullcontext()
                with context as baseline:
                    if baseline:
                        state = baseline[1]
                        if state['client_id'] != run.state['client_id']:
                            raise ValueError('Client ID differs from the refresh baseline. Use the same Spotify app.')
                        expected = run.state.get('refresh_baseline_created_at')
                        if expected and state['created_at'] != expected:
                            raise ValueError('The refresh baseline was replaced. Restore the original run folder.')
                        run.state['refresh_baseline_created_at'] = state['created_at']
                    scopes = 'playlist-read-private playlist-read-collaborative' if selected else audit.SCOPES
                    api = audit.Spotify(run.state['client_id'], audit.authorize(run.state['client_id'], scopes))
                    run.execute(api, baseline)
            except (Exception, KeyboardInterrupt) as error:
                current_request = run.state.get('current_request', 'none')
                run.db.rollback()
                run.state, legacy_embedded = read_state(run.db)
                run.legacy_embedded |= legacy_embedded
                run.state.update(status='paused', last_error=str(error) or type(error).__name__,
                                 current_request=current_request)
                if isinstance(error, audit.SpotifyRateLimit):
                    run.state['cooldown_until'] = error.retry_at
                run.checkpoint('session_stopped', error=run.state['last_error'])
                raise
            if export_json:
                run.export_json()
            print('Finished:', run.state['status'], flush=True)
            return 0 if run.state['status'].startswith('completed') else 2
    except (Exception, KeyboardInterrupt) as error:
        print('Paused/stopped:', str(error) or type(error).__name__, flush=True)
        print('Do not start over. Resume the same folder after any cooldown.', flush=True)
        return 1
    finally:
        if run:
            run.close()


if __name__ == '__main__':
    raise SystemExit(main())
