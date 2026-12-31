import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import memory


class AntigravityCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.home)
        self.root = self.home / "vault"
        (self.root / ".obsidian").mkdir(parents=True)
        os.chdir(self.root)
        self.workspace = self.home / "项目 A"

    def cli(self, *args):
        return memory.main(list(args), self.home)

    def fixture(self, sid="one", flavor="antigravity", project="orders", uris=None, full=True):
        root = self.home / ".gemini" / flavor
        logs = root / "brain" / sid / ".system_generated/logs"
        logs.mkdir(parents=True)
        db = sqlite3.connect(root / "conversation_summaries.db")
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS conversation_summaries "
                   "(conversation_id text,workspace_uris text,project_id text)")
        db.execute("INSERT INTO conversation_summaries VALUES(?,?,?)",
                   (sid, json.dumps(uris if uris is not None else [self.workspace.as_uri()]), project))
        db.commit()
        row = dict(type="USER_INPUT", source="USER_EXPLICIT", created_at="2026-05-01T01:00:00Z",
                   content="<USER_REQUEST>库存预扣</USER_REQUEST>editor-private")
        short = dict(row, content="<USER_REQUEST>截断", truncated_fields=["content"])
        (logs / "transcript.jsonl").write_text(json.dumps(short)+"\n")
        path = logs / "transcript_full.jsonl"
        if full:
            events = [row, dict(type="SYSTEM_MESSAGE", source="SYSTEM", content="private"),
                      dict(type="GENERIC", source="MODEL", content="private"),
                      dict(type="PLANNER_RESPONSE", source="MODEL", thinking="private",
                           content="通过测试", tool_calls=["private"], truncated_fields=["thinking"])]
            path.write_text("".join(json.dumps(evt)+"\n" for evt in events))
        return path

    def register(self):
        groups = self.cli("discover")["groups"]
        self.cli("register", "orders", *groups)
        path = self.home / "map.json"
        path.write_text(json.dumps(dict(mode="code", folder="orders",
                                       modules=[dict(name="库存", scope="库存操作", basis="README")])))
        proposal = self.cli("map-propose", "orders", str(path))
        self.cli("map-confirm", "orders", "--map-id", proposal["candidate"]["map_id"], "--confirm")
        return list(groups.values())

    def test_desktop_full_and_incremental(self):
        path = self.fixture()
        groups = self.register()
        self.assertEqual(groups[0]["cwd"], str(self.workspace))
        rows = self.cli("scan", "orders", "--writer", "one", "--since", "2026-05-01")["events"]
        self.assertEqual([r["text"] for r in rows], ["库存预扣", "通过测试"])
        self.assertEqual([r["role"] for r in rows], ["user", "assistant"])
        self.assertEqual(rows[0]["time"], "2026-05-01T01:00:00Z")
        self.assertFalse(any(r["truncated"] for r in rows))
        self.assertEqual(self.cli("evidence", rows[0]["id"]), rows[0])
        self.assertNotIn("private", str(self.cli("source-sample", "orders")))
        source = self.cli("show")
        cursor = next(iter(source["ends"].values()))
        with path.open("a") as out:
            print(json.dumps(dict(type="USER_INPUT", source="USER_EXPLICIT", content="改为锁定")), file=out)
        from sessions import read_slice
        items, _, _ = read_slice(dict(path=str(path), agent="antigravity", cwd=str(self.workspace),
                                     ref=rows[0]["id"].split(".")[0]), cursor, 10000)
        self.assertEqual([r["text"] for r in items], ["改为锁定"])

    def test_cli_short_fallback(self):
        self.fixture(flavor="antigravity-cli", full=False)
        self.register()
        rows = self.cli("scan", "orders", "--writer", "one")["events"]
        self.assertEqual(rows[0]["text"], "截断")
        self.assertTrue(rows[0]["truncated"])

    def test_duplicate_sessions_and_native_project_boundary(self):
        self.fixture()
        self.fixture(flavor="antigravity-cli")
        self.fixture(sid="two", project="billing")
        groups = self.register()
        self.assertEqual(len(groups), 2)
        self.assertEqual(sum(len(g["sessions"]) for g in groups), 2)

    def test_ambiguous_and_missing_index(self):
        self.fixture(uris=["file:///project-a", "file:///project-b"])
        self.fixture(sid="two", uris=["file://remote/work"])
        self.fixture(sid="three", uris=[])
        result = self.cli("discover")
        self.assertFalse(result["groups"])
        self.assertEqual(result["unrecognized"]["antigravity"], 3)

    def test_short_transcript_cannot_establish_current_fact(self):
        self.fixture(full=False)
        self.register()
        row = self.cli("scan", "orders", "--writer", "one")["events"][0]
        topic = dict(path="orders/库存/锁定.md", reason="项目", refs=[row["id"]])
        memory.classify({"rows": [row]}, [topic])
        with self.assertRaisesRegex(ValueError, "truncated evidence"):
            memory.stage(self.root, dict(rows=[row], topics=[topic], ends={}),
                         {topic["path"]: [dict(refs=topic["refs"], state="active")]})
