"""End-to-end search tests using a disposable project with no Git dependency."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


READER = Path(__file__).resolve().parents[1] / "scripts" / "read_knowledge.py"


class SearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "cache"
        vault = Path(tmp.name) / "vault"
        vault.mkdir()
        (vault / ".obsidian").mkdir()
        self.root = vault / "Backend-Knowledge" / "Projects" / "demo"
        self.root.mkdir(parents=True)
        self.config = vault / ".obsidian-knowledge.json"
        self.settings = {"project_id": "demo", "vault_path": str(vault)}

    def note(self, name, body):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(body, encoding="utf-8")
        return path

    def search(self, query, *args, error=None):
        self.config.write_text(json.dumps(self.settings), encoding="utf-8")
        run = subprocess.run([sys.executable, str(READER), "search", "--config",
                              str(self.config), "--query", query, *args],
                             capture_output=True, text=True, env=dict(os.environ, XDG_CACHE_HOME=str(self.cache)))
        if error:
            self.assertEqual(run.returncode, 2)
            self.assertIn(error, run.stderr)
            return
        self.assertEqual(run.returncode, 0, run.stderr)
        header, *lines = run.stdout.splitlines()
        self.assertEqual(json.loads(header)["project_id"], "demo")
        return [json.loads(line) for line in lines]

    def test_compound_synonyms_and_exact_match_priority(self):
        self.note("a.md", "# 撤单\n未发货时允许操作")
        self.note("b.md", "# 订单取消")
        self.note("c.md", "# Order Cancellation")
        self.note("d.md", "订单 " * 500)
        self.note("e.md", "# 退款")
        hits = self.search("订单 取消")
        self.assertEqual(hits[0]["path"], "b.md")
        self.assertEqual({h["path"] for h in hits[1:3]}, {"a.md", "c.md"})
        self.assertEqual(hits[3]["path"], "d.md")
        self.assertEqual(len(hits), 4)
        matched = {h["path"]: h["matched_terms"] for h in self.search("取消订单")}
        self.assertIn("撤单", matched["a.md"])

    def test_chinese_compound_query_and_project_metadata_noise(self):
        header = "---\nproject_id: order-service\ntags:\n  - order-service\n---\n"
        self.note("flows.md", header + "# 撤单状态机")
        self.note("other.md", header + "# 会话管理")
        hits = self.search("订单取消状态机")
        self.assertEqual([h["path"] for h in hits], ["flows.md"])
        self.assertIn("撤单", hits[0]["matched_terms"])
        self.assertEqual(self.search("订单"), [])

    def test_link_to_named_note_is_a_backlink_and_not_a_new_seed(self):
        self.note("Flows/撤单.md", "操作步骤")
        self.note("APIs/回调.md", "相关流程 [[撤单]] 和 [[记账]]")
        self.note("记账.md", "财务记录")
        hits = self.search("撤单")
        self.assertEqual([h["path"] for h in hits], ["Flows/撤单.md", "APIs/回调.md"])
        self.assertEqual(hits[1]["related_via"]["direction"], "backlink")

    def test_project_vocabulary_is_bidirectional_and_optional(self):
        self.note("a.md", "拣配中心的路由规则")
        self.note("b.md", "Fulfillment Hub")
        self.assertEqual(self.search("履约中台"), [])
        self.settings["synonyms"] = [["履约中台", "拣配中心", "fulfillment hub"]]
        hits = self.search("履约中台")
        self.assertEqual({h["path"] for h in hits}, {"a.md", "b.md"})
        self.assertIn("拣配中心", self.search("FULFILLMENT HUB")[-1]["matched_terms"])

    def test_invalid_synonyms_dont_broaden_search(self):
        self.settings["synonyms"] = [["库存", " "]]
        self.search("库存", error="synonyms")
        self.settings["synonyms"] = ["库存", "存货"]
        self.search("库存", error="synonyms")

    def test_custom_groups_extend_builtin_vocabulary_and_tags(self):
        self.settings["synonyms"] = [["撤单", "终止订购"], ["终止订购", "关闭订购"]]
        self.note("a.md", "---\ntags: [关闭订购, 状态机]\n---\n业务规则")
        self.note("b.md", "---\ntitle: 终止订购\n---\n业务入口")
        hits = self.search("取消订单")
        self.assertEqual({h["path"] for h in hits}, {"a.md", "b.md"})
        self.assertEqual(self.search("state machine")[0]["path"], "a.md")

    def test_field_weights_term_coverage_and_snippets(self):
        self.note("a.md", "限流 " * 300)
        self.note("b.md", "说明" * 500 + "限流与重试需要一起配置。")
        self.note("c.md", "---\naliases:\n  - 限流重试\n---\n# 配置")
        hits = self.search("限流 重试")
        self.assertEqual([h["path"] for h in hits], ["c.md", "b.md", "a.md"])
        self.assertIn("限流与重试", hits[1]["snippets"][0])
        self.assertLessEqual(len(hits[1]["snippets"][0]), 350)

    def test_cross_module_outgoing_backlink_and_one_hop_bound(self):
        self.note("Flows/入口.md", "# 撤单\n[[Modules/锁定#解锁|库存]]")
        self.note("Modules/锁定.md", "# 释放库存\n[[仓储]]")
        self.note("APIs/通知.md", "回调处理 [[Backend-Knowledge/Projects/demo/Flows/入口.md]]")
        self.note("仓储.md", "出库流程")
        hits = self.search("取消订单")
        self.assertEqual(hits[0]["path"], "Flows/入口.md")
        self.assertEqual(len(hits), 3)
        self.assertEqual({h["path"]: h["related_via"] for h in hits[1:]}, {
            "Modules/锁定.md": {"path": "Flows/入口.md", "direction": "outgoing"},
            "APIs/通知.md": {"path": "Flows/入口.md", "direction": "backlink"},
        })
        self.assertIn("释放库存", str(hits))
        self.assertEqual(self.search("取消订单", "--direct-only"), hits[:1])

    def test_unique_short_links_cycles_and_duplicate_edges(self):
        self.note("A/start.md", "# 查账\n[[end]] [[end|明细]] [[start]]")
        self.note("B/end.md", "账本 [[start]]")
        self.note("C/other.md", "查账 [[end]]")
        hits = self.search("查账")
        self.assertEqual([h["path"] for h in hits], ["A/start.md", "C/other.md", "B/end.md"])
        self.assertEqual(hits, self.search("查账"))
        self.assertEqual(hits[:2], self.search("查账", "--limit", "2"))

    def test_full_paths_resolve_same_named_notes_and_escaped_aliases(self):
        self.note("流程.md", "# 凭证\n[[Backend-Knowledge/Projects/demo/记账#条件\\|入口]]")
        self.note("记账.md", "总账")
        self.note("Modules/记账.md", "明细")
        self.assertEqual([h["path"] for h in self.search("凭证")], ["流程.md", "记账.md"])

    def test_only_three_best_matches_expand_links_and_limit_is_global(self):
        for n in range(30):
            self.note(f"Modules/m{n:02}.md", "模块说明")
        for n in range(4):
            self.note(f"f{n}.md", f"# 路由策略\n[[m{n:02}]]")
        hits = self.search("路由策略")
        self.assertEqual([h["path"] for h in hits[4:]],
                         ["Modules/m00.md", "Modules/m01.md", "Modules/m02.md"])
        self.assertEqual(len(self.search("模块说明", "--limit", "100")), 25)

    def test_no_invented_links_from_ambiguous_unsafe_or_example_targets(self):
        self.note("入口.md", "# 出单\n[[重名]] [[../越界]] [[丢失]] [[跳转]] [[过大]]\n"
                  "[[Backend-Knowledge/Projects/other/越界]]\n"
                  "`[[示例]]`\n```md\n[[样例]]\n```\n<!-- [[隐藏]] -->")
        for name in ("A/重名", "B/重名", "示例", "样例", "隐藏", "越界"):
            self.note(name + ".md", "内部资料")
        external = self.note("../other/越界.md", "出单")
        (self.root / "跳转.md").symlink_to(external)
        self.note("过大.md", "出单" * 90000)
        self.assertEqual([h["path"] for h in self.search("出单")], ["入口.md"])

    def test_english_word_boundaries_and_literal_identifiers(self):
        self.note("a.md", "rapid border repayment")
        self.note("b.md", "接口")
        self.note("c.md", "OrderController.cancelOrder()")
        self.assertEqual([h["path"] for h in self.search("API")], ["b.md"])
        self.assertEqual(self.search("OrderController.cancelOrder")[0]["path"], "c.md")

    def test_cached_search_invalidates_links_paths_content_and_corruption(self):
        start = self.note("a.md", "撤单 [[end]]")
        end = self.note("end.md", "unique-private-content")
        self.note("c.md", "其他")
        hits = self.search("取消订单")
        self.assertEqual([h["path"] for h in hits], ["a.md", "end.md"])
        index, = self.cache.rglob("notes-*.json")
        self.assertNotIn(b"unique-private-content", index.read_bytes())
        self.assertNotIn(b"end.md", index.read_bytes())
        self.assertEqual(self.search("取消订单"), hits)
        index.write_bytes(b"corrupt")
        self.assertEqual(self.search("取消订单"), hits)
        start.write_text("退款 [[c]]", encoding="utf-8")
        self.assertEqual(self.search("取消订单"), [])
        self.assertEqual([h["path"] for h in self.search("退款")], ["a.md", "c.md"])
        end.rename(end.with_name("撤单.md"))
        self.assertEqual(self.search("取消订单")[0]["path"], "撤单.md")
        start.unlink()
        self.assertEqual(self.search("退款"), [])
        self.settings["search_cache"] = False
        self.assertEqual(self.search("取消订单")[0]["path"], "撤单.md")

    def test_large_index_skips_unrelated_markdown_for_a_fresh_query(self):
        from unittest import mock
        with mock.patch.object(sys, "path", [str(READER.parent), *sys.path]):
            import note_search
        for n in range(1000):
            self.note(f"m{n % 20}/p{n}.md", "# 其他业务模块\n文档说明")
        self.note("target.md", "退款 [[other]]")
        self.note("other.md", "账务明细")
        self.search("不存在的关键词")
        index, = self.cache.rglob("notes-*.json")
        with mock.patch.object(note_search, "parse", wraps=note_search.parse) as parse:
            actual = note_search.search(self.root, "退款", [], 8, False, index)
            self.assertLess(parse.call_count, 10)
        self.assertEqual(actual, note_search.search(self.root, "退款", [], 8, False))
        self.assertEqual([n["path"] for n in actual], ["target.md", "other.md"])
