"""S5: relationship and character synthesis with evidence citations.

For each relation with enough evidence: types (controlled list), label, cited summary, per-direction
attitude, turning points, and facts the model considers wrong in context ("disputed").
For each notable character: role, cited summary, traits, appearance.
Citations are validated: ids not in the prompt's evidence are removed and counted.

Output: data/work/<slug>/s5_synthesis.json
"""
from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel

from .config import Book
from .llm import LLMClient, LLMError
from .s0_cast import load_prompt

REL_TYPES = Literal["parent_child", "siblings", "spouses", "engaged", "romantic", "family_other", "friends",
                    "allies", "rivals", "enemies", "master_servant", "leader_follower", "mentor_student",
                    "owner_pet", "acquaintances", "other"]
MAX_EVIDENCE = 45
CITE = re.compile(r"\[(e\d{5}(?:\s*,\s*e\d{5})*)\]")


class TurningPoint(BaseModel):
    ch: int
    change: str
    evidence: list[str]


class Disputed(BaseModel):
    evidence: str
    reason: str


class RelationSynthesis(BaseModel):
    types: list[REL_TYPES]
    label: str
    summary: str
    a_to_b: str
    b_to_a: str
    arc: list[TurningPoint]
    disputed: list[Disputed]
    confidence: float


class Trait(BaseModel):
    trait: str
    evidence: list[str]


class CharacterSynthesis(BaseModel):
    role: str
    summary: str
    traits: list[Trait]
    appearance: str
    confidence: float


def family_guard(types: list[str], facts: list[dict], disputed: set[str]) -> tuple[list[str], list[str]]:
    """Keep parent_child only when an undisputed parent_of fact backs it, and never together with siblings.

    `facts` are the pair's fact evidence items. Returns (types, notes on what was dropped). The real parent pairs in
    the gold sets all carry several undisputed parent facts; make-believe and caretaker roles do not.
    """
    if "parent_child" not in types:
        return types, []
    parent = [e for e in facts if e.get("rel_type") == "parent_of" and e["id"] not in disputed]
    reason = None
    if not parent:
        reason = "no undisputed parent fact in the text"
    elif "siblings" in types:
        reason = "the pair are siblings"
    if reason is None:
        return types, []
    kept = [t for t in types if t != "parent_child"] or ["other"]
    return kept, [f"dropped parent_child: {reason}"]


def sample_evidence(evs: list[dict], k: int = MAX_EVIDENCE) -> list[dict]:
    """All facts + interactions sampled evenly across the story (keeps chronology)."""
    facts = [e for e in evs if e["type"] == "fact"][:10]
    rest = [e for e in evs if e["type"] != "fact"]
    room = k - len(facts)
    if len(rest) > room:
        step = len(rest) / room
        rest = [rest[int(i * step)] for i in range(room)]
    return sorted(facts + rest, key=lambda e: e["para"])


def render_evidence(e: dict, names: dict[str, str]) -> str:
    if e["type"] == "interaction":
        sb = "" if e["s_ba"] is None else f"/{e['s_ba']:+.1f}"
        return (f"[{e['id']}] ch{e['ch']} {e['kind']} {names[e['a']]} -> {names[e['b']]} "
                f"(sentiment {e['s_ab']:+.1f}{sb}): {e['description']} | \"{e['quote']}\"")
    if e["type"] == "fact":
        return f"[{e['id']}] ch{e['ch']} FACT: {names[e['src']]} is {e['relation']} {names[e['dst']]} | \"{e['quote']}\""
    return f"[{e['id']}] ch{e['ch']} APPEARANCE{' (temporary)' if e['temporary'] else ''}: " \
           f"{e['trait']} | \"{e['quote']}\""


def clean_citations(obj, allowed: set[str], bad: list[str]):
    """Drop cited ids not in `allowed` (recursively over strings and id lists)."""
    if isinstance(obj, str):
        if re.fullmatch(r"e\d{5}", obj):
            if obj not in allowed:
                bad.append(obj)
                return None
            return obj

        def fix(m):
            ids = [i.strip() for i in m.group(1).split(",")]
            ok = [i for i in ids if i in allowed]
            bad.extend(i for i in ids if i not in allowed)
            return f"[{', '.join(ok)}]" if ok else ""
        return CITE.sub(fix, obj)
    if isinstance(obj, list):
        return [x for x in (clean_citations(v, allowed, bad) for v in obj) if x is not None]
    if isinstance(obj, dict):
        return {k: clean_citations(v, allowed, bad) for k, v in obj.items()}
    return obj


def review_notes(book: Book) -> dict[str, str]:
    """S6 corrections per relation key, as prompt text (empty if S6 has not run)."""
    p = book.work_dir / "s6_refined.json"
    if not p.exists():
        return {}
    d = json.loads(p.read_text(encoding="utf-8"))
    names = {c["id"]: c["name"] for c in d["cast"]}
    notes = {}
    for key, r in d["relations"].items():
        if not r.get("patches") or r.get("source") == "s6":
            continue
        lines = [f"- {p['reason']} (\"{p['quote']}\")" for p in r["patches"]]
        notes[key] = ("WHOLE-BOOK REVIEW. A reviewer read the entire book and proposed these corrections. They are "
                      "usually right and take precedence over evidence that is mistaken in context (e.g. make-believe "
                      "roles taken literally), which belongs in `disputed`. But the reviewer can miss a passage: if an "
                      "evidence quote plainly states the opposite of a correction in the narrator's own words (e.g. "
                      "the text says \"her child\" where the reviewer says it never does), trust the text, keep "
                      "that evidence undisputed and keep the type it supports. Corrected label: "
                      f"\"{r['label']}\"; types: "
                      f"{', '.join(r['types']) or '-'}; sentiment {r['sentiment']}.\n" + "\n".join(lines))
    return notes


