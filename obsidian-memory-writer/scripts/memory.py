"""Local, Vault-scoped workflow. Run from the installed Vault root."""
import argparse
import datetime
import fcntl
import json
import os
import re
import random
import secrets
import sqlite3
import sys
from pathlib import Path

import audit
import feature_index
import project_map
import notes
import related
from notes import canonical
from sessions import check, digest, discover, read_slice, verify, evidence, sample_window, map_sample


def load(path):
    return json.loads(Path(path).read_text())


def save(db, state):
    db.execute("INSERT OR REPLACE INTO workspace VALUES(1,?)", (canonical(state),))
    db.commit()


def archive(db, category, key, payload):
    db.execute("INSERT INTO archive VALUES(?,?,?)", (category, key, canonical(payload)))


def retrieve(db, category, key):
    row = db.execute("SELECT body FROM archive WHERE category=? AND id=?", (category, key)).fetchone()
    check(row, "unknown " + category)
    return json.loads(row[0])


def archive_ids(db, category):
    return [row[0] for row in db.execute(
        "SELECT id FROM archive WHERE category=? ORDER BY rowid DESC LIMIT 20", (category,))]


def project_files(home, keys):
    groups, _ = discover(home)
    files = {}
    for key in keys:
        check(key in groups, "missing project group: " + key)
        group = groups[key]
        for file in group["files"]:
            check(file["ref"] not in files, "duplicate session id")
            files[file["ref"]] = dict(file, agent=group["agent"], cwd=group["cwd"])
    return files


def validate(root, batch):
    if "map" in batch:
        mapping = batch["map"]
        check(mapping["base"] == project_map.fingerprint(root, mapping["folder"]),
              "project index changed; reconfirm map")
    feature_index.verify(root, batch.get("index_versions", {}))
    if batch.get("code_versions"):
        expected = batch["code_versions"]
        current = {k: digest(v) for k, v in related.code_notes(root, batch["project"]) if k in expected}
        check(expected == current, "linked code knowledge changed; reclassify and review")
    for ref, cursor in batch["ends"].items():
        verify(batch["files"][ref], cursor)
    for name, (old, _) in batch.get("changes", {}).items():
        check(notes.read(root, name) == old, "note changed: " + name)


def scan(state, home, args):
    check(not state.get("batch"), "pending batch: resume with show, or discard")
    mapping = project_map.approved(Path.cwd(), state, args.project)
    keys = state["projects"][args.project]
    files = project_files(home, keys)
    check(args.limit > 0 and args.chars > 0 and args.writer.strip(), "invalid budget or model")
    batch = dict(project=args.project, map=mapping, files={}, rows=[], ends={}, stats={},
                 writer=args.writer, seed=secrets.token_hex(16))
    left = args.chars
    check(set(args.session or []) <= set(files), "unknown session for this project")
    skipped_dates = 0
    children = [ref for ref, file in files.items() if file.get("subagent")]
    if args.since and args.until:
        check(args.since <= args.until, "invalid date range")
    for ref, source in files.items():
        if source.get("subagent") and not args.session:
            continue
        if args.since or args.until:
            date = source["date"]
            if not date or (args.since and date < str(args.since)) or (args.until and date > str(args.until)):
                skipped_dates += 1
                continue
        if args.session and ref not in args.session:
            continue
        if ref in state["excluded"]:
            continue
        if len(batch["ends"]) >= args.limit or left <= 0:
            break
        cursor = state["progress"].get(ref, {})
        rows, end, stats = read_slice(source, cursor, left)
        if stats["errors"] or stats["remaining"] or stats["bytes"]:
            batch["stats"][ref] = stats
        if not stats["bytes"]:
            continue
        if not rows:
            state["progress"][ref] = end
            continue
        batch["files"][ref] = source
        batch["ends"][ref] = end
        batch["rows"].extend(rows)
        left -= stats["chars"]
    if batch["rows"]:
        state["batch"] = batch
    return {"stats": batch["stats"], "chars": args.chars-left, "events": batch["rows"],
            "pending": bool(batch["rows"]), "session_count": len(files),
            "subagents_require_selection": children if not args.session else [],
            "outside_session_dates_or_undated": skipped_dates}


