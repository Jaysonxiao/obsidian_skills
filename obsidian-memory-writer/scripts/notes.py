"""Managed Markdown sections and conflict-checked local publication."""
import difflib
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path

from sessions import check, clean, digest

BEGIN = "<!-- BEGIN MEMORY -->"
END = "<!-- END MEMORY -->"
STATES = ("active", "proposed", "disputed", "superseded", "deprecated", "archived")
HEADINGS = ("当前结论", "待验证提议", "存在争议", "已取代", "已废弃", "归档")


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def check_project_boundary(root, path):
    registry = root / ".knowledge-config/projects.json"
    check(registry.resolve() == registry, "linked project registry")
    if not registry.exists():
        return
    def normalized(value):
        return unicodedata.normalize("NFC", value.as_posix()).casefold().rstrip("/") + "/"

    candidate = normalized(path)
    for project in json.loads(registry.read_text())["projects"].values():
        custom = project.get("knowledge_path")
        if custom:
            directory = normalized((root / custom).resolve())
            check(not candidate.startswith(directory) and not directory.startswith(candidate),
                  "overlaps registered code notes")


def target(root, name):
    check(isinstance(name, str) and name.endswith(".md") and
          all(part and part == part.strip() and not part.startswith(".") and
              not re.search(r'[\\:*?"<>|#\[\]\x00-\x1f]', part) for part in name.split("/")),
          "unsafe note path")
    path = root / "Memory" / name
    check_project_boundary(root, path)
    check(path.resolve() == path and not path.is_symlink(), "linked note path")
    check(not path.exists() or (path.is_file() and path.stat().st_nlink == 1),
          "expected regular unlinked file")
    return path


def read(root, name):
    path = target(root, name)
    return path.read_bytes().decode() if path.exists() else None


def documents(root):
    folder = root / "Memory"
    check(folder.resolve() == folder, "linked Memory")
    check_project_boundary(root, folder)
    for path in sorted(folder.rglob("*.md")):
        if path.name.casefold() == "_index.md" or path.is_symlink() or not path.is_file() or path.resolve() != path:
            continue
        if path.stat().st_nlink == 1:
            yield path.relative_to(folder).as_posix(), path.read_text()


def inventory(root, query="", history=False):
    result = []
    for name, body in documents(root):
        if not history and BEGIN in body:
            rows = parse(body)
            body = "\n".join(e["text"] for e in rows if e["section"] in ACTIVE)
            if any(e["section"] == "存在争议" for e in rows):
                body += "\n存在争议，请查阅历史。"
        if query.casefold() in (name + "\n" + body).casefold():
            item = {"path": name}
            if query:
                found = body.casefold().find(query.casefold())
                start = max(0, found - 400) if found >= 4000 else 0
                item["text"] = body[start:start + 4000]
                item["truncated"] = len(body) > 4000
            result.append(item)
    return result


# One independently reviewable assertion per paragraph, including narrative sections.
ACTIVE = ("当前结论", "背景", "问题现象", "原因", "设计取舍", "处理方式", "适用范围", "注意事项", "验证方法")
SECTIONS = ACTIVE + HEADINGS[1:]
FOOT = re.compile(r"\[\^(mem[0-9]+)\]")
LEGACY = re.compile(r"- (.+) 〔(\d{4}-\d\d-\d\d · .+)〕")


