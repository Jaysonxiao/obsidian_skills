"""Reproducible independent-review packets. No model calls or network."""
import random
from sessions import check, digest
from notes import canonical, BEGIN, END


def samples(batch, risks, claims):
    rng = random.Random(batch["seed"])
    ids = sorted(set(claims) - risks)
    selected = sorted(risks) + rng.sample(ids, min(20, len(ids)))
    used = {ref.split(".")[0] for claim in claims.values() for ref in claim["refs"]}
    refs = {r["id"].split(".")[0] for r in batch["rows"]}
    groups = [sorted(used & refs), sorted(refs - used)]
    sampled = [x for group in groups for x in rng.sample(group, min(5, len(group)))]
    rest = sorted(refs - set(sampled))
    sampled.extend(rng.sample(rest, min(10-len(sampled), len(rest))))
    return selected, sampled


def packet(batch):
    selected, sessions = batch["sample"]
    refs = {ref for k in selected for ref in batch["claims"][k]["refs"]}
    rows = batch["rows"]
    indexes = set()
    for i, row in enumerate(rows):
        if row["id"] in refs:
            indexes.update(j for j in range(max(0, i-2), min(len(rows), i+3))
                           if rows[j]["id"].split(".")[0] == row["id"].split(".")[0])
        if row["id"].split(".")[0] in sessions:
            indexes.add(i)
    return {"batch": batch["id"], "writer": batch["writer"],
            "sessions": sessions, "events": [rows[i] for i in sorted(indexes)],
            "partial": any(s["remaining"] or s["errors"] for s in batch["stats"].values()),
            "scope": "Selected excerpts only. Request additional evidence for later changes."}


def compare(batch, report):
    check(report["batch"] == batch["id"], "wrong review batch")
    reviewer = report["reviewer"].strip().casefold()
    check(reviewer and reviewer != batch["writer"].strip().casefold(), "independent model required")
    check(report["findings"].strip(), "record independent evidence assessment first")
    batch["blind"] = report
    selected, sessions = batch["sample"]
    names = {batch["claims"][k]["path"] for k in selected}
    topics = [t for t in batch["topics"] if t["path"] in names or any(
        r.split(".")[0] in sessions for r in t["refs"])]
    prior = {n: pair[0].split(BEGIN)[1].split(END)[0] for n, pair in batch["changes"].items()
             if n in names and pair[0]}
    return {"batch": batch["id"], "claims": {k: batch["claims"][k] for k in selected},
            "sessions": sessions, "topics": topics, "prior": prior}


def verdict(batch, report):
    check(report["batch"] == batch["id"] and
          report["reviewer"] == batch["blind"]["reviewer"], "review mismatch")
    expected = set(batch["sample"][0] + batch["sample"][1])
    check(expected and set(report["results"]) == expected, "incomplete sample")
    known = {row["id"] for row in batch["rows"]}
    for key, result in report["results"].items():
        refs = set(result["refs"])
        check(refs and refs <= known and result["reason"].strip(), "missing review evidence")
        if key in batch["claims"]:
            check(refs.intersection(batch["claims"][key]["refs"]), "wrong claim evidence")
        else:
            check(any(r.startswith(key+".") for r in refs), "wrong session evidence")
        check(result["accuracy"] == "supported" and result["freshness"] in ("current", "historical")
              and result["complete"] is True, "unresolved review finding: " + key)
        if key in batch["claims"] and batch["claims"][key]["state"] == "active":
            check(result["freshness"] == "current", "stale active claim")
    return digest(canonical(report))


def stock(root, seed):
    """Draw a read-only sample of published active lines; never send it anywhere."""
    from notes import inventory, read, parse, ACTIVE
    pool = []
    for item in inventory(root):
        name = item["path"]
        text = read(root, name)
        if not text or text.count(BEGIN) != 1 or text.count(END) != 1:
            continue
        for entry in parse(text):
            if entry["section"] in ACTIVE:
                pool.append(dict(path=name, claim=entry["text"], section=entry["section"],
                                 source=entry["source"], version=digest(text)))
    return dict(seed=seed, population=len(pool),
                sample=random.Random(seed).sample(pool, min(len(pool), 10)))
