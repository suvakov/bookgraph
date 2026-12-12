"""S6: draft-and-refine, in the spirit of chargraph's iterations, but grounded.

global: a long-context model reads the whole book + the current draft graph and returns
        corrections as *patches* (not a rewritten JSON), each with a paragraph id + quote.
        Patches are checked like S2 quotes; removals are kept only as "doubts", never applied.
chunk:  a second pass per chunk (the model re-reads its own S1 draft). Not part of the pipeline;
        `run_refine_chunks` is kept for tests.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Literal, Optional

from pydantic import BaseModel

from .bookdata import BookData
from .config import Book
from .llm import LLMClient, LLMError
from .s0_cast import load_prompt
from .s1_extract import CastIndex, Fact, Interaction, build_messages
from .s2_verify import match, normalize_pid, verify_item
from .s5_synthesize import REL_TYPES


# ---------------------------------------------------------------- global


OPS = ("add_character", "add_relation", "fix_relation", "merge_characters", "remove_relation")


class Correction(BaseModel):
    op: Literal["add_character", "add_relation", "fix_relation", "merge_characters", "remove_relation"]
    a: Optional[str]
    b: Optional[str]
    name: Optional[str]
    types: list[REL_TYPES]
    label: Optional[str]
    sentiment: Optional[float]
    reason: str
    para: str
    quote: str


class Corrections(BaseModel):
    corrections: list[Correction]


def build_draft(g: dict, syn: dict) -> dict:
    """Compact, editable view of the S4/S5 graph that the refiner sees and patches."""
    names = {c["id"]: c["name"] for c in g["characters"]}
    key = lambda r: f"{r['a']}-{r['b']}"
    disputed = {x["evidence"] for v in syn["relations"].values() for x in v["disputed"]}
    ev = {e["id"]: e for e in g["evidence"]}
    fact_ev = {key(r): [ev[i] for i in r["evidence"] if ev[i]["type"] == "fact"] for r in g["relations"]}
    cast = [{"id": c["id"], "name": c["name"], "aliases": c["aliases"][:5], "description": c["description"]}
            for c in g["characters"]]
    rels = {}
    for r in g["relations"]:
        s = syn["relations"].get(key(r))
        facts = sorted({f"{names[e['a']]} {e['rel_type']} {names[e['b']]}" for e in fact_ev.get(key(r), [])
                        if e["id"] not in disputed})
        rels[key(r)] = {"a": r["a"], "b": r["b"], "label": s["label"] if s else None,
                                     "types": s["types"] if s else [], "facts": facts,
                                     "sentiment": r["sentiment"], "weight": r["weight"], "source": "draft"}
    return {"cast": cast, "relations": rels, "merges": [], "doubts": []}


def draft_text(draft: dict) -> str:
    names = {c["id"]: c["name"] for c in draft["cast"]}
    lines = ["CAST (id | name | aliases | description):"]
    for c in draft["cast"]:
        lines.append(f"{c['id']} | {c['name']} | {', '.join(c['aliases']) or '-'} | {c['description']}")
    lines.append("\nRELATIONSHIPS (pair | label | types | stated facts | sentiment -1..1 | weight 0..1):")
    for r in draft["relations"].values():
        sent = "-" if r["sentiment"] is None else f"{r['sentiment']:+.2f}"
        lines.append(f"{r['a']} {names[r['a']]} — {r['b']} {names[r['b']]} | {r['label'] or '-'} | "
                     f"{','.join(r['types']) or '-'} | {'; '.join(r['facts']) or '-'} | {sent} | {r['weight']:.2f}")
    return "\n".join(lines)


def apply_corrections(draft: dict, corr: list[dict]) -> dict:
    """Apply verified corrections. Removals are only recorded as doubts (they proved unreliable)."""
    d = json.loads(json.dumps(draft))
    ids = {c["id"] for c in d["cast"]}
    for c in corr:
        if c["status"] == "unverified" or not c["refs_ok"]:
            continue
        ev = {"para": c["para"], "quote": c["quote"], "reason": c["reason"]}
        if c["op"] == "add_character" and c["name"]:
            nid = f"n{len(ids) + 1:03d}"
            ids.add(nid)
            d["cast"].append({"id": nid, "name": c["name"], "aliases": [], "description": c["reason"],
                              "source": "s6", "evidence": ev})
        elif c["op"] in ("add_relation", "fix_relation") and c["a"] and c["b"] and c["a"] != c["b"]:
            key = f"{c['b']}-{c['a']}" if f"{c['b']}-{c['a']}" in d["relations"] else f"{c['a']}-{c['b']}"
            r = d["relations"].setdefault(key, {"a": c["a"], "b": c["b"], "label": None, "types": [], "facts": [],
                                                "sentiment": None, "weight": 0.0, "source": "s6"})
            new = {"label": c["label"] or r["label"], "types": c["types"] or r["types"],
                   "sentiment": c["sentiment"] if c["sentiment"] is not None else r["sentiment"]}
            same = (new["label"] == r["label"] and set(new["types"]) == set(r["types"])
                    and new["sentiment"] == r["sentiment"])
            if same and r["source"] != "s6":
                c["noop"] = True
                continue
            r.update(new)
            r["facts"] = []  # the corrected label/types supersede the stated facts
            r.setdefault("patches", []).append({"op": c["op"], **ev})
        elif c["op"] == "merge_characters":
            d["merges"].append({"a": c["a"], "b": c["b"], **ev})
        elif c["op"] == "remove_relation":
            d["doubts"].append({"a": c["a"], "b": c["b"], **ev})
    return d


def verify_corrections(corrections: list[Correction], bd: BookData, ids: set[str]) -> list[dict]:
    out = []
    for c in corrections:
        pid = normalize_pid(c.para)
        status, _ = match(c.quote, bd.by_id[pid]["text"]) if pid in bd.by_id else ("unverified", 0)
        if status == "unverified":  # the quote may be right but the paragraph id off
            for p in bd.paragraphs:
                if match(c.quote, p["text"])[0] != "unverified":
                    status, pid = "relocated", p["id"]
                    break
        refs_ok = c.op == "add_character" or (all(x in ids for x in (c.a, c.b) if x) and bool(c.a))
        out.append({**c.model_dump(), "para": pid, "status": status, "refs_ok": refs_ok})
    return out


def run_s6(book: Book, rounds: int = 2, models: list[str] | None = None) -> dict:
    """Pipeline stage: refined draft -> s6_refined.json (+ per-round log in s6_refine_log.json)."""
    rep = run_refine_global(book, models=models, rounds=rounds, out_name="s6_refine_log.json")
    (book.work_dir / "s6_refined.json").write_text(json.dumps(rep["draft"], indent=1, ensure_ascii=False),
                                                   encoding="utf-8")
    return rep


def run_refine_global(book: Book, models: list[str] | None = None, tag: str = "", rounds: int = 2,
                      out_name: str | None = None) -> dict:
    """Up to `rounds` passes: each sees the draft patched by the previous verified corrections."""
    d = book.work_dir
    bd = BookData(book)
    g = json.loads((d / "s4_graph.json").read_text(encoding="utf-8"))
    syn = json.loads((d / "s5_synthesis.json").read_text(encoding="utf-8"))
    text = "\n\n".join(
        (f"\n## {bd.chapter_label(p['ch'])}\n\n" if i == 0 or p["ch"] != bd.paragraphs[i - 1]["ch"] else "")
        + bd.render([p["id"]]) for i, p in enumerate(bd.paragraphs))
    client = LLMClient("s6_refine", models=models)
    draft = build_draft(g, syn)
    report = {"rounds": []}
    for k in range(rounds):
        user = (f"BOOK: {book.title} by {book.author}\n\n=== FULL TEXT ===\n{text}\n=== END ===\n\n"
                f"=== DRAFT ===\n{draft_text(draft)}")
        res = client.complete([{"role": "system", "content": load_prompt("s6_refine_global")},
                               {"role": "user", "content": user}], schema=Corrections)
        ids = {c["id"] for c in draft["cast"]}
        out = verify_corrections(res.parsed.corrections, bd, ids)
        draft = apply_corrections(draft, out)
        report["rounds"].append({
            "model": res.model, "usage": res.usage, "n": len(out),
            "verified": sum(1 for x in out if x["status"] != "unverified" and x["refs_ok"]),
            "noop": sum(1 for x in out if x.get("noop")),
            "by_op": {op: sum(1 for x in out if x["op"] == op) for op in OPS}, "corrections": out})
        if not out:
            break
    report["draft"] = draft
    (d / (out_name or f"s6_refine_global{tag}.json")).write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report


# ---------------------------------------------------------------- chunk


class WrongItem(BaseModel):
    item: Literal["interaction", "fact", "physical"]
    index: int
    reason: str


class ChunkReview(BaseModel):
    missing_interactions: list[Interaction]
    missing_facts: list[Fact]
    wrong: list[WrongItem]


def run_refine_chunks(book: Book, chunk_ids: list[str], workers: int = 6) -> dict:
    d = book.work_dir
    bd = BookData(book)
    idx = CastIndex(json.loads((d / "s0_cast.json").read_text(encoding="utf-8")))
    chunks = bd.chunks()
    pos = {k.id: i for i, k in enumerate(chunks)}
    s1 = {json.loads(l)["chunk"]: json.loads(l) for l in (d / "s1_extract.jsonl").read_text(encoding="utf-8").splitlines()}
    client = LLMClient("s1_extract")  # same model as the draft: self-refinement
    results = {}

    def job(cid: str) -> None:
        i = pos[cid]
        msgs = build_messages(book, bd, idx, chunks, i)
        draft = s1[cid]["result"]
        draft_view = {k: draft[k] for k in ("interactions", "facts", "physical")}
        msgs[0]["content"] = load_prompt("s6_refine_chunk")
        msgs[1]["content"] += "\n\nDRAFT EXTRACTION:\n" + json.dumps(draft_view, ensure_ascii=False, indent=0)
        try:
            res = client.complete(msgs, schema=ChunkReview)
        except LLMError as e:
            results[cid] = {"error": str(e)[:200]}
            return
        r = res.parsed
        add_i = [{**x.model_dump(), **verify_item(x.model_dump(), chunks[i].pids, bd)} for x in r.missing_interactions]
        add_f = [{**x.model_dump(), **verify_item(x.model_dump(), chunks[i].pids, bd)} for x in r.missing_facts]
        wrong = []
        for w in r.wrong:
            lst = draft[{"interaction": "interactions", "fact": "facts", "physical": "physical"}[w.item]]
            wrong.append({**w.model_dump(), "draft_item": lst[w.index] if 0 <= w.index < len(lst) else None})
        results[cid] = {"draft_counts": {k: len(v) for k, v in draft_view.items()},
                        "added_interactions": add_i, "added_facts": add_f, "wrong": wrong,
                        "cost": (res.usage or {}).get("cost")}

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(job, chunk_ids))
    ok = [r for r in results.values() if "error" not in r]
    allx = [x for r in ok for x in r["added_interactions"] + r["added_facts"]]
    report = {
        "chunks": len(chunk_ids),
        "draft_items": sum(sum(r["draft_counts"].values()) for r in ok),
        "added_interactions": sum(len(r["added_interactions"]) for r in ok),
        "added_facts": sum(len(r["added_facts"]) for r in ok),
        "added_verified": sum(1 for x in allx if x["status"] != "unverified"),
        "flagged_wrong": sum(len(r["wrong"]) for r in ok),
        "cost": round(sum(r["cost"] or 0 for r in ok), 5),
        "results": results,
    }
    (d / "s6_refine_chunks.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report
