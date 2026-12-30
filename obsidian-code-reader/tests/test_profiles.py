"""Multi-profile (frontend/fullstack) discovery, link isolation and synonym tests for Reader."""
import json
import subprocess
import sys
import unittest

from reader_case import READER, ReaderCase


WRITER = READER.parents[2] / "obsidian-knowledge-writer" / "scripts" / "knowledge.py"


class ReaderProfileTests(ReaderCase):
    @unittest.skipUnless(WRITER.is_file(), "requires the full two-Skill workspace")
    def test_reader_resolves_frontend_project_from_vault_registry_and_expands_synonyms(self):
        def writer(*args):
            return subprocess.check_output(
                [sys.executable, str(WRITER), "--vault", str(self.vault), *args],
                env=self.env, text=True,
            )

        writer("register", "--project", "flow-web", "--repo", str(self.repo),
               "--branch", "main", "--profile", "frontend")
        drafts = self.vault / ".knowledge-config" / "staging" / "flow-web" / "drafts"
        (drafts / "Pages").mkdir(parents=True)
        (drafts / "State").mkdir(parents=True)
        (drafts / "Integrations").mkdir(parents=True)
        (drafts / "Pages" / "工作台.md").write_text(
            "---\nproject_id: flow-web\ntags:\n  - frontend-knowledge\n  - flow-web\n---\n"
            "<!-- BEGIN GENERATED -->\n# 工作台\n关联 [[State/认证状态]] 和 "
            "[[Backend-Knowledge/Projects/flow-service/APIs/订单接口|订单接口]]\n<!-- END GENERATED -->\n",
            encoding="utf-8",
        )
        (drafts / "State" / "认证状态.md").write_text(
            "---\nproject_id: flow-web\ntags:\n  - frontend-knowledge\n---\n"
            "<!-- BEGIN GENERATED -->\n# Pinia Store\n使用 Axios 拦截器刷新 Token\n<!-- END GENERATED -->\n",
            encoding="utf-8",
        )
        (drafts / "Integrations" / "订单接口.md").write_text(
            "---\nproject_id: flow-web\ntags:\n  - frontend-knowledge\n---\n"
            "<!-- BEGIN GENERATED -->\n# 本地同名占位\n不该被跨项目后端链接误命中\n<!-- END GENERATED -->\n",
            encoding="utf-8",
        )
        plan_id = writer("preview", "--project", "flow-web").split("PLAN ID: ")[1].splitlines()[0]
        writer("apply", "--project", "flow-web", "--plan-id", plan_id, "--confirm")

        # Reader config needs ONLY project_id and vault_path; knowledge_path is resolved via projects.json.
        self.config.write_text(json.dumps({"project_id": "flow-web", "vault_path": str(self.vault)}),
                               encoding="utf-8")
        header = self.assert_status("current", False)
        expected_root = str((self.vault / "Frontend-Knowledge" / "Projects" / "flow-web").resolve())
        self.assertEqual(header["knowledge_path"], expected_root)

        # Synonym expansion: 状态管理 -> store, interceptor -> 拦截器.
        _, store_hits = self.reader("search", "--query", "状态管理")
        hits = [json.loads(line) for line in store_hits.splitlines()]
        self.assertEqual(hits[0]["path"], "State/认证状态.md")
        self.assertIn("store", hits[0]["matched_terms"])
        # Backlink from Pages/工作台.md resolves inside Frontend-Knowledge/Projects/flow-web.
        self.assertEqual(hits[1]["path"], "Pages/工作台.md")
        self.assertEqual(hits[1]["related_via"], {"path": "State/认证状态.md", "direction": "backlink"})

        _, interceptor_hits = self.reader("search", "--query", "interceptor")
        self.assertEqual(json.loads(interceptor_hits.splitlines()[0])["path"], "State/认证状态.md")

        # Cross-project link [[Backend-Knowledge/Projects/flow-service/APIs/订单接口]] must NOT match local Integrations/订单接口.md.
        _, page_hits = self.reader("search", "--query", "工作台")
        page_paths = [json.loads(line)["path"] for line in page_hits.splitlines()]
        self.assertEqual(page_paths, ["Pages/工作台.md", "State/认证状态.md"])

        # Boilerplate frontend-knowledge tag must not cause spurious matches.
        _, tag_hits = self.reader("search", "--query", "frontend-knowledge")
        self.assertEqual(tag_hits, "")

        _, body = self.reader("show", "--note", "Pages/工作台.md")
        self.assertIn("工作台", body)

    def test_frontend_full_path_wikilinks_and_explicit_knowledge_path(self):
        custom = self.vault / "Web-Apps" / "portal"
        (custom / "Pages").mkdir(parents=True)
        (custom / "Server").mkdir(parents=True)
        (custom / "Pages" / "入口.md").write_text(
            "# 门户入口\n[[Web-Apps/portal/Server/鉴权]] [[Web-Apps/other/Server/鉴权]]\n",
            encoding="utf-8",
        )
        (custom / "Server" / "鉴权.md").write_text("# Express 中间件\nJWT 校验\n", encoding="utf-8")
        self.config.write_text(json.dumps({
            "project_id": "portal",
            "vault_path": str(self.vault),
            "knowledge_path": "Web-Apps/portal",
        }), encoding="utf-8")

        _, out = self.reader("search", "--query", "门户入口")
        hits = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([h["path"] for h in hits], ["Pages/入口.md", "Server/鉴权.md"])

        # Middleware English/Chinese synonym check.
        _, mw = self.reader("search", "--query", "middleware")
        self.assertEqual(json.loads(mw.splitlines()[0])["path"], "Server/鉴权.md")

    def test_unsafe_knowledge_path_rejected(self):
        outside = self.repo.parent / "outside"
        outside.mkdir()
        (self.vault / "Web-Apps").mkdir()
        (self.vault / "Web-Apps" / "linked").symlink_to(outside)
        for bad in ("../outside", ".knowledge-config/sync-state", "Single", "Web-Apps/linked"):
            with self.subTest(bad=bad):
                self.config.write_text(json.dumps({
                    "project_id": "demo",
                    "vault_path": str(self.vault),
                    "knowledge_path": bad,
                }), encoding="utf-8")
                run = subprocess.run(
                    [sys.executable, str(READER), "status"],
                    cwd=self.repo, env=self.env, text=True, capture_output=True,
                )
                self.assertEqual(run.returncode, 2)
