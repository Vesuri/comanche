# sha256, hashes, pins and keep() copied from X-Wing tools/extract_original_data.py at 7d52e3c.
"""Hashing, manifest pins, and keeping an output tree with the previous one moved to .replaced/."""
from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parent.parent


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def hashes(directory):
    result = {}
    for path in sorted(Path(directory).rglob('*')):
        if path.is_symlink():
            raise ValueError('OUTPUT / SYMLINK: ' + str(path))
        if path.is_file():
            result[path.relative_to(directory).as_posix()] = sha256(path)
    return result


def pins(path):
    result = {}
    for line in Path(path).read_text().splitlines():
        digest, name = line.split('  ', 1)
        if name in result or len(digest) != 64:
            raise ValueError('MANIFEST / INVALID ENTRY: ' + name)
        result[name] = digest
    return result


def manifest_text(result):
    return ''.join(f'{digest}  {name}\n' for name, digest in sorted(result.items()))


def keep(output, destination):
    """Move output to destination; a differing destination moves to .replaced/ first."""
    output, destination = Path(output), Path(destination)
    if destination.is_symlink():
        raise ValueError('DESTINATION / SYMLINK')
    if destination.exists():
        if destination.is_dir() and hashes(destination) == hashes(output):
            return
        backup = ROOT / '.replaced'
        backup.mkdir(exist_ok=True)
        holder = Path(tempfile.mkdtemp(prefix=destination.name + '-', dir=backup))
        destination.rename(holder / destination.name)
        print('Previous output retained at', (holder / destination.name).relative_to(ROOT))
    destination.parent.mkdir(parents=True, exist_ok=True)
    output.rename(destination)
