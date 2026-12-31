"""The tolerant readers of the state files (one JSON file and a JSON-lines log) and the name of
the temporary file of a state write. common keeps their names, so every module uses them through
common."""
import json
import os
import threading
import time
from pathlib import Path


def read_json(path, default=None):
    """The JSON in path, or default when it is missing or unreadable.

    A state file that exists but cannot be read is being replaced right now (on Windows the
    swap briefly denies access; elsewhere a reader can meet a half-written copy from a
    foreign tool): retry for a short time, so a reader never takes it for an empty state.
    """
    path = Path(path)
    for attempt in range(25):
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return default
        except (OSError, ValueError):
            if attempt == 24 or not os.path.exists(path):  # it never raises
                return default
            time.sleep(0.02)
    return default


def read_dict(path):
    """The JSON object in path, else {}: also for a file that holds another JSON value. A scan over
    the records of each session uses it, so one bad record stops no work of the other ones."""
    value = read_json(path)
    return value if isinstance(value, dict) else {}


def temp_path(path):
    """The hidden temporary file of `common.atomic_write` for path, in this process and thread."""
    path = Path(path)
    return path.with_name(f'.{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')


def read_jsonl(path, tail=None):
    """Every JSON object of a log, in order. A torn or bad line is skipped, also one cut inside a
    UTF-8 character. tail: read only about the last tail bytes (the first part line is dropped)."""
    try:
        with open(path, 'rb') as fh:
            start = max(0, fh.seek(0, os.SEEK_END) - tail) if tail else 0
            fh.seek(start)
            raw = fh.read()
    except OSError:
        return []
    lines = raw.split(b'\n')
    out = []
    for line in lines[1:] if start else lines:
        try:
            obj = json.loads(line.decode('utf-8', 'replace'))
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out
