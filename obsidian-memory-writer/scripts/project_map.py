"""Human approval of module/subject boundaries is separate from note publication."""
from pathlib import Path
import re
import secrets
import unicodedata

import notes
from sessions import check, clean, digest

START = "<!-- BEGIN PROJECT MAP -->"
END = "<!-- END PROJECT MAP -->"


def key(text):
    return unicodedata.normalize("NFC", text).casefold()


def index_path(mapping):
    return mapping["folder"] + "/_index.md"


def fingerprint(root, folder):
    text = notes.read(root, folder + "/_index.md")
    return digest(text) if text is not None else None


def validate_map(root, proposal):
    check(proposal["mode"] in ("code", "chat"), "expected code or chat")
    modules = proposal["modules"]
    check(isinstance(modules, list) and modules, "at least one module required")
    names = set()
    for name in [proposal["folder"]] + [m["name"] for m in modules]:
        check(isinstance(name, str) and "/" not in name and key(name) != "_index"
              and not name.casefold().endswith(".md"), "invalid map folder or module")
        notes.target(root, name + "/_index.md")
    for item in modules:
        name = key(item["name"])
        check(name not in names, "duplicate module")
        names.add(name)
        for field in ("scope", "basis"):
            value = item[field]
            check(isinstance(value, str) and value.strip() and clean(value) == value
                  and not re.search(r"[\x00-\x1f<>\[\]]", value), "invalid map " + field)
    return dict(mode=proposal["mode"], folder=proposal["folder"],
                modules=[{k: m[k] for k in ("name", "scope", "basis")} for m in modules])


def propose(root, state, project, payload):
    groups = state["projects"][project]
    proposal = validate_map(root, payload)
    folder = proposal["folder"]
    for other, record in state.get("maps", {}).items():
        check(other == project or key(record["folder"]) != key(folder), "project folder already claimed")
    old = state.get("maps", {}).get(project)
    check(not old or old["folder"] == folder, "project folder migration requires separate review")
    current = notes.read(root, index_path(proposal))
    version = old["version"] if old else 0
    if current is not None:
        managed(current, project)
        version = max(version, int(re.search(r"(?m)^版本 (\d+) · ", current.split(START)[1])[1]))
    new = dict(**proposal, project=project, groups=sorted(groups), version=version + 1,
               map_id=secrets.token_hex(16), base=fingerprint(root, folder))
    state.setdefault("proposals", {})[project] = new
    return dict(candidate=new, previous=old, requires_confirmation=True)


def confirm(root, state, project, map_id):
    proposal = state.get("proposals", {}).get(project)
    check(proposal and proposal["map_id"] == map_id, "unknown or outdated map id")
    check(proposal["groups"] == sorted(state["projects"][project])
          and proposal["base"] == fingerprint(root, proposal["folder"]), "map inputs changed")
    for other, record in state.get("maps", {}).items():
        check(other == project or key(record["folder"]) != key(proposal["folder"]),
              "project folder already claimed")
    state.setdefault("maps", {})[project] = proposal
    del state["proposals"][project]
    return proposal


def approved(root, state, project):
    record = state.get("maps", {}).get(project)
    check(record and project not in state.get("proposals", {}), "confirm project map before scanning")
    check(record["groups"] == sorted(state["projects"][project]), "source groups changed; reconfirm map")
    check(record["base"] == fingerprint(root, record["folder"]), "project index changed; reconfirm map")
    return record


def require_path(mapping, path):
    parts = Path(path).parts
    check(len(parts) == 3 and parts[0] == mapping["folder"]
          and parts[1] in {m["name"] for m in mapping["modules"]},
          "outside confirmed map; leave pending and propose a map revision")


def managed(old, project):
    check(old.count(START) == old.count(END) == 1 and old.index(START) < old.index(END),
          "unmanaged project index")
    body = old.split(START)[1].split(END)[0]
    check(re.search(r"(?m)^版本 \d+ · " + re.escape(project) + r" · ", body),
          "invalid or foreign project index")


def update(root, mapping, changes):
    folder = mapping["folder"]
    project = mapping["project"]
    name = index_path(mapping)
    old = notes.read(root, name)
    if old is not None:
        managed(old, project)
    template = old if old is not None else f"# {folder}\n\n{START}\n{END}\n"
    heading = "功能地图" if mapping["mode"] == "code" else "主题地图"
    blocks = [f"版本 {mapping['version']} · {project} · {heading}"]
    for module in mapping["modules"]:
        title = module["name"]
        path = f"{folder}/{title}/_index.md"
        visible = changes[path][1] if path in changes else notes.read(root, path)
        link = f"[[Memory/{path[:-3]}|{title}]]" if visible else title + "（尚无索引）"
        blocks.append(f"## {link}\n\n{module['scope']}")
    new = template.split(START)[0] + START + "\n\n" + "\n\n".join(blocks) + "\n\n" + END + template.split(END)[1]
    if new != old:
        changes[name] = [old, new]
