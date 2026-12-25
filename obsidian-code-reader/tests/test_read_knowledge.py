"""Reader freshness and read-only CLI regression tests."""
import json
import os
import unittest

from reader_case import ReaderCase


class ReaderTests(ReaderCase):
    def test_ignore_local_config_and_ignored_files(self):
        (self.repo / "debug.log").touch()
        header = self.assert_status("current", False)
        self.assertEqual(header["knowledge_commit"], self.base)
        self.assertEqual(header["repository_head"], self.base)

    def test_unstaged_changes_and_restore(self):
        self.source.write_text("version = 2\n", encoding="utf-8")
        self.assert_status("working-tree-dirty", True)
        self.source.write_text("version = 1\n", encoding="utf-8")
        self.assert_status("current", False)
        self.source.unlink()
        self.assert_status("working-tree-dirty", True)

    def test_staged_changes(self):
        self.source.write_text("version = 2\n", encoding="utf-8")
        self.git("add", "source.py")
        self.assert_status("working-tree-dirty", True)

    def test_staged_config_is_not_ignored(self):
        self.git("add", self.config.name)
        self.assert_status("working-tree-dirty", True)

    def test_only_active_untracked_config_is_exempt(self):
        custom = self.repo / "本机 config.json"
        self.config.rename(custom)
        args = ("status", "--config", str(custom))
        header, _ = self.reader(*args)
        self.assertEqual(header["freshness"], "current")
        self.config.touch()
        header, _ = self.reader(*args)
        self.assertEqual(header["freshness"], "working-tree-dirty")

    def test_untracked_files(self):
        self.git("config", "status.showUntrackedFiles", "no")
        (self.repo / "新增.py").touch()
        self.assert_status("working-tree-dirty", True)

    def test_stale_commit_with_and_without_local_changes(self):
        self.git("commit", "--allow-empty", "-qm", "new commit")
        self.assert_status("stale-or-diverged", False)
        self.source.unlink()
        header = self.assert_status("stale-or-diverged", True)
        self.assertNotEqual(header["repository_head"], header["knowledge_commit"])

    def test_missing_sync_state_still_reports_edits(self):
        self.state.unlink()
        self.source.unlink()
        self.assert_status("unknown", True)

    def test_failed_status_never_reports_current(self):
        index = self.repo.parent / "invalid-index"
        index.write_bytes(b"invalid")
        self.env["GIT_INDEX_FILE"] = str(index)
        header = self.assert_status("unknown", None)
        self.assertEqual(header["repository_head"], self.base)

    def test_non_repository_can_still_read_notes(self):
        self.repo = self.repo.parent
        self.config.rename(self.repo / self.config.name)
        self.env["GIT_CEILING_DIRECTORIES"] = str(self.repo.parent)
        self.assert_status("unknown", None)
        _, body = self.reader("show", "--note", self.note.name)
        self.assertIn("订单流程", body)

    def test_missing_git_leaves_search_available(self):
        self.env["PATH"] = str(self.vault)
        self.assert_status("unknown", None)
        _, body = self.reader("search", "--query", "订单")
        self.assertEqual(json.loads(body)["path"], self.note.name)

    def test_all_actions_report_edits_without_writing_vault_or_index(self):
        # Force a stat refresh on the tracked file without changing its content.
        os.utime(self.source, (1000000000, 1000000000))
        (self.repo / "local.py").touch()
        index = self.repo / ".git" / "index"
        def snapshot():
            paths = [index, *self.vault.rglob("*")]
            return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                    for p in paths}

        before = snapshot()
        status = self.assert_status("working-tree-dirty", True)
        search, results = self.reader("search", "--query", "订单")
        show, note = self.reader("show", "--note", self.note.name)
        self.assertEqual(search, status)
        self.assertEqual(show, status)
        self.assertEqual(json.loads(results)["path"], self.note.name)
        self.assertIn("订单流程", note)
        self.assertEqual(snapshot(), before)


if __name__ == "__main__":
    unittest.main()
