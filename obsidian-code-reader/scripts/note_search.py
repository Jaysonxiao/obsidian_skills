"""Local term expansion, field ranking and one-hop Obsidian link search."""
from collections import defaultdict
import os
from pathlib import Path
import re
import unicodedata
from zlib import crc32

import local_cache


# Keep distinct business operations (e.g. cancellation vs refund) separate.
DEFAULT_GROUPS = [
    ["取消订单", "订单取消", "撤销订单", "订单撤销", "撤单", "cancel order",
     "order cancellation", "cancelorder"],
    ["创建订单", "订单创建", "下单", "place order", "create order", "createorder"],
    ["订单", "order", "orders"],
    ["取消", "撤销", "cancel", "cancellation"],
    ["支付", "付款", "payment", "pay"],
    ["退款", "退费", "refund"],
    ["库存", "存货", "inventory", "stock"],
    ["预占库存", "库存预占", "库存预留", "预留库存", "stock reservation"],
    ["接口", "api"],
    ["数据库", "database", "db"],
    ["身份认证", "身份验证", "authentication"],
    ["授权", "authorization"],
    ["消息队列", "message queue", "mq"],
    ["限流", "rate limiting", "rate limit"],
    ["重试", "retry"],
    ["幂等", "idempotency", "idempotent"],
    ["状态机", "state machine", "statemachine"],
    ["组件", "component", "components"],
    ["路由", "router", "route", "routes"],
    ["状态管理", "store", "state management"],
    ["页面", "page", "pages"],
    ["表单", "form", "forms"],
    ["权限", "permission", "permissions"],
    ["拦截器", "interceptor", "interceptors"],
    ["中间件", "middleware"],
    ["代理", "proxy"],
    ["环境变量", "environment variable", "env"],
]
WIKI = re.compile(r"\[\[([^\[\]\n]+)\]\]")
FRONTMATTER = re.compile(r"\A\ufeff?---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", re.S)
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.+)$", re.M)
PROPERTY = re.compile(r"^(title|alias(?:es)?|tags?):[ \t]*(.*(?:\n[ \t]*-[ \t]+.*)*)", re.M | re.I)
CHINESE = re.compile(r"[\u3400-\u9fff]+")
FULL_MATCH = 60


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def vocabulary(custom):
    if not isinstance(custom, list):
        raise ValueError("synonyms must be a list of term groups")
    groups = {}
    for group in DEFAULT_GROUPS + custom:
        if not isinstance(group, list) or not all(isinstance(t, str) and t.strip() for t in group):
            raise ValueError("synonyms groups must contain non-empty strings")
        terms = {normalize(" ".join(t.split())) for t in group}
        if len(terms) < 2:
            raise ValueError("synonyms groups need at least two distinct terms")
        # Extend an existing group when a project supplies another name for it.
        merged = terms.union(*(groups.get(t, ()) for t in terms))
        for term in merged:
            groups[term] = merged
    return groups


def compile_query(query, custom):
    groups = vocabulary(custom)
    words = normalize(query).split()
    phrase = " ".join(words)
    forms = {phrase}
    if CHINESE.search(phrase):
        forms.add("".join(words))
        # Longest known concept first, e.g. 订单取消状态机 -> 订单取消 + 状态机.
        terms = sorted((t for t in groups if CHINESE.fullmatch(t)), key=len, reverse=True)
        split = re.compile("(" + "|".join(terms) + ")")
        words = [part for word in words for part in split.split(word) if part]

    def alternatives(originals):
        terms = originals.union(*(groups.get(t, ()) for t in originals))
        result = []
        for term in sorted(terms):
            # Match API beside Chinese text but avoid 'api' in 'rapid'.
            left = r"(?<![a-z0-9])" if term[0].isascii() and term[0].isalnum() else ""
            right = r"(?![a-z0-9])" if term[-1].isascii() and term[-1].isalnum() else ""
            result.append((term, re.compile(left + re.escape(term) + right), term in originals))
        return result

    parts = [alternatives({w}) for w in dict.fromkeys(words)] if len(words) > 1 else []
    return [alternatives(forms), *parts]


