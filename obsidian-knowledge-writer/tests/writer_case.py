"""Exercise the Writer CLI with an isolated Git repository and Vault."""
import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


WRITER = Path(__file__).resolve().parents[1] / "scripts" / "knowledge.py"
spec = importlib.util.spec_from_file_location("knowledge", WRITER)
knowledge = importlib.util.module_from_spec(spec)
with mock.patch.object(sys, "path", [str(WRITER.parent), *sys.path]):
    spec.loader.exec_module(knowledge)
NOTE = "# 标题\n<!-- BEGIN GENERATED -->\n版本一\n<!-- END GENERATED -->\n人工笔记\n"


class WriterCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(XDG_CACHE_HOME=str(root / "cache"), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        # Direct calls used for fault injection must use the same isolated Git config as the CLI.
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.repo = root / "repo"
        self.repo.mkdir()
        self.git("init", "-b", "release")
        self.git("config", "user.name", "Writer Test")
        self.git("config", "user.email", "writer@example.test")
        self.commit("first")

        self.vault = root / "vault"
        (self.vault / ".obsidian").mkdir(parents=True)
        self.writer("init")
        self.writer("register", "--repo", str(self.repo), "--branch", "release")
        self.config = self.vault / ".knowledge-config"
        stage = self.config / "staging" / "demo"
        self.plan = stage / "preview-plan.json"
        self.draft = stage / "drafts" / "overview.md"
        self.draft.parent.mkdir(parents=True)
        self.draft.write_text(NOTE, encoding="utf-8")
        self.note = self.vault / "Backend-Knowledge" / "Projects" / "demo" / "overview.md"
        self.state = self.config / "sync-state" / "demo.json"

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), *args], env=self.env, text=True
        ).strip()

    def commit(self, message):
        (self.repo / "source.txt").write_text(message, encoding="utf-8")
        self.git("add", "source.txt")
        self.git("commit", "-qm", message)

    def writer(self, action, *args, error=None):
        cmd = [sys.executable, str(WRITER), "--vault", str(self.vault), action]
        if action != "init":
            cmd.extend(["--project", "demo"])
        result = subprocess.run(cmd + list(args), env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 2 if error else 0, result.stderr or result.stdout)
        if error:
            self.assertIn(error, result.stderr)
        elif action == "preview":
            # Approval uses the ID presented to the reviewer, never the latest file.
            match = re.search(r"^PLAN ID: ([0-9a-f]{64})$", result.stdout, re.M)
            self.assertIsNotNone(match, result.stdout)
            self.plan_id = match[1]
        return result.stdout

    def bind_test_plan(self, plan):
        """Construct a deliberately inconsistent fixture to test checks after ID validation."""
        plan.pop("plan_id", None)
        self.plan_id = knowledge.digest(knowledge.dump(plan).encode())
        plan["plan_id"] = self.plan_id
        self.plan.write_text(knowledge.dump(plan), encoding="utf-8")

    def snapshot(self):
        return {p.relative_to(self.vault): p.read_bytes() if p.is_file() else None
                for p in self.vault.rglob("*")}

    def assert_rejected(self, error, *args):
        before = self.snapshot()
        self.writer(*args, error=error)
        self.assertEqual(self.snapshot(), before)

    def publish(self):
        self.writer("preview")
        return json.loads(self.writer("apply", "--confirm", "--plan-id", self.plan_id))

    def freeze_clock(self):
        instant = datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc)
        clock = mock.patch.object(knowledge.datetime, "datetime")
        clock.start().now.return_value = instant
        self.addCleanup(clock.stop)

    def apply_in_process(self):
        # Run under the patched clock while checking the same JSON as the CLI.
        with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            knowledge.apply(self.vault, "demo", True, self.plan_id)
        return json.loads(output.getvalue())

    def publish_and_advance_source(self):
        self.publish()
        self.assertEqual(self.note.read_text(encoding="utf-8"), NOTE)
        self.commit("second")
        inspection = json.loads(self.writer("inspect"))
        self.assertEqual(inspection["branch"], "release")
        self.assertNotEqual(inspection["base_commit"], inspection["target_commit"])
        # Stage the unchanged note explicitly for the next batch.
        self.draft.write_text(NOTE, encoding="utf-8")
