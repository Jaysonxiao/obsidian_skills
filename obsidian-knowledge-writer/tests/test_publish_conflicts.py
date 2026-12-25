"""Exercise stale approvals and real CLI lock contention without timing sleeps."""
import json
from pathlib import Path
from unittest import mock

from writer_case import NOTE, WriterCase, knowledge


class ApprovalTests(WriterCase):
    def test_full_reviewed_id_required_even_with_confirm(self):
        self.writer("preview")
        self.assert_rejected("--plan-id", "apply", "--confirm")
        self.assert_rejected("full --plan-id", "apply", "--confirm", "--plan-id", self.plan_id[:12])
        self.assert_rejected("approved plan ID mismatch", "apply", "--confirm", "--plan-id", "0"*64)
        self.assert_rejected("requires --confirm", "apply", "--plan-id", self.plan_id)

    def test_old_approval_cannot_publish_another_diff_for_same_snapshot(self):
        self.writer("preview")
        first_id = self.plan_id
        first = json.loads(self.plan.read_bytes())
        self.draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        self.writer("preview")
        second = json.loads(self.plan.read_bytes())
        self.assertEqual(first["snapshot_id"], second["snapshot_id"])
        self.assertNotEqual(first_id, self.plan_id)
        self.assert_rejected("approved plan ID mismatch", "apply", "--plan-id", first_id, "--confirm")
        self.assertFalse(self.note.exists())
        result = json.loads(self.writer("apply", "--plan-id", self.plan_id, "--confirm"))
        self.assertEqual(result["plan_id"], self.plan_id)
        self.assertEqual(json.loads(self.state.read_bytes())["plan_id"], self.plan_id)
        self.assertIn("版本二", self.note.read_text(encoding="utf-8"))

    def test_repeated_preview_gets_new_id_even_with_frozen_clock(self):
        self.freeze_clock()
        with mock.patch("sys.stdout"):
            knowledge.preview(self.vault, "demo")
            first = json.loads(self.plan.read_bytes())
            knowledge.preview(self.vault, "demo")
        second = json.loads(self.plan.read_bytes())
        self.assertEqual(first["created_at"], second["created_at"])
        self.assertEqual(first["entries"], second["entries"])
        self.assertNotEqual(first["plan_id"], second["plan_id"])
        self.assert_rejected("approved plan ID mismatch", "apply", "--plan-id", first["plan_id"], "--confirm")

    def test_plan_cannot_drop_a_reviewed_document_or_reuse_a_copied_id(self):
        self.draft.with_name("other.md").write_text(NOTE, encoding="utf-8")
        self.writer("preview")
        plan = json.loads(self.plan.read_bytes())
        plan["entries"].pop()
        self.plan.write_text(json.dumps(plan), encoding="utf-8")
        self.assert_rejected("approved plan ID mismatch", "apply", "--plan-id", self.plan_id, "--confirm")

    def test_legacy_plan_cannot_be_applied(self):
        self.writer("preview")
        plan = json.loads(self.plan.read_bytes())
        plan["schema_version"] = 2
        del plan["plan_id"]
        self.plan.write_text(json.dumps(plan), encoding="utf-8")
        self.assert_rejected("run preview again", "apply", "--plan-id", self.plan_id, "--confirm")

    def test_other_process_cannot_preview_apply_or_change_scope_during_backup(self):
        self.writer("preview")
        reserve = knowledge.create_backup_dir

        def competing_session(*args):
            for command in [("preview",), ("apply", "--plan-id", self.plan_id, "--confirm"),
                            ("ignore-temp", "--path", "source.txt")]:
                self.assert_rejected("Writer busy", *command)
            return reserve(*args)

        with mock.patch.object(knowledge, "create_backup_dir", side_effect=competing_session):
            result = self.apply_in_process()
        self.assertEqual(result["published"], 1)
        self.assertEqual(len(list(Path(result["backup"]).parent.iterdir())), 1)
        self.draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        self.writer("preview")

    def test_lock_is_project_scoped(self):
        self.writer("preview")
        (self.config / "staging" / "other").mkdir()
        with knowledge.project_lock(self.vault, "other"):
            self.writer("apply", "--plan-id", self.plan_id, "--confirm")
        self.assertEqual(self.note.read_text(encoding="utf-8"), NOTE)


