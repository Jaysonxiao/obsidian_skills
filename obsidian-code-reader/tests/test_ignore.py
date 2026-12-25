"""Reader-only filtering and interoperability with Writer's temporary rules."""
import json
import subprocess
import sys
import unittest

from reader_case import ReaderCase, READER


WRITER = READER.parents[2] / "obsidian-knowledge-writer" / "scripts" / "knowledge.py"


class IgnoreTests(ReaderCase):
    def setUp(self):
        super().setUp()
        self.rules = self.repo / ".knowledgeignore"
        self.temporary = self.vault / ".knowledge-config" / "temporary-ignores" / "demo.json"

    def temporary_rule(self):
        self.temporary.parent.mkdir(parents=True, exist_ok=True)
        record = {"commit": self.base, "blob": self.git("rev-parse", "HEAD:source.py")}
        self.temporary.write_text(json.dumps({"source.py": record}), encoding="utf-8")

    def sync_head(self):
        self.state.write_text(json.dumps({"last_synced_commit": self.git("rev-parse", "HEAD")}),
                              encoding="utf-8")

    def test_local_rules_filter_staged_unstaged_deleted_and_mixed_changes(self):
        self.rules.write_text("# personal\n/source.py\n", encoding="utf-8")
        self.assert_status("current", False)
        self.source.write_bytes(b"debug")
        self.assert_status("current", False)
        self.git("add", "source.py")
        self.source.unlink()
        self.assertEqual(self.assert_status("current", False)["ignored_change_count"], 1)
        self.git("add", "-u")
        self.assert_status("current", False)
        (self.repo / "real.py").touch()
        self.assert_status("working-tree-dirty", True)

    def test_directory_patterns_negation_and_untracked_siblings(self):
        self.rules.write_text("/scratch/\n**/*LocalTest.py\nsrc/*\n!src/real.py\n", encoding="utf-8")
        for name in ("scratch/调试 1.py", "src/demo.py", "deep/a\nbLocalTest.py"):
            file = self.repo / name
            file.parent.mkdir(exist_ok=True)
            file.touch()
        self.assertEqual(self.assert_status("current", False)["ignored_change_count"], 3)
        (self.repo / "src" / "real.py").touch()
        self.assert_status("working-tree-dirty", True)

    def test_rename_requires_both_paths_to_be_ignored(self):
        self.git("mv", "source.py", "new name.py")
        for rule in ["source.py\n", "new name.py\n"]:
            self.rules.write_text(rule, encoding="utf-8")
            self.assert_status("working-tree-dirty", True)
        self.rules.write_text("*.py\n", encoding="utf-8")
        self.assert_status("current", False)

    def test_deleted_policy_falls_back_to_commit_and_local_copy_overrides(self):
        self.rules.write_text("source.py\n", encoding="utf-8")
        self.git("add", ".knowledgeignore")
        self.git("commit", "-qm", "shared exclusions")
        self.sync_head()
        self.source.write_bytes(b"local")
        self.rules.unlink()
        self.assert_status("current", False)
        self.rules.write_text("other.py\n", encoding="utf-8")
        self.assert_status("working-tree-dirty", True)

    def test_active_temporary_rule_and_manual_release(self):
        self.temporary_rule()
        self.source.write_bytes(b"proxy")
        self.assert_status("current", False)
        self.git("add", "source.py")
        self.assert_status("current", False)
        self.temporary.unlink()
        self.assert_status("working-tree-dirty", True)

    def test_other_project_does_not_suppress_edits(self):
        self.temporary_rule()
        self.temporary.rename(self.temporary.with_name("other.json"))
        self.source.write_bytes(b"proxy")
        self.assert_status("working-tree-dirty", True)

    def test_overlap_counts_once_and_unrelated_changes_still_warn(self):
        self.temporary_rule()
        self.rules.write_text("source.py\n", encoding="utf-8")
        self.source.write_bytes(b"proxy")
        self.assertEqual(self.assert_status("current", False)["ignored_change_count"], 1)
        (self.repo / ".gitignore").write_bytes(b"*.tmp\n")
        self.git("add", ".gitignore")
        status = self.assert_status("working-tree-dirty", True)
        self.assertEqual(status["ignored_change_count"], 1)
        self.assertIsNone(status["ignore_warning"])

    def test_symlinked_rules_cannot_hide_real_edits(self):
        external = self.repo.parent / "external"
        external.write_text("source.py\n", encoding="utf-8")
        self.rules.symlink_to(external)
        self.source.write_bytes(b"changed")
        self.assertTrue(self.assert_status("working-tree-dirty", True)["ignore_warning"])

    def test_unrelated_commit_keeps_ignore_without_masking_stale_knowledge(self):
        self.temporary_rule()
        self.source.write_bytes(b"proxy")
        self.git("commit", "--allow-empty", "-qm", "unrelated")
        self.assert_status("stale-or-diverged", False)
        self.sync_head()
        self.assert_status("current", False)
        self.state.unlink()
        self.assert_status("unknown", False)

    def test_change_then_revert_never_reactivates_old_rule(self):
        self.temporary_rule()
        initial = self.source.read_bytes()
        self.source.write_bytes(b"new upstream code")
        self.git("commit", "-qam", "changed upstream")
        self.source.write_bytes(b"proxy")
        self.assert_status("stale-or-diverged", True)
        self.rules.write_text("source.py\n", encoding="utf-8")
        self.assert_status("stale-or-diverged", False)
        self.rules.unlink()
        self.source.write_bytes(initial)
        self.git("commit", "-qam", "reverted")
        self.sync_head()
        self.source.write_bytes(b"proxy")
        self.assert_status("working-tree-dirty", True)

    def test_all_actions_filter_changes_without_writing_repository_or_vault(self):
        self.temporary_rule()
        self.source.write_bytes(b"local")
        self.rules.write_text("debug.py\n", encoding="utf-8")
        (self.repo / "debug.py").touch()

        def snapshot():
            paths = [*self.repo.rglob("*"), *self.vault.rglob("*")]
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in paths if p.is_file()}

        before = snapshot()
        status = self.assert_status("current", False)
        self.assertEqual(status["ignored_change_count"], 2)
        search, results = self.reader("search", "--query", "订单")
        show, note = self.reader("show", "--note", self.note.name)
        self.assertEqual(search, status)
        self.assertEqual(show, status)
        self.assertEqual(json.loads(results)["path"], self.note.name)
        self.assertIn("订单流程", note)
        self.assertEqual(snapshot(), before)

    def test_broken_rule_data_cannot_hide_edits_or_prevent_note_access(self):
        self.temporary_rule()
        self.source.write_bytes(b"local")
        for invalid in ["{", "[]", '{"source.py":{"commit":"bad"}}']:
            self.temporary.write_text(invalid, encoding="utf-8")
            status, note = self.reader("show", "--note", self.note.name)
            self.assertTrue(status["working_tree_dirty"])
            self.assertTrue(status["ignore_warning"])
            self.assertIn("订单流程", note)

    @unittest.skipUnless(WRITER.is_file(), "requires the full two-Skill workspace")
    def test_independent_skill_packages_ship_identical_ignore_logic(self):
        self.assertEqual(READER.with_name("knowledge_ignore.py").read_bytes(),
                         WRITER.with_name("knowledge_ignore.py").read_bytes())

    @unittest.skipUnless(WRITER.is_file(), "requires the full two-Skill workspace")
    def test_writer_and_reader_share_the_same_rule_format(self):
        def writer(*args):
            return subprocess.check_output([sys.executable, str(WRITER), "--vault", str(self.vault),
                                            *args], env=self.env, text=True)

        writer("register", "--project", "demo", "--repo", str(self.repo), "--branch", "main")
        self.source.write_bytes(b"local")
        writer("ignore-temp", "--project", "demo", "--path", "source.py")
        self.assert_status("current", False)
        writer("unignore", "--project", "demo", "--path", "source.py")
        self.assert_status("working-tree-dirty", True)

    @unittest.skipUnless(WRITER.is_file(), "requires the full two-Skill workspace")
    def test_writer_publication_then_scope_release_without_head_change(self):
        def writer(*args):
            return subprocess.check_output([sys.executable, str(WRITER), "--vault", str(self.vault),
                                            *args], env=self.env, text=True)

        writer("register", "--project", "demo", "--repo", str(self.repo), "--branch", "main")
        writer("ignore-temp", "--project", "demo", "--path", "source.py")
        drafts = self.vault / ".knowledge-config" / "staging" / "demo" / "drafts"
        drafts.mkdir()
        (drafts / "new.md").write_text("<!-- BEGIN GENERATED -->\n订单\n<!-- END GENERATED -->")
        plan_id = writer("preview", "--project", "demo").split("PLAN ID: ")[1].splitlines()[0]
        writer("apply", "--project", "demo", "--plan-id", plan_id, "--confirm")
        self.assertFalse(self.assert_status("current", False)["knowledge_scope_changed"])
        writer("unignore", "--project", "demo", "--path", "source.py")
        status = self.assert_status("scope-changed", False)
        self.assertTrue(status["knowledge_scope_changed"])
        self.assertEqual(self.reader("search", "--query", "订单")[0], status)
        self.assertEqual(self.reader("show", "--note", self.note.name)[0], status)
        self.rules.write_text("# same scope\nsource.py\n")
        self.assertFalse(self.assert_status("current", False)["knowledge_scope_changed"])
        self.rules.write_text("nonexistent.file\n")
        self.source.write_bytes(b"local change")
        self.assertTrue(self.assert_status("scope-changed", True)["knowledge_scope_changed"])
        self.git("commit", "--allow-empty", "-qm", "unrelated")
        self.assert_status("stale-or-diverged", True)

    def test_legacy_scope_invalid_controls_and_narrowing(self):
        self.assertIsNone(self.assert_status("current", False)["knowledge_scope_changed"])
        self.state.write_text(json.dumps({"last_synced_commit": self.base, "excluded_path_hashes": []}))
        self.rules.write_text("# no exclusions\n")
        self.assertFalse(self.assert_status("current", False)["knowledge_scope_changed"])
        self.rules.write_text("source.py\n")
        self.assertTrue(self.assert_status("scope-changed", False)["knowledge_scope_changed"])
        self.rules.write_bytes(b"\x00")
        status = self.assert_status("unknown", False)
        self.assertTrue(status["ignore_warning"])
        self.assertIsNone(status["knowledge_scope_changed"])

    @unittest.skipUnless(WRITER.is_file(), "requires the full two-Skill workspace")
    def test_standalone_modules_are_reproducible_from_writer(self):
        from pathlib import Path
        import shutil
        source = WRITER.parents[2]
        root = self.repo.parent / "distribution"
        script = root / "tools" / "sync_shared.py"
        script.parent.mkdir(parents=True)
        shutil.copy(source / "tools" / script.name, script)
        for skill in ("obsidian-knowledge-writer", "obsidian-code-reader"):
            (root / skill / "scripts").mkdir(parents=True)
        for name in ("knowledge_ignore.py", "local_cache.py"):
            shutil.copy(WRITER.with_name(name), root / "obsidian-knowledge-writer" / "scripts" / name)
        command = [sys.executable, str(script)]
        self.assertNotEqual(subprocess.run(command + ["--check"], capture_output=True).returncode, 0)
        subprocess.run(command, check=True)
        subprocess.run(command + ["--check"], check=True)
        for name in ("knowledge_ignore.py", "local_cache.py"):
            copied = root / "obsidian-code-reader" / "scripts" / name
            self.assertEqual(copied.read_bytes(), READER.with_name(name).read_bytes())