def classify(batch, topics):
    check(isinstance(topics, list) and topics, "topics required")
    known = {row["id"] for row in batch["rows"]}
    covered = set()
    for topic in topics:
        check(topic["reason"].strip() and topic["refs"] and set(topic["refs"]) <= known,
              "missing classification reason or invalid event")
        covered.update(topic["refs"])
        if topic["path"] == "":
            raise ValueError("empty path; use null to skip")
        if topic["path"] is not None:
            path = topic["path"]
            if "map" in batch:
                project_map.require_path(batch["map"], path)
            target = notes.target(Path.cwd(), path)
            check(target.name.casefold() != feature_index.INDEX, "reserved feature index")
            if "scene_type" in topic:
                feature_index.validate_category(topic["scene_type"])
            if not target.exists():
                parts = Path(path).parts
                check(feature_index.scene_path(path), "use project/feature/scene.md")
                feature = parts[1].removesuffix(".md")
                check("map" in batch or feature not in {"代码知识", "长期记忆", "需求资料", "技术决策", "问题排查", "历史记录",
                                      "工作", "学习", "生活", "设计决策", "项目经验", "排障经验"},
                      "classify by feature, not document type")
                check(topic.get("feature", feature) == feature, "feature does not match path")
            check(isinstance(topic.get("keywords", []), list), "keywords must be a list")
    check(covered == known, "classify all events, including skipped ones")
    batch.update(topics=topics)


def stage(root, batch, payload):
    validate(root, batch)
    paths, labels = {}, {}
    for topic in batch["topics"]:
        if topic["path"]:
            paths.setdefault(topic["path"], set()).update(topic["refs"])
            if "scene_type" in topic:
                label = labels.setdefault(topic["path"], topic["scene_type"])
                check(label == topic["scene_type"], "conflicting labels on one scene")
    check(set(paths) == set(payload), "draft paths must match classification")
    truncated = {row["id"] for row in batch["rows"] if row["truncated"]}
    claims, changes, risks = {}, {}, set()
    normalized = set()
    for name, entries in payload.items():
        key = name.casefold()
        check(key not in normalized, "duplicate path")
        normalized.add(key)
        old = notes.read(root, name)
        for item in entries:
            check(item["state"] in notes.STATES and item["refs"] and
                  set(item["refs"]) <= paths[name], "invalid claim status or source")
            if item["state"] == "active":
                check(set(item["refs"]) - truncated, "truncated evidence alone cannot establish current facts")
            datetime.date.fromisoformat(item["as_of"])
            cid = "c" + digest(canonical([name, item]))[:16]
            check(cid not in claims, "duplicate claim")
            claims[cid] = dict(item, path=name)
            if old or item.get("risk", True) or item["state"] != "active" or truncated.intersection(item["refs"]):
                risks.add(cid)
        if old and name in labels:
            check(feature_index.category(old) == labels[name], "reuse the existing scene_type")
        new = notes.render(batch["project"], name, old, entries, labels.get(name))
        if new != old:
            changes[name] = [old, new]
    if batch.get("map", {}).get("mode") == "chat":
        check(not any(c.get("code_note") for c in claims.values()), "chat mode excludes code notes")
        batch["code_versions"] = {}
    else:
        batch["code_versions"] = related.verify_claims(root, batch["project"], payload)
    batch["index_versions"] = feature_index.update(root, changes)
    if "map" in batch and payload:
        project_map.update(root, batch["map"], changes)
    batch.update(changes=changes, claims=claims, risks=sorted(risks),
                 sample=audit.samples(batch, risks, claims))
    batch["id"] = digest(canonical(batch))
    return audit.packet(batch)


def preview(root, db, state, restore=None):
    if restore:
        check(restore == state.get("latest"), "only latest backup can be restored")
        backup = retrieve(db, "backup", restore)
        changes = {name: [new, old] for name, (old, new) in backup["changes"].items()}
        for ref in state.get("forgotten", []):
            check(all(ref + "." not in (new or "") for _, new in changes.values()),
                  "restore would reintroduce withdrawn evidence")
        validate(root, {"ends": {}, "changes": changes})
        expected = backup.get("after_indexes", {})
        feature_index.verify(root, expected)
        plan = dict(restore=restore, changes=changes, index_versions=expected)
    else:
        batch = state["batch"]
        check(batch.get("review"), "independent review required")
        validate(root, batch)
        plan = dict(batch=batch["id"], review=batch["review"], changes=batch["changes"],
                    index_versions=batch.get("index_versions", {}))
    plan["id"] = secrets.token_hex(24)
    state["plan"] = plan
    out = dict(plan_id=plan["id"], diff=notes.diff(plan["changes"]),
               review=plan.get("review"), restore=restore)
    if not restore:
        out.update(project=batch["project"], topics=batch["topics"], sample=batch["sample"],
                   risk_count=len(batch["risks"]), claim_count=len(batch["claims"]),
                   sessions=len(batch["ends"]), stats=batch["stats"])
    return out