def rank(patterns, headings, body):
    """Give each concept its best field match, regardless of repetition count."""
    scores, matched = [], []
    for variants in patterns:
        best = 0
        for term, pattern, literal in variants:
            weight = 12 if pattern.search(headings) else 7 if pattern.search(body) else 0
            if weight:
                matched.append(term)
                best = max(best, weight if literal else weight - 3)
        scores.append(best)
    whole, *parts = scores
    coverage = sum(parts) // len(parts) if parts else 0
    if whole or (parts and all(parts)):
        score = FULL_MATCH + 2 * whole + coverage
    else:
        score = max(1, 3 * coverage) if matched else 0
    return score, list(dict.fromkeys(matched))


def snippets(text, matched):
    """Centre excerpts on hits, even if the first paragraph is very long."""
    results = []
    paragraphs = re.split(r"\n[ \t]*\n", text) if matched else ()
    for paragraph in paragraphs:
        paragraph = paragraph.strip().replace("\n", " ")
        lower = normalize(paragraph)
        offsets = [lower.find(t) for t in matched if t in lower]
        if offsets:
            start = max(0, min(offsets) - 90)
            results.append(paragraph[start:start + 350])
            if len(results) == 3:
                break
    return results or [text.strip()[:350].replace("\n", " ")]


def property_terms(header):
    """Read simple Obsidian scalars/lists, excluding project-wide boilerplate."""
    project = re.search(r"^project_id:[ \t]*(.+)$", header, re.M)
    ignored = {
        "backend-knowledge", "frontend-knowledge", "fullstack-knowledge",
        project[1].strip(" '\"") if project else "",
    }
    for key, value in PROPERTY.findall(header):
        if key.lower().startswith("tag"):
            for tag in re.findall(r"[\w/-]+", re.sub(r"(?m)^[ \t]*- ", "", value)):
                if tag not in ignored:
                    yield tag
        else:
            yield value


def link_targets(text):
    # Code examples and comments are not evidence of business relationships.
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    fence = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if fence:
            if stripped.startswith(fence):
                fence = None
        elif stripped.startswith(("~~~", "```")):
            fence = stripped[:3]
        else:
            for raw in WIKI.findall(re.sub(r"`[^`]*`", "", line)):
                target = raw.replace(r"\|", "|").split("|")[0].split("#")[0].strip()
                if target:
                    yield normalize(target).removesuffix(".md")


def project_prefix(root, vault=None):
    """Return the normalized Vault-relative prefix for this project's notes."""
    if vault is not None:
        base = Path(vault).resolve()
        if root.is_relative_to(base):
            return normalize(root.relative_to(base).as_posix()) + "/"
    for ancestor in root.parents:
        if (ancestor / ".obsidian").is_dir():
            return normalize(root.relative_to(ancestor).as_posix()) + "/"
    return "backend-knowledge/projects/" + normalize(root.name) + "/"


def managed_root_prefixes(prefix):
    roots = {
        "backend-knowledge/projects/",
        "frontend-knowledge/projects/",
        "fullstack-knowledge/projects/",
    }
    stripped = prefix.rstrip("/")
    if "/" in stripped:
        roots.add(stripped.rsplit("/", 1)[0] + "/")
    return roots


def relationships(paths, links, prefix):
    """Resolve only known project paths. Never open a file named by a link."""
    names = defaultdict(list)
    for path in paths:
        name = normalize(path).removesuffix(".md")
        names[local_cache.key(prefix + name)].append(path)
        names[local_cache.key(name)].append(path)
        if "/" in name:
            names[local_cache.key(name.rsplit("/", 1)[1])].append(path)
    graph = defaultdict(dict)
    for source, targets in links.items():
        for target in targets:
            candidates = names.get(target, ())
            if len(candidates) == 1 and candidates[0] != source:
                dest = candidates[0]
                graph[source][dest] = "outgoing"
                graph[dest].setdefault(source, "backlink")
    return graph


