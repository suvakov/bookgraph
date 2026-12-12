"""S3: entity resolution.

Maps every character reference produced by S1 that is not a cast id ("NEW:Panther",
"NEW:Alice's sister", a bare "Ada") to: an existing cast id, a new character, or nothing.
Clear cases are decided by string rules; the rest by one batched LLM call with evidence.

Output: data/work/<slug>/s3_characters.json  {characters: [...], ref_map: {ref: id|null}, decisions}
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Literal, Optional

from pydantic import BaseModel

from .bookdata import BookData
from .config import Book
from .llm import LLMClient
from .s0_cast import load_prompt

ARTICLES = re.compile(r"^(?:the|a|an|my|our|his|her|their|poor|old|little)\s+", re.I)


def norm_name(s: str) -> str:
    s = s.replace("’", "'").strip()
    s = re.sub(r"^NEW:\s*", "", s)
    while True:
        t = ARTICLES.sub("", s)
        if t == s:
            break
        s = t
    return re.sub(r"\s+", " ", s).strip(" .,'\"").lower()


class Decision(BaseModel):
    ref: str
    decision: Literal["same", "new", "not_character"]
    same_as: Optional[str]
    name: Optional[str]
    kind: Optional[Literal["person", "animal", "creature", "group", "other"]]
    gender: Optional[Literal["male", "female", "unknown", "mixed"]]
    description: Optional[str]
    reason: str


class Decisions(BaseModel):
    decisions: list[Decision]


def collect_refs(book: Book, cast_ids: set[str]) -> dict[str, dict]:
    """All non-cast refs from S1 with their evidence (descriptions, quotes, paragraphs)."""
    refs: dict[str, dict] = defaultdict(lambda: {"n": 0, "descriptions": set(), "kinds": set(),
                                                 "quotes": [], "paras": set()})
    s1 = [json.loads(l) for l in (book.work_dir / "s1_extract.jsonl").read_text(encoding="utf-8").splitlines()]
    for rec in s1:
        res = rec["result"]
        for n in res["new_characters"]:
            r = refs[canon_ref(n["ref"])]
            r["descriptions"].add(n["description"])
            r["kinds"].add(n["kind"])
            if n["name"]:
                r["descriptions"].add(f"called: {n['name']}")
        for p in res["present"]:
            if p["char"] not in cast_ids:
                r = refs[canon_ref(p["char"])]
                r["n"] += 1
                r["paras"].update(p["paras"][:3])
        for key, fields in (("interactions", ("a", "b")), ("facts", ("a", "b")), ("physical", ("char",))):
            for it in res[key]:
                for f in fields:
                    if it[f] not in cast_ids:
                        r = refs[canon_ref(it[f])]
                        r["n"] += 1
                        if len(r["quotes"]) < 4:
                            r["quotes"].append(f"[{it['para']}] {it['quote']}")
    for r in refs.values():
        r["descriptions"] = sorted(r["descriptions"])
        r["kinds"] = sorted(r["kinds"])
        r["paras"] = sorted(r["paras"])
    return dict(refs)


def canon_ref(ref: str) -> str:
    return ref if ref.startswith("NEW:") else f"NEW:{ref}"


def rule_match(ref: str, chars: list[dict]) -> str | None:
    """Unambiguous string match against cast names/aliases/epithets (articles ignored), or a
    one-word reference equal to exactly one word of exactly one cast name."""
    n = norm_name(ref)
    exact = {c["id"] for c in chars for x in [c["name"], *c["aliases"], *c.get("epithets", [])]
             if norm_name(x) == n}
    if len(exact) == 1:
        return exact.pop()
    if exact:
        return None
    if " " not in n and len(n) > 3:
        word_hits = {c["id"] for c in chars for x in [c["name"], *c["aliases"]]
                     if n in norm_name(x).split()}
        if len(word_hits) == 1:
            return word_hits.pop()
    return None


def run_s3(book: Book, force: bool = False) -> dict:
    out_path = book.work_dir / "s3_characters.json"
    cast = json.loads((book.work_dir / "s0_cast.json").read_text(encoding="utf-8"))
    chars = [dict(c, merged_from=[]) for c in cast["characters"]]
    ids = {c["id"] for c in chars}
    refs = collect_refs(book, ids)
    if out_path.exists() and not force:
        saved = json.loads(out_path.read_text(encoding="utf-8"))
        if saved.get("refs") == sorted(refs):  # S1 unchanged: nothing new to resolve
            return saved
    bd = BookData(book)

    ref_map: dict[str, str | None] = {}
    decisions: list[dict] = []
    ask = []
    for ref, info in sorted(refs.items(), key=lambda kv: -kv[1]["n"]):
        hit = rule_match(ref, chars)
        if hit:
            ref_map[ref] = hit
            decisions.append({"ref": ref, "decision": "same", "same_as": hit, "by": "rule"})
        else:
            ask.append((ref, info))

    if ask:
        cast_txt = "\n".join(
            f"{c['id']} | {c['name']} | also: {'; '.join(c['aliases'][:6]) or '-'} | "
            f"epithets: {'; '.join(c.get('epithets', [])[:4]) or '-'} | {c['kind']} | {c['description']}"
            for c in chars)
        client = LLMClient("s3_resolve")
        for i in range(0, len(ask), 15):
            batch = ask[i:i + 15]
            blocks = []
            for ref, info in batch:
                paras = "\n".join(f"  [{p}] {bd.by_id[p]['text'][:400]}" for p in info["paras"][:2] if p in bd.by_id)
                blocks.append(
                    f"REFERENCE {ref}  (used {info['n']}x)\n"
                    f"  extractor notes: {'; '.join(info['descriptions'])[:400] or '-'}\n"
                    f"  quotes: {' | '.join(info['quotes'])[:600] or '-'}\n{paras}")
            user = (f"BOOK: {book.title} by {book.author}\n\nCAST:\n{cast_txt}\n\nREFERENCES:\n\n"
                    + "\n\n".join(blocks))
            res = client.complete([{"role": "system", "content": load_prompt("s3_resolve")},
                                   {"role": "user", "content": user}], schema=Decisions)
            got = {canon_ref(d.ref): d for d in res.parsed.decisions}
            for ref, info in batch:
                d = got.get(ref)
                if d is None:
                    decisions.append({"ref": ref, "decision": "missing", "by": "llm"})
                    ref_map[ref] = None
                    continue
                rec = {**d.model_dump(), "ref": ref, "by": "llm"}
                if d.decision == "same" and d.same_as in ids:
                    ref_map[ref] = d.same_as
                elif d.decision == "new":
                    nid = f"c{len(chars) + 1:03d}"
                    chars.append({
                        "id": nid, "name": d.name or norm_name(ref).title(), "aliases": [], "epithets": [],
                        "kind": d.kind or (info["kinds"][0] if info["kinds"] else "person"),
                        "gender": d.gender or "unknown", "description": d.description or "",
                        "importance": "minor", "mentions": 0, "first_pid": None, "merged_from": [],
                        "source": "s3"})
                    ids.add(nid)
                    ref_map[ref] = nid
                    rec["new_id"] = nid
                else:
                    ref_map[ref] = None
                decisions.append(rec)

    # merge-by-name: two NEW refs that became the same new character are already mapped;
    # record provenance on the target character
    by_id = {c["id"]: c for c in chars}
    for ref, cid in ref_map.items():
        if cid:
            by_id[cid]["merged_from"].append(ref)
    data = {"book": book.slug, "characters": chars, "ref_map": ref_map, "decisions": decisions, "refs": sorted(refs)}
    out_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data