def apply(root, db, state, args):
    plan = state["plan"]
    check(args.confirm and plan["id"] == args.plan_id, "approval mismatch")
    if "restore" not in plan and "forget" not in plan:
        batch = state["batch"]
        check(batch.get("map") == project_map.approved(root, state, batch["project"]), "map changed")
        check(batch["id"] == plan["batch"] and batch["review"] == plan["review"],
              "review changed")
        validate(root, batch)
    else:
        check(not state.get("batch"), "discard pending batch before restore")
    validate(root, {"ends": {}, "changes": plan["changes"]})
    expected = plan.get("index_versions", {})
    feature_index.verify(root, expected)
    backup = dict(changes=plan["changes"], progress=state["progress"].copy(),
                  after_indexes=feature_index.after_versions(expected, plan["changes"]))
    archive(db, "backup", plan["id"], backup)
    state["interrupted"] = plan["id"]
    save(db, state)
    notes.publish(root, plan["changes"])
    if "forget" in plan:
        ref = plan["forget"]
        state["excluded"] = sorted(set(state["excluded"] + [ref]))
        state["forgotten"] = sorted(set(state.get("forgotten", []) + [ref]))
        state["progress"].pop(ref, None)
    elif "restore" in plan:
        state["progress"] = retrieve(db, "backup", plan["restore"])["progress"]
    else:
        record = state["maps"][batch["project"]]
        record["base"] = project_map.fingerprint(root, record["folder"])
        state["progress"].update(batch["ends"])
        archive(db, "report", batch["id"], dict(
            verdict=batch["review"], writer=batch["writer"], sample=batch["sample"],
            seed=batch["seed"], topics=batch["topics"], blind=batch["blind"],
            claims=batch["claims"], stats=batch["stats"], risks=batch["risks"]))
        del state["batch"]
    state["latest"] = plan["id"]
    del state["plan"], state["interrupted"]
    return {"backup": plan["id"], "changed": list(plan["changes"])}


