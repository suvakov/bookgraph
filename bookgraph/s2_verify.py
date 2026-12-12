"""S2: verify that every quote really occurs in the cited paragraph (code only, no LLM).

Statuses: exact (substring after normalisation), fuzzy (partial_ratio >= 90 in cited paragraph),
stitched (pieces in order with a dialogue tag left out),
relocated (found in another paragraph of the same chunk; para corrected), unverified.
Also flags references to unknown character ids.

Output: data/work/<slug>/s2_evidence.jsonl + s2_report.json
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from rapidfuzz import fuzz

from .bookdata import BookData
from .config import Book

FUZZY_MIN = 90

_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "`": "'", "—": "-", "–": "-",
                         "_": "", " ": " "})


def normalize(s: str) -> str:
    s = s.translate(_QUOTES).replace("--", "-").lower()
    s = re.sub(r"\s+", " ", s)
    return s.strip(" \"'.,;:!?-")


def match(quote: str, para: str) -> tuple[str, float]:
    q, p = normalize(quote), normalize(para)
    if not q:
        return "unverified", 0.0
    if q in p:
        return "exact", 100.0
    if len(q) < 12:
        return "unverified", 0.0
    score = fuzz.partial_ratio(q, p)
    if score >= FUZZY_MIN:
        return "fuzzy", float(score)
    if stitched(q, p):
        return "stitched", float(score)
    return "unverified", float(score)


def stitched(q: str, p: str) -> bool:
    """Quote = pieces of the paragraph in order with small gaps left out, typically a dialogue
    tag: “Would you tell me,” said Alice, “why ...” -> "Would you tell me, why ..."."""
    pieces = [x.strip(" \"',;:-") for x in re.split(r"[,;:\"]|\s-\s?|-\s", q)]
    pieces = [x for x in pieces if x]
    if len(pieces) < 2 or sum(len(x) for x in pieces) < 15:
        return False
    pos = 0
    for x in pieces:
        i = p.find(x, pos)
        if i == -1 or (pos and i - pos > 60):  # gap too large: not just a dialogue tag
            return False
        pos = i + len(x)
    return True


_PID = re.compile(r"^p?(\d+)$")


def normalize_pid(pid: str) -> str:
    """'p0052' / '52' / 'p00052' -> 'p00052'."""
    m = _PID.match(pid.strip().lower())
    return f"p{int(m.group(1)):05d}" if m else pid


def verify_item(item: dict, chunk_pids: list[str], bd: BookData) -> dict:
    cited = normalize_pid(item.get("para", ""))
    if cited in bd.by_id:
        status, score = match(item["quote"], bd.by_id[cited]["text"])
        if status != "unverified":
            return {"status": status, "score": score, "para": cited, "cited_in_chunk": cited in chunk_pids}
    best = ("unverified", 0.0, cited)
    for pid in chunk_pids:
        if pid == cited:
            continue
        status, score = match(item["quote"], bd.by_id[pid]["text"])
        if status != "unverified" and score > best[1]:
            best = ("relocated", score, pid)
    return {"status": best[0], "score": best[1], "para": best[2], "cited_in_chunk": cited in chunk_pids}


def run_s2(book: Book, in_name: str = "s1_extract.jsonl", out_prefix: str = "s2") -> dict:
    bd = BookData(book)
    cast = json.loads((book.work_dir / "s0_cast.json").read_text(encoding="utf-8"))
    ids = {c["id"] for c in cast["characters"]}
    records = [json.loads(l) for l in (book.work_dir / in_name).read_text(encoding="utf-8").splitlines()]

    def ref_ok(r: str) -> bool:
        return r in ids or r.startswith("NEW:")

    items, stats = [], defaultdict(Counter)
    bad_refs = Counter()
    presence_bad = 0
    for rec in records:
        res = rec["result"]
        for p in res["present"]:
            presence_bad += sum(1 for pid in p["paras"] if pid not in rec["pids"])
            if not ref_ok(p["char"]):
                bad_refs[p["char"]] += 1
        for typ, key in (("interaction", "interactions"), ("fact", "facts"), ("physical", "physical")):
            for it in res[key]:
                v = verify_item(it, rec["pids"], bd)
                refs = [it["a"], it["b"]] if typ != "physical" else [it["char"]]
                for r in refs:
                    if not ref_ok(r):
                        bad_refs[r] += 1
                row = {"type": typ, "chunk": rec["chunk"], "ch": rec["ch"], "model": rec["model"], **it,
                       "cited_para": it["para"], **v, "refs_ok": all(ref_ok(r) for r in refs)}
                items.append(row)
                stats[typ][v["status"]] += 1
                stats["all"][v["status"]] += 1

    out = book.work_dir / f"{out_prefix}_evidence.jsonl"
    with open(out, "w", encoding="utf-8") as fh:
        for row in items:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def rate(c: Counter) -> float:
        n = sum(c.values())
        return round((c["exact"] + c["fuzzy"] + c["stitched"] + c["relocated"]) / n, 4) if n else 0.0

    report = {
        "book": book.slug, "chunks": len(records),
        "items": {k: dict(v) for k, v in stats.items()},
        "verified_rate": {k: rate(v) for k, v in stats.items()},
        "exact_or_fuzzy_in_cited_para": round(
            (stats["all"]["exact"] + stats["all"]["fuzzy"] + stats["all"]["stitched"])
            / max(1, sum(stats["all"].values())), 4),
        "bad_refs": dict(bad_refs.most_common(20)),
        "presence_paras_outside_chunk": presence_bad,
        "cost": round(sum((r["usage"] or {}).get("cost") or 0 for r in records), 5),
    }
    (book.work_dir / f"{out_prefix}_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
