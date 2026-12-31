"""Local Antigravity desktop and CLI transcript discovery. No daemon or model calls."""
import datetime
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOTS = (".gemini/antigravity", ".gemini/antigravity-cli")


def workspace(value):
    uris = json.loads(value or "[]")
    if not isinstance(uris, list) or len(uris) != 1 or not isinstance(uris[0], str):
        return None
    uri = urlsplit(uris[0])
    if uri.scheme != "file" or uri.netloc not in ("", "localhost") or uri.query or uri.fragment:
        return None
    path = Path(unquote(uri.path, errors="strict"))
    if not path.is_absolute() or ".." in path.parts:
        return None
    return str(path.resolve())


def index(root):
    db = root / "conversation_summaries.db"
    if db.resolve() != db or not db.is_file():
        raise ValueError("missing index")
    # Read active WAL snapshots through SQLite. No sidecar creation for idle indexes.
    wal, shm, journal = [db.with_name(db.name + suffix) for suffix in ("-wal", "-shm", "-journal")]
    if any(p.is_symlink() for p in (wal, shm, journal)) or journal.exists():
        raise ValueError("unsafe or busy index")
    if wal.exists() and not shm.is_file():
        raise ValueError("incomplete WAL")
    mode = "?mode=ro" if wal.exists() else "?mode=ro&immutable=1"
    with closing(sqlite3.connect(db.as_uri() + mode, uri=True)) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(conversation_summaries)")}
        parent = "parent_conversation_id" if "parent_conversation_id" in columns else "NULL"
        sql = f"SELECT conversation_id, workspace_uris, project_id, {parent} FROM conversation_summaries"
        return {sid: (uris, project, bool(parent_id))
                for sid, uris, project, parent_id in conn.execute(sql)}


def discover(home, groups, unknown, digest):
    seen = set()
    for folder in ROOTS:
        root = home / folder
        brain = root / "brain"
        if not brain.is_dir():
            continue
        if brain.resolve() != brain:
            unknown[root.name] = "linked brain"
            continue
        try:
            entries = index(root)
        except (OSError, ValueError, sqlite3.Error):
            unknown[root.name] = "index unavailable or busy"
            continue
        missing = 0
        for session in sorted(brain.iterdir()):
            logs = session / ".system_generated/logs"
            if not session.is_dir() or logs.resolve() != logs or not logs.is_dir():
                continue
            sid = session.name
            if sid in seen:
                continue
            try:
                uris, project, child = entries[sid]
                cwd = workspace(uris)
                if not cwd:
                    raise ValueError("ambiguous workspace")
                path = next(f for f in (logs / "transcript_full.jsonl", logs / "transcript.jsonl")
                            if f.resolve() == f and f.is_file() and f.stat().st_size)
                with path.open("rb") as stream:
                    first = json.loads(stream.readline())
                stamp = first.get("created_at")
                try:
                    date = datetime.date.fromisoformat(str(stamp)[:10]).isoformat()
                except ValueError:
                    date = None
            except (OSError, ValueError, KeyError, StopIteration, TypeError, AttributeError):
                missing += 1
                continue
            native = digest(str(project))[:16] if project else None
            key = digest("antigravity:" + str(native) + ":" + cwd)[:16]
            group = groups.setdefault(key, dict(agent="antigravity", cwd=cwd,
                                                project_ref=native, files=[]))
            group["files"].append(dict(path=str(path), date=date, subagent=child,
                                       ref=digest("antigravity:" + sid)[:20]))
            seen.add(sid)
        if missing:
            unknown[root.name] = missing


def messages(obj):
    """Only user-visible content. Do not expose editor context, thinking or tool calls."""
    text = obj.get("content")
    if not isinstance(text, str) or not text.strip():
        return
    kind = obj.get("type"), obj.get("source")
    if kind == ("USER_INPUT", "USER_EXPLICIT"):
        if "<USER_REQUEST>" in text:
            text = text.split("<USER_REQUEST>", 1)[1].split("</USER_REQUEST>", 1)[0]
        elif text.lstrip().startswith("<"):
            return
        yield "user", text.strip()
    elif kind == ("PLANNER_RESPONSE", "MODEL"):
        yield "assistant", text