def pairs(text):
    # A collision only adds candidates. Exact ranking always uses current Markdown.
    return {crc32(text[i:i+2].encode()) % 8192 for i in range(len(text) - 1)}


def signature(text):
    bits = bytearray(1024)
    for bit in pairs(text):
        bits[bit // 8] |= 1 << (bit % 8)
    return bits.hex()


def candidate(record, stamp, terms):
    if not isinstance(record, dict) or record.get("stamp") != stamp:
        return True
    try:
        bits = bytes.fromhex(record["pairs"])
        return any(all(bits[b // 8] & (1 << (b % 8)) for b in group) for group in terms)
    except (ValueError, KeyError, IndexError, TypeError):
        return True


def parse(file):
    text = file.read_text(encoding="utf-8")
    metadata = FRONTMATTER.match(text)
    body = text[metadata.end():] if metadata else text
    visible = WIKI.sub(lambda m: m[1].partition("|")[2], body)
    fields = [file.stem, *HEADING.findall(visible)]
    if metadata:
        fields.extend(property_terms(metadata.group(1)))
    return text, body, normalize("\n".join(fields)), normalize(visible)


def inventory(folder):
    """Check metadata without opening every note or following directory links."""
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                yield from inventory(entry.path)
            elif entry.name.endswith(".md") and entry.is_file(follow_symlinks=False):
                info = entry.stat(follow_symlinks=False)
                if info.st_size <= 500000:
                    yield Path(entry.path), info


def search(root, query, custom, limit, direct_only, cache=None, vault=None):
    root = root.resolve()
    patterns = compile_query(query, custom)
    terms = [pairs(t) for group in patterns for t, _, _ in group]
    previous = local_cache.load(cache)
    index, notes, links = {}, {}, {}
    prefix = project_prefix(root, vault)
    managed_roots = managed_root_prefixes(prefix)
    for file, info in inventory(root):
        stamp = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
        path = file.relative_to(root).as_posix()
        key = local_cache.key(path)
        record = previous.get(key)
        note = {"path": path, "score": 0, "matched_terms": []}
        if candidate(record, stamp, terms):
            if file.resolve() != file:
                continue
            text, body, headings, visible = parse(file)
            score, matched = rank(patterns, headings, visible)
            note.update(score=score, matched_terms=matched, snippets=snippets(body, matched))
            if not record or record.get("stamp") != stamp:
                targets = {local_cache.key(t) for t in link_targets(text)
                           if t.startswith(prefix) or not any(t.startswith(r) for r in managed_roots)}
                record = {"stamp": stamp, "links": sorted(targets),
                          "pairs": signature(headings + "\n" + visible) if cache else ""}
        index[key] = record
        links[path] = record["links"]
        notes[path] = note

    if index != previous:
        local_cache.save(cache, index)

    def ordered(hits):
        return sorted(hits, key=lambda h: (-h["score"], h["path"]))

    if not direct_only:
        graph = relationships(notes, links, prefix)
        seeds = ordered(n for n in notes.values() if n["score"] >= FULL_MATCH)[:3]
        for seed in seeds:
            for path, direction in graph[seed["path"]].items():
                note = notes[path]
                if note["score"] >= FULL_MATCH or "related_via" in note:
                    continue
                # Strong direct hits first, then neighbours, then partial hits.
                note["score"] = 36 + (seed["score"] - FULL_MATCH) // 3 + note["score"] // 4
                note["related_via"] = {"path": seed["path"], "direction": direction}
    hits = ordered(n for n in notes.values() if n["score"])[:max(1, min(limit, 25))]
    for hit in hits:
        if "snippets" not in hit:
            file = root / hit["path"]
            if file.resolve() != file or not file.is_file() or file.stat().st_size > 500000:
                raise ValueError("related note changed during search")
            hit["snippets"] = snippets(parse(file)[1], [])
    return hits
