"""Derived navigation only: no new claims, evidence or independent publication."""
import re
from pathlib import Path

import notes
from sessions import check, digest

START = "<!-- BEGIN FEATURE INDEX -->"
END = "<!-- END FEATURE INDEX -->"
INDEX = "_index.md"


def scene_path(name):
    parts = Path(name).parts
    return len(parts) == 3 and parts[-1].casefold() != INDEX


def category(text):
    match = re.search(r"^scene_type: ([^\n]+)$", text.split(notes.BEGIN)[0], re.M)
    return match[1] if match else "使用场景"


def validate_category(value):
    check(isinstance(value, str) and re.fullmatch(r"[\w\u4e00-\u9fff·-]{1,24}", value),
          "scene_type must be a short label")


def snapshot(root, folder):
    path = notes.target(root, folder + "/" + INDEX).parent
    return {folder + "/" + p.name: notes.read(root, folder + "/" + p.name)
            for p in sorted(path.glob("*.md")) if not p.name.startswith(".")}


def versions(files):
    return {name: digest(text) for name, text in files.items() if text is not None}


def verify(root, expected):
    for folder, version in expected.items():
        check(versions(snapshot(root, folder)) == version,
              "feature contents changed; rebuild index: " + folder)


def render(folder, files, old):
    project, feature = folder.split("/")
    if old is None:
        old = f"# {feature}\n\n{START}\n{END}\n"
    check(old.count(START) == old.count(END) == 1 and old.index(START) < old.index(END),
          "unmanaged or damaged feature index: " + folder)
    sections, cautions, related, features = {}, [], set(), set()
    for name, text in sorted(files.items()):
        if not scene_path(name) or not text or notes.BEGIN not in text:
            continue
        rows = notes.parse(text)
        if not rows:
            continue
        active = [row for row in rows if row["section"] in notes.ACTIVE]
        headings = {row["section"] for row in rows}
        link = f"[[Memory/{name[:-3]}|{Path(name).stem}]]"
        if "存在争议" in headings:
            label = "存在争议"
        elif active:
            label = category(text)
            validate_category(label)
        elif "待验证提议" in headings:
            label = "待验证提议"
        else:
            label = "历史资料"
        line = "- " + link
        if active and label != "存在争议":
            first = next((e for e in active if e["section"] == "当前结论"), active[0])
            summary = first["text"]
            if len(summary) <= 120:
                line += "　" + summary
            for row in active:
                for target in re.findall(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]", row["text"]):
                    parts = target.split("/")
                    if (len(parts) == 4 and parts[:2] == ["Memory", project]
                            and parts[2] != feature and parts[3] == "_index"):
                        features.add(f"- [[{target}|{parts[2]}]]")
                if row["section"] == "注意事项" and row != first:
                    cautions.append(f"- {link}　{row['text']}")
                for target in re.findall(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]", row["source"]):
                    related.add(f"- [[{target}]]")
        sections.setdefault(label, []).append(line)
    count = sum(map(len, sections.values()))
    blocks = [f"{project} · {feature} · {count} 篇场景笔记"]
    if cautions:
        blocks.append("## 重要约束与风险\n\n" + "\n".join(cautions))
    priority = {"首次接入": 0, "正常流程": 1, "日常操作": 1, "使用范围": 1, "操作禁忌": 4,
                "存在争议": 5, "待验证提议": 6, "历史资料": 7}
    for label in sorted(sections, key=lambda x: (priority.get(x, 3), x)):
        blocks.append("## " + label + "\n\n" + "\n".join(sections[label]))
    if features:
        blocks.append("## 关联功能\n\n" + "\n".join(sorted(features)))
    if related:
        blocks.append("## 关联代码知识\n\n" + "\n".join(sorted(related)))
    return old.split(START)[0] + START + "\n\n" + "\n\n".join(blocks) + "\n\n" + END + old.split(END)[1]


def update(root, changes):
    """Overlay drafts on unchanged siblings. Include index in the same atomicity boundary."""
    expected = {}
    folders = {str(Path(name).parent) for name in changes if scene_path(name)}
    for folder in sorted(folders):
        files = snapshot(root, folder)
        expected[folder] = versions(files)
        index = folder + "/" + INDEX
        for name, (before, after) in changes.items():
            if str(Path(name).parent) == folder:
                check(files.get(name) == before, "scene changed while indexing")
                files[name] = after
        old = files.get(index)
        new = render(folder, files, old)
        if new != old:
            changes[index] = [old, new]
    return expected


def after_versions(before, changes):
    result = {folder: dict(files) for folder, files in before.items()}
    for name, (_, new) in changes.items():
        folder = str(Path(name).parent)
        if folder in result:
            if new is None:
                result[folder].pop(name, None)
            else:
                result[folder][name] = digest(new)
    return result
