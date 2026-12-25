"""Check approval gates, evidence in the preview and the actual published bytes."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from writer_case import NOTE, WriterCase, knowledge


class PublicationTests(WriterCase):
    def test_concurrent_directory_creation_never_reuses_a_backup(self):
        self.freeze_clock()
        head = self.git("rev-parse", "HEAD")
        # Exercise directory allocation only, not concurrent writes to one Vault.
        with ThreadPoolExecutor(max_workers=4) as pool:
            tasks = [pool.submit(knowledge.create_backup_dir, self.vault, "demo", head)
                     for _ in range(8)]
            backups = {task.result() for task in tasks}
        self.assertEqual(len(backups), 8)
        self.assertEqual(backups, set((self.config / "backups" / "demo").iterdir()))
        self.assertTrue(all(path.is_dir() for path in backups))

    def test_permission_error_during_backup_creation_stops_publication(self):
        self.writer("preview")
        parent = self.config / "backups" / "demo"
        parent.mkdir()
        before = self.snapshot()
        mkdir = Path.mkdir

        def deny_backup(path, *args, **kwargs):
            if path.parent == parent:
                raise PermissionError("cannot create backup")
            return mkdir(path, *args, **kwargs)

        with mock.patch.object(Path, "mkdir", deny_backup):
            with self.assertRaisesRegex(PermissionError, "cannot create backup"):
                knowledge.apply(self.vault, "demo", True, self.plan_id)
        self.assertEqual(self.snapshot(), before)

    def test_repeated_publications_same_second_keep_independent_backups(self):
        self.freeze_clock()
        head = self.git("rev-parse", "HEAD")
        backups = []
        for version in ("一", "二", "三"):
            self.draft.write_text(NOTE.replace("版本一", "版本" + version), encoding="utf-8")
            self.writer("preview")
            result = self.apply_in_process()
            self.assertEqual(result["commit"], head)
            self.assertEqual(result["cleanup_warnings"], [])
            backups.append(Path(result["backup"]))

        name = "20260102T030405Z-" + head[:12]
        self.assertEqual([b.name for b in backups], [name, name + "-1", name + "-2"])
        for backup, version in zip(backups, ("一", "二", "三")):
            archived = backup / ".staging" / "drafts" / self.draft.name
            self.assertEqual(archived.read_text(encoding="utf-8"), NOTE.replace("版本一", "版本" + version))
        self.assertFalse((backups[0] / self.note.name).exists())
        self.assertEqual((backups[1] / self.note.name).read_text(encoding="utf-8"), NOTE)
        self.assertIn("版本二", (backups[2] / self.note.name).read_text(encoding="utf-8"))
        self.assertIn("版本三", self.note.read_text(encoding="utf-8"))

    def test_preview_without_approval_cannot_publish_or_advance_state(self):
        self.assert_rejected("missing/invalid preview plan", "apply", "--confirm", "--plan-id", "0" * 64)
        before = self.snapshot()
        output = self.writer("preview")
        after = self.snapshot()
        after.pop(self.plan.relative_to(self.vault))
        self.assertEqual(after, before)
        self.assertIn("--- before/overview.md", output)
        self.assertIn("+++ after/overview.md", output)
        self.assertIn("+版本一", output)
        self.assert_rejected("requires --confirm", "apply", "--plan-id", self.plan_id)
        self.assertFalse(self.note.exists())
        self.assertFalse(self.state.exists())

    def test_first_publication_binds_source_and_cannot_be_replayed(self):
        head = self.git("rev-parse", "HEAD")
        self.writer("preview")
        reviewed = self.plan.read_bytes()
        plan = json.loads(reviewed)
        self.assertEqual(plan["target_commit"], head)
        self.assertIsNone(plan["base_commit"])
        self.assertIsNone(plan["state_sha256"])
        self.assertIsNone(plan["entries"][0]["target_sha256"])
        result = json.loads(self.writer("apply", "--confirm", "--plan-id", self.plan_id))
        self.assertEqual(result["commit"], head)
        self.assertEqual(result["published"], 1)
        self.assertEqual(Path(result["state"]), self.state)
        state = json.loads(self.state.read_bytes())
        self.assertEqual(state["project_id"], "demo")
        self.assertEqual(state["repo_path"], str(self.repo))
        self.assertEqual(state["branch"], "release")
        self.assertEqual(state["last_synced_commit"], head)
        self.assertEqual(state["documents"], 1)
        self.assertEqual(self.note.read_bytes(), NOTE.encode())
        self.assert_rejected("missing/invalid preview plan", "apply", "--confirm", "--plan-id", self.plan_id)
        self.plan.write_bytes(reviewed)
        self.assert_rejected("sync state changed", "apply", "--confirm", "--plan-id", self.plan_id)

    def test_merge_hashes_exact_backup_and_manual_sections(self):
        self.publish_and_advance_source()
        # Preserve CRLF, UTF-8, trailing spaces and a missing final newline outside markers.
        old = ("---\r\ntitle: 原有标题\r\n---\r\n" + NOTE.rstrip("\n") + "  ").encode()
        self.note.write_bytes(old)
        unchanged = self.note.with_name("unrelated.md")
        unchanged.write_bytes(b"manual only")
        previous = self.state.read_bytes()
        draft = NOTE.replace("版本一", "版本二").replace("人工笔记", "未发布的备注").encode()
        self.draft.write_bytes(draft)
        expected = old.replace("版本一".encode(), "版本二".encode())
        output = self.writer("preview")
        self.assertIn("-版本一", output)
        self.assertIn("+版本二", output)
        self.assertNotIn("未发布的备注", output)
        plan = json.loads(self.plan.read_bytes())
        entry, = plan["entries"]
        self.assertEqual(plan["state_sha256"], hashlib.sha256(previous).hexdigest())
        self.assertEqual(entry["draft_sha256"], hashlib.sha256(draft).hexdigest())
        self.assertEqual(entry["target_sha256"], hashlib.sha256(old).hexdigest())
        self.assertEqual(entry["new_sha256"], hashlib.sha256(expected).hexdigest())
        result = json.loads(self.writer("apply", "--confirm", "--plan-id", self.plan_id))
        backup = Path(result["backup"])
        self.assertEqual((backup / self.note.name).read_bytes(), old)
        self.assertEqual((backup / "previous-state.json").read_bytes(), previous)
        self.assertEqual(self.note.read_bytes(), expected)
        self.assertEqual(unchanged.read_bytes(), b"manual only")
        self.assertFalse((backup / unchanged.name).exists())

    def test_missing_duplicate_or_reversed_markers_abort_entire_batch(self):
        other = self.draft.with_name("z.md")
        for invalid in ["人工笔记", NOTE * 2, "<!-- END GENERATED --><!-- BEGIN GENERATED -->"]:
            with self.subTest(invalid=invalid):
                other.write_text(invalid, encoding="utf-8")
                self.assert_rejected("exactly one generated marker pair", "preview")
        other.write_text(NOTE, encoding="utf-8")
        self.note.parent.mkdir()
        self.note.write_text("旧版人工内容", encoding="utf-8")
        self.assert_rejected("exactly one generated marker pair", "preview")

    def test_missing_or_empty_staging(self):
        self.draft.unlink()
        self.assert_rejected("At least one draft", "preview")
        self.draft.parent.rmdir()
        self.assert_rejected("No staging drafts", "preview")

    def test_conflict_on_later_target_prevents_all_writes(self):
        self.publish_and_advance_source()
        self.draft.with_name("a.md").write_text(NOTE, encoding="utf-8")
        self.writer("preview")
        self.note.write_bytes(self.note.read_bytes() + b"manual edit")
        self.assert_rejected("draft or Vault document changed", "apply", "--confirm", "--plan-id", self.plan_id)
        self.note.unlink()
        self.assert_rejected("draft or Vault document changed", "apply", "--confirm", "--plan-id", self.plan_id)

    def test_new_target_created_after_preview_is_protected(self):
        self.writer("preview")
        self.note.parent.mkdir()
        self.note.write_bytes(b"created by editor")
        self.assert_rejected("draft or Vault document changed", "apply", "--confirm", "--plan-id", self.plan_id)

    def test_missing_draft_or_redirected_target_after_preview(self):
        self.writer("preview")
        self.draft.unlink()
        self.assert_rejected(self.draft.name, "apply", "--confirm", "--plan-id", self.plan_id)
        self.draft.write_text(NOTE, encoding="utf-8")
        self.note.parent.mkdir()
        outside = self.vault / "personal.md"
        self.note.symlink_to(outside)
        self.assert_rejected("path escapes designated root", "apply", "--confirm", "--plan-id", self.plan_id)
        self.assertFalse(outside.exists())

    def test_state_change_even_at_same_baseline_invalidates_preview(self):
        self.publish_and_advance_source()
        self.draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        self.writer("preview")
        self.state.write_bytes(self.state.read_bytes() + b"\n")
        self.assert_rejected("sync state changed", "apply", "--confirm", "--plan-id", self.plan_id)
        self.state.unlink()
        self.assert_rejected("sync state changed", "apply", "--confirm", "--plan-id", self.plan_id)

    def test_wrong_project_version_or_inconsistent_plan_is_rejected(self):
        self.writer("preview")
        original = self.plan.read_bytes()
        for field, value, message in [
            ("project_id", "other", "missing/invalid preview plan"),
            ("schema_version", 1, "missing/invalid preview plan"),
            ("base_commit", "wrong", "baseline changed"),
            ("new_sha256", "wrong", "merged content changed"),
        ]:
            with self.subTest(field=field):
                plan = json.loads(original)
                target = plan["entries"][0] if field == "new_sha256" else plan
                target[field] = value
                self.bind_test_plan(plan)
                self.assert_rejected(message, "apply", "--confirm", "--plan-id", self.plan_id)
