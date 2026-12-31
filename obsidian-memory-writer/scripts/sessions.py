"""Read-only adapters for local JSONL histories. Never run recorded commands."""
import datetime
import hashlib
import json
import re
from pathlib import Path

import antigravity

ROOTS = {"codex": ".codex/sessions", "claude": ".claude/projects"}
SECRET = re.compile(
    r"(?i)(?:bearer\s+\S+|(?:sk-|ghp_|github_pat_|xox[baprs]-)[\w-]{6,}|"
    r"(?:password|passwd|token|authorization|api[_-]?key|secret|cookie)[\"']?\s*[:=].*|"
    r"\w+://[^\s/]+:[^\s/]+@\S+|[\w.+-]+@[\w.-]+\.\w+)"
)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def clean(text):
    if "PRIVATE KEY" in text.upper():
        return "[sensitive block omitted]"
    text = SECRET.sub("[redacted]", text).replace(str(Path.home()), "~")
    return re.sub(r"/(?:Users|home)/[^/\s]+", "~", text)


def metadata(path, agent, *, with_child=False):
    with path.open("rb") as stream:
        for _ in range(32):
            line = stream.readline()
            if not line or not line.endswith(b"\n"):
                break
            obj = json.loads(line)
            if agent == "codex":
                if obj.get("type") != "session_meta":
                    continue
                item = obj["payload"]
                sid = item.get("id")
            else:
                item = obj
                sid = obj.get("sessionId")
            cwd = item.get("cwd")
            if sid and cwd and Path(cwd).is_absolute():
                stamp = obj.get("timestamp") or item.get("timestamp") or ""
                try:
                    date = datetime.date.fromisoformat(str(stamp)[:10]).isoformat()
                except ValueError:
                    date = None
                origin = item.get("source")
                child = (isinstance(origin, dict) and "subagent" in origin
                         or item.get("isSidechain") is True or "subagents" in path.parts)
                values = str(sid), str(Path(cwd).resolve()), date
                return values + (child,) if with_child else values
    raise ValueError("no session metadata")


def discover(home):
    groups, unknown = {}, {}
    for agent, folder in ROOTS.items():
        root = home / folder
        if root.resolve() != root:
            unknown[agent] = "linked root"
            continue
        for path in sorted(root.rglob("*.jsonl")):
            if not path.is_file() or path.resolve() != path:
                continue
            try:
                sid, cwd, date, child = metadata(path, agent, with_child=True)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                unknown[agent] = unknown.get(agent, 0) + 1
                continue
            key = digest(agent + ":" + cwd)[:16]
            entry = groups.setdefault(key, dict(agent=agent, cwd=cwd, files=[]))
            ref = digest(agent + ":" + sid + ":" + path.name)[:20]
            entry["files"].append(dict(path=str(path), ref=ref, date=date, subagent=child))
    antigravity.discover(home, groups, unknown, digest)
    return groups, unknown


def messages(obj, agent):
    """Normalize supported user-visible messages and selected command results."""
    if agent == "antigravity":
        yield from antigravity.messages(obj)
        return
    if agent == "codex":
        if obj.get("type") == "event_msg":
            event = obj["payload"]
            role = {"user_message": "user", "agent_message": "assistant"}.get(event.get("type"))
            if role:
                yield role, event.get("message", "")
            return
        if obj.get("type") != "response_item":
            return
        item = obj["payload"]
        if item.get("type") in ("function_call_output", "custom_tool_call_output"):
            yield "tool", item.get("output", "")
            return
        if item.get("type") != "message":
            return
    else:
        if obj.get("type") not in ("user", "assistant") or obj.get("isMeta"):
            return
        item = obj["message"]
    role = item.get("role")
    if role not in ("user", "assistant"):
        return
    content = item.get("content", [])
    if isinstance(content, str):
        yield role, content
        return
    for block in content:
        kind = block.get("type")
        if kind in ("input_text", "output_text", "text"):
            yield role, block.get("text", "")
        elif kind == "tool_result":
            value = block.get("content", "")
            if isinstance(value, list):
                value = "\n".join(x.get("text", "") for x in value if x.get("type") == "text")
            yield "tool", value


INSTRUCTION_PREFIXES = ("<environment_context>", "<permissions instructions>",
                        "<INSTRUCTIONS>", "# AGENTS.md instructions")


