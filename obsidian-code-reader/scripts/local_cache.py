"""Private, disposable JSON caches. Edit Writer's copy and run tools/sync_shared.py."""
import hashlib
import json
import os
from pathlib import Path
import tempfile


def key(value):
    return hashlib.sha256(value.encode()).hexdigest()


def location(kind, identity, *protected):
    """Never create cache data in a source repository or Vault."""
    try:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        if not base.is_absolute():
            return None
        folder = base.resolve() / "obsidian-knowledge"
        if folder.is_symlink() or any(folder.is_relative_to(path.resolve()) for path in protected):
            return None
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = folder.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            return None
        return folder / (kind + "-" + key(str(identity)) + ".json")
    except (OSError, RuntimeError):
        return None


def load(path):
    if path is None or path.is_symlink():
        return {}
    try:
        checksum, raw = path.read_bytes().split(b"\n", 1)
        if checksum == hashlib.sha256(raw).hexdigest().encode():
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def save(path, data):
    if path is None:
        return
    temp = None
    try:
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(hashlib.sha256(raw).hexdigest().encode() + b"\n" + raw)
        os.replace(temp, path)
    except OSError:
        if temp:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
