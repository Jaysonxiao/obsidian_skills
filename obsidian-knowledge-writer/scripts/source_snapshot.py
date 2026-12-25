"""Read committed blobs through a project-scoped, filtered Git snapshot."""
import hashlib
import json

import local_cache
from knowledge_ignore import RULES, exclusions, ignore_rules, ignored_paths, run, scope_inputs, tree

def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


class Snapshot:
    def __init__(self, repo, head, base, records, previous_exclusions=(), *, cache=None, expected=None):
        self.repo = repo
        self.head = head
        self.base = base
        self.previous_exclusions = set(previous_exclusions)
        # Only a query pinned to the ID returned by a fresh inspect may use
        # cached metadata. Rebind every cached path and blob to that exact ID.
        if cache and expected:
            saved = local_cache.load(cache)
            if saved.get("id") == expected:
                controls = {} if (repo / RULES).exists() else tree(repo, head, [RULES])
                self.rules = ignore_rules(repo, controls)
                self.scope_id = scope_inputs(self.rules, records)
                self.current = saved.get("files")
                self.excluded = saved.get("excluded")
                if (isinstance(self.current, dict) and isinstance(self.excluded, list)
                        and self.binding() == expected):
                    self.id = expected
                    self.visible = set(self.current)
                    return
        self.current = tree(repo, head)
        self.rules = ignore_rules(repo, self.current)
        self.scope_id = scope_inputs(self.rules, records)
        blocked, self.excluded = exclusions(repo, head, self.current, self.rules, records)
        self.visible = self.current.keys() - blocked
        self.current = {p: oid for p, oid in self.current.items() if p in self.visible}
        self.id = self.binding()
        if cache and (not expected or self.id == expected):
            local_cache.save(cache, {"id": self.id, "files": self.current, "excluded": self.excluded})

    def binding(self):
        binding = [str(self.repo), self.head, self.base, self.scope_id, self.current,
                   self.excluded, sorted(self.previous_exclusions)]
        return fingerprint(json.dumps(binding, sort_keys=True).encode())

    def check(self, expected):
        if expected != self.id:
            raise ValueError("source snapshot or ignore rules changed; run inspect and preview again")

    def previous_paths(self):
        if not self.base:
            return {}
        old = tree(self.repo, self.base)
        removed = old.keys() - self.current.keys()
        blocked = {RULES} | ignored_paths(self.rules, removed)
        excluded = self.previous_exclusions.union(self.excluded)
        return {p: oid for p, oid in old.items()
                if p not in blocked and fingerprint(p.encode()) not in excluded}

    def read(self, path, previous=False):
        if previous:
            # The old tree can be large. Resolve only this literal path and
            # enforce both the previously published and the current filters.
            oid = None
            if (self.base and path != RULES and fingerprint(path.encode()) not in self.previous_exclusions
                    and fingerprint(path.encode()) not in self.excluded
                    and path not in ignored_paths(self.rules, [path])):
                oid = tree(self.repo, self.base, [path]).get(path)
        else:
            oid = self.current.get(path) if path in self.visible else None
        if not oid:
            raise ValueError("path not available in filtered snapshot")
        return run(self.repo, "cat-file", "blob", oid)

    def changes(self):
        if not self.base:
            return ["A\t" + p for p in sorted(self.visible)]
        old = self.previous_paths()
        added = self.visible - old.keys()
        deleted = old.keys() - self.visible
        # Keep Git's rename information only if both names are visible. Crossing
        # an exclusion boundary produces just the visible addition or deletion.
        raw = run(self.repo, "diff", "--no-ext-diff", "--no-textconv", "--name-status",
                  "-z", "--find-renames", self.base, self.head)
        fields = iter(raw.rstrip(b"\0").split(b"\0") if raw else ())
        changes = []
        for code in fields:
            path = next(fields).decode()
            if code.startswith(b"R"):
                dest = next(fields).decode()
                if path in deleted and dest in added:
                    changes.append(f"{code.decode()}\t{path}\t{dest}")
                    deleted.remove(path)
                    added.remove(dest)
            elif path in self.visible and path in old:
                changes.append(f"{code.decode()}\t{path}")
        changes.extend("A\t" + path for path in added)
        changes.extend("D\t" + path for path in deleted)
        return sorted(changes)

    def search(self, query, limit):
        """Literal, fixed-string grep over explicit approved paths at the pinned SHA."""
        if not query.strip() or "\n" in query:
            raise ValueError("search requires a single non-empty line")
        paths = sorted(self.visible)
        for start in range(0, len(paths), 128):
            output = run(self.repo, "--literal-pathspecs", "grep", "--no-textconv", "--no-color",
                         "--no-column", "--no-heading", "--no-break", "-I", "-n", "-z",
                         "-F", "-e", query, self.head, "--", *paths[start:start + 128],
                         allow_empty=True)
            # With -z the path (possibly containing newlines) and line number
            # terminate with NUL. Only the matching text terminates with LF.
            offset = 0
            while offset < len(output):
                end_name = output.index(b"\0", offset)
                end_number = output.index(b"\0", end_name + 1)
                end_text = output.index(b"\n", end_number + 1)
                path = output[offset:end_name].decode().removeprefix(self.head + ":")
                line = output[end_name + 1:end_number]
                text = output[end_number + 1:end_text]
                offset = end_text + 1
                if path in self.visible:
                    yield {"path": path, "line": int(line), "text": text.decode(errors="replace")[:500]}
                    limit -= 1
                    if limit == 0:
                        return
