"""Maintain standalone Reader distributions from the canonical Writer modules."""
import argparse
from pathlib import Path


def sync(root, check):
    stale = []
    for name in ("knowledge_ignore.py", "local_cache.py"):
        source = root / "obsidian-knowledge-writer" / "scripts" / name
        target = root / "obsidian-code-reader" / "scripts" / name
        content = source.read_bytes()
        if target.is_file() and target.read_bytes() == content:
            continue
        if check:
            stale.append(name)
        else:
            target.write_bytes(content)
    if stale:
        raise SystemExit("Run python3 tools/sync_shared.py to update " + ", ".join(stale))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    sync(Path(__file__).resolve().parents[1], parser.parse_args().check)
