#!/usr/bin/env python3
"""Profile cold and repeated queries on generated data or an explicit registered project."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / skill / "scripts") for skill in
                ("obsidian-knowledge-writer", "obsidian-code-reader")]
import knowledge
import note_search
import source_snapshot


def fixture(tmp, sources, notes):
    repo, vault = tmp / "repo", tmp / "vault"
    repo.mkdir()
    (vault / ".obsidian").mkdir(parents=True)
    (vault / ".knowledge-config").mkdir()
    item = {"repo_path": str(repo), "branch": "main"}
    knowledge.registry(vault).write_text(json.dumps({"projects": {"demo": item}}))
    for i in range(sources):
        path = repo / f"module{i % 50}" / f"Service{i}.java"
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"class Service{i} {{ void submitOrder() {{}} }}\n")
    (repo / ".knowledgeignore").write_text("module49/\n")
    for args in (["init", "-q", "-b", "main", "--template="], ["add", "."],
                 ["-c", "user.name=Bench", "-c", "user.email=bench@example.test",
                  "commit", "-qm", "fixture"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    root = knowledge.note_root(vault, "demo")
    for i in range(notes):
        path = root / f"module{i % 50}" / f"Flow{i}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(("# 撤单 [[Flow1]]\n" if i == 0 else f"# 流程 {i}\n") +
                        "每个模块负责校验请求、记录日志和维护自己的业务状态。\n" * 24, encoding="utf-8")
    return vault, "demo"


def benchmark(vault, project, query, tmp):
    report = {}

    def timed(name, fn):
        start = time.perf_counter()
        result = fn()
        report[name + "_ms"] = round((time.perf_counter() - start) * 1000, 2)
        return result

    root = knowledge.note_root(vault, project)
    if not knowledge.ID_RE.fullmatch(project) or not root.is_dir() or root.resolve() != (
            vault / "Backend-Knowledge" / "Projects" / project):
        raise ValueError("invalid project notes directory")
    cold = timed("snapshot_cold", lambda: knowledge.manifest(vault, project, False, query=True)[1])
    with mock.patch.object(source_snapshot, "tree", wraps=source_snapshot.tree) as listing:
        warm = timed("snapshot_warm", lambda: knowledge.manifest(
            vault, project, False, query=True, expected=cold.id)[1])
        report["warm_full_trees"] = sum(len(call.args) == 2 for call in listing.call_args_list)
    if cold.id != warm.id or cold.current != warm.current:
        raise RuntimeError("snapshot changed during benchmark")
    report["visible_sources"] = len(cold.visible)
    index = tmp / "notes.json"
    with mock.patch.object(note_search, "parse", wraps=note_search.parse) as parse:
        results = timed("search_cold", lambda: note_search.search(root, query, [], 8, False, index))
        report["cold_note_reads"] = parse.call_count
        parse.reset_mock()
        repeat = timed("search_warm", lambda: note_search.search(root, query, [], 8, False, index))
        report["warm_note_reads"] = parse.call_count
    if repeat != results:
        raise RuntimeError("search results changed during benchmark")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vault", type=Path)
    p.add_argument("--project")
    p.add_argument("--sources", type=int, default=5000)
    p.add_argument("--notes", type=int, default=2000)
    p.add_argument("--query", default="取消订单")
    args = p.parse_args()
    if bool(args.vault) != bool(args.project):
        p.error("provide --vault and --project together")
    if min(args.sources, args.notes) < 1:
        p.error("fixture counts must be positive")
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory).resolve()
        os.environ["XDG_CACHE_HOME"] = str(tmp / "cache")
        if args.vault:
            vault, project = knowledge.root(args.vault), args.project
        else:
            for name in list(os.environ):
                if name.startswith("GIT_"):
                    del os.environ[name]
            os.environ.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
            vault, project = fixture(tmp, args.sources, args.notes)
        report = benchmark(vault, project, args.query, tmp)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