def check_scope(obj, source):
    item = obj.get("payload") if source["agent"] == "codex" else obj
    cwd = item.get("cwd") if isinstance(item, dict) else None
    check(not cwd or str(Path(cwd).resolve()) == source["cwd"], "mixed project")


def source_truncated(obj):
    return "content" in (obj.get("truncated_fields") or []) or (
        obj.get("type") == "USER_INPUT" and "<USER_REQUEST>" in obj.get("content", "")
        and "</USER_REQUEST>" not in obj["content"])


def extract(obj, source, offset):
    for i, (role, text) in enumerate(messages(obj, source["agent"])):
        if not isinstance(text, str) or not text.strip():
            continue
        if text.lstrip().startswith(INSTRUCTION_PREFIXES):
            continue
        if "PRIVATE KEY" in text.upper():
            text = "[sensitive block omitted]"
        if role == "tool":
            lines = [x for x in text.splitlines() if re.search(
                r"(?i)\b(error|failed|exception|passed|exit code)\b|失败|报错", x)]
            text = "\n".join(lines[:5])[:800]
            if not text:
                continue
        text = clean(text.strip())
        fingerprint = digest(json.dumps(obj, sort_keys=True))[:12]
        row = dict(id=f"{source['ref']}.{offset}.{i}.{fingerprint}", role=role,
                   time=obj.get("timestamp") or obj.get("created_at", ""), text=text[:6000], truncated=source_truncated(obj) or len(text) > 6000)
        if role == "assistant" and FINDING.search(row["text"]):
            row["signal"] = "review"
        yield row


# Only suppress an entire short, unambiguous progress message. Mixed messages survive.
ROUTINE = re.compile(
    r"(?:我(?:先|会|正在)?|正在|接下来|现在|继续|马上)?(?:再|继续|先)?"
    r"(?:检查|查看|读取|运行|执行|等待|跑|重跑|分析|整理)(?:一下|这批|当前|相关|全部|完整的?)*"
    r"(?:文件|目录|项目结构|代码|日志|测试|回归测试|测试结果|测试完成|进度|输出)[。.…！! ]*"
    r"|(?:running tests|checking files|working on it|please wait)[. ]*", re.I)
FINDING = re.compile(
    r"发现|根因|修复|错误|失败|遗漏|误判|风险|改为|放弃|回滚|冲突|验证通过|不再|"
    r"\b(?:failed|regression|root cause|fixed|reverted|bug|error)\b", re.I)


def prefix(stream, length):
    h = hashlib.sha256()
    while length:
        chunk = stream.read(min(length, 1048576))
        if not chunk:
            break
        h.update(chunk)
        length -= len(chunk)
    return h


def verify(source, cursor):
    path = Path(source["path"])
    check(path.resolve() == path, "source path changed")
    check(path.stat().st_size == cursor["size"], "session size changed; discard and rescan")
    with path.open("rb") as stream:
        check(prefix(stream, cursor["end"]).hexdigest() == cursor["hash"],
              "evidence changed; discard batch and rescan")


def read_slice(source, cursor, budget):
    path = Path(source["path"])
    check(path.resolve() == path, "linked source")
    rows, errors, used, filtered = [], 0, 0, 0
    info = path.stat()
    size = info.st_size
    if (cursor.get("end") == size and cursor.get("mtime") == info.st_mtime_ns
            and cursor.get("inode") == info.st_ino):
        return [], cursor, dict(start=size, bytes=0, chars=0, errors=0, remaining=0)
    with path.open("rb") as stream:
        start = cursor.get("end", 0)
        h = prefix(stream, start)
        if start and h.hexdigest() != cursor["hash"]:
            stream.seek(0)
            h, start = hashlib.sha256(), 0
        recent = cursor.get("recent", []) if start else []
        while True:
            pos = stream.tell()
            line = stream.readline()
            if not line.endswith(b"\n") or stream.tell() > size:
                stream.seek(pos)
                break
            try:
                obj = json.loads(line)
                check_scope(obj, source)
                events = list(extract(obj, source, pos))
            except (json.JSONDecodeError, UnicodeError, AttributeError, TypeError, KeyError):
                errors += 1
                break
            # Pair duplicate Codex records across JSONL lines and budget boundaries.
            pending, unique = list(recent), []
            for event in events:
                if source["agent"] == "codex" and event["role"] != "tool":
                    kind = obj["type"]
                    signature = digest(event["role"] + event["text"])
                    other = "event_msg" if kind == "response_item" else "response_item"
                    if [other, signature] in pending:
                        pending.remove([other, signature])
                        continue
                    pending.append([kind, signature])
                unique.append(event)
            events = []
            for event in unique:
                if event["role"] == "assistant":
                    if ROUTINE.fullmatch(event["text"]):
                        continue
                events.append(event)
            cost = sum(len(x["text"]) for x in events)
            if cost > budget - used:
                stream.seek(pos)
                break
            filtered += len(unique) - len(events)
            recent = pending[-12:]
            rows.extend(events)
            used += cost
            h.update(line)
        end = stream.tell()
        return rows, dict(end=end, hash=h.hexdigest(), size=size,
                          mtime=info.st_mtime_ns, inode=info.st_ino, recent=recent), dict(
            start=start, bytes=end-start, chars=used, errors=errors, filtered_progress=filtered,
            remaining=path.stat().st_size-end)


