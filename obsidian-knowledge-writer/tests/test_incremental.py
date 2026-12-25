"""Verify the baseline and diff with real commits on the registered branch."""
import json

from writer_case import NOTE, WriterCase


class IncrementalTests(WriterCase):
    def inspect(self, base, files):
        before = self.snapshot()
        result = json.loads(self.writer("inspect"))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(result["mode"], "incremental" if base else "initial")
        self.assertEqual(result["base_commit"], base)
        self.assertEqual(result["target_commit"], self.git("rev-parse", "HEAD"))
        self.assertCountEqual(result["files"], files)

    def test_initial_inspection_and_clean_sync_have_no_side_effects(self):
        status = json.loads(self.writer("status"))
        self.assertEqual(status["state"], {})
        self.assertEqual(status["head"], self.git("rev-parse", "HEAD"))
        self.assertFalse(self.state.exists())
        self.inspect(None, ["A\tsource.txt"])
        published = self.publish()
        self.inspect(published["commit"], [])
        self.assertEqual(json.loads(self.writer("status"))["state"], json.loads(self.state.read_bytes()))

    def test_multi_commit_diff_and_next_round_start_at_last_publication(self):
        (self.repo / "old name.txt").write_bytes(b"rename me")
        (self.repo / "obsolete.txt").write_bytes(b"remove me")
        self.git("add", ".")
        self.git("commit", "-qm", "seed paths")
        base = self.publish()["commit"]
        previous = self.state.read_bytes()
        self.git("mv", "old name.txt", "new name.txt")
        (self.repo / "obsolete.txt").unlink()
        self.git("commit", "-qam", "move and delete")
        self.commit("second")
        (self.repo / "added.txt").write_bytes(b"new content")
        self.git("add", "added.txt")
        self.git("commit", "-qm", "add file")
        expected = ["R100\told name.txt\tnew name.txt", "D\tobsolete.txt",
                    "M\tsource.txt", "A\tadded.txt"]
        self.inspect(base, expected)
        self.draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        self.writer("preview")
        self.inspect(base, expected)
        self.assertEqual(self.state.read_bytes(), previous)
        head = self.git("rev-parse", "HEAD")
        result = json.loads(self.writer("apply", "--confirm", "--plan-id", self.plan_id))
        self.assertEqual(result["commit"], head)
        self.assertEqual(json.loads(self.state.read_bytes())["last_synced_commit"], head)
        self.inspect(head, [])
        self.commit("third")
        self.inspect(head, ["M\tsource.txt"])

    def test_new_commit_after_preview_requires_fresh_plan(self):
        base = self.publish()["commit"]
        self.commit("second")
        self.draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        self.writer("preview")
        (self.repo / "late.txt").write_bytes(b"later")
        self.git("add", "late.txt")
        self.git("commit", "-qm", "after preview")
        self.assert_rejected("HEAD changed since preview", "apply", "--confirm", "--plan-id", self.plan_id)
        self.inspect(base, ["M\tsource.txt", "A\tlate.txt"])
        self.draft.write_text(NOTE.replace("版本一", "版本三"), encoding="utf-8")
        result = self.publish()
        self.assertEqual(result["commit"], self.git("rev-parse", "HEAD"))
        self.assertIn("版本三", self.note.read_text(encoding="utf-8"))

    def test_dirty_repository_uses_only_committed_source_through_publication(self):
        head = self.git("rev-parse", "HEAD")
        source = self.repo / "source.txt"
        source.write_bytes(b"staged")
        (self.repo / "staged.txt").write_bytes(b"staged addition")
        self.git("add", ".")
        source.write_bytes(b"local edits")
        (self.repo / "untracked.txt").write_bytes(b"scratch")
        index = self.repo / ".git" / "index"
        before = index.read_bytes()
        self.inspect(None, ["A\tsource.txt"])
        key = json.loads(self.writer("inspect"))["snapshot_id"]
        self.assertEqual(self.writer("read", "--snapshot", key, "--path", "source.txt"), "first")
        self.writer("preview", "--snapshot", key)
        source.write_bytes(b"more local edits")
        result = json.loads(self.writer("apply", "--confirm", "--plan-id", self.plan_id))
        self.assertEqual(result["commit"], head)
        self.assertEqual(source.read_bytes(), b"more local edits")
        self.assertEqual(index.read_bytes(), before)
        self.assertEqual(self.git("show", ":source.txt"), "staged")
        self.assertEqual((self.repo / "untracked.txt").read_bytes(), b"scratch")

    def test_diverged_history_blocks_inspection_and_preview_on_same_branch(self):
        base = self.publish()["commit"]
        # Rewrite only the disposable test repo. The branch name stays unchanged.
        (self.repo / "source.txt").write_bytes(b"replacement")
        self.git("commit", "--amend", "-qam", "replace initial commit")
        self.assertNotEqual(self.git("rev-parse", "HEAD"), base)
        self.draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        for action in ("inspect", "preview"):
            with self.subTest(action=action):
                self.assert_rejected("previous published SHA is not ancestor", action)
