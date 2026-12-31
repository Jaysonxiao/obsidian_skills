"""Look only in the current project's registered published code knowledge."""
import json
import re
import unicodedata
from pathlib import Path

import notes
from sessions import check, clean, digest

ROOTS = {"backend": "Backend-Knowledge", "frontend": "Frontend-Knowledge",
         "fullstack": "Fullstack-Knowledge"}


def code_notes(root, project):
    registry = root / ".knowledge-config/projects.json"
    check(registry.resolve() == registry, "linked registry")
    if not registry.is_file():
        return
    config = json.loads(registry.read_text()).get("projects", {}).get(project)
    if not config:
        return
    base = config.get("knowledge_path")
    if not base:
        profile = ROOTS[config.get("profile", "backend")]
        base = f"{profile}/Projects/{project}"
    folder = root / base
    check(not Path(base).is_absolute() and all(part and not part.startswith(".")
          for part in base.split("/")) and folder.resolve() == folder
          and base.split("/")[0].casefold() != "memory", "unsafe code knowledge root")
    for path in sorted(folder.rglob("*.md")):
        name = path.relative_to(root).as_posix()
        if (path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1
                or any(p.startswith(".") for p in path.parts[len(root.parts):])
                or re.search(r"[\[\]|#\x00-\x1f]", name)):
            continue
        yield name, path.read_text(encoding="utf-8")


def normalized(text):
    value = unicodedata.normalize("NFKC", text).casefold().strip()
    value = re.sub(r"^(?:[-*+] |#+ )", "", value)
    return re.sub(r"[\s`*]", "", value).rstrip("。.")


def candidates(root, project, topics):
    terms = {}
    for topic in topics:
        path = topic["path"]
        if path:
            words = [Path(path).parts[1].removesuffix(".md"), Path(path).stem]
            words.extend(topic.get("keywords", []))
            terms.setdefault(path, set()).update(w.casefold() for w in words if w.strip())
    found = {name: [] for name in terms}
    if terms:
        for path, text in code_notes(root, project):
            body = text.casefold()
            for name, words in terms.items():
                hits = [word for word in words if word in path.casefold() or word in body]
                if not hits:
                    continue
                pos = max(0, min((body.find(w) for w in hits if w in body), default=0) - 80)
                score = len(hits) + 3 * sum(w in path.casefold() for w in hits)
                found[name].append(dict(path=path, score=score, excerpt=clean(text[pos:pos+300])))
    return {k: sorted(v, key=lambda x: -x["score"])[:5] for k, v in found.items()}


def verify_claims(root, project, payload):
    """Require an explicit reclassification for duplicates, never silently lose facts."""
    required = {row["code_note"] for rows in payload.values() for row in rows if row.get("code_note")}
    versions = {}
    facts = {normalized(row["text"]) for rows in payload.values() for row in rows
             if row["state"] == "active"}
    if required or facts:
        for path, body in code_notes(root, project):
            if path in required:
                versions[path] = digest(body)
            if any(normalized(line) in facts for line in body.splitlines() if line.strip()):
                raise ValueError(f"duplicate code fact in {path}; reclassify or retain only new context")
    check(required == set(versions), "code_note outside project or missing")
    return versions


def backlinks(root, project, code_note):
    """Resolve current claim footnotes without maintaining a second link index."""
    check(any(name == code_note for name, _ in code_notes(root, project)),
          "code_note outside project or missing")
    link = "[[" + code_note[:-3] + "]]"
    matches = []
    for name, body in notes.documents(root):
        if not body or notes.BEGIN not in body or link not in body:
            continue
        claims = []
        rows = notes.parse(body)
        if any(row["section"] == "存在争议" for row in rows):
            continue
        for row in rows:
            if row["section"] not in notes.ACTIVE:
                continue
            fields = row["source"].split(" · ")
            if len(fields) == 4 and fields[1] == project and fields[3] == link:
                claims.append(dict(as_of=fields[0], section=row["section"], text=row["text"]))
        if claims:
            matches.append(dict(path="Memory/" + name, claims=claims))
    return dict(project=project, code_note=code_note, backlinks=matches)
