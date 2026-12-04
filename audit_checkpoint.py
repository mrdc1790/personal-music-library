"""Read version 1 audit checkpoints without loading all playlist responses at once."""

import codecs
import json
import shutil
from uuid import uuid4
from zipfile import ZipFile


def playlist_metadata(metadata):
    """Keep playlist fields and page summaries. Occurrences have their own table."""
    compact = metadata
    for key in ('items', 'tracks'):
        page = metadata.get(key)
        if isinstance(page, dict) and isinstance(page.get('items'), list):
            if compact is metadata:
                compact = metadata.copy()
            compact[key] = {field: value for field, value in page.items() if field != 'items'}
    return compact


class CheckpointJSON:
    """Decode one source or manifest entry at a time from a SQLite text blob."""

    def __init__(self, blob):
        self.blob = blob
        self.utf8 = codecs.getincrementaldecoder('utf-8')()
        self.decoder = json.JSONDecoder()
        self.buffer = ''
        self.offset = 0
        self.eof = False

    def refill(self, size=256 * 1024):
        chunk = self.blob.read(size)
        self.eof = not chunk
        self.buffer = self.buffer[self.offset:] + self.utf8.decode(chunk, final=self.eof)
        self.offset = 0

    def peek(self):
        while True:
            while self.offset < len(self.buffer):
                char = self.buffer[self.offset]
                if char not in ' \t\r\n':
                    return char
                self.offset += 1
            if self.eof:
                return ''
            self.refill()

    def expect(self, char):
        if self.peek() != char:
            raise ValueError(f'Invalid audit checkpoint JSON: expected {char!r}.')
        self.offset += 1

    def value(self):
        self.peek()
        size = 256 * 1024
        while True:
            try:
                value, end = self.decoder.raw_decode(self.buffer, self.offset)
            except json.JSONDecodeError:
                if self.eof:
                    raise
            else:
                if self.eof or (end < len(self.buffer) and self.buffer[end] in ' \t\r\n,:]}'):
                    self.offset = end
                    return value
            self.refill(size)
            size *= 2

    def entries(self, opening, closing):
        self.expect(opening)
        if self.peek() != closing:
            yield
            while self.peek() == ',':
                self.expect(',')
                yield
        self.expect(closing)

    def key(self):
        if self.peek() != '"':
            raise ValueError('Invalid audit checkpoint JSON: expected an object key.')
        key = self.value()
        self.expect(':')
        return key


def read_state(db):
    """Return working state and whether it omitted any legacy embedded pages."""
    if db.execute('SELECT 1 FROM run_state WHERE id=1').fetchone() is None:
        return None, False
    state = {}
    omitted = False
    with db.blobopen('run_state', 'data', 1, readonly=True) as blob:
        stream = CheckpointJSON(blob)
        for _ in stream.entries('{', '}'):
            key = stream.key()
            if key == 'sources':
                sources = {}
                for _source in stream.entries('{', '}'):
                    source_id = stream.key()
                    source = stream.value()
                    if 'metadata' in source:
                        compact = playlist_metadata(source['metadata'])
                        omitted |= compact is not source['metadata']
                        source['metadata'] = compact
                    sources[source_id] = source
                state[key] = sources
            elif key == 'manifest':
                manifest = []
                for _playlist in stream.entries('[', ']'):
                    metadata = stream.value()
                    compact = playlist_metadata(metadata)
                    omitted |= compact is not metadata
                    manifest.append(compact)
                    del metadata
                state[key] = manifest
            else:
                state[key] = stream.value()
        if stream.peek():
            raise ValueError('Unexpected data after audit checkpoint.')
    return state, omitted


def archive_embedded_pages(db, folder):
    """Keep the exact legacy JSON before publishing a compact checkpoint."""
    target = folder / f'legacy-checkpoint-{uuid4().hex}.zip'
    temp = target.with_suffix('.tmp')
    snapshot = db.execute("SELECT rowid FROM metadata WHERE key='snapshot'").fetchone()
    try:
        with ZipFile(temp, 'w') as archive:
            with db.blobopen('run_state', 'data', 1, readonly=True) as blob:
                with archive.open('run-state.json', 'w', force_zip64=True) as member:
                    shutil.copyfileobj(blob, member, length=1024 * 1024)
            if snapshot:
                with db.blobopen('metadata', 'data', snapshot[0], readonly=True) as blob:
                    with archive.open('snapshot-metadata.json', 'w', force_zip64=True) as member:
                        shutil.copyfileobj(blob, member, length=1024 * 1024)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target
