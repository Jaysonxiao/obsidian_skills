"""Two-step, version-bound acknowledgements and reversible backup recovery."""
import argparse
import json
from pathlib import Path
import re
from unittest import mock

from writer_case import NOTE, WriterCase, knowledge


class MaintenanceTests(WriterCase):
    def preview_operation(self, action, *args):
        output = self.writer(action, *args)
        self.approved = re.search(r"^PLAN ID: ([a-f0-9]{64})$", output, re.M)[1]
        return output

    def execute(self, action, error=None):
        args = (action, "--plan-id", self.approved, "--confirm")
        if error:
            return self.assert_rejected(error, *args)
        return json.loads(self.writer(*args))

    def ack(self):
        snapshot = json.loads(self.writer("inspect"))["snapshot_id"]
        return self.preview_operation("acknowledge", "--snapshot", snapshot, "--reason", "仅调整格式")

    def restore(self, result):
        return self.preview_operation("restore", "--backup", result["backup"])

    def test_acknowledge_only_ignored_change_and_undo(self):
        (self.repo / ".knowledgeignore").write_text("source.txt\n", encoding="utf-8")
        previous = self.publish()
        original = self.state.read_bytes()
        self.commit("ignored change")
        self.assertEqual(json.loads(self.writer("inspect"))["files"], [])
        self.assertIn("仅调整格式", self.ack())
        self.assertEqual(self.state.read_bytes(), original)
        self.assert_rejected("wrong operation", "apply", "--plan-id", self.approved, "--confirm")
        self.assert_rejected("requires both", "acknowledge", "--plan-id", self.approved)
        self.assert_rejected("requires both", "acknowledge", "--confirm")
        result = self.execute("acknowledge")
        state = json.loads(self.state.read_bytes())
        self.assertEqual(state["last_synced_commit"], self.git("rev-parse", "HEAD"))
        self.assertEqual(state["base_commit"], previous["commit"])
        self.assertEqual(state["reason"], "仅调整格式")
        self.assertEqual(state["plan_id"], self.approved)
        self.assertEqual(result["changed_notes"], 0)
        self.assertEqual(self.note.read_bytes(), NOTE.encode())
        self.assertFalse(self.plan.exists())
        self.assertEqual((Path(result["backup"]) / "previous-state.json").read_bytes(), original)
        self.restore(result)
        self.execute("restore")
        self.assertEqual(self.state.read_bytes(), original)

    def test_ack_rejects_first_sync_blank_reason_and_unchanged_baseline(self):
        self.assert_rejected("previous publication", "acknowledge", "--reason", "test")
        self.publish()
        key = json.loads(self.writer("inspect"))["snapshot_id"]
        self.assert_rejected("non-empty", "acknowledge", "--snapshot", key, "--reason", "  ")
        self.assert_rejected("already synchronized", "acknowledge", "--snapshot", key, "--reason", "test")

    def test_ack_checks_pending_drafts_snapshot_state_and_old_approval(self):
        self.publish_and_advance_source()
        self.ack()
        old = self.approved
        self.ack()
        self.assert_rejected("approved plan ID mismatch", "acknowledge", "--plan-id", old, "--confirm")
        self.draft.write_text(NOTE.replace("版本一", "new"), encoding="utf-8")
        self.execute("acknowledge", "pending draft")
        self.draft.unlink()
        self.state.write_bytes(self.state.read_bytes() + b"\n")
        self.execute("acknowledge", "inputs changed")
        self.ack()
        self.writer("ignore-temp", "--path", "source.txt")
        self.execute("acknowledge", "snapshot or ignore rules changed")
        self.ack()
        self.commit("third")
        self.execute("acknowledge", "snapshot or ignore rules changed")

    def test_ack_same_head_after_scope_change(self):
        self.writer("ignore-temp", "--path", "source.txt")
        self.publish()
        self.writer("unignore", "--path", "source.txt")
        self.assertIn("source.txt", self.ack())
        self.execute("acknowledge")
        self.assertEqual(json.loads(self.state.read_bytes())["excluded_path_hashes"], [])
        self.assertEqual(json.loads(self.writer("inspect"))["files"], [])

    def releases(self):
        first = self.publish()
        self.before = self.state.read_bytes()
        self.commit("second")
        self.draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        self.extra = self.note.with_name("extra.md")
        self.draft.with_name("extra.md").write_text(NOTE, encoding="utf-8")
        second = self.publish()
        self.after = self.state.read_bytes()
        return first, second

    def test_restore_replaces_and_deletes_only_reviewed_notes_and_can_itself_be_undone(self):
        first, second = self.releases()
        self.assert_rejected("current sync state", "restore", "--backup", first["backup"])
        untouched = self.note.with_name("manual.md")
        untouched.write_bytes(b"unrelated")
        self.draft.write_bytes(b"work in progress")
        output = self.restore(second)
        self.assertIn("DELETE Backend-Knowledge/Projects/demo/extra.md", output)
        self.assertIn("-版本二", output)
        self.assertEqual(self.state.read_bytes(), self.after)
        self.assert_rejected("requires both", "restore", "--confirm")
        self.execute("acknowledge", "wrong operation")
        undo = self.execute("restore")
        self.assertEqual(self.state.read_bytes(), self.before)
        self.assertFalse(self.extra.exists())
        self.assertEqual(self.note.read_bytes(), NOTE.encode())
        self.assertEqual(self.draft.read_bytes(), b"work in progress")
        self.execute("restore", "missing/invalid")
        self.restore(undo)
        self.execute("restore")
        self.assertTrue(self.extra.exists())
        self.assertEqual(self.state.read_bytes(), self.after)
        self.assertIn("版本二", self.note.read_text(encoding="utf-8"))
        self.assertEqual(untouched.read_bytes(), b"unrelated")

    def test_restore_initial_publication_and_recover_it_again(self):
        result = self.publish()
        state = self.state.read_bytes()
        self.restore(result)
        undo = self.execute("restore")
        self.assertFalse(self.state.exists())
        self.assertFalse(self.note.exists())
        self.restore(undo)
        self.execute("restore")
        self.assertEqual(self.state.read_bytes(), state)
        self.assertEqual(self.note.read_bytes(), NOTE.encode())

    def test_restore_legacy_archived_plan_when_verified(self):
        first = self.publish()
        (Path(first["backup"]) / ".recovery.json").unlink()
        self.restore(first)
        self.execute("restore")
        self.assertFalse(self.state.exists())

    def test_restore_rejects_wrong_path_modified_backup_and_manual_edit(self):
        _, result = self.releases()
        for path in ("../demo", str(self.vault), "/tmp"):
            self.assert_rejected("invalid project backup", "restore", "--backup", path)
        self.restore(result)
        self.extra.write_bytes(b"manual edit")
        self.execute("restore", "live note changed")
        self.extra.write_bytes(NOTE.encode())
        backup = Path(result["backup"])
        (backup / self.note.name).write_bytes(b"bad backup")
        self.execute("restore", "backup or live note changed")
        (backup / ".recovery.json").write_bytes(b"{}")
        self.execute("restore", "invalid recovery manifest")

    def test_restore_rolls_back_deleted_and_replaced_notes_on_state_failure(self):
        _, second = self.releases()
        self.restore(second)
        write = knowledge.atomic

        def fail_state(path, data, **kwargs):
            if path == self.state:
                raise PermissionError("simulated")
            write(path, data, **kwargs)

        args = argparse.Namespace(action="restore", project="demo", confirm=True, plan_id=self.approved,
                                  snapshot=None, reason=None, backup=None)
        with mock.patch.object(knowledge, "atomic", side_effect=fail_state):
            with self.assertRaisesRegex(PermissionError, "simulated"):
                knowledge.review_maintenance(self.vault, args)
        self.assertEqual(self.extra.read_bytes(), NOTE.encode())
        self.assertIn("版本二", self.note.read_text(encoding="utf-8"))
        self.assertEqual(self.state.read_bytes(), self.after)
        self.assertTrue(self.plan.is_file())

    def test_restore_rejects_symlink_inside_backup_and_replaced_approval(self):
        _, second = self.releases()
        self.restore(second)
        old = self.approved
        self.restore(second)
        self.assert_rejected("approved plan ID mismatch", "restore", "--plan-id", old, "--confirm")
        path = Path(second["backup"]) / self.note.name
        outside = self.vault / "outside.md"
        path.rename(outside)
        path.symlink_to(outside)
        self.execute("restore", "redirected path")
        self.assertEqual(outside.read_bytes(), NOTE.encode())

    def test_ack_and_restore_obey_project_lock(self):
        first = self.publish()
        with knowledge.project_lock(self.vault, "demo"):
            self.assert_rejected("Writer busy", "restore", "--backup", first["backup"])
            self.assert_rejected("Writer busy", "acknowledge", "--reason", "test")