def run_s5_revise(book: Book, workers: int = 4) -> dict:
    """Re-synthesize only the relations S6 corrected -> s5_revised.json (export prefers these)."""
    notes = review_notes(book)
    return run_s5(book, workers=workers, out_name="s5_revised.json", notes=notes, only=set(notes),
                  characters=False)


def run_s5(book: Book, min_episodes: int = 2, max_characters: int = 25, workers: int = 4,
           graph_name: str = "s4_graph.json", out_name: str = "s5_synthesis.json",
           notes: dict[str, str] | None = None, only: set[str] | None = None, characters: bool = True) -> dict:
    d = book.work_dir
    g = json.loads((d / graph_name).read_text(encoding="utf-8"))
    names = {c["id"]: c["name"] for c in g["characters"]}
    chars = {c["id"]: c for c in g["characters"]}
    ev = {e["id"]: e for e in g["evidence"]}
    client = LLMClient("s5_synthesize")
    lock = threading.Lock()
    rel_out, char_out, errors, bad_cites = {}, {}, [], []

    def rel_job(r: dict) -> None:
        a, b = chars[r["a"]], chars[r["b"]]
        evs = sample_evidence([ev[i] for i in r["evidence"]])
        allowed = {e["id"] for e in evs}
        user = (f"BOOK: {g['book']['title']} by {g['book']['author']}\n\n"
                f"A = {a['name']}: {a['description']}\nB = {b['name']}: {b['description']}\n\n"
                f"Statistics: {r['episodes']} interaction episodes, chapters {r['first_ch']}-{r['last_ch']} "
                f"of {g['stats']['chapters']}.\n\nEVIDENCE:\n" + "\n".join(render_evidence(e, names) for e in evs))
        if notes and f"{r['a']}-{r['b']}" in notes:
            user += "\n\n" + notes[f"{r['a']}-{r['b']}"]
        try:
            res = client.complete([{"role": "system", "content": load_prompt("s5_relation")},
                                   {"role": "user", "content": user}], schema=RelationSynthesis)
        except LLMError as e:
            errors.append((f"{r['a']}-{r['b']}", str(e)[:200]))
            return
        bad: list[str] = []
        out = clean_citations(res.parsed.model_dump(), allowed, bad)
        facts = [ev[i] for i in r["evidence"] if ev[i]["type"] == "fact"]
        out["types"], dropped = family_guard(out["types"], facts, {x["evidence"] for x in out["disputed"]})
        if dropped:
            out["type_checks"] = dropped
        with lock:
            bad_cites.extend(bad)
            rel_out[f"{r['a']}-{r['b']}"] = {**out, "model": res.model, "n_evidence": len(evs),
                                            "invalid_citations": len(bad)}

    rels = [r for r in g["relations"] if r["episodes"] >= min_episodes
            or (r["episodes"] >= 1 and r["facts"])]
    if only is not None:
        rels = [r for r in g["relations"] if f"{r['a']}-{r['b']}" in only]
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(rel_job, rels))

    def char_job(c: dict) -> None:
        cid = c["id"]
        mine = [e for e in g["evidence"] if cid in (e.get("a"), e.get("b"), e.get("char"))]
        phys = [e for e in mine if e["type"] == "physical"][:12]
        evs = sample_evidence([e for e in mine if e["type"] != "physical"], MAX_EVIDENCE - len(phys))
        evs = sorted(evs + phys, key=lambda e: e["para"])
        allowed = {e["id"] for e in evs}
        rel_lines = []
        for r in g["relations"]:
            key = f"{r['a']}-{r['b']}"
            if cid in (r["a"], r["b"]) and key in rel_out:
                other = names[r["b"] if r["a"] == cid else r["a"]]
                rel_lines.append(f"- with {other}: {rel_out[key]['label']}")
        user = (f"BOOK: {g['book']['title']} by {g['book']['author']}\n\nCHARACTER: {c['name']} "
                f"(also: {', '.join(c['aliases'][:6]) or '-'}): {c['description']}\n\nRELATIONSHIPS:\n"
                + ("\n".join(rel_lines[:15]) or "-") + "\n\nEVIDENCE:\n"
                + "\n".join(render_evidence(e, names) for e in evs))
        try:
            res = client.complete([{"role": "system", "content": load_prompt("s5_character")},
                                   {"role": "user", "content": user}], schema=CharacterSynthesis)
        except LLMError as e:
            errors.append((cid, str(e)[:200]))
            return
        bad: list[str] = []
        out = clean_citations(res.parsed.model_dump(), allowed, bad)
        with lock:
            bad_cites.extend(bad)
            char_out[cid] = {**out, "model": res.model, "invalid_citations": len(bad)}

    notable = [c for c in g["characters"] if c["main"] or c["presence"] >= 5 or c["degree"] >= 3][:max_characters]
    if not characters:
        notable = []
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(char_job, notable))

    data = {"relations": rel_out, "characters": char_out, "errors": errors,
            "invalid_citations": len(bad_cites)}
    (d / out_name).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return data