def run(root, home, db, state, args):
    cmd = args.command
    if cmd == "status":
        return dict(maps=state.get("maps", {}), awaiting=list(state.get("proposals", {})), projects=state["projects"], pending=bool(state.get("batch")),
                    processed_sessions=len(state["progress"]), backups=archive_ids(db, "backup"),
                    latest=state.get("latest"),
                    reports=archive_ids(db, "report"), rejected=archive_ids(db, "failed"),
                    excluded=state["excluded"], interrupted=state.get("interrupted"))
    if cmd == "recover":
        check(args.confirm and args.plan_id == state.get("interrupted"), "wrong recovery id")
        for name, (before, after) in retrieve(db, "backup", args.plan_id)["changes"].items():
            if notes.read(root, name) != before:
                notes.swap(root, name, after, before)
        del state["interrupted"], state["plan"]
        return {"rolled_back": args.plan_id}
    check(not state.get("interrupted"), "check status and recover interrupted publication")
    if cmd == "map-show":
        return dict(confirmed=state.get("maps", {}).get(args.project),
                    candidate=state.get("proposals", {}).get(args.project))
    if cmd in ("map-propose", "map-confirm"):
        state.pop("plan", None)
        if cmd == "map-propose":
            return project_map.propose(root, state, args.project, load(args.file))
        result = project_map.confirm(root, state, args.project, args.map_id)
        pending = state.get("batch")
        if pending and pending["project"] == args.project:
            for field in ("topics", "index_versions", "code_versions", "id", "sample", "risks",
                          "claims", "changes", "review", "blind"):
                pending.pop(field, None)
            pending["map"] = result
        return result
    if cmd == "report":
        result = retrieve(db, "failed" if args.failed else "report", args.batch)
        check(not any(ref in canonical(result) for ref in state.get("forgotten", [])),
              "report references withdrawn evidence")
        return result
    if cmd == "discover":
        groups, unknown = discover(home)
        for group in groups.values():
            group["subagents"] = [f["ref"] for f in group["files"] if f.get("subagent")]
            group["sessions"] = {f["ref"]: f["date"] for f in group.pop("files")}
        return {"groups": groups, "unrecognized": unknown,
                "unsupported": ["cursor", "pi"]}
    if cmd == "register":
        check(not state.get("batch") and re.fullmatch("[a-z0-9_-]+", args.project),
              "pending batch or invalid project")
        project_files(home, args.groups)
        for key, groups in state["projects"].items():
            check(key == args.project or not set(groups).intersection(args.groups),
                  "source group already registered")
        check(set(state["projects"].get(args.project, [])) <= set(args.groups),
              "retain previous project groups when adding a source")
        state["projects"][args.project] = args.groups
        return state["projects"]
    if cmd == "exclude":
        check(not state.get("batch") and args.session, "discard batch before exclusion")
        state["excluded"] = sorted(set(state["excluded"] + args.session))
        return state["excluded"]
    if cmd in ("map-sample", "source-sample"):
        files = project_files(home, state["projects"][args.project])
        check(set(args.session or []) <= set(files), "unknown session")
        main = [k for k, file in files.items() if not file.get("subagent")]
        pool = sorted(set(args.session or main) - set(state["excluded"]))
        seed = args.seed or secrets.token_hex(16)
        rng = random.Random(seed)
        data = []
        for ref in rng.sample(pool, min(10, len(pool))):
            try:
                sampler = map_sample if cmd == "map-sample" else sample_window
                data.append(sampler(files[ref], rng))
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                data.append(dict(session=ref, status="unavailable"))
        return dict(seed=seed, population=len(pool), sample=data)
    if cmd == "locate":
        ref = args.event.split(".")[0]
        check(ref in state["progress"] and ref not in state["excluded"], "source unavailable")
        files = project_files(home, state["projects"][args.project])
        source = files[ref]
        cursor = state["progress"][ref]
        check(int(args.event.split(".")[1]) < cursor["end"], "unpublished event")
        verify(source, dict(cursor, size=Path(source["path"]).stat().st_size))
        return evidence(source, args.event)
    if cmd == "scan":
        state.pop("plan", None)
        return scan(state, home, args)
    if cmd == "discard":
        state.pop("plan", None)
        state.pop("batch", None)
        return {"discarded": True}
    if cmd == "forget":
        check(not state.get("batch"), "discard pending batch first")
        check(re.fullmatch(r"[a-f0-9]{20}", args.session), "expected session id")
        changes = notes.forget_changes(root, args.session)
        check(changes or args.session in state["progress"], "unknown session")
        expected = feature_index.update(root, changes)
        plan = dict(id=secrets.token_hex(24), changes=changes, forget=args.session,
                    index_versions=expected)
        state["plan"] = plan
        return dict(plan_id=plan["id"], diff=notes.diff(changes), exclude=args.session,
                    retained="Original chats, manual text, reports, backups and other devices remain.")
    if cmd == "restore":
        check(not state.get("batch"), "pending batch")
        return preview(root, db, state, args.backup)
    if cmd == "apply":
        return apply(root, db, state, args)
    batch = state["batch"]
    if cmd not in ("show", "evidence"):
        check(batch.get("map") == project_map.approved(root, state, batch["project"]),
              "pending batch requires a confirmed map")
    if cmd == "packet":
        validate(root, batch)
        return audit.packet(batch)
    if cmd == "show":
        return {k: v for k, v in batch.items() if k not in ("files", "seed")}
    if cmd == "evidence":
        validate(root, batch)
        check(any(row["id"] == args.event for row in batch["rows"]), "unknown event")
        return evidence(batch["files"][args.event.split(".")[0]], args.event)
    if cmd == "preview":
        return preview(root, db, state)
    if cmd != "classify":
        validate(root, batch)
    state.pop("plan", None)
    if cmd in ("review", "compare"):
        batch.pop("review", None)
        save(db, state)
    payload = load(args.file)
    if cmd == "classify":
        for key in ("index_versions", "code_versions", "id", "sample", "risks", "claims", "changes", "review", "blind"):
            batch.pop(key, None)
        validate(root, batch)
        classify(batch, payload)
        return {"classified": len(payload),
                "related_code": {} if batch["map"]["mode"] == "chat" else related.candidates(root, batch["project"], payload)}
    if cmd == "stage":
        check("id" not in batch, "reclassify before replacing a draft")
        return stage(root, batch, payload)
    if cmd == "compare":
        return audit.compare(batch, payload)
    if cmd == "review":
        try:
            token = audit.verdict(batch, payload)
        except (ValueError, KeyError, TypeError, AttributeError):
            archive(db, "failed", secrets.token_hex(16), dict(batch=batch["id"], report=payload))
            db.commit()
            raise
        batch["review"] = payload
        return {"accepted": token}
    raise ValueError("unknown command")


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("status", "discover", "preview", "discard", "show"):
        sub.add_parser(name)
    reverse = sub.add_parser("backlinks", help="List current memories referencing a registered code note")
    reverse.add_argument("project")
    reverse.add_argument("code_note")
    sub.add_parser("map-show").add_argument("project")
    proposal = sub.add_parser("map-propose")
    proposal.add_argument("project")
    proposal.add_argument("file")
    confirm = sub.add_parser("map-confirm")
    confirm.add_argument("project")
    confirm.add_argument("--map-id", required=True)
    confirm.add_argument("--confirm", action="store_true", required=True)
    report = sub.add_parser("report")
    report.add_argument("batch")
    report.add_argument("--failed", action="store_true")
    sub.add_parser("stock").add_argument("--seed")
    sub.add_parser("packet")
    sub.add_parser("index").add_argument("folder")
    for command in ("map-sample", "source-sample"):
        source_sample = sub.add_parser(command)
        source_sample.add_argument("project")
        source_sample.add_argument("--seed")
        source_sample.add_argument("--session", action="append")
    loc = sub.add_parser("locate")
    loc.add_argument("project")
    loc.add_argument("event")
    sub.add_parser("evidence").add_argument("event")
    reg = sub.add_parser("register")
    reg.add_argument("project")
    reg.add_argument("groups", nargs="+")
    scan_cmd = sub.add_parser("scan")
    scan_cmd.add_argument("project")
    scan_cmd.add_argument("--writer", required=True)
    scan_cmd.add_argument("--since", type=datetime.date.fromisoformat)
    scan_cmd.add_argument("--until", type=datetime.date.fromisoformat)
    scan_cmd.add_argument("--chars", type=int, default=30000)
    scan_cmd.add_argument("--limit", type=int, default=20)
    for part in (scan_cmd, sub.add_parser("exclude")):
        part.add_argument("--session", action="append")
    for name in ("classify", "stage", "compare", "review"):
        sub.add_parser(name).add_argument("file")
    for name in ("apply", "recover"):
        part = sub.add_parser(name)
        part.add_argument("--plan-id", required=True)
        part.add_argument("--confirm", action="store_true")
    sub.add_parser("forget").add_argument("session")
    sub.add_parser("restore").add_argument("backup")
    search = sub.add_parser("search")
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--history", action="store_true")
    return p


