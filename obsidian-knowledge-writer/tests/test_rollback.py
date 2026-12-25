"""Inject one failure per run, keeping file writes and Git operations real."""
import json
from pathlib import Path
from unittest import mock

from writer_case import NOTE, WriterCase, knowledge


class RollbackTests(WriterCase):
    def setUp(self):
        super().setUp()
        flows = self.draft.parent / "Flows"
        flows.mkdir()
        (flows / "a.md").write_text("---\ntitle: 原标题\n---\n" + NOTE, encoding="utf-8")
        self.base = self.publish()["commit"]
        self.commit("second")
        self.first = self.note.parent / "Flows" / "a.md"
        self.created = self.first.with_name("b.md")
        self.original = {path: path.read_bytes() for path in (self.first, self.note, self.state)}
        for draft in (flows / "a.md", flows / "b.md", self.draft):
            draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        self.writer("preview")
        self.backups = self.config / "backups" / "demo"

    def fail_replacement(self, destination):
        """Exercise real replacements and exclusive creations except at one failure."""
        replace = knowledge.os.replace
        link = knowledge.os.link
        exchange = knowledge.exchange
        failed = False
        writes = []

        def inject(src, dst, operation=replace):
            nonlocal failed
            if not failed and destination(dst):
                failed = True
                raise PermissionError("injected replace failure")
            operation(src, dst)
            writes.append(dst)

        before = self.snapshot()
        backups = set(self.backups.iterdir())
        with mock.patch.object(knowledge.os, "replace", side_effect=inject), \
                mock.patch.object(knowledge, "exchange", side_effect=lambda src, dst: inject(src, dst, exchange)), \
                mock.patch.object(knowledge.os, "link", side_effect=lambda src, dst: inject(src, dst, link)):
            with self.assertRaisesRegex(PermissionError, "injected replace failure"):
                knowledge.apply(self.vault, "demo", True, self.plan_id)

        # Only the recovery backup may be new. This also catches leaked temp files,
        # skipped state restoration or premature cleanup of the reviewed staging area.
        backup, = set(self.backups.iterdir()) - backups
        after = self.snapshot()
        relative = backup.relative_to(self.vault)
        self.assertEqual({p: v for p, v in after.items() if not p.is_relative_to(relative)}, before)
        self.assertFalse((backup / ".staging").exists())
        self.assertFalse(self.created.exists())
        return backup, [p for p in writes if p in (self.first, self.created, self.note, self.state)]

    def assert_complete_backup(self, backup):
        files = {p.relative_to(backup): p.read_bytes() for p in backup.rglob("*") if p.is_file()}
        manifest = json.loads(files.pop(Path(".recovery.json")))
        self.assertEqual(manifest["project_id"], "demo")
        self.assertEqual(set(manifest["entries"]), {"Flows/a.md", "Flows/b.md", "overview.md"})
        self.assertEqual(files, {
            Path("Flows/a.md"): self.original[self.first],
            Path("overview.md"): self.original[self.note],
            Path("previous-state.json"): self.original[self.state],
        })

    def test_backup_failure_before_any_live_write(self):
        backup, writes = self.fail_replacement(lambda p: p.name == "previous-state.json")
        self.assertEqual(writes, [])
        self.assertEqual((backup / "Flows" / "a.md").read_bytes(), self.original[self.first])
        self.assertEqual({p.name for p in backup.iterdir()}, {"Flows", "overview.md"})

    def test_first_note_failure_preserves_previous_release(self):
        backup, writes = self.fail_replacement(lambda p: p == self.first)
        self.assert_complete_backup(backup)
        self.assertNotIn(self.first, writes)
        self.assertNotIn(self.created, writes)
        self.assertNotIn(self.note, writes)

    def test_late_note_failure_restores_existing_note_and_removes_new_one(self):
        backup, writes = self.fail_replacement(lambda p: p == self.note)
        self.assert_complete_backup(backup)
        self.assertEqual(writes[:2], [self.first, self.created])
        self.assertIn(self.first, writes[2:])
        self.assertNotIn(self.note, writes)

    def test_failed_incremental_state_write_reverses_all_note_changes(self):
        backup, writes = self.fail_replacement(lambda p: p == self.state)
        self.assert_complete_backup(backup)
        self.assertEqual(writes[:3], [self.first, self.created, self.note])
        self.assertEqual([p for p in writes[3:] if p != self.state], [self.note, self.first])
        inspection = json.loads(self.writer("inspect"))
        self.assertEqual(inspection["base_commit"], self.base)
        self.assertEqual(inspection["files"], ["M\tsource.txt"])

    def test_immediate_retry_after_rollback_at_same_head_and_same_second(self):
        self.freeze_clock()
        approved_plan = self.plan.read_bytes()
        failed_backup, _ = self.fail_replacement(lambda p: p == self.note)
        result = self.apply_in_process()
        retry_backup = Path(result["backup"])
        self.assertNotEqual(retry_backup, failed_backup)
        self.assert_complete_backup(failed_backup)
        self.assertEqual((retry_backup / "previous-state.json").read_bytes(),
                         self.original[self.state])
        self.assertEqual((retry_backup / ".staging" / self.plan.name).read_bytes(), approved_plan)
        self.assertEqual(result["published"], 3)
        for path in (self.first, self.created, self.note):
            self.assertIn("版本二", path.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(self.state.read_bytes())["last_synced_commit"],
                         self.git("rev-parse", "HEAD"))

    def test_followup_publication_after_rollback_includes_unpublished_commits(self):
        failed_backup, _ = self.fail_replacement(lambda p: p == self.note)
        (self.repo / "later.txt").write_bytes(b"follow-up")
        self.git("add", "later.txt")
        self.git("commit", "-qm", "third")
        self.assert_rejected("HEAD changed since preview", "apply", "--confirm", "--plan-id", self.plan_id)
        inspection = json.loads(self.writer("inspect"))
        self.assertEqual(inspection["base_commit"], self.base)
        self.assertCountEqual(inspection["files"], ["M\tsource.txt", "A\tlater.txt"])
        self.draft.write_text(NOTE.replace("版本一", "版本三"), encoding="utf-8")
        result = self.publish()
        self.assertEqual(result["published"], 3)
        self.assertEqual(result["commit"], self.git("rev-parse", "HEAD"))
        self.assertEqual(json.loads(self.state.read_bytes())["last_synced_commit"], result["commit"])
        self.assertIn("版本三", self.note.read_text(encoding="utf-8"))
        self.assertTrue(self.created.is_file())
        self.assert_complete_backup(failed_backup)
        self.assertEqual(json.loads(self.writer("inspect"))["files"], [])
