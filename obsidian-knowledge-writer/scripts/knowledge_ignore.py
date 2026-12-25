"""Git ignore semantics. Edit Writer's copy and run tools/sync_shared.py."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


RULES = ".knowledgeignore"


def scope_inputs(rules, records):
    """At a fixed HEAD, identical controls imply identical exclusions."""
    return hashlib.sha256(rules + b"\0" + json.dumps(records, sort_keys=True).encode()).hexdigest()


def exclusions(repo, head, files, rules, records):
    blocked = ignored_paths(rules, files) | active_ignores(repo, head, files, records) | {RULES}
    return blocked, sorted(hashlib.sha256(p.encode()).hexdigest() for p in files.keys() & blocked)


def run(repo, *args, data=None, allow_empty=False, env=None):
    command = ["git", "--no-optional-locks", "-C", str(repo), *args]
    result = subprocess.run(command, input=data, capture_output=True, env=env)
    if result.returncode and not (allow_empty and result.returncode == 1):
        raise ValueError(result.stderr.decode(errors="replace").strip() or "Git snapshot read failed")
    return result.stdout


def tree(repo, commit, paths=None):
    """Regular files only. Never traverse a Git symlink or a submodule."""
    files = {}
    if paths is not None and not paths:
        return files
    specs = ["--", *paths] if paths is not None else []
    listing = run(repo, "--literal-pathspecs", "ls-tree", "-rz", "--full-tree", commit, *specs)
    for record in listing.split(b"\0"):
        if not record:
            continue
        meta, path = record.split(b"\t", 1)
        mode, kind, oid = meta.split()
        if kind == b"blob" and mode in (b"100644", b"100755"):
            files[path.decode()] = oid.decode()
    return files


def ignore_rules(repo, files):
    # The local control file can be untracked. A local deletion must not silently
    # expose paths covered by a committed policy.
    path = repo / RULES
    if path.is_symlink():
        raise ValueError(".knowledgeignore cannot be a symlink")
    if path.exists():
        if not path.is_file():
            raise ValueError(".knowledgeignore must be a regular file")
        data = path.read_bytes()
    elif RULES in files:
        data = run(repo, "cat-file", "blob", files[RULES])
    else:
        return b""
    if b"\0" in data:
        raise ValueError("invalid .knowledgeignore")
    data.decode("utf-8")
    return data


def ignored_paths(rules, paths):
    """Use Git's pattern engine without inheriting the repo or user's Git ignores."""
    if not rules or not paths:
        return set()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    with tempfile.TemporaryDirectory() as directory:
        run(directory, "init", "-q", "--template=", env=env)
        (Path(directory) / ".gitignore").write_bytes(rules)
        data = b"".join(b"./" + path.encode() + b"\0" for path in paths)
        output = run(directory, "-c", "core.ignorecase=false", "-c", "core.excludesFile=" + os.devnull,
                     "check-ignore", "--no-index", "-z", "--stdin", data=data,
                     allow_empty=True, env=env)
    return {p.decode().removeprefix("./") for p in output.split(b"\0") if p}


def active_ignores(repo, head, files, records):
    active = set()
    for path, record in records.items():
        if path not in files or files[path] != record["blob"]:
            continue
        start = record["commit"]
        if start != head:
            # Do not reactivate a rule after a later revert to the same blob.
            check = run(repo, "merge-base", start, head, allow_empty=True).strip()
            if check != start.encode():
                continue
            if run(repo, "--literal-pathspecs", "rev-list", "-1", start + ".." + head, "--", path):
                continue
        active.add(path)
    return active


def temporary_path(vault, project):
    path = vault / ".knowledge-config" / "temporary-ignores" / (project + ".json")
    if Path(project).name != project or path.resolve() != path:
        raise ValueError("unsafe temporary ignore configuration path")
    return path


def temporary_config(vault, project):
    path = temporary_path(vault, project)
    if not path.exists():
        return {}
    records = json.loads(path.read_bytes())
    if not isinstance(records, dict):
        raise ValueError("invalid temporary ignore configuration")
    for name, record in records.items():
        if (not name or "\0" in name or Path(name).is_absolute() or ".." in Path(name).parts
                or not isinstance(record, dict)):
            raise ValueError("invalid temporary ignore record")
        for key in ("commit", "blob"):
            value = record.get(key)
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", value):
                raise ValueError("invalid temporary ignore version")
    return records
