from pathlib import Path
from contextlib import closing, redirect_stderr, redirect_stdout
import io
import json
import sqlite3
import tempfile
import time
import tracemalloc
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import audit
from audit_checkpoint import read_state
import checkpoint_export
import library
from preview_audit import load_trial
from resumable_audit import Run, check_cooldown, run_lock, cooldown_path, main

class API:
    client_id = 'a' * 32
    def __init__(self, responses):
        self.responses = responses
        self.calls = []
    def get(self, path):
        self.calls.append(path)
        value = self.responses[path]
        if isinstance(value, list):
            value = value.pop(0)
        if isinstance(value, BaseException):
            raise value
        return value

def entry(id):
    return {'track': {'id': id, 'uri': 'spotify:track:' + id}, 'added_at': id}

def page(items, next=None, total=None):
    return {'items': items, 'next': next, 'total': len(items) if total is None else total}


class CheckpointMemoryTests(unittest.TestCase):
    def test_legacy_state_load_is_bounded_and_first_save_archives_original(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            with closing(Run(folder, API.client_id)) as run:
                state = run.state
                embedded = 'x' * (512 * 1024)
                for index in range(24):
                    key = str(index)
                    meta = dict(id=key, name='Playlist ☃', snapshot_id='v1',
                                tracks=dict(items=[embedded], total=2))
                    state['manifest'].append(dict(id=key))
                    state['sources'][key] = dict(metadata=meta, status='capturing',
                                                 next='next-page', count=1, total=2)
                state['manifest'][0] = dict(id='0', items=dict(items=[embedded], total=2))
                raw_state = json.dumps(state, ensure_ascii=False)
                raw_snapshot = json.dumps(run.snapshot(False))
                run.db.execute('UPDATE run_state SET data=? WHERE id=1', (raw_state,))
                run.db.execute("UPDATE metadata SET data=? WHERE key='snapshot'", (raw_snapshot,))
                run.db.commit()

            with closing(sqlite3.connect(folder / 'library.sqlite')) as db:
                tracemalloc.start()
                try:
                    compact, trimmed = read_state(db)
                    _, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                self.assertTrue(trimmed)
                self.assertLess(peak, 8 * 1024 * 1024)
                self.assertEqual(compact['manifest'][0]['items'], {'total': 2})
                source = compact['sources']['0']
                self.assertEqual(source['metadata']['tracks'], {'total': 2})
                self.assertEqual(source['metadata']['name'], 'Playlist ☃')
                self.assertEqual((source['next'], source['count']), ('next-page', 1))

            with closing(Run(folder)) as run, redirect_stdout(io.StringIO()):
                self.assertFalse(list(folder.glob('legacy-checkpoint-*.zip')))
                run.save()
                run.save()
                saved, trimmed = read_state(run.db)
                self.assertFalse(trimmed)
                self.assertEqual(saved['sources'], compact['sources'])
            archive, = folder.glob('legacy-checkpoint-*.zip')
            with ZipFile(archive) as archived:
                self.assertEqual(archived.read('run-state.json'), raw_state.encode('utf-8'))
                self.assertEqual(archived.read('snapshot-metadata.json'), raw_snapshot.encode('utf-8'))


class SelectedPlaylistTests(unittest.TestCase):
    a, b = 'A' * 22, 'B' * 22

    def test_cli_captures_and_imports_only_selected_playlists(self):
        a, b = self.a, self.b
        first = f'playlists/{a}/items?limit=50&market=from_token'
        second = f'playlists/{b}/items?limit=50&market=from_token'
        local_uri = 'spotify:local:Artist:Album:Song:123'
        local = {'is_local': True, 'item': {'id': None, 'name': 'Song', 'uri': local_uri}}
        api = API({
            'me': {'id': 'account'},
            f'playlists/{a}': {'id': a, 'name': 'First', 'snapshot_id': 'v1',
                               'items': page([entry('embedded-only')], total=4)},
            f'playlists/{b}': {'id': b, 'name': 'Second', 'snapshot_id': 'v1'},
            first: page([local, {'item': None}, local, entry('only-a')]),
            second: page([entry('only-b'), local]),
        })
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch('resumable_audit.data_root', return_value=root), \
                    patch('audit.authorize', return_value={}) as authorize, \
                    patch('audit.Spotify', return_value=api), redirect_stdout(io.StringIO()) as output:
                result = main(['--client-id', API.client_id, '--output', str(root),
                               '--playlist', f'https://open.spotify.com/intl-en/playlist/{a}?si=example',
                               '--playlist', f'spotify:playlist:{b}'])
            self.assertEqual(result, 0)
            self.assertRegex(output.getvalue(), r'\[Playlist 1/2 \| session \d+:\d{2}:\d{2}\] First: 4/4 placements checkpointed')
            self.assertRegex(output.getvalue(), r'\[Playlist 2/2 \| session \d+:\d{2}:\d{2}\] Second: 2/2 placements checkpointed')
            authorize.assert_called_once_with(API.client_id, 'playlist-read-private playlist-read-collaborative')
            self.assertEqual(api.calls, ['me', f'playlists/{a}', first, f'playlists/{a}',
                                         f'playlists/{b}', second, f'playlists/{b}'])
            folder, = root.iterdir()
            self.assertFalse((folder / 'run-state.json').exists())
            saved = json.loads((folder / 'snapshot.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['selected_playlists'], [a, b])
            self.assertFalse(saved['liked_exported'])
            self.assertEqual(saved['playlists'][0]['metadata']['items'], {'next': None, 'total': 4})
            self.assertNotIn('embedded-only', json.dumps(saved))
            self.assertEqual([row['position'] for row in saved['occurrences'] if row['is_local']], [0, 2, 1])
            self.assertTrue(saved['occurrences'][1]['missing'])
            trial = load_trial(folder / 'library.sqlite', selected=[a, b])
            self.assertEqual(trial['known_sources'], 2)
            self.assertFalse(trial['discovery_complete'])
            with closing(library.connect(root / 'catalog.sqlite', write=True)) as catalog:
                sid = library.import_snapshot(catalog, saved, 'Selected playlists')
                for operation, sources, expected in (
                    ('union', [a, b], {local_uri, 'spotify:track:only-a', 'spotify:track:only-b'}),
                    ('intersection', [a, b], {local_uri}),
                    ('difference', [a, b], {'spotify:track:only-a'}),
                    ('difference', [b, a], {'spotify:track:only-b'}),
                ):
                    rows = library.set_query(catalog, sid, operation, sources)
                    self.assertEqual({row['track_key'] for row in rows}, expected)

    def test_resume_keeps_selection_and_failed_coverage(self):
        a, b = self.a, self.b
        first = f'playlists/{a}/items?limit=50&market=from_token'
        second = f'playlists/{b}/items?limit=50&market=from_token'
        responses = {
            'me': {'id': 'account'},
            f'playlists/{a}': {'id': a, 'name': 'First', 'snapshot_id': 'v1'},
            f'playlists/{b}': RuntimeError('HTTP 403'),
            first: page([entry('a')]),
        }
        with tempfile.TemporaryDirectory() as temporary:
            with closing(Run(temporary, API.client_id, [a, b])) as run:
                run.execute(API(responses))
                self.assertEqual(run.state['status'], 'partial')
                self.assertFalse(run.snapshot()['playlists'][1]['exported'])
            legacy = Path(temporary) / 'run-state.json'
            legacy.write_text('{"version": 1}', encoding='utf-8')
            responses.update({f'playlists/{b}': {'id': b, 'name': 'Second', 'snapshot_id': 'v1'},
                              second: page([entry('b')])})
            resumed = API(responses)
            with closing(Run(temporary)) as run, redirect_stdout(io.StringIO()) as output:
                run.execute(resumed)
                self.assertTrue(run.state['status'].startswith('completed'))
                self.assertEqual([playlist['metadata']['id'] for playlist in run.snapshot()['playlists']], [a, b])
                self.assertEqual([row['returned_id'] for row in run.rows], ['a', 'b'])
            self.assertIn('[Playlist 2/2 |', output.getvalue())
            self.assertEqual(resumed.calls, ['me', f'playlists/{b}', second, f'playlists/{b}', f'playlists/{a}'])
            self.assertEqual(legacy.read_text(encoding='utf-8'), '{"version": 1}')

    def test_cli_rejects_other_links_and_duplicate_selection(self):
        for args in (
            ['--playlist', f'https://example.com/playlist/{self.a}'],
            ['--playlist', self.a, '--playlist', f'spotify:playlist:{self.a}'],
            ['--playlist', self.a, '--resume', 'another-run'],
        ):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                main(args)
            self.assertEqual(raised.exception.code, 2)


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name) / 'run'
        self.run = Run(self.folder, API.client_id)
        self.addCleanup(lambda: self.run.close())
    def base(self):
        return {'me': {'id': 'account'},
                'me/playlists?limit=50': page([{'id': 'p', 'name': 'P'}]),
                'playlists/p': {'id': 'p', 'name': 'P', 'snapshot_id': 'v1'},
                'me/tracks?limit=50&market=from_token': page([])}
    def reopen(self):
        self.run.close()
        self.run = Run(self.folder)
    def test_resume_incomplete_playlist_same_version_skips_saved_page(self):
        r = self.base()
        first = 'playlists/p/items?limit=50&market=from_token'
        later = 'playlists/p/items?limit=50&offset=1'
        r[first] = page([entry('one')], later, 2)
        r[later] = audit.SpotifyRateLimit('test cooldown', 1)
        with self.assertRaises(audit.SpotifyRateLimit):
            self.run.execute(API(r))
        self.assertEqual(len(self.run.rows), 1)
        self.reopen()
        self.run.state['cooldown_until'] = 0
        r[later] = page([entry('two')], total=2)
        api = API(r)
        self.run.execute(api)
        self.assertNotIn(first, api.calls)
        self.assertEqual([x['returned_id'] for x in self.run.rows], ['one', 'two'])
        self.assertTrue(self.run.state['status'].startswith('completed'))
    def test_changed_playlist_discards_stale_checkpoint(self):
        self.test_resume_incomplete_playlist_same_version_skips_saved_page()
        self.reopen()
        r = self.base()
        r['playlists/p'] = {'id': 'p', 'snapshot_id': 'v2'}
        r['playlists/p/items?limit=50&market=from_token'] = page([entry('replacement')])
        self.run.execute(API(r))
        self.assertEqual([x['returned_id'] for x in self.run.rows], ['replacement'])
    def test_completed_playlist_only_fetches_metadata(self):
        r = self.base()
        r['playlists/p/items?limit=50&market=from_token'] = page([entry('one')])
        self.run.execute(API(r))
        self.reopen()
        api = API(self.base())
        self.run.execute(api)
        self.assertEqual(api.calls.count('playlists/p'), 1)
        self.assertEqual(len(self.run.rows), 1)
    def test_request_logging_does_not_write_a_checkpoint(self):
        api = API(self.base())
        with patch.object(self.run, 'save', wraps=self.run.save) as save:
            self.run.request(api, 'me')
        save.assert_not_called()
        self.assertEqual(self.run.state['current_request'], 'me ')
        log = (self.folder / 'run.log.jsonl').read_text(encoding='utf-8')
        self.assertEqual([json.loads(line)['event'] for line in log.splitlines()],
                         ['request', 'request_succeeded'])
    def test_likes_same_total_shift_is_detected(self):
        r = self.base()
        r['playlists/p/items?limit=50&market=from_token'] = page([])
        r['me/tracks?limit=50&market=from_token'] = page([entry('old')], 'likes-next', 2)
        r['likes-next'] = audit.SpotifyRateLimit('pause', 1)
        with self.assertRaises(audit.SpotifyRateLimit):
            self.run.execute(API(r))
        self.reopen()
        self.run.state['cooldown_until'] = 0
        r['me/tracks?limit=50&market=from_token'] = page([entry('new'), entry('last')])
        api = API(r)
        self.run.execute(api)
        self.assertNotIn('likes-next', api.calls)
        self.assertEqual([x['returned_id'] for x in self.run.rows], ['new', 'last'])
    def test_unchanged_liked_prefix_continues(self):
        r = self.base()
        r['playlists/p/items?limit=50&market=from_token'] = page([])
        r['me/tracks?limit=50&market=from_token'] = page([entry('first')], 'likes-next', 2)
        r['likes-next'] = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run.execute(API(r))
        self.reopen()
        r['likes-next'] = page([entry('second')], total=2)
        self.run.execute(API(r))
        self.assertEqual([x['returned_id'] for x in self.run.rows], ['first', 'second'])
    def test_uncommitted_page_rows_are_rolled_back(self):
        r = self.base()
        r['playlists/p/items?limit=50&market=from_token'] = page([entry('first'), entry('second')])
        original = audit.occurrence
        def interrupt(source, name, position, item):
            if position == 1:
                raise KeyboardInterrupt()
            return original(source, name, position, item)
        with patch('audit.occurrence', side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run.execute(API(r))
        self.reopen()
        self.assertEqual(len(self.run.rows), 0)
        self.assertEqual(self.run.state['sources']['p']['count'], 0)
    def test_account_and_cooldown_guards(self):
        self.run.state['cooldown_until'] = time.time() + 100
        api = API({})
        with self.assertRaisesRegex(RuntimeError, 'Cooldown'):
            self.run.execute(api)
        self.assertEqual(api.calls, [])
        self.run.state.update(cooldown_until=0, account_id='other')
        with self.assertRaisesRegex(RuntimeError, 'Account mismatch'):
            self.run.execute(API(self.base()))
        self.assertEqual(len(self.run.rows), 0)
    def test_app_cooldown_blocks_new_runs(self):
        with patch('resumable_audit.data_root', return_value=Path(self.temp.name)):
            cooldown_path(API.client_id).write_text(json.dumps({'retry_at': time.time() + 100}))
            with self.assertRaisesRegex(RuntimeError, 'cooldown active'):
                check_cooldown(API.client_id)
    def test_process_lock_prevents_duplicate_writer(self):
        with run_lock(self.folder):
            with self.assertRaises((RuntimeError, BlockingIOError)):
                with run_lock(self.folder):
                    self.fail('two writers acquired the same run')
    def test_log_has_request_and_cooldown_but_no_token(self):
        r=self.base()
        r['playlists/p']=audit.SpotifyRateLimit('HTTP 429 at playlists/p', 100)
        with self.assertRaises(audit.SpotifyRateLimit):
            self.run.execute(API(r))
        text=(self.folder/'RUN STATUS.txt').read_text(encoding='utf-8')
        self.assertIn('Do not resume before',text)
        self.assertIn('HTTP 429', text)
        self.assertIn('pending | P',text)
        self.assertIn('Request at last checkpoint: playlists/p', text)
        self.assertIn('request_failed',(self.folder/'run.log.jsonl').read_text())


class RefreshTests(unittest.TestCase):
    likes = 'me/tracks?limit=50&market=from_token'
    discovery = 'me/playlists?limit=50'

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.old = self.root / 'original audit'
        self.output = self.root / 'new audits'

    def responses(self, playlists, likes=None):
        values = {'me': {'id': 'account'}, self.discovery: page(
            [{'id': key, 'name': key} for key in playlists]), self.likes: page(likes or [])}
        values.update({
            f'playlists/{key}': {'id': key, 'name': key, 'snapshot_id': 'v1'}
            for key in playlists
        })
        return values

    def items(self, key):
        return f'playlists/{key}/items?limit=50&market=from_token'

    def capture_baseline(self, responses, selected=None):
        with closing(Run(self.old, API.client_id, selected)) as run, redirect_stdout(io.StringIO()):
            run.execute(API(responses))
            return run.state

    def cli(self, api, *args, client_id=API.client_id):
        with patch('resumable_audit.data_root', return_value=self.root), \
                patch('audit.authorize', return_value={}) as authorize, \
                patch('audit.Spotify', return_value=api), redirect_stdout(io.StringIO()) as output:
            result = main(['--client-id', client_id, '--output', str(self.output), *args])
        return result, output.getvalue(), authorize.call_count

    def refresh(self, api, *args):
        return self.cli(api, '--refresh-from', str(self.old), *args)

    def new_folder(self):
        folder, = self.output.iterdir()
        return folder

    def test_refresh_reuses_occurrences_and_discovers_current_playlists(self):
        local = {'is_local': True, 'item': {'uri': 'spotify:local:Artist:Album:Song:123'}}
        raw = [entry('repeat'), local, {'item': None}, entry('repeat')]
        original = self.responses(['same', 'changed', 'removed', 'unreadable', 'empty'], [entry('old-like')])
        original.update({self.items('same'): page(raw), self.items('changed'): page([entry('old')]),
                         self.items('removed'): page([entry('gone')]),
                         self.items('unreadable'): page([entry('private')]), self.items('empty'): page([])})
        old_state = self.capture_baseline(original)
        old_db = self.old / 'library.sqlite'
        original_bytes = old_db.read_bytes()
        current = self.responses(['added', 'same', 'changed', 'unreadable', 'empty'], [entry('new-like')])
        current.update({self.items('added'): page([entry('added')]),
                        self.items('changed'): page([entry('new')]),
                        'playlists/changed': {'id': 'changed', 'name': 'Changed', 'snapshot_id': 'v2'},
                        'playlists/same': {'id': 'same', 'name': 'Renamed', 'snapshot_id': 'v1'},
                        'playlists/unreadable': RuntimeError('HTTP 403')})
        api = API(current)
        result, output, _ = self.refresh(api, '--export-json')
        self.assertEqual(result, 2, output)
        self.assertEqual(api.calls, ['me', self.discovery, 'playlists/added', self.items('added'),
                                    'playlists/added', 'playlists/same', 'playlists/changed',
                                    self.items('changed'), 'playlists/changed',
                                    'playlists/unreadable', 'playlists/empty', self.likes])
        self.assertEqual(original_bytes, old_db.read_bytes())
        folder = self.new_folder()
        exported = json.loads((folder / 'snapshot.json').read_text(encoding='utf-8'))
        saved = checkpoint_export.snapshot(folder / 'library.sqlite')
        self.assertNotEqual(saved['created_at'], old_state['created_at'])
        self.assertEqual([p['metadata']['id'] for p in saved['playlists']], [
            'added', 'same', 'changed', 'unreadable', 'empty'])
        coverage = saved['checkpoint']['sources']
        self.assertEqual(coverage['unreadable']['status'], 'failed')
        self.assertEqual(coverage['empty']['provider_total'], 0)
        self.assertEqual(coverage['same']['completed_at'], old_state['sources']['same']['completed_at'])
        self.assertGreater(coverage['same']['validated_at'], coverage['same']['completed_at'])
        self.assertEqual(coverage['same']['reused_from_created_at'], old_state['created_at'])
        self.assertEqual(exported['playlists'][1]['reused_from_created_at'], old_state['created_at'])
        rows = [row for row in saved['occurrences'] if row['source'] == 'same']
        self.assertEqual([(row['position'], row['source_name'], row['raw']) for row in rows],
                         [(position, 'Renamed', item) for position, item in enumerate(raw)])
        self.assertEqual({row['returned_id'] for row in saved['occurrences'] if row['source'] != 'same'},
                         {'added', 'new', 'new-like'})
        with closing(library.connect(self.root / 'catalog.sqlite', write=True)) as catalog:
            before = library.import_snapshot(catalog, checkpoint_export.snapshot(old_db), 'Baseline')
            after = library.import_snapshot(catalog, saved, 'Refresh')
            self.assertNotEqual(before, after)

    def test_partial_baseline_and_inconsistent_counts_are_recaptured(self):
        values = self.responses(['failed', 'missing_row', 'different_total', 'same'])
        values['playlists/failed'] = RuntimeError('HTTP 403')
        for key in ['missing_row', 'different_total', 'same']:
            values[self.items(key)] = page([entry('old')])
        self.assertEqual(self.capture_baseline(values)['status'], 'partial')
        database = self.old / 'library.sqlite'
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("DELETE FROM occurrences WHERE source='missing_row'")
        current = self.responses(['failed', 'missing_row', 'different_total', 'same'])
        current['playlists/different_total']['items'] = {'total': 2}
        current[self.items('different_total')] = page([entry('new'), entry('also-new')])
        for key in ['failed', 'missing_row']:
            current[self.items(key)] = page([entry('new')])
        result, output, _ = self.refresh(API(current))
        self.assertEqual(result, 0, output)
        saved = checkpoint_export.snapshot(self.new_folder() / 'library.sqlite')
        self.assertEqual([key for key, source in saved['checkpoint']['sources'].items()
                          if source.get('reused_from_created_at')], ['same'])

    def test_interrupted_copy_rolls_back_and_resume_keeps_progress(self):
        original = self.responses(['first', 'second'])
        for key in ['first', 'second']:
            original[self.items(key)] = page([entry(key)])
        self.capture_baseline(original)
        checkpoint = Run.checkpoint

        def interrupt(run, event, **fields):
            if event == 'playlist_reused_from_baseline' and fields['source'] == 'second':
                raise KeyboardInterrupt
            return checkpoint(run, event, **fields)

        with patch.object(Run, 'checkpoint', interrupt):
            result, output, _ = self.refresh(API(self.responses(['first', 'second'])))
        self.assertEqual(result, 1, output)
        folder = self.new_folder()
        saved = checkpoint_export.snapshot(folder / 'library.sqlite')
        self.assertEqual([row['source'] for row in saved['occurrences']], ['first'])
        self.assertEqual(saved['checkpoint']['sources']['second']['status'], 'pending')
        events = folder / 'run.log.jsonl'
        api = API(self.responses(['first', 'second']))
        del api.responses[self.discovery]
        result, output, _ = self.cli(api, '--resume', str(folder))
        self.assertEqual(result, 0, output)
        self.assertEqual(api.calls, ['me', 'playlists/second', 'playlists/first', self.likes])
        self.assertEqual(events.read_text(encoding='utf-8').count('playlist_reused_from_baseline'), 2)
        self.assertEqual(len(checkpoint_export.snapshot(folder / 'library.sqlite')['occurrences']), 2)

    def test_wrong_app_and_account_cannot_reuse_rows(self):
        self.capture_baseline(self.responses([]))
        api = API({})
        result, output, auth_calls = self.cli(api, '--refresh-from', str(self.old), client_id='b' * 32)
        self.assertEqual(result, 1)
        self.assertIn('Client ID differs', output)
        self.assertEqual(auth_calls, 0)
        self.assertEqual(api.calls, [])
        api = API({'me': {'id': 'other-account'}})
        result, output, _ = self.refresh(api)
        self.assertEqual(result, 1)
        self.assertIn('Account differs', output)
        self.assertEqual(api.calls, ['me'])

    def test_completed_refresh_is_a_standalone_baseline_for_the_following_week(self):
        original = self.responses(['same'], [entry('week-one')])
        original[self.items('same')] = page([entry('saved')])
        old_state = self.capture_baseline(original)
        week_two = API(self.responses(['same'], [entry('week-two')]))
        result, output, _ = self.refresh(week_two)
        self.assertEqual(result, 0, output)
        baseline = self.new_folder()
        (self.old / 'library.sqlite').unlink()
        week_three = API(self.responses(['same'], [entry('week-three')]))
        result, output, _ = self.cli(week_three, '--refresh-from', str(baseline))
        self.assertEqual(result, 0, output)
        self.assertEqual(week_three.calls, ['me', self.discovery, 'playlists/same', self.likes])
        new, = set(self.output.iterdir()) - {baseline}
        saved = checkpoint_export.snapshot(new / 'library.sqlite')
        source = saved['checkpoint']['sources']['same']
        prior = checkpoint_export.snapshot(baseline / 'library.sqlite')
        self.assertEqual(source['reused_from_created_at'], prior['created_at'])
        self.assertEqual(source['completed_at'], old_state['sources']['same']['completed_at'])
        self.assertEqual([row['returned_id'] for row in saved['occurrences']], ['week-three', 'saved'])

    def test_concurrently_changed_baseline_does_not_publish_copied_rows(self):
        original = self.responses(['same'])
        original[self.items('same')] = page([entry('saved')])
        self.capture_baseline(original)
        api = API(self.responses(['same']))
        get = api.get

        def edit_baseline(path):
            if path == 'playlists/same':
                with closing(sqlite3.connect(self.old / 'library.sqlite')) as db, db:
                    db.execute("UPDATE occurrences SET data='{}' WHERE source='same'")
            return get(path)

        with patch.object(api, 'get', side_effect=edit_baseline):
            result, output, _ = self.refresh(api)
        self.assertEqual(result, 1)
        self.assertIn('refresh baseline changed while open', output)
        saved = checkpoint_export.snapshot(self.new_folder() / 'library.sqlite')
        self.assertEqual(saved['occurrences'], [])
        self.assertEqual(saved['checkpoint']['sources']['same']['status'], 'pending')

    def test_unfinished_or_selected_baseline_is_rejected_before_authorization(self):
        with closing(Run(self.old, API.client_id, ['p'])):
            result, output, auth_calls = self.refresh(API({}))
        self.assertEqual(result, 1)
        self.assertIn('finished full-library audit', output)
        self.assertEqual(auth_calls, 0)
        self.capture_baseline({'me': {'id': 'account'},
                               'playlists/p': {'snapshot_id': 'v1'},
                               self.items('p'): page([])}, selected=['p'])
        result, output, auth_calls = self.refresh(API({}))
        self.assertEqual(result, 1)
        self.assertIn('finished full-library audit', output)
        self.assertEqual(auth_calls, 0)