def parse(body):
    """Parse only our marked region. Refuse to drop unknown or damaged text."""
    check(body.count(BEGIN) == body.count(END) == 1 and body.index(BEGIN) < body.index(END),
          "unmanaged note or invalid markers")
    raw = body.split(BEGIN)[1].split(END)[0]
    section = None
    entries, definitions = [], {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        if line.startswith("## "):
            section = line[3:]
            check(section in SECTIONS + ("来源",), "unknown section in managed region")
            continue
        foot = FOOT.match(line)
        if section == "来源" and foot:
            label = foot[1]
            check(label not in definitions and line[foot.end():].startswith(": "), "invalid footnote")
            definitions[label] = line[foot.end()+2:]
            continue
        check(section in SECTIONS, "unrecognized managed text")
        legacy = LEGACY.fullmatch(line)
        if legacy:
            text, source = legacy.groups()
            label = None
        else:
            match = re.fullmatch(r"(?:- )?(.+)\[\^(mem[0-9]+)\]", line)
            check(match, "missing evidence marker")
            text, label = match.groups()
            source = None
        entries.append(dict(section=section, text=text, label=label, source=source, line=line))
    labels = set()
    for entry in entries:
        if entry["label"]:
            labels.add(entry["label"])
            entry["source"] = definitions.get(entry["label"])
            check(entry["source"], "missing evidence")
    check(labels == set(definitions), "orphan evidence")
    return entries


def format_note(old, entries):
    prefix, rest = old.split(BEGIN)
    suffix = rest.split(END)[1]
    reserved = set(FOOT.findall(prefix + suffix))
    existing = {e["label"] for e in entries if e.get("label")}
    check(not existing.intersection(reserved), "manual footnote collision")
    reserved.update(existing)
    serial = 1
    blocks, sources = [], {}
    by_source = {e["source"]: e["label"] for e in entries if e.get("label")}
    for section in SECTIONS:
        lines = []
        for entry in entries:
            if entry["section"] != section:
                continue
            label = by_source.get(entry["source"])
            if not label:
                while f"mem{serial}" in reserved:
                    serial += 1
                label = f"mem{serial}"
                serial += 1
                by_source[entry["source"]] = label
            mark = f"[^{label}]"
            bullet = "- " if section == "当前结论" else ""
            lines.append(bullet + entry["text"] + mark)
            sources[mark] = entry["source"]
        if lines:
            blocks.append("## " + section + "\n\n" + "\n\n".join(lines))
    if sources:
        blocks.append("## 来源\n\n" + "\n".join(k + ": " + v for k, v in sources.items()))
    return prefix + BEGIN + "\n\n" + "\n\n".join(blocks) + "\n\n" + END + suffix


def render(project, name, old, claims, scene_type=None):
    check(claims, "empty note")
    if old is None:
        ident = digest(project + "/" + name)[:24]
        label = f"scene_type: {scene_type}\n" if scene_type else ""
        old = (f"---\nmemory_id: {ident}\n{label}---\n# {Path(name).stem}\n\n"
               f"{BEGIN}\n{END}\n")
    entries = parse(old)
    for item in claims:
        for retired in item.get("retire", []):
            matches = [e for e in entries if e.get("line") == retired and
                       e["section"] in ACTIVE + ("待验证提议",)]
            check(len(matches) == 1, "unknown superseded line")
            matches[0]["section"] = "已取代"
    added = False
    for item in claims:
        text = item["text"]
        check(text.strip() and len(text.splitlines()) == 1 and text == text.strip()
              and not re.search(r"<[a-zA-Z!/]|\]\(|!\[|\[\^|[\x00-\x1f]|^(?:#|[-*+] |>)", text)
              and clean(text) == text, "unsafe claim or possible secret")
        section = HEADINGS[STATES.index(item["state"])]
        if item["state"] == "active":
            section = item.get("section", section)
            check(section in ACTIVE, "invalid active section")
        duplicate = next((e for e in entries if e["text"] == text and (
            e["section"] == section or (e["section"] in ACTIVE and section in ACTIVE))), None)
        if duplicate:
            if item.get("code_note"):
                link = " · [[" + item["code_note"][:-3] + "]]"
                check(duplicate["source"].endswith(link),
                      "code link differs; explicitly retire the previous claim and review")
            continue
        source = f"{item['as_of']} · {project} · {', '.join(item['refs'])}"
        if item.get("code_note"):
            source += " · [[" + item["code_note"][:-3] + "]]"
        entries.append(dict(text=text, section=section, source=source))
        added = True
    check(added or not any(i.get("retire") for i in claims), "replacement required")
    return format_note(old, entries) if added else old


def diff(changes):
    return {k: "".join(difflib.unified_diff((old or "").splitlines(True),
                                           (new or "").splitlines(True), k, k))
            for k, (old, new) in changes.items()}


def swap(root, name, before, after):
    path = target(root, name)
    check(read(root, name) == before, "conflict: " + name)
    if after is None:
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(after.encode())
        tmp = Path(stream.name)
    try:
        check(read(root, name) == before, "concurrent edit: " + name)
        if before is None:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def publish(root, changes):
    done = []
    try:
        for name, (before, after) in changes.items():
            swap(root, name, before, after)
            done.append(name)
    except Exception:
        for name in reversed(done):
            before, after = changes[name]
            swap(root, name, after, before)
        raise


def forget_changes(root, ref):
    """Withdraw whole managed lines referencing a session, leaving manual text intact."""
    changes = {}
    for item in inventory(root):
        name = item["path"]
        old = read(root, name)
        if not old or ref + "." not in old or BEGIN not in old:
            continue
        entries = parse(old)
        kept = [e for e in entries if ref + "." not in e["source"]]
        if len(kept) != len(entries):
            changes[name] = [old, format_note(old, kept)]
    return changes