def evidence(source, event_id):
    ref, pos, _, _ = event_id.split(".")
    check(ref == source["ref"] and int(pos) >= 0, "event outside selection")
    with open(source["path"], "rb") as stream:
        if int(pos):
            stream.seek(int(pos)-1)
            check(stream.read(1) == b"\n", "invalid event position")
        stream.seek(int(pos))
        obj = json.loads(stream.readline())
    for row in extract(obj, source, int(pos)):
        if row["id"] == event_id:
            return row
    raise ValueError("missing event")


def sample_window(source, rng, count=6):
    """Random contiguous window of visible dialogue before Writer topic selection."""
    from collections import deque

    path = Path(source["path"])
    check(path.resolve() == path, "source path changed")
    recent = deque(maxlen=count)
    selected = []
    windows = 0
    info = path.stat()
    with path.open("rb") as stream:
        while True:
            pos = stream.tell()
            line = stream.readline()
            if not line:
                break
            check(line.endswith(b"\n"), "incomplete source")
            obj = json.loads(line)
            check_scope(obj, source)
            for index, (role, text) in enumerate(messages(obj, source["agent"])):
                if role not in ("user", "assistant") or not isinstance(text, str):
                    continue
                if not text.strip() or text.lstrip().startswith(INSTRUCTION_PREFIXES):
                    continue
                sanitized = clean(text)
                recent.append(dict(offset=pos, index=index, role=role,
                                   time=obj.get("timestamp") or obj.get("created_at", ""), text=sanitized[:1200],
                                   truncated=source_truncated(obj) or len(sanitized) > 1200))
                if len(recent) == count:
                    windows += 1
                    if rng.randrange(windows) == 0:
                        selected = list(recent)
    check(path.stat().st_mtime_ns == info.st_mtime_ns, "source changed")
    return dict(session=source["ref"], version=info.st_mtime_ns, window=selected or list(recent),
                status="sampled" if recent else "no_visible_messages")


def map_sample(source, rng, count=6):
    """Bounded user-intent sample, with the first and most recent request retained."""
    path = Path(source["path"])
    check(path.resolve() == path, "source path changed")
    version = path.stat()
    first = latest = None
    middle, seen = [], set()
    with path.open("rb") as stream:
        for line in stream:
            check(line.endswith(b"\n"), "incomplete source")
            obj = json.loads(line)
            check_scope(obj, source)
            for role, text in messages(obj, source["agent"]):
                if role != "user" or not isinstance(text, str):
                    continue
                text = text.strip()
                if not text or text.startswith(INSTRUCTION_PREFIXES):
                    continue
                signature = digest(text)
                if signature in seen:
                    continue
                seen.add(signature)
                intent = dict(time=obj.get("timestamp") or obj.get("created_at", ""),
                              text=clean(text)[:180])
                if first is None:
                    first = intent
                    continue
                if latest is not None:
                    slot = rng.randrange(len(seen)-2)
                    if len(middle) < count-2:
                        middle.append(latest)
                    elif slot < count-2:
                        middle[slot] = latest
                latest = intent
    check(path.stat().st_mtime_ns == version.st_mtime_ns, "source changed")
    return dict(session=source["ref"], status="sampled" if first else "no_user_requests",
                requests=[x for x in [first, *middle, latest] if x])
