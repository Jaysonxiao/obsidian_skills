import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import memory
import notes
import audit


class MemoryCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        root = self.home / "vault"
        (root / ".obsidian").mkdir(parents=True)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(root)
        self.root = root
        self.cwd = str(self.home / "orders")
        self.file = self.home / ".codex/sessions/2026/s.jsonl"
        self.file.parent.mkdir(parents=True)
        self.add(type="session_meta", timestamp="2026-02-01T00:00:00Z", payload=dict(id="one", cwd=self.cwd))
        self.msg("下单锁定库存")
        self.path = "订单/库存扣减/下单锁定.md"
        self.note = root / "Memory" / self.path
        self.group = next(iter(self.run_cli("discover")["groups"]))
        self.run_cli("register", "order", self.group)
        self.approve_map()

    def propose_map(self, mode="code", name="库存扣减"):
        path = self.home / "map.json"
        payload = dict(mode=mode, folder="订单",
                       modules=[dict(name=name, scope="库存流程", basis="项目说明" if mode=="code" else "聊天样本")])
        path.write_text(json.dumps(payload))
        return self.run_cli("map-propose", "order", str(path))["candidate"]["map_id"]

    def approve_map(self, mode="code", name="库存扣减"):
        return self.run_cli("map-confirm", "order", "--map-id", self.propose_map(mode, name), "--confirm")

    def run_cli(self, *args):
        return memory.main(list(args), self.home)

    def add(self, **event):
        with self.file.open("a") as f:
            print(json.dumps(event, ensure_ascii=False), file=f)

    def msg(self, text):
        self.add(type="response_item", payload=dict(type="message", role="user",
                 content=[dict(type="input_text", text=text)]))

    def submit(self, cmd, data):
        tmp = self.home / "input.json"
        tmp.write_text(json.dumps(data))
        return self.run_cli(cmd, str(tmp))

    def scan(self, *args):
        return self.run_cli("scan", "order", "--writer", "writer", *args)["events"]

    def prepare(self, retire=None):
        events = self.scan()
        self.refs = [row["id"] for row in events]
        self.submit("classify", [dict(path=self.path, reason="业务", refs=self.refs)])
        entry = dict(text=events[0]["text"], state="active", refs=self.refs,
                     as_of="2026-01-01", retire=retire or [])
        self.packet = self.submit("stage", {self.path: [entry]})
        self.report = dict(reviewer="other-model", batch=self.packet["batch"], findings="核对")
        return self.packet

    def approved(self):
        data = self.submit("compare", self.report)
        ids = list(data["claims"]) + data["sessions"]
        self.report["results"] = {k: dict(refs=self.refs, reason="confirmed", complete=True,
                                          accuracy="supported", freshness="current") for k in ids}
        self.submit("review", self.report)
        return self.run_cli("preview")["plan_id"]

    def apply(self, plan):
        return self.run_cli("apply", "--plan-id", plan, "--confirm")

    def test_incremental_retire_restore(self):
        self.prepare()
        self.apply(self.approved())
        self.assertEqual(self.scan(), [])
        old = self.note.read_text()
        self.note.write_text(old + "手写内容")
        self.msg("取消库存锁定")
        self.prepare([next(line for line in old.splitlines() if line.startswith("- "))])
        self.assertEqual(len(self.refs), 1)
        plan = self.approved()
        self.apply(plan)
        self.assertTrue(self.note.read_text().endswith("手写内容"))
        self.assertFalse(self.run_cli("search", "下单锁定库存"))
        self.assertTrue(self.run_cli("search", "下单锁定库存", "--history"))
        preview = self.run_cli("restore", plan)
        self.apply(preview["plan_id"])
        self.assertEqual(self.note.read_text(), old + "手写内容")
        self.assertEqual(len(self.scan()), 1)

    def test_review(self):
        self.assertNotIn("claims", self.prepare())
        with self.assertRaises(ValueError):
            self.run_cli("preview")
        with self.assertRaises(ValueError):
            self.submit("compare", dict(self.report, reviewer="Writer"))
        plan = self.approved()
        self.report["results"] = {}
        with self.assertRaises(ValueError):
            self.submit("review", self.report)
        with self.assertRaises(KeyError):
            self.apply(plan)
        self.assertFalse(self.note.exists())

    def test_approval_conflicts(self):
        self.prepare()
        stale = self.approved()
        plan = self.run_cli("preview")["plan_id"]
        with self.assertRaises(ValueError):
            self.apply(stale)
        self.note.parent.mkdir(parents=True)
        self.note.write_text("手工")
        with self.assertRaises(ValueError):
            self.apply(plan)
        self.assertEqual(self.note.read_text(), "手工")

    def test_rewritten_source(self):
        self.prepare()
        plan = self.approved()
        self.file.write_text(self.file.read_text().replace("库存", "产品"))
        with self.assertRaises(ValueError):
            self.apply(plan)

    def test_project_isolation_claude(self):
        path = self.home / ".claude/projects/x/log.jsonl"
        path.parent.mkdir(parents=True)
        event = dict(type="user", sessionId="aa", cwd=self.cwd, message=dict(
            role="user", content=[dict(type="text", text="claude correction")]))
        path.write_text(json.dumps(event)+"\n")
        groups = self.run_cli("discover")["groups"]
        self.assertEqual(len(self.scan()), 1)
        self.run_cli("discard")
        self.run_cli("register", "order", *groups)
        with self.assertRaisesRegex(ValueError, "source groups"):
            self.scan()
        self.approve_map()
        self.assertEqual(len(self.scan()), 2)

    def test_budget_partial_and_filter(self):
        self.add(type="response_item", payload=dict(type="reasoning", text="do not expose"))
        self.add(type="response_item", payload=dict(type="function_call_output",
                 output="do not expose\nerror: token=badsecret"))
        with self.file.open("a") as stream:
            stream.write('{"type":')
        rows = self.scan("--chars", "6")
        self.assertEqual(len(rows), 1)
        self.run_cli("discard")
        rows = self.scan()
        self.assertEqual(len(rows), 2)
        self.assertNotIn("badsecret", str(rows))
        self.assertNotIn("do not expose", str(rows))
        self.assertEqual(rows[0], self.run_cli("evidence", rows[0]["id"]))

    def test_unsafe_paths(self):
        (self.root / "Memory").symlink_to(self.home)
        for name in ("../outside.md", "fine.md", "/absolute.md", "bad\n.md"):
            with self.assertRaises(ValueError):
                notes.target(self.root, name)

    def test_skip(self):
        ref = self.scan()[0]["id"]
        self.submit("classify", [dict(path=None, reason="duplicate", refs=[ref])])
        self.packet = self.submit("stage", {})
        self.refs = [ref]
        self.report = dict(reviewer="other-model", batch=self.packet["batch"], findings="无新增")
        self.apply(self.approved())
        self.assertFalse(self.note.exists())
        self.assertEqual(self.scan(), [])

    def test_failed_write_recovery(self):
        self.prepare()
        plan = self.approved()
        with patch.object(notes, "publish", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.apply(plan)
        self.assertEqual(self.run_cli("status")["interrupted"], plan)
        self.run_cli("recover", "--plan-id", plan, "--confirm")
        self.assertFalse(self.note.exists())

    def test_random_sample(self):
        batch = dict(seed="test", rows=[{"id": f"s{i}.0.0"} for i in range(30)])
        claims = {str(i): {"refs": [f"s{i}.0.0"]} for i in range(25)}
        sample = audit.samples(batch, {"0"}, claims)
        self.assertEqual(sample, audit.samples(batch, {"0"}, claims))
        self.assertEqual(len(sample[0]), 21)
        self.assertIn("0", sample[0])
        self.assertEqual(len(set(sample[1])), 10)

    def test_codex_event_stream_and_duplicates(self):
        self.add(type="event_msg", payload=dict(type="user_message", message="下单锁定库存"))
        self.add(type="event_msg", payload=dict(type="agent_message", message="已收到"))
        self.add(type="event_msg", payload=dict(type="agent_reasoning", message="hidden"))
        self.add(type="event_msg", payload=dict(type="user_message", message="请撤回"))
        rows = self.scan()
        self.assertEqual([x["text"] for x in rows], ["下单锁定库存", "已收到", "请撤回"])

    def test_event_only(self):
        self.file.write_text("")
        self.add(type="session_meta", payload=dict(id="one", cwd=self.cwd))
        self.add(type="event_msg", payload=dict(type="user_message", message="这是我的决策"))
        self.assertEqual(self.scan()[0]["text"], "这是我的决策")

    def test_dates(self):
        self.assertFalse(self.scan("--since", "2026-03-01"))
        self.assertEqual(len(self.scan("--since", "2026-02-01", "--until", "2026-02-01")), 1)

    def test_stock_audit(self):
        packet = self.prepare()
        self.assertEqual(self.run_cli("packet"), packet)
        self.apply(self.approved())
        self.assertEqual(self.run_cli("stock", "--seed", "test")["population"], 1)
        self.msg("后续消息")
        row = self.run_cli("locate", "order", self.refs[0])
        self.assertEqual(row["text"], "下单锁定库存")
        self.assertIn("verdict", self.run_cli("report", packet["batch"]))
        self.run_cli("exclude", "--session", self.refs[0].split(".")[0])
        with self.assertRaises(ValueError):
            self.run_cli("locate", "order", self.refs[0])

    def test_approval_invalidated_on_new_correction(self):
        self.prepare()
        plan = self.approved()
        self.msg("不要这样做了")
        with self.assertRaisesRegex(ValueError, "size changed"):
            self.apply(plan)

    def test_review_reject_stale_claim(self):
        self.prepare()
        self.approved()
        claim = next(iter(self.report["results"]))
        self.report["results"][claim]["freshness"] = "historical"
        with self.assertRaisesRegex(ValueError, "stale active claim"):
            self.submit("review", self.report)
        with self.assertRaises(ValueError):
            self.run_cli("preview")

    def test_source_sample_before_scan(self):
        self.add(type="response_item", payload=dict(type="reasoning", text="private"))
        self.msg("token=not-for-review")
        result = self.run_cli("source-sample", "order", "--seed", "42")
        self.assertEqual(result, self.run_cli("source-sample", "order", "--seed", "42"))
        self.assertEqual(result["population"], 1)
        self.assertEqual(len(result["sample"][0]["window"]), 2)
        self.assertNotIn("private", str(result))
        self.assertNotIn("not-for-review", str(result))
        self.assertEqual(self.run_cli("status")["processed_sessions"], 0)
        self.run_cli("exclude", "--session", result["sample"][0]["session"])
        self.assertFalse(self.run_cli("source-sample", "order")["sample"])

    def test_unavailable_sample(self):
        self.add(type="turn_context", payload=dict(cwd="/other"))
        result = self.run_cli("source-sample", "order")
        self.assertEqual(result["sample"][0]["status"], "unavailable")
        self.assertNotIn("库存", str(result))

    def test_forget(self):
        packet = self.prepare()
        self.apply(self.approved())
        ref = self.refs[0].split(".")[0]
        before = self.note.read_text() + "我的手写内容"
        self.note.write_text(before)
        preview = self.run_cli("forget", ref)
        self.assertEqual(self.note.read_text(), before)
        self.assertIn("下单锁定库存", preview["diff"][self.path])
        self.apply(preview["plan_id"])
        self.assertNotIn("下单锁定库存", self.note.read_text())
        self.assertTrue(self.note.read_text().endswith("我的手写内容"))
        with self.assertRaises(ValueError):
            self.run_cli("report", packet["batch"])
        with self.assertRaisesRegex(ValueError, "withdrawn"):
            self.run_cli("restore", preview["plan_id"])
        self.msg("新增消息")
        self.assertFalse(self.scan())

    def test_registry_overlap(self):
        self.prepare()
        plan = self.approved()
        registry = self.root / ".knowledge-config/projects.json"
        registry.parent.mkdir()
        registry.write_text(json.dumps({"projects": {"other": {"knowledge_path": "Memory/订单"}}}))
        with self.assertRaisesRegex(ValueError, "registered code notes"):
            self.apply(plan)
        self.assertFalse(self.note.exists())

    def test_unmanaged_note(self):
        self.note.parent.mkdir(parents=True)
        self.note.write_text("用户原文")
        with self.assertRaisesRegex(ValueError, "unmanaged note"):
            self.prepare()
        self.assertEqual(self.note.read_text(), "用户原文")

    def test_failed_review_archive(self):
        self.prepare()
        self.approved()
        self.report["results"] = {}
        with self.assertRaises(ValueError):
            self.submit("review", self.report)
        failed = self.run_cli("status")["rejected"][0]
        self.assertEqual(self.run_cli("report", failed, "--failed")["report"], self.report)

    def test_installed_skill_uses_own_vault(self):
        import shutil
        import subprocess
        folder = self.root / ".agents/skills/obsidian-memory-writer"
        shutil.copytree(Path(memory.__file__).parent.parent, folder,
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        script = str(folder / "scripts/memory.py")
        other = self.home / "other"
        (other / ".obsidian").mkdir(parents=True)
        env = dict(os.environ, HOME=str(self.home))
        result = subprocess.run([sys.executable, script, "discover"], env=env,
                                capture_output=True, text=True, check=True)
        self.assertIn(self.group, json.loads(result.stdout)["groups"])
        result = subprocess.run([sys.executable, script, "status"], cwd=other, env=env,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("installed Vault mismatch", result.stderr)

    def test_evidence_cannot_point_to_rewritten_history(self):
        self.prepare()
        self.apply(self.approved())
        old = self.refs[0]
        self.file.write_text(self.file.read_text().replace("库存", "商品"))
        self.prepare()
        self.apply(self.approved())
        with self.assertRaises(ValueError):
            self.run_cli("locate", "order", old)

    def test_no_partial_multi_note_publication(self):
        actual = notes.swap
        def fault(root, name, before, after):
            if name == "b.md":
                raise OSError("failed")
            actual(root, name, before, after)
        with patch.object(notes, "swap", side_effect=fault):
            with self.assertRaises(OSError):
                notes.publish(self.root, {"a.md": [None, "one"], "b.md": [None, "two"]})
        self.assertFalse((self.root / "Memory/a.md").exists())

    def test_feature_layout_and_legacy_upgrade(self):
        legacy = ("# 库存\n<!-- BEGIN MEMORY -->\n## 当前结论\n"
                  "- 旧方案 〔2025-12-01 · order · old.0.0〕\n<!-- END MEMORY -->\n手写")
        line = legacy.splitlines()[3]
        def entry(text, section):
            return dict(state="active", section=section, text=text, as_of="2026-01-01", refs=["new.0.0"])
        changes = [dict(entry("锁定库存", "处理方式"), retire=[line]), entry("防止超卖", "原因")]
        body = notes.render("order", self.path, legacy, changes)
        self.assertLess(body.index("## 原因"), body.index("## 处理方式"))
        self.assertNotIn("old.0.0", body.split("## 来源")[0])
        self.assertIn("old.0.0", body.split("## 来源")[1])
        self.assertTrue(body.endswith("手写"))
        self.assertEqual(notes.render("order", self.path, body, changes[1:]), body)
        self.assertEqual(len(notes.parse(body)), 3)
        with self.assertRaises(ValueError):
            notes.parse(body.replace("[^mem1]:", "[^mem4]:"))

    def test_feature_path(self):
        event = self.scan()[0]["id"]
        for path in ("订单/库存.md", "订单/库存/_index.md", "订单/库存/a/b.md", "订单/代码知识/扣减.md", "订单/长期记忆/库存.md", "库存.md"):
            with self.assertRaises(ValueError):
                self.submit("classify", [dict(path=path, reason="库存", refs=[event])])
        self.submit("classify", [dict(path="订单/库存扣减/并发保护.md", feature="库存扣减",
                                      reason="按功能拆分", refs=[event])])

    def test_registered_code_match_duplicate_and_conflict(self):
        config = self.root / ".knowledge-config"
        config.mkdir()
        name = "业务/订单/库存.md"
        path = self.root / name
        path.parent.mkdir(parents=True)
        path.write_text("# 库存\n- 下单锁定库存。")
        (config / "projects.json").write_text(json.dumps(
            {"projects": {"order": {"knowledge_path": "业务/订单"}}}))
        self.refs = [self.scan()[0]["id"]]
        topic = dict(path=self.path, reason="业务", refs=self.refs)
        result = self.submit("classify", [topic])
        self.assertEqual(result["related_code"][self.path][0]["path"], name)
        entry = dict(text="下单锁定库存", state="active", refs=self.refs, as_of="2026-01-01")
        with self.assertRaisesRegex(ValueError, "duplicate code"):
            self.submit("stage", {self.path: [entry]})
        entry.update(text="支付时扣减会导致支付后无货。", section="设计取舍", code_note=name)
        packet = self.submit("stage", {self.path: [entry]})
        self.report = dict(reviewer="other", batch=packet["batch"], findings="已核对")
        plan = self.approved()
        self.assertIn("[[业务/订单/库存]]", self.run_cli("show")["changes"][self.path][1])
        path.write_text("新版本")
        with self.assertRaisesRegex(ValueError, "linked code"):
            self.apply(plan)
        self.assertFalse(self.note.exists())
        self.assertEqual(path.read_text(), "新版本")

    def test_live_code_backlinks(self):
        config = self.root / ".knowledge-config"
        config.mkdir()
        (config / "projects.json").write_text(json.dumps(
            {"projects": {"order": {"knowledge_path": "业务/订单"}}}))
        name = "业务/订单/库存.md"
        code = self.root / name
        code.parent.mkdir(parents=True)
        code.write_text("实现")
        self.note.parent.mkdir(parents=True, exist_ok=True)
        item = dict(text="保留可用库存", state="active", as_of="2026-01-01",
                    refs=["example"], code_note=name)
        body = notes.render("order", self.path, None, [
            item, dict(item, text="旧原因", state="superseded"),
            dict(item, text="待定", state="proposed")])
        self.note.write_text(body + "\n[[业务/订单/库存]]")
        self.note.with_name("other.md").write_text(notes.render("other", self.path, None, [item]))
        def query():
            return self.run_cli("backlinks", "order", name)["backlinks"]
        self.assertEqual(query(), [dict(path="Memory/" + self.path, claims=[
            dict(as_of="2026-01-01", section="当前结论", text=item["text"])])])
        with self.assertRaisesRegex(ValueError, "code link differs"):
            notes.render("order", self.path, body, [dict(item, code_note="新路径.md")])
        self.note.write_text(body.replace("## 待验证提议", "## 存在争议"))
        self.assertEqual(query(), [])
        self.note.write_text(body.replace("## 当前结论", "## 已废弃"))
        self.assertEqual(query(), [])
        self.assertEqual(code.read_text(), "实现")
        with self.assertRaisesRegex(ValueError, "outside project"):
            self.run_cli("backlinks", "order", "其他/库存.md")

    def test_filter_only_empty_progress(self):
        for text in ["我先运行测试。", "我先运行测试，发现 event_msg 被误判为空。"]:
            self.add(type="event_msg", payload=dict(type="agent_message", message=text))
        self.msg("我先运行测试。")
        rows = self.scan()
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]["signal"], "review")
        self.assertEqual(rows[2]["role"], "user")
        self.assertEqual(self.run_cli("evidence", rows[1]["id"]), rows[1])

    def test_subagent_requires_explicit_selection(self):
        self.file = self.file.with_name("child.jsonl")
        self.add(type="session_meta", payload=dict(id="child", cwd=self.cwd, source={"subagent": {}}))
        self.msg("重复记录")
        ref = self.run_cli("discover")["groups"][self.group]["subagents"][0]
        self.assertEqual(len(self.scan()), 1)
        self.run_cli("discard")
        self.assertEqual(self.scan("--session", ref)[0]["text"], "重复记录")

    def test_shared_footnotes_and_stock(self):
        def claim(section, text):
            return dict(section=section, text=text, refs=["r.1.2"], state="active", as_of="2026-01-01")
        body = notes.render("order", self.path, None, [claim("原因", "缺少库存"), claim("处理方式", "预扣")])
        self.assertEqual(body.count("[^mem1]:"), 1)
        self.assertEqual(body.count("[^mem1]"), 3)
        self.note.parent.mkdir(parents=True)
        self.note.write_text(body)
        self.assertEqual(self.run_cli("stock")["population"], 2)
        self.assertNotIn("r.1.2", self.run_cli("search", "预扣")[0]["text"])
        self.assertNotIn("[^mem1]", notes.forget_changes(self.root, "r")[self.path][1])

    def test_code_note_scope(self):
        config = self.root / ".knowledge-config"
        config.mkdir()
        (config / "projects.json").write_text(json.dumps({"projects": {
            "order": {"profile": "frontend"}, "other": {"profile": "backend"}}}))
        for domain, proj in [("Frontend", "order"), ("Backend", "other")]:
            path = self.root / (domain+"-Knowledge") / "Projects" / proj / "库存.md"
            path.parent.mkdir(parents=True)
            path.write_text(domain + "库存")
        ref = self.scan()[0]["id"]
        data = self.submit("classify", [dict(path=self.path, refs=[ref], reason="业务", keywords=["库存"])])
        self.assertIn("Frontend库存", str(data))
        self.assertNotIn("Backend库存", str(data))
        with self.assertRaisesRegex(ValueError, "outside project"):
            self.submit("stage", {self.path:[dict(text="原因", refs=[ref], state="active",
                         as_of="2026-01-01", code_note="Backend-Knowledge/Projects/other/库存.md")]})

    def test_index_incremental_and_restore(self):
        idx = self.note.with_name("_index.md")
        self.prepare()
        self.assertFalse(idx.exists())
        self.apply(self.approved())
        self.assertIn("[[Memory/订单/库存扣减/下单锁定|下单锁定]]", idx.read_text())
        idx.write_text(idx.read_text() + "人工链接")
        before = idx.read_text()
        self.msg("超时后先确认支付状态")
        self.path = "订单/库存扣减/超时释放.md"
        self.prepare()
        plan = self.approved()
        self.assertIn("订单/库存扣减/_index.md", self.run_cli("show")["changes"])
        self.apply(plan)
        body = self.run_cli("index", "订单/库存扣减")["text"]
        self.assertTrue(body.endswith("人工链接"))
        self.assertIn("下单锁定", body)
        self.assertIn("超时释放", body)
        self.assertEqual(self.run_cli("stock")["population"], 2)
        self.assertEqual(len(self.run_cli("search")), 2)
        self.apply(self.run_cli("restore", plan)["plan_id"])
        self.assertEqual(idx.read_text(), before)

    def test_index_unknown_file_protected(self):
        self.note.parent.mkdir(parents=True)
        idx = self.note.with_name("_index.md")
        idx.write_text("手写目录")
        with self.assertRaisesRegex(ValueError, "unmanaged"):
            self.prepare()
        self.assertEqual(idx.read_text(), "手写目录")

    def test_index_sibling_change_blocks_publish(self):
        self.prepare()
        plan = self.approved()
        self.note.parent.mkdir(parents=True)
        self.note.with_name("并发新增.md").write_text("作者新写入")
        with self.assertRaisesRegex(ValueError, "feature contents changed"):
            self.apply(plan)
        self.assertFalse(self.note.exists())

    def test_index_forget(self):
        self.prepare()
        self.apply(self.approved())
        plan = self.run_cli("forget", self.refs[0].split(".")[0])
        self.assertIn("订单/库存扣减/_index.md", plan["diff"])
        self.apply(plan["plan_id"])
        self.assertNotIn("下单锁定", self.note.with_name("_index.md").read_text())

    def test_index_types_and_history(self):
        row = self.scan()[0]["id"]
        types = [("正常流程","active"), ("风险提示","active"), ("设计讨论","proposed"), ("版本","superseded")]
        topics = [dict(path=f"订单/库存扣减/{label}示例.md", scene_type=label, reason="业务", refs=[row])
                  for label, _ in types]
        self.submit("classify", topics)
        self.submit("stage", {t["path"]:[dict(state=state, text="断言"+label, refs=[row],
                       as_of="2026-01-01")] for t, (label,state) in zip(topics, types)})
        body = self.run_cli("show")["changes"]["订单/库存扣减/_index.md"][1]
        for h in ("正常流程", "风险提示", "历史资料", "待验证提议"):
            self.assertIn("## "+h, body)
        self.assertNotIn("断言版本", body)
        self.assertNotIn("断言设计讨论", body)

    def test_unconfirmed_map_blocks_scan_and_allows_sampling(self):
        self.add(type="event_msg", payload=dict(type="agent_message", message="不可作为用户决定"))
        for i in range(10):
            self.msg("提问" + str(i))
        self.propose_map()
        sample = self.run_cli("map-sample", "order", "--seed", "17")
        self.assertNotIn("不可作为用户决定", str(sample))
        self.assertEqual(len(sample["sample"][0]["requests"]), 6)
        self.assertEqual(sample["sample"][0]["requests"][-1]["text"], "提问9")
        with self.assertRaisesRegex(ValueError, "confirm project map"):
            self.scan()
        self.assertEqual(self.run_cli("status")["processed_sessions"], 0)
        self.assertFalse((self.root / "Memory").exists())

    def test_revised_map_requires_new_confirmation(self):
        old = self.propose_map()
        new = self.propose_map("chat", "口语")
        with self.assertRaisesRegex(ValueError, "outdated"):
            self.run_cli("map-confirm", "order", "--map-id", old, "--confirm")
        self.run_cli("map-confirm", "order", "--map-id", new, "--confirm")
        ref = self.scan()[0]["id"]
        with self.assertRaisesRegex(ValueError, "outside confirmed map"):
            self.submit("classify", [dict(path=self.path, reason="跨模块", refs=[ref])])
        with patch.object(memory.related, "candidates", side_effect=AssertionError):
            self.submit("classify", [dict(path="订单/口语/日常练习.md", reason="聊天", refs=[ref])])
        self.assertFalse((self.root / "Memory").exists())

    def test_map_revision_invalidates_batch_approval(self):
        self.prepare()
        old = self.approved()
        self.propose_map()
        with self.assertRaises(KeyError):
            self.apply(old)
        self.approve_map()
        self.assertNotIn("topics", self.run_cli("show"))
        self.assertFalse(self.note.exists())

    def test_project_index_is_published_only_after_apply(self):
        self.prepare()
        plan = self.approved()
        self.assertFalse((self.root / "Memory").exists())
        self.apply(plan)
        self.assertIn("[[Memory/订单/库存扣减/_index|库存扣减]]", self.run_cli("index", "订单")["text"])
        self.assertEqual(self.scan(), [])
        self.assertEqual(len(self.run_cli("search")), 1)
        self.assertEqual(self.run_cli("stock")["population"], 1)

    def test_manual_map_change_requires_reconfirmation(self):
        self.prepare()
        self.apply(self.approved())
        index = self.root / "Memory/订单/_index.md"
        index.write_text(index.read_text() + "用户备注")
        with self.assertRaisesRegex(ValueError, "reconfirm"):
            self.scan()
        self.approve_map()
        self.msg("调整限额")
        self.prepare()
        self.apply(self.approved())
        self.assertTrue(index.read_text().endswith("用户备注"))