class EditorConflictTests(WriterCase):
    def setUp(self):
        super().setUp()
        self.publish_and_advance_source()
        self.old_state = self.state.read_bytes()
        self.old_note = self.note.read_bytes()
        self.draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        self.extra = self.note.with_name("second.md")
        self.draft.with_name("second.md").write_text(NOTE, encoding="utf-8")
        self.writer("preview")
        self.reviewed = self.plan.read_bytes()

    def conflict_after_write(self, destination, edit, message, expected_plan=None):
        """Let the editor save at a known point between real filesystem operations."""
        write = knowledge.atomic
        saved = False

        def intercept(path, data, **kwargs):
            nonlocal saved
            write(path, data, **kwargs)
            if not saved and destination(path):
                saved = True
                edit()

        with mock.patch.object(knowledge, "atomic", side_effect=intercept):
            with self.assertRaisesRegex(knowledge.Conflict, message) as exc:
                self.apply_in_process()
        self.assertTrue(saved)
        self.assertIn("backup:", str(exc.exception))
        self.assertEqual(self.plan.read_bytes(), self.reviewed if expected_plan is None else expected_plan)
        self.assertTrue(self.draft.exists())
        return str(exc.exception)

    def test_editor_save_while_backing_up_is_preserved(self):
        manual = self.old_note + b"Obsidian edit"
        self.conflict_after_write(lambda p: p.name == "previous-state.json",
                                  lambda: self.note.write_bytes(manual), "overview.md")
        self.assertEqual(self.note.read_bytes(), manual)
        self.assertFalse(self.extra.exists())
        self.assertEqual(self.state.read_bytes(), self.old_state)
        # The lock was released and a fresh preview will incorporate the manual edit.
        self.publish()
        self.assertTrue(self.note.read_bytes().endswith(b"Obsidian edit"))

    def test_new_target_appears_mid_batch_rolls_back_prior_note(self):
        self.conflict_after_write(lambda p: p == self.note,
                                  lambda: self.extra.write_bytes(b"manual creation"), "second.md")
        self.assertEqual(self.extra.read_bytes(), b"manual creation")
        self.assertEqual(self.note.read_bytes(), self.old_note)
        self.assertEqual(self.state.read_bytes(), self.old_state)

    def test_external_deletion_is_not_recreated(self):
        self.conflict_after_write(lambda p: p.name == "previous-state.json",
                                  self.note.unlink, "overview.md")
        self.assertFalse(self.note.exists())
        self.assertEqual(self.state.read_bytes(), self.old_state)

    def test_rollback_keeps_edited_existing_note_and_removes_untouched_new_one(self):
        def edit():
            self.note.write_bytes(self.note.read_bytes() + b"manual save")

        error = self.conflict_after_write(lambda p: p == self.extra, edit, "rollback incomplete")
        self.assertIn(str(self.note), error)
        self.assertTrue(self.note.read_bytes().endswith(b"manual save"))
        self.assertFalse(self.extra.exists())
        self.assertEqual(self.state.read_bytes(), self.old_state)

    def test_rollback_preserves_edited_new_note_and_continues_restoring_others(self):
        error = self.conflict_after_write(lambda p: p == self.extra,
                                          lambda: self.extra.write_bytes(b"user revision"),
                                          "rollback incomplete")
        self.assertIn(str(self.extra), error)
        self.assertEqual(self.extra.read_bytes(), b"user revision")
        self.assertEqual(self.note.read_bytes(), self.old_note)
        self.assertEqual(self.state.read_bytes(), self.old_state)

    def test_external_state_update_is_not_reverted_on_abort(self):
        external = self.old_state + b"\n"
        self.conflict_after_write(lambda p: p == self.extra,
                                  lambda: self.state.write_bytes(external), "demo.json")
        self.assertEqual(self.note.read_bytes(), self.old_note)
        self.assertFalse(self.extra.exists())
        self.assertEqual(self.state.read_bytes(), external)

    def test_plan_replaced_before_state_commit_aborts_publication(self):
        replacement = self.reviewed + b"\n"
        self.conflict_after_write(lambda p: p == self.extra,
                                  lambda: self.plan.write_bytes(replacement), "preview-plan.json",
                                  expected_plan=replacement)
        self.assertEqual(self.note.read_bytes(), self.old_note)
        self.assertFalse(self.extra.exists())
        self.assertEqual(self.state.read_bytes(), self.old_state)

    def test_save_between_final_read_and_swap_is_restored(self):
        swap = knowledge.exchange
        manual = self.old_note + b"late save"
        saved = False

        def save_then_swap(temp, target):
            nonlocal saved
            if target == self.note and not saved:
                saved = True
                target.write_bytes(manual)
            swap(temp, target)

        with mock.patch.object(knowledge, "exchange", side_effect=save_then_swap):
            with self.assertRaisesRegex(knowledge.Conflict, "concurrent save restored"):
                self.apply_in_process()
        self.assertEqual(self.note.read_bytes(), manual)
        self.assertFalse(self.extra.exists())
        self.assertEqual(self.state.read_bytes(), self.old_state)
        self.assertEqual(self.plan.read_bytes(), self.reviewed)
        self.assertFalse(list(self.vault.rglob(".writer-*")))

    def test_two_saves_during_swap_retain_both_versions_for_recovery(self):
        swap = knowledge.exchange

        def concurrent_saves(temp, target):
            target.write_bytes(b"first save")
            swap(temp, target)
            target.write_bytes(b"second save")

        with mock.patch.object(knowledge, "exchange", side_effect=concurrent_saves):
            with self.assertRaisesRegex(knowledge.Conflict, "inspect both") as error:
                self.apply_in_process()
        recovery, = self.note.parent.glob(".writer-*")
        self.assertIn(str(recovery), str(error.exception))
        self.assertEqual(recovery.read_bytes(), b"first save")
        self.assertEqual(self.note.read_bytes(), b"second save")
        self.assertEqual(self.state.read_bytes(), self.old_state)

    def test_new_target_appears_after_final_read(self):
        link = knowledge.os.link

        def save_then_link(temp, target):
            if target == self.extra:
                target.write_bytes(b"manual creation")
            link(temp, target)

        with mock.patch.object(knowledge.os, "link", side_effect=save_then_link):
            with self.assertRaisesRegex(knowledge.Conflict, "file appeared"):
                self.apply_in_process()
        self.assertEqual(self.extra.read_bytes(), b"manual creation")
        self.assertEqual(self.note.read_bytes(), self.old_note)
        self.assertEqual(self.state.read_bytes(), self.old_state)
        self.assertFalse(list(self.vault.rglob(".writer-*")))

    def test_save_during_rollback_removal_is_retained(self):
        replace = knowledge.os.replace
        swap = knowledge.exchange

        def fail_state(temp, target):
            if target == self.state:
                raise PermissionError("cannot commit")
            swap(temp, target)

        def edit_before_removal(src, dst):
            if src == self.extra:
                src.write_bytes(b"edit during rollback")
            replace(src, dst)

        with mock.patch.object(knowledge, "exchange", side_effect=fail_state), \
                mock.patch.object(knowledge.os, "replace", side_effect=edit_before_removal):
            with self.assertRaisesRegex(knowledge.Conflict, "rollback incomplete.*concurrent save retained"):
                self.apply_in_process()
        self.assertEqual(self.extra.read_bytes(), b"edit during rollback")
        self.assertEqual(self.note.read_bytes(), self.old_note)
        self.assertEqual(self.state.read_bytes(), self.old_state)
        self.assertFalse(list(self.vault.rglob(".writer-*")))
