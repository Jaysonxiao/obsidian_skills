"""HEAD-only analysis, project exclusions and file-version-scoped local skips."""
import json

from writer_case import NOTE, WriterCase


class SnapshotTests(WriterCase):
    def setUp(self):
        super().setUp()
        self.rules = self.repo / ".knowledgeignore"

    def add_files(self, paths):
        for name in paths:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("shared marker " + name, encoding="utf-8")
            self.git("add", "--", name)
        self.git("commit", "-qm", "fixture files")

    def inspect(self):
        return json.loads(self.writer("inspect"))

    def files(self, key):
        return json.loads(self.writer("files", "--snapshot", key))

    def read(self, key, path, *args, error=None):
        return self.writer("read", "--snapshot", key, "--path", path, *args, error=error)

    def test_local_gitignore_syntax_filters_inventory_search_and_reads(self):
        self.add_files(["src/业务 文件.java", "src/LocalTest.java", "local/test.py",
                        "src/local/test.py", "generated/a.js", "generated/keep.js", "test.log"])
        self.rules.write_text("# 本地测试\n/local/\n**/*Test.java\ngenerated/*\n"
                              "!generated/keep.js\n*.log\n", encoding="utf-8")
        # Git's own ignore files must not silently expand Writer's exclusion list.
        (self.repo / ".gitignore").write_text("*.java\n", encoding="utf-8")
        data = self.inspect()
        key = data["snapshot_id"]
        allowed = ["generated/keep.js", "source.txt", "src/local/test.py", "src/业务 文件.java"]
        self.assertEqual(self.files(key), allowed)
        self.assertEqual(data["files"], ["A\t" + p for p in allowed])
        matches = json.loads(self.writer("search", "--snapshot", key, "--query", "shared marker"))
        self.assertEqual({hit["path"] for hit in matches}, set(allowed) - {"source.txt"})
        for path in ["src/LocalTest.java", "local/test.py", "generated/a.js", "test.log",
                     ".knowledgeignore", "../source.txt", "/source.txt", "source.txt:bad"]:
            with self.subTest(path=path):
                self.read(key, path, error="not available")
        self.assertEqual(self.read(key, "src/业务 文件.java"), "shared marker src/业务 文件.java")

    def test_committed_rules_survive_local_deletion_and_links_are_not_followed(self):
        self.rules.write_text("source.txt\n", encoding="utf-8")
        (self.repo / "outside").symlink_to(self.vault)
        self.git("add", ".knowledgeignore", "outside")
        self.git("commit", "-qm", "tracked rules")
        self.rules.unlink()
        data = self.inspect()
        self.assertEqual(data["files"], [])
        self.read(data["snapshot_id"], "outside", error="not available")
        self.rules.symlink_to(self.repo / "source.txt")
        self.assert_rejected("cannot be a symlink", "inspect")

    def test_incremental_diff_filters_both_sides_of_renames_and_deletions(self):
        self.add_files(["public.txt", "private/in.txt", "private/hidden.txt", "private/delete.txt"])
        self.rules.write_text("private/\n", encoding="utf-8")
        self.publish()
        self.git("mv", "public.txt", "private/out.txt")
        self.git("mv", "private/in.txt", "新文件.txt")
        (self.repo / "private/delete.txt").unlink()
        (self.repo / "private/hidden.txt").write_bytes(b"updated")
        self.git("commit", "-qam", "cross scope")
        data = self.inspect()
        self.assertCountEqual(data["files"], ["A\t新文件.txt", "D\tpublic.txt"])
        self.read(data["snapshot_id"], "private/in.txt", "--base", error="not available")
        self.assertIn("public.txt", self.read(data["snapshot_id"], "public.txt", "--base"))

    def test_incremental_base_and_target_ignore_staged_deletions_and_local_edits(self):
        self.publish()
        self.commit("second")
        (self.repo / "source.txt").unlink()
        self.git("add", "-u")
        (self.repo / "source.txt").write_bytes(b"local")
        data = self.inspect()
        key = data["snapshot_id"]
        self.assertEqual(data["files"], ["M\tsource.txt"])
        self.assertEqual(self.read(key, "source.txt", "--base"), "first")
        self.assertEqual(self.read(key, "source.txt"), "second")
        self.assertEqual(json.loads(self.writer("search", "--snapshot", key, "--query", "local")), [])

    def test_changed_head_or_rules_invalidate_analysis_and_preview(self):
        key = self.inspect()["snapshot_id"]
        self.writer("preview", "--snapshot", key)
        self.rules.write_text("source.txt\n", encoding="utf-8")
        for action in ("files", "preview"):
            self.assert_rejected("snapshot or ignore rules changed", action, "--snapshot", key)
        self.assert_rejected("snapshot or ignore rules changed", "apply", "--confirm", "--plan-id", self.plan_id)
        self.rules.unlink()
        self.commit("second")
        self.read(key, "source.txt", error="snapshot or ignore rules changed")
        self.assert_rejected("snapshot or ignore rules changed", "preview", "--snapshot", key)

    def test_unignored_unchanged_file_returns_after_baseline_advanced(self):
        self.rules.write_text("source.txt\n", encoding="utf-8")
        self.add_files(["public.txt"])
        self.publish()
        self.assertEqual(self.inspect()["files"], [])
        self.rules.unlink()
        data = self.inspect()
        self.assertEqual(data["files"], ["A\tsource.txt"])
        self.read(data["snapshot_id"], "source.txt", "--base", error="not available")
        self.assertEqual(self.read(data["snapshot_id"], "source.txt"), "first")
        self.draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        self.publish()
        self.assertEqual(self.inspect()["files"], [])

    def test_temporary_ignore_survives_unrelated_commit_then_expires_on_file_update(self):
        self.publish()
        path = self.repo / "source.txt"
        path.write_bytes(b"local proxy")
        self.writer("ignore-temp", "--path", path.name)
        self.add_files(["other.txt"])
        data = self.inspect()
        self.assertEqual(data["files"], ["A\tother.txt"])
        self.read(data["snapshot_id"], path.name, error="not available")
        self.assertEqual(json.loads(self.writer("status"))["temporary_ignores"], [path.name])
        self.draft.write_text(NOTE.replace("版本一", "版本二"), encoding="utf-8")
        self.publish()
        self.assertEqual(path.read_bytes(), b"local proxy")
        self.commit("upstream update")
        path.write_bytes(b"local proxy")
        data = self.inspect()
        self.assertEqual(data["files"], ["A\tsource.txt"])
        self.assertEqual(self.read(data["snapshot_id"], path.name), "upstream update")
        self.assertEqual(path.read_bytes(), b"local proxy")
        status = json.loads(self.writer("status"))
        self.assertEqual(status["temporary_ignores"], [])
        self.assertEqual(status["expired_ignores"], [path.name])
        self.commit("first")
        self.assertIn(path.name, self.files(self.inspect()["snapshot_id"]))

    def test_temporary_ignore_and_manual_release_invalidate_prior_approval(self):
        self.add_files(["another.txt"])
        self.writer("preview")
        self.writer("ignore-temp", "--path", "source.txt", "--path", "another.txt")
        self.assert_rejected("snapshot or ignore rules changed", "apply", "--confirm", "--plan-id", self.plan_id)
        self.assertEqual(self.inspect()["files"], [])
        self.writer("preview")
        self.writer("unignore", "--path", "source.txt")
        self.assert_rejected("snapshot or ignore rules changed", "apply", "--confirm", "--plan-id", self.plan_id)
        self.assertEqual(self.inspect()["files"], ["A\tsource.txt"])
        self.writer("unignore", "--path", "another.txt")
        self.assertEqual(self.files(self.inspect()["snapshot_id"]), ["another.txt", "source.txt"])

    def test_rename_expires_temporary_rule_and_never_follows_new_name(self):
        self.publish()
        self.writer("ignore-temp", "--path", "source.txt")
        self.git("mv", "source.txt", "renamed.txt")
        self.git("commit", "-qm", "rename")
        self.assertEqual(self.inspect()["files"], ["R100\tsource.txt\trenamed.txt"])
        self.assertEqual(json.loads(self.writer("status"))["expired_ignores"], ["source.txt"])

    def test_local_pull_expires_only_the_file_that_changed(self):
        self.add_files(["stable.txt"])
        self.publish()
        upstream = self.repo.parent / "upstream"
        self.git("clone", "-q", "--local", str(self.repo), str(upstream))
        self.writer("ignore-temp", "--path", "source.txt", "--path", "stable.txt")
        (upstream / "source.txt").write_bytes(b"new upstream version")
        self.git("-C", str(upstream), "-c", "user.name=Test", "-c", "user.email=test@example.test",
                 "commit", "-qam", "upstream update")
        (self.repo / "stable.txt").write_bytes(b"local debugging")
        self.git("fetch", "-q", str(upstream), "release")
        self.assertEqual(self.inspect()["files"], [])
        self.git("pull", "-q", "--ff-only", str(upstream), "release")
        data = self.inspect()
        self.assertEqual(data["files"], ["M\tsource.txt"])
        self.assertEqual(self.read(data["snapshot_id"], "source.txt"), "new upstream version")
        self.assertEqual(json.loads(self.writer("status"))["temporary_ignores"], ["stable.txt"])
        self.assertEqual((self.repo / "stable.txt").read_bytes(), b"local debugging")

    def test_search_uses_literal_paths_and_skips_filtered_neighbours(self):
        self.add_files(["src/a[1].py", "src/a1.py", "src/a\nb.py"])
        self.rules.write_text("/src/a1.py\n", encoding="utf-8")
        key = self.inspect()["snapshot_id"]
        hits = json.loads(self.writer("search", "--snapshot", key, "--query", "shared marker"))
        self.assertEqual({h["path"] for h in hits}, {"src/a[1].py", "src/a\nb.py"})
        self.assertEqual([h["line"] for h in hits], [1, 1])

    def test_persistent_ignore_still_applies_after_temporary_expiry(self):
        self.writer("ignore-temp", "--path", "source.txt")
        self.rules.write_text("source.txt\n", encoding="utf-8")
        self.commit("changed")
        self.assertEqual(self.inspect()["files"], [])
        self.assertEqual(json.loads(self.writer("status"))["expired_ignores"], ["source.txt"])
        self.writer("unignore", "--path", "source.txt")
        self.assertEqual(self.inspect()["files"], [])

    def test_only_exact_regular_head_paths_can_be_temporarily_ignored(self):
        (self.repo / "scratch.txt").touch()
        for path in ("../source.txt", "scratch.txt", "*.txt", "/source.txt"):
            with self.subTest(path=path):
                self.assert_rejected("regular HEAD file", "ignore-temp", "--path", "source.txt",
                                     "--path", path)

    def test_older_preview_without_snapshot_binding_cannot_be_applied(self):
        self.writer("preview")
        plan = json.loads(self.plan.read_bytes())
        del plan["snapshot_id"]
        self.bind_test_plan(plan)
        self.assert_rejected("run inspect and preview again", "apply", "--confirm", "--plan-id", self.plan_id)

    def test_cache_reuses_visible_entries_and_rejects_tampered_blob_or_changed_controls(self):
        from pathlib import Path
        from unittest import mock
        from writer_case import knowledge
        import source_snapshot
        self.add_files(["hidden.txt", "allowed.txt"])
        self.rules.write_text("hidden.txt\n")
        key = self.inspect()["snapshot_id"]
        cache, = Path(self.env["XDG_CACHE_HOME"]).rglob("snapshot-*.json")
        self.assertNotIn(b"hidden.txt", cache.read_bytes())
        head = self.git("rev-parse", "HEAD")
        with mock.patch.object(source_snapshot, "tree", side_effect=AssertionError("rebuilt tree")):
            snapshot = source_snapshot.Snapshot(self.repo, head, None, {}, cache=cache, expected=key)
            self.assertEqual(snapshot.read("source.txt"), b"first")
            self.assertEqual(snapshot.visible, {"source.txt", "allowed.txt"})
        saved = knowledge.local_cache.load(cache)
        saved["files"]["source.txt"] = self.git("rev-parse", "HEAD:hidden.txt")
        knowledge.local_cache.save(cache, saved)
        self.assertEqual(self.read(key, "source.txt"), "first")
        cache.write_bytes(b"corrupt")
        self.assertEqual(self.files(key), ["allowed.txt", "source.txt"])
        self.rules.write_text("hidden.txt\nsource.txt\n")
        self.read(key, "source.txt", error="snapshot or ignore rules changed")

    def test_cache_directory_inside_repo_or_vault_is_disabled(self):
        for path in (self.vault, self.repo):
            self.env["XDG_CACHE_HOME"] = str(path)
            self.assertEqual(self.files(self.inspect()["snapshot_id"]), ["source.txt"])
            self.assertFalse((path / "obsidian-knowledge").exists())

    def test_large_snapshot_queries_avoid_full_tree_scan_including_base_reads(self):
        from pathlib import Path
        from unittest import mock
        import source_snapshot
        for n in range(1500):
            path = self.repo / f"module{n % 30}" / f"f{n}.java"
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"class Example {}")
        self.git("add", ".")
        self.git("commit", "-qm", "large source tree")
        base = self.publish()["commit"]
        self.commit("new")
        data = self.inspect()
        cache, = Path(self.env["XDG_CACHE_HOME"]).rglob("snapshot-*.json")
        with mock.patch.object(source_snapshot, "tree", wraps=source_snapshot.tree) as listing:
            snapshot = source_snapshot.Snapshot(self.repo, data["target_commit"], base, {},
                                                cache=cache, expected=data["snapshot_id"])
            self.assertEqual(len(snapshot.visible), 1501)
            self.assertEqual(snapshot.read("source.txt", True), b"first")
            self.assertEqual(snapshot.read("source.txt"), b"new")
            self.assertEqual([call.args[2] for call in listing.call_args_list],
                             [[".knowledgeignore"], ["source.txt"]])
