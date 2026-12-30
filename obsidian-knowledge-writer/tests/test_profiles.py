"""Multi-profile (backend/frontend/fullstack) and dynamic knowledge_path regression tests."""
import json
from pathlib import Path
import re
import subprocess
import sys

from writer_case import NOTE, WRITER, WriterCase


class ProfileTests(WriterCase):
    def run_cli(self, *args, error=None):
        cmd = [sys.executable, str(WRITER), "--vault", str(self.vault), *args]
        result = subprocess.run(cmd, env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 2 if error else 0, result.stderr or result.stdout)
        if error:
            self.assertIn(error, result.stderr)
        return result.stdout

    def make_repo(self, name, branch="main"):
        repo = self.repo.parent / name
        repo.mkdir()
        for args in (
            ["init", "-b", branch],
            ["config", "user.name", "Profile Test"],
            ["config", "user.email", "profile@example.test"],
        ):
            subprocess.check_call(["git", "-C", str(repo), *args], env=self.env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (repo / "package.json").write_text('{"name":"' + name + '"}\n', encoding="utf-8")
        subprocess.check_call(["git", "-C", str(repo), "add", "."], env=self.env)
        subprocess.check_call(["git", "-C", str(repo), "commit", "-qm", "init"], env=self.env)
        return repo

    def test_frontend_and_fullstack_full_lifecycle(self):
        web_repo = self.make_repo("flow-web")
        reg = json.loads(self.run_cli(
            "register", "--project", "flow-web", "--repo", str(web_repo),
            "--branch", "main", "--profile", "frontend",
        ))
        self.assertEqual(reg["profile"], "frontend")
        self.assertEqual(reg["knowledge_path"], "Frontend-Knowledge/Projects/flow-web")

        status = json.loads(self.run_cli("status", "--project", "flow-web"))
        self.assertEqual(status["profile"], "frontend")
        self.assertEqual(status["knowledge_path"], "Frontend-Knowledge/Projects/flow-web")

        inspected = json.loads(self.run_cli("inspect", "--project", "flow-web"))
        self.assertEqual(inspected["profile"], "frontend")
        self.assertEqual(inspected["knowledge_path"], "Frontend-Knowledge/Projects/flow-web")

        drafts = self.config / "staging" / "flow-web" / "drafts"
        (drafts / "Pages").mkdir(parents=True)
        (drafts / "Pages" / "工作台.md").write_text(NOTE, encoding="utf-8")
        preview_out = self.run_cli("preview", "--project", "flow-web", "--snapshot", inspected["snapshot_id"])
        self.assertIn("PROFILE: frontend  PATH: Frontend-Knowledge/Projects/flow-web", preview_out)
        plan_id = re.search(r"^PLAN ID: ([0-9a-f]{64})$", preview_out, re.M)[1]

        applied = json.loads(self.run_cli("apply", "--project", "flow-web", "--plan-id", plan_id, "--confirm"))
        published_note = self.vault / "Frontend-Knowledge" / "Projects" / "flow-web" / "Pages" / "工作台.md"
        self.assertTrue(published_note.is_file())
        self.assertEqual(published_note.read_text(encoding="utf-8"), NOTE)
        state = json.loads((self.config / "sync-state" / "flow-web.json").read_bytes())
        self.assertEqual(state["profile"], "frontend")
        self.assertEqual(state["knowledge_path"], "Frontend-Knowledge/Projects/flow-web")

        # Acknowledge a no-impact commit then restore both acknowledge and initial publish.
        (web_repo / "README.md").write_text("docs\n", encoding="utf-8")
        subprocess.check_call(["git", "-C", str(web_repo), "add", "README.md"], env=self.env)
        subprocess.check_call(["git", "-C", str(web_repo), "commit", "-qm", "readme"], env=self.env)
        snap2 = json.loads(self.run_cli("inspect", "--project", "flow-web"))["snapshot_id"]
        ack_prev = self.run_cli("acknowledge", "--project", "flow-web", "--snapshot", snap2, "--reason", "仅文档")
        ack_id = re.search(r"^PLAN ID: ([0-9a-f]{64})$", ack_prev, re.M)[1]
        ack_res = json.loads(self.run_cli("acknowledge", "--project", "flow-web", "--plan-id", ack_id, "--confirm"))

        for backup in (ack_res["backup"], applied["backup"]):
            rest_prev = self.run_cli("restore", "--project", "flow-web", "--backup", backup)
            rest_id = re.search(r"^PLAN ID: ([0-9a-f]{64})$", rest_prev, re.M)[1]
            self.run_cli("restore", "--project", "flow-web", "--plan-id", rest_id, "--confirm")
        self.assertFalse(published_note.exists())
        self.assertFalse((self.config / "sync-state" / "flow-web.json").exists())

        # Fullstack default path.
        bff_repo = self.make_repo("portal-bff")
        bff_reg = json.loads(self.run_cli(
            "register", "--project", "portal-bff", "--repo", str(bff_repo),
            "--branch", "main", "--profile", "fullstack",
        ))
        self.assertEqual(bff_reg["knowledge_path"], "Fullstack-Knowledge/Projects/portal-bff")

    def test_custom_knowledge_path_overlap_and_unsafe_paths_rejected(self):
        repo_a = self.make_repo("web-a")
        repo_b = self.make_repo("web-b")
        self.run_cli(
            "register", "--project", "web-a", "--repo", str(repo_a),
            "--branch", "main", "--profile", "frontend", "--knowledge-path", "Web-Apps/portal",
        )
        for bad in ("../escape", "/abs/path", ".obsidian/notes", ".knowledge-config/x",
                    "SingleFolder", "Web-Apps//portal", "Web-Apps/portal/"):
            with self.subTest(bad=bad):
                self.run_cli(
                    "register", "--project", "web-b", "--repo", str(repo_b),
                    "--branch", "main", "--profile", "frontend", "--knowledge-path", bad,
                    error="invalid knowledge path",
                )
        for overlapping in ("Web-Apps/portal", "Web-Apps/portal/admin", "Web-Apps"):
            with self.subTest(overlapping=overlapping):
                err = "invalid knowledge path" if "/" not in overlapping else "overlaps with project"
                self.run_cli(
                    "register", "--project", "web-b", "--repo", str(repo_b),
                    "--branch", "main", "--profile", "frontend", "--knowledge-path", overlapping,
                    error=err,
                )
        # Symlinked target directories (escaping Vault or redirected inside Vault) are rejected.
        outside = self.repo.parent / "outside-notes"
        outside.mkdir()
        (self.vault / "Web-Apps").mkdir(parents=True, exist_ok=True)
        (self.vault / "Web-Apps" / "linked").symlink_to(outside)
        self.run_cli(
            "register", "--project", "web-b", "--repo", str(repo_b),
            "--branch", "main", "--profile", "frontend", "--knowledge-path", "Web-Apps/linked",
            error="path escapes designated root",
        )
        inside = self.vault / "Other-Dir"
        inside.mkdir()
        (self.vault / "Web-Apps" / "redirected").symlink_to(inside)
        self.run_cli(
            "register", "--project", "web-b", "--repo", str(repo_b),
            "--branch", "main", "--profile", "frontend", "--knowledge-path", "Web-Apps/redirected",
            error="unsafe project notes directory",
        )

    def test_legacy_registry_without_profile_remains_compatible(self):
        registry = self.config / "projects.json"
        data = json.loads(registry.read_bytes())
        data["projects"]["demo"].pop("profile", None)
        registry.write_text(json.dumps(data), encoding="utf-8")

        status = json.loads(self.writer("status"))
        self.assertEqual(status["profile"], "backend")
        self.assertEqual(status["knowledge_path"], "Backend-Knowledge/Projects/demo")

        # Re-registering with same backend defaults succeeds idempotently.
        self.writer("register", "--repo", str(self.repo), "--branch", "release")
        # Attempting to switch an existing project to frontend is blocked.
        self.writer("register", "--repo", str(self.repo), "--branch", "release", "--profile", "frontend",
                    error="manual migration required")

    def test_tampering_knowledge_path_or_profile_invalidates_preview_and_restore(self):
        self.writer("preview")
        registry = self.config / "projects.json"
        data = json.loads(registry.read_bytes())
        data["projects"]["demo"]["knowledge_path"] = "Frontend-Knowledge/Projects/demo"
        registry.write_text(json.dumps(data), encoding="utf-8")
        self.assert_rejected("knowledge path changed since preview", "apply", "--confirm", "--plan-id", self.plan_id)

        # Restore back to original path, publish, then tamper before restore.
        data["projects"]["demo"]["knowledge_path"] = "Backend-Knowledge/Projects/demo"
        registry.write_text(json.dumps(data), encoding="utf-8")
        published = self.publish()

        data["projects"]["demo"]["knowledge_path"] = "Frontend-Knowledge/Projects/demo"
        registry.write_text(json.dumps(data), encoding="utf-8")
        self.assert_rejected("knowledge path changed", "restore", "--backup", published["backup"])
