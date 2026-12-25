"""Branch, no-op publication and staging lifecycle regression tests."""
import io
import json
from pathlib import Path
import unittest
from unittest import mock

from writer_case import NOTE, WriterCase, knowledge


class WriterTests(WriterCase):
    def test_wrong_branch_and_detached_head(self):
        self.git("branch", "other")
        for checkout in [("other",), ("--detach", "HEAD")]:
            self.git("checkout", "-q", *checkout)
            for action in ["inspect", "preview"]:
                with self.subTest(checkout=checkout, action=action):
                    self.assert_rejected("expected registered branch 'release'", action)

    def test_branch_switch_after_preview_at_same_commit(self):
        self.writer("preview")
        self.git("checkout", "-qb", "other")
        self.assert_rejected("expected registered branch 'release'", "apply", "--confirm", "--plan-id", self.plan_id)
        self.git("checkout", "-q", "--detach", "HEAD")
        self.assert_rejected("detached HEAD", "apply", "--confirm", "--plan-id", self.plan_id)

    def test_registration_change_after_preview(self):
        self.writer("preview")
        self.git("checkout", "-qb", "other")
        registry = self.config / "projects.json"
        data = json.loads(registry.read_bytes())
        data["projects"]["demo"]["branch"] = "other"
        registry.write_text(json.dumps(data), encoding="utf-8")
        self.assert_rejected("branch changed since preview", "apply", "--confirm", "--plan-id", self.plan_id)

    def test_legacy_plan_requires_new_preview(self):
        self.writer("preview")
        plan = json.loads(self.plan.read_bytes())
        del plan["branch"]
        self.bind_test_plan(plan)
        self.assert_rejected("run preview again", "apply", "--confirm", "--plan-id", self.plan_id)
        self.writer("preview")
        self.writer("apply", "--confirm", "--plan-id", self.plan_id)
        self.assertEqual(self.note.read_text(encoding="utf-8"), NOTE)

    def test_preview_rejects_unchanged_merged_notes(self):
        self.publish_and_advance_source()
        self.assert_rejected("No document changes", "preview")
        self.draft.write_text(NOTE.replace("人工笔记", "草稿中的人工内容"), encoding="utf-8")
        self.assert_rejected("No document changes", "preview")

    def test_apply_rechecks_for_changes_before_backup(self):
        self.publish_and_advance_source()
        self.draft.with_name("extra.md").write_text(NOTE, encoding="utf-8")
        self.writer("preview")
        # Simulate a plan containing only a valid but unchanged entry.
        plan = json.loads(self.plan.read_bytes())
        plan["entries"] = [e for e in plan["entries"] if e["relative_path"] == "overview.md"]
        self.assertEqual(len(plan["entries"]), 1)
        self.bind_test_plan(plan)
        self.assert_rejected("No document changes", "apply", "--confirm", "--plan-id", self.plan_id)

    def test_mixed_changes_publish_and_advance_baseline(self):
        self.publish_and_advance_source()
        self.draft.with_name("extra.md").write_text(NOTE, encoding="utf-8")
        self.writer("preview")
        result = json.loads(self.writer("apply", "--confirm", "--plan-id", self.plan_id))
        self.assertEqual(result["published"], 1)
        self.assertEqual(result["cleaned_drafts"], 2)
        self.assertFalse(list(self.draft.parent.rglob("*.md")))
        self.assertEqual(self.note.read_bytes(), self.note.with_name("extra.md").read_bytes())
        self.assertEqual(json.loads(self.state.read_bytes())["last_synced_commit"],
                         self.git("rev-parse", "HEAD"))

    def test_generated_section_update_preserves_manual_content(self):
        self.publish_and_advance_source()
        updated = NOTE.replace("版本一", "版本二")
        self.draft.write_text(updated.replace("人工笔记", "草稿备注"), encoding="utf-8")
        self.writer("preview")
        result = json.loads(self.writer("apply", "--confirm", "--plan-id", self.plan_id))
        self.assertEqual(self.note.read_text(encoding="utf-8"), updated)
        archive = Path(result["backup"]) / ".staging" / "drafts" / self.draft.name
        self.assertIn("草稿备注", archive.read_text(encoding="utf-8"))
        self.assertFalse(self.draft.exists())
        self.assertEqual(json.loads(self.state.read_bytes())["last_synced_commit"],
                         self.git("rev-parse", "HEAD"))

    def test_success_cleans_only_reviewed_files_and_next_preview_is_fresh(self):
        nested = self.draft.parent / "Flows" / "下单.md"
        nested.parent.mkdir()
        nested.write_text(NOTE, encoding="utf-8")
        self.writer("preview")
        reviewed_plan = self.plan.read_bytes()
        pending = nested.with_name("取消.md")
        pending.write_text(NOTE, encoding="utf-8")
        other = self.config / "staging" / "other" / "drafts" / self.draft.name
        other.parent.mkdir(parents=True)
        other.write_text(NOTE, encoding="utf-8")

        result = json.loads(self.writer("apply", "--confirm", "--plan-id", self.plan_id))
        self.assertFalse(self.draft.exists())
        self.assertFalse(nested.exists())
        self.assertFalse(self.plan.exists())
        archive = Path(result["backup"]) / ".staging"
        self.assertEqual((archive / self.plan.name).read_bytes(), reviewed_plan)
        self.assertEqual((archive / "drafts" / "Flows" / nested.name).read_text(encoding="utf-8"), NOTE)
        self.assertEqual(result["cleaned_drafts"], 2)
        self.assertEqual(result["cleanup_warnings"], [])
        self.assertEqual(pending.read_text(encoding="utf-8"), NOTE)
        self.assertEqual(other.read_text(encoding="utf-8"), NOTE)
        self.assertFalse((self.note.parent / "Flows" / pending.name).exists())
        self.writer("preview")
        entries = json.loads(self.plan.read_bytes())["entries"]
        self.assertEqual([e["relative_path"] for e in entries], ["Flows/取消.md"])

    def test_failed_validation_keeps_staging(self):
        self.writer("preview")
        self.draft.write_text(NOTE + "编辑中\n", encoding="utf-8")
        self.assert_rejected("draft or Vault document changed", "apply", "--confirm", "--plan-id", self.plan_id)

    def test_failed_state_write_rolls_back_without_cleaning(self):
        self.writer("preview")
        write = knowledge.atomic
        def fail_state(path, data, **kwargs):
            if path == self.state:
                raise PermissionError("state write failed")
            write(path, data, **kwargs)

        with mock.patch.object(knowledge, "atomic", side_effect=fail_state):
            with self.assertRaisesRegex(PermissionError, "state write failed"):
                knowledge.apply(self.vault, "demo", True, self.plan_id)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.note.exists())
        self.assertTrue(self.plan.exists())
        self.assertEqual(self.draft.read_text(encoding="utf-8"), NOTE)

    def test_edit_during_publication_keeps_new_draft_and_plan(self):
        self.writer("preview")
        write = knowledge.atomic
        def edit_after_sync(path, data, **kwargs):
            write(path, data, **kwargs)
            if path == self.state:
                self.draft.write_text(NOTE + "下一轮\n", encoding="utf-8")
                self.plan.write_text("{}", encoding="utf-8")

        with mock.patch.object(knowledge, "atomic", side_effect=edit_after_sync), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            knowledge.apply(self.vault, "demo", True, self.plan_id)
        result = json.loads(output.getvalue())
        self.assertEqual(result["cleaned_drafts"], 0)
        self.assertEqual(len(result["cleanup_warnings"]), 2)
        self.assertIn("changed during publication", result["cleanup_warnings"][0])
        self.assertEqual(self.draft.read_text(encoding="utf-8"), NOTE + "下一轮\n")
        self.assertEqual(self.plan.read_bytes(), b"{}")
        self.assertEqual(self.note.read_text(encoding="utf-8"), NOTE)

    def test_cleanup_error_does_not_undo_publication(self):
        self.writer("preview")
        with mock.patch.object(Path, "rename", side_effect=PermissionError("read-only")), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            knowledge.apply(self.vault, "demo", True, self.plan_id)
        result = json.loads(output.getvalue())
        self.assertEqual(result["cleaned_drafts"], 0)
        self.assertIn("read-only", str(result["cleanup_warnings"]))
        self.assertEqual(self.draft.read_text(encoding="utf-8"), NOTE)
        self.assertEqual(self.note.read_text(encoding="utf-8"), NOTE)
        self.assertEqual(json.loads(self.state.read_bytes())["last_synced_commit"],
                         self.git("rev-parse", "HEAD"))


if __name__ == "__main__":
    unittest.main()
