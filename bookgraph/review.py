"""Human-readable review of S0-S2 output (markdown), for checking extraction quality.

Output: data/work/<slug>/review.md
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from statistics import mean

from .config import Book


def _load(book: Book):
    d = book.work_dir
    cast = json.loads((d / "s0_cast.json").read_text(encoding="utf-8"))
    ev = [json.loads(l) for l in (d / "s2_evidence.jsonl").read_text(encoding="utf-8").splitlines()]
    s1 = [json.loads(l) for l in (d / "s1_extract.jsonl").read_text(encoding="utf-8").splitlines()]
    return cast, ev, s1


def write_review(book: Book) -> str:
    cast, ev, s1 = _load(book)
    names = {c["id"]: c["name"] for c in cast["characters"]}
    nm = lambda r: names.get(r, r)  # noqa: E731
    L = [f"# Review: {book.title}", ""]

    # presence (paragraph count per character)
    pres = Counter()
    for rec in s1:
        for p in rec["result"]["present"]:
            pres[p["char"]] += len(p["paras"])
    L += ["## Cast (S0) with S1 presence", "",
          "| id | name | kind | importance | name mentions | paragraphs present (S1) |", "|---|---|---|---|---:|---:|"]
    for c in cast["characters"]:
        L.append(f"| {c['id']} | {c['name']} | {c['kind']} | {c['importance']} | {c['mentions']} | {pres.get(c['id'], 0)} |")
    never = [c["name"] for c in cast["characters"] if pres.get(c["id"], 0) == 0]
    L += ["", f"Cast members never marked present in S1: {', '.join(never) or 'none'}", ""]

    # new characters proposed in S1
    new = Counter()
    for rec in s1:
        for n in rec["result"]["new_characters"]:
            new[n["ref"]] += 1
    L += ["## NEW characters proposed by S1", ""]
    L += [f"- {r} ×{n}" for r, n in new.most_common()] or ["- none"]
    L.append("")

    # pairs
    inter = [e for e in ev if e["type"] == "interaction" and e["status"] != "unverified"]
    pairs = defaultdict(list)
    for e in inter:
        pairs[tuple(sorted((e["a"], e["b"])))].append(e)
    L += ["## Top pairs (episodes = distinct chunk × kind)", "",
          "| pair | entries | episodes | kinds | mean sentiment a→b | chapters |", "|---|---:|---:|---|---:|---|"]
    ranked = sorted(pairs.items(), key=lambda kv: -len({(e["chunk"], e["kind"]) for e in kv[1]}))
    for (a, b), es in ranked[:30]:
        eps = len({(e["chunk"], e["kind"]) for e in es})
        kinds = Counter(e["kind"] for e in es)
        sent = mean(e["sentiment_a_to_b"] for e in es)
        chs = sorted({e["ch"] for e in es})
        L.append(f"| {nm(a)} – {nm(b)} | {len(es)} | {eps} | "
                 f"{', '.join(f'{k} {v}' for k, v in kinds.most_common())} | {sent:+.2f} | "
                 f"{chs[0]}–{chs[-1]} ({len(chs)}) |")
    L += ["", f"Total pairs: {len(pairs)}, interactions: {len(inter)}", ""]

    # sample evidence for the top 6 pairs
    L += ["## Evidence samples (top pairs, chronological, max 6 each)", ""]
    for (a, b), es in ranked[:6]:
        L += [f"### {nm(a)} – {nm(b)}", ""]
        es = sorted(es, key=lambda e: e["para"])
        step = max(1, len(es) // 6)
        for e in es[::step][:6]:
            sb = e["sentiment_b_to_a"]
            L.append(f"- `{e['para']}` ch{e['ch']} **{e['kind']}** {nm(e['a'])}→{nm(e['b'])} "
                     f"({e['sentiment_a_to_b']:+.1f}/{'—' if sb is None else f'{sb:+.1f}'}): "
                     f"{e['description']}  \n  > {e['quote']}")
        L.append("")

    # facts
    facts = defaultdict(list)
    for e in ev:
        if e["type"] == "fact":
            facts[(e["a"], e["relation"].lower().strip(), e["b"])].append(e)
    L += ["## Facts (deduplicated)", "", "| a | relation | b | n | example quote |", "|---|---|---|---:|---|"]
    for (a, rel, b), es in sorted(facts.items(), key=lambda kv: -len(kv[1])):
        L.append(f"| {nm(a)} | {rel} | {nm(b)} | {len(es)} | {es[0]['quote'][:90]} |")
    L.append("")

    # physical
    phys = defaultdict(list)
    for e in ev:
        if e["type"] == "physical":
            phys[e["char"]].append(e)
    L += ["## Physical descriptions (~ = temporary state)", ""]
    for cid, es in sorted(phys.items(), key=lambda kv: -len(kv[1])):
        L.append(f"- **{nm(cid)}**: " + "; ".join(f"{'~' if e.get('temporary') else ''}{e['trait']} (`{e['para']}`)" for e in es[:8]))
    L.append("")

    unver = [e for e in ev if e["status"] == "unverified"]
    L += ["## Unverified items", ""]
    L += [f"- {e['type']} `{e['cited_para']}`: {e['quote']}" for e in unver] or ["- none"]

    out = "\n".join(L) + "\n"
    (book.work_dir / "review.md").write_text(out, encoding="utf-8")
    return out
