"""Read-only Reader CLI checks against a temporary repository and Vault."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


READER = Path(__file__).resolve().parents[1] / "scripts" / "read_knowledge.py"


class ReaderCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(XDG_CACHE_HOME=str(root / "cache"), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.repo = root / "repo"
        self.repo.mkdir()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Reader Test")
        self.git("config", "user.email", "reader@example.test")
        self.source = self.repo / "source.py"
        self.source.write_text("version = 1\n", encoding="utf-8")
        (self.repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "initial")
        self.base = self.git("rev-parse", "HEAD")

        self.vault = root / "vault"
        (self.vault / ".obsidian").mkdir(parents=True)
        self.note = self.vault / "Backend-Knowledge" / "Projects" / "demo" / "orders.md"
        self.note.parent.mkdir(parents=True)
        self.note.write_text("# 订单流程\n", encoding="utf-8")
        self.state = self.vault / ".knowledge-config" / "sync-state" / "demo.json"
        self.state.parent.mkdir(parents=True)
        self.state.write_text(json.dumps({"last_synced_commit": self.base}), encoding="utf-8")
        self.config = self.repo / ".obsidian-knowledge.json"
        self.config.write_text(json.dumps({"project_id": "demo", "vault_path": str(self.vault)}),
                               encoding="utf-8")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env,
                                       text=True).strip()

    def reader(self, *args):
        output = subprocess.check_output([sys.executable, str(READER), *args],
                                         cwd=self.repo, env=self.env, text=True)
        header, _, body = output.partition("\n")
        return json.loads(header), body

    def assert_status(self, freshness, dirty):
        header, body = self.reader("status")
        self.assertEqual(body, "")
        self.assertEqual(header["freshness"], freshness)
        self.assertIs(header["working_tree_dirty"], dirty)
        return header