def main(argv=None, home=None):
    args = parser().parse_args(argv)
    root = Path.cwd().resolve()
    check((root / ".obsidian").is_dir(), "run from Vault root")
    script = Path(__file__).resolve()
    for parent in script.parents:
        if (parent / ".obsidian").is_dir():
            check(root == parent, "installed Vault mismatch")
            break
    if args.command == "backlinks":
        return related.backlinks(root, args.project, args.code_note)
    if args.command == "index":
        check(len(Path(args.folder).parts) in (1, 2), "use project or project/feature")
        name = args.folder + "/" + feature_index.INDEX
        text = notes.read(root, name)
        check(text is not None, "no published feature index")
        return dict(path=name, text=text)
    if args.command == "stock":
        return audit.stock(root, args.seed or secrets.token_hex(16))
    if args.command == "search":
        return notes.inventory(root, args.query, args.history)
    home = home or Path.home().resolve()
    store = home / ".local/share/obsidian-memory" / digest(str(root))
    check(store.resolve() == store and root not in store.parents, "unsafe local state path")
    store.mkdir(parents=True, mode=0o700, exist_ok=True)
    for name in ("lock", "state.db"):
        check(not (store / name).is_symlink(), "linked local state")
    with (store / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db = sqlite3.connect(store / "state.db")
        try:
            db.execute("CREATE TABLE IF NOT EXISTS workspace(id INTEGER PRIMARY KEY, body TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS archive(category TEXT, id TEXT, body TEXT, "
                       "PRIMARY KEY(category,id))")
            row = db.execute("SELECT body FROM workspace WHERE id=1").fetchone()
            state = json.loads(row[0]) if row else dict(projects={}, progress={}, excluded=[])
            result = run(root, home, db, state, args)
            save(db, state)
            return result
        finally:
            db.close()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
        sys.exit(f"memory: {exc}")
