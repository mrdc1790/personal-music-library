"""Read selected fields from a rekordbox collection XML export."""

import hashlib
from pathlib import PureWindowsPath
import re
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree


FIELDS = {"title": "Name", "artist": "Artist", "album": "Album", "genre": "Genre",
          "bpm": "AverageBpm", "initial_key": "Tonality"}


def local_path(value):
    try:
        url = urlsplit(value)
        path = unquote(url.path, errors="strict")
    except (UnicodeError, ValueError):
        return None
    if url.scheme != "file" or url.netloc.lower() not in ("", "localhost") or url.query or url.fragment:
        return None
    if not path.startswith("/") or path.startswith("//") or any(c in path for c in "\r\n\0"):
        return None
    if re.match(r"^/[A-Za-z]:/", path):
        return PureWindowsPath(path[1:]).as_posix()
    return path


def read_collection(path):
    raw = path.read_bytes()
    root = ElementTree.fromstring(raw)
    collection = root.find("COLLECTION")
    if root.tag != "DJ_PLAYLISTS" or collection is None:
        raise ValueError("Choose a rekordbox collection XML export.")
    entries = []
    unmapped = 0
    collection_rows = collection.findall("TRACK")
    declared = collection.get("Entries")
    for track in collection_rows:
        location = local_path(track.get("Location", ""))
        if location is None:
            unmapped += 1
            continue
        entries.append(dict(path=location, status="complete", track_id=track.get("TrackID"),
                            tags={field: track.attrib[name].strip() for field, name in FIELDS.items()
                                  if track.attrib.get(name, "").strip()}))
    consistent = declared is None or (declared.isascii() and declared.isdecimal()
                                      and int(declared) == len(collection_rows))
    return dict(version=1, source_kind="rekordbox_xml", entries=entries,
                status="complete" if consistent and not unmapped else "incomplete",
                export=dict(path=str(path.resolve()), sha256=hashlib.sha256(raw).hexdigest(),
                            tracks_reported=len(collection_rows), unresolved_locations=unmapped,
                            declared_entries=declared, counts_agree=consistent))
