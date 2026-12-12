"""S4: aggregate verified evidence into a graph (code only, no LLM).

- applies the S3 ref map, drops unverified / unresolved / self-referencing items
- evidence gets stable ids (e00001...), sorted by paragraph
- pair weight from *episodes* (distinct chunk x kind), so it doesn't depend on how finely
  a model splits a conversation into entries
- per-direction sentiment and per-chapter trajectories
- facts normalised to a controlled, directed relation vocabulary
- character importance from presence, mentions and weighted degree

Output: data/work/<slug>/s4_graph.json
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from statistics import mean

from .bookdata import BookData
from .config import Book

KIND_WEIGHT = {"action": 3.0, "dialogue": 2.0, "letter": 1.5, "thought": 1.0, "mention": 0.5}

# (regex on the relation phrase, canonical type, reversed?) — "a <phrase> b"
# reversed=True means the canonical direction is b -> a (e.g. "a is the daughter of b" => b parent_of a)
RELATION_RULES: list[tuple[str, str, bool]] = [
    (r"\bgrand(mother|father|parent)s?\b", "grandparent_of", False),
    (r"\bgrand(son|daughter|child|children)s?\b", "grandparent_of", True),
    (r"\b(descendant|great-grand)", "relative_of", False),
    (r"\b(mother|father|parent|mamma|papa|mama)s?\b", "parent_of", False),
    (r"\b(son|daughter|child|children|baby)s?\b", "parent_of", True),
    (r"\b(brother|sister|sibling|twin)s?\b", "sibling_of", False),
    (r"\b(wife|wives|husband|married|spouse)s?\b", "spouse_of", False),
    (r"\b(engaged|betrothed|fianc)", "engaged_to", False),
    (r"\b(in love|lovers?|sweethearts?|beloved|courting|admirers?|romantic)\b", "romantic", False),
    (r"\b(uncle|aunt|cousin|nephew|niece|kinsman|kinswoman|relative|related)s?\b", "relative_of", False),
    (r"\b(friend|companion|comrade|ally|allies|playmate|fairy)s?\b", "friend_of", False),
    (r"\b(enem(y|ies)|foes?|rivals?|nemesis|adversar(y|ies)|mutilator|murderer|killer)\b", "enemy_of", False),
    (r"\b(captain|leader|chief|king|queen|commander|head|ruler)s? of\b", "leader_of", False),
    (r"\b(crew|band|followers?|subjects?|members?|one of|part of|soldiers?|henchm[ae]n|braves?|"
     r"warriors?|princess of|prince of|pirates?)\b", "member_of", False),
    (r"\b(servants?|maids?|nurses?|footm[ae]n|butlers?|valets?|bo.?sun|employees?|cooks?|"
     r"housemaids?|governess|secretary|clerks?)\b", "serves", False),
    (r"\b(employer|mistress of|master of)\b", "serves", True),
    (r"\b(pet|dog|cat)s?\b", "pet_of", False),
    (r"\bowners?\b", "pet_of", True),
    (r"\b(mentor|teacher|tutor|guardian|protector|rescuer|savio(u)?r)s?\b", "mentor_of", False),
    (r"\b(pupils?|students?|wards?|protege)\b", "mentor_of", True),
    (r"\b(lives with|lodger|neighbou?r|housemate)s?\b", "lives_with", False),
]
SYMMETRIC = {"sibling_of", "spouse_of", "engaged_to", "romantic", "relative_of", "friend_of", "enemy_of",
             "lives_with"}


def normalize_relation(phrase: str) -> tuple[str, bool]:
    p = phrase.lower()
    for pat, typ, rev in RELATION_RULES:
        if re.search(pat, p):
            return typ, rev
    return "other", False


def run_s4(book: Book) -> dict:
    d = book.work_dir
    bd = BookData(book)
    s3 = json.loads((d / "s3_characters.json").read_text(encoding="utf-8"))
    chars = {c["id"]: c for c in s3["characters"]}
    ref_map = s3["ref_map"]

    def resolve(r: str) -> str | None:
        if r in chars:
            return r
        return ref_map.get(r if r.startswith("NEW:") else f"NEW:{r}")

    raw = [json.loads(l) for l in (d / "s2_evidence.jsonl").read_text(encoding="utf-8").splitlines()]
    raw = [e for e in raw if e["status"] != "unverified"]
    raw.sort(key=lambda e: (e["para"], e["type"]))

    evidence, dropped = [], Counter()
    for e in raw:
        fields = ("char",) if e["type"] == "physical" else ("a", "b")
        mapped = {f: resolve(e[f]) for f in fields}
        if any(v is None for v in mapped.values()):
            dropped["unresolved"] += 1
            continue
        if e["type"] != "physical" and mapped["a"] == mapped["b"]:
            dropped["self"] += 1
            continue
        ev = {"id": f"e{len(evidence) + 1:05d}", "type": e["type"], "ch": bd.by_id[e["para"]]["ch"],
              "para": e["para"], "chunk": e["chunk"], "quote": e["quote"], "status": e["status"], **mapped}
        if e["type"] == "interaction":
            ev.update(kind=e["kind"], description=e["description"],
                      s_ab=e["sentiment_a_to_b"], s_ba=e["sentiment_b_to_a"])
        elif e["type"] == "fact":
            typ, rev = normalize_relation(e["relation"])
            # src/dst keep the text's orientation ("src <relation> dst");
            # a/b are the canonical direction of rel_type (a parent_of b)
            ev.update(src=ev["a"], dst=ev["b"], relation=e["relation"], rel_type=typ, rel_reversed=rev)
            if rev:
                ev["a"], ev["b"] = ev["b"], ev["a"]
        else:
            ev.update(trait=e["trait"], temporary=e.get("temporary", False))
        evidence.append(ev)

    # presence (paragraph-level) from S1
    presence: dict[str, set[str]] = defaultdict(set)
    for line in (d / "s1_extract.jsonl").read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        for p in rec["result"]["present"]:
            cid = resolve(p["char"])
            if cid:
                presence[cid].update(pid for pid in p["paras"] if pid in rec["pids"])

    n_ch = len(bd.chapters)
    # ---- relations
    pairs: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for ev in evidence:
        if ev["type"] in ("interaction", "fact"):
            pairs[tuple(sorted((ev["a"], ev["b"])))].append(ev)

    relations = []
    for (x, y), evs in pairs.items():
        inter = [e for e in evs if e["type"] == "interaction"]
        facts = [e for e in evs if e["type"] == "fact"]
        episodes = {(e["chunk"], e["kind"]) for e in inter}
        raw_w = sum(KIND_WEIGHT[k] for _, k in episodes) + 1.0 * len({e["rel_type"] for e in facts})

        def directed(src: str, dst: str) -> list[float]:
            out = [e["s_ab"] for e in inter if e["a"] == src and e["b"] == dst]
            out += [e["s_ba"] for e in inter if e["a"] == dst and e["b"] == src and e["s_ba"] is not None]
            return out

        sxy, syx = directed(x, y), directed(y, x)
        by_ch: dict[int, list[dict]] = defaultdict(list)
        for e in inter:
            by_ch[e["ch"]].append(e)
        timeline = []
        for ch in sorted(by_ch):
            es = by_ch[ch]
            vals = [e["s_ab"] for e in es] + [e["s_ba"] for e in es if e["s_ba"] is not None]
            timeline.append({"ch": ch, "n": len(es), "sentiment": round(mean(vals), 3)})
        fact_types = Counter()
        for f in facts:
            key = f["rel_type"] if f["rel_type"] in SYMMETRIC else f"{f['rel_type']}:{f['a']}"
            fact_types[key] += 1
        relations.append({
            "a": x, "b": y, "entries": len(inter), "episodes": len(episodes),
            "kinds": dict(Counter(e["kind"] for e in inter)),
            "raw_weight": round(raw_w, 3),
            "sentiment_ab": round(mean(sxy), 3) if sxy else None,
            "sentiment_ba": round(mean(syx), 3) if syx else None,
            "sentiment": round(mean(sxy + syx), 3) if sxy or syx else None,
            "facts": dict(fact_types), "first_ch": min(e["ch"] for e in evs), "last_ch": max(e["ch"] for e in evs),
            "timeline": timeline, "evidence": [e["id"] for e in evs],
        })
    max_w = max((math.log1p(r["raw_weight"]) for r in relations), default=1.0)
    for r in relations:
        r["weight"] = round(math.log1p(r["raw_weight"]) / max_w, 4)
    relations.sort(key=lambda r: -r["weight"])

    # ---- characters
    wdeg = Counter()
    deg = Counter()
    for r in relations:
        for c in (r["a"], r["b"]):
            wdeg[c] += r["weight"]
            deg[c] += 1
    ch_presence = {cid: Counter(bd.by_id[p]["ch"] for p in ps) for cid, ps in presence.items()}
    max_p = max((len(v) for v in presence.values()), default=1)
    max_wd = max(wdeg.values(), default=1)
    max_m = max((c["mentions"] for c in chars.values()), default=1) or 1
    out_chars = []
    for cid, c in chars.items():
        if cid not in presence and cid not in deg:
            continue  # never present nor connected
        score = 0.5 * len(presence.get(cid, ())) / max_p + 0.3 * wdeg[cid] / max_wd + 0.2 * c["mentions"] / max_m
        out_chars.append({
            **{k: c[k] for k in ("id", "name", "aliases", "epithets", "kind", "gender", "description")},
            "importance_s0": c["importance"], "mentions": c["mentions"],
            "presence": len(presence.get(cid, ())), "degree": deg[cid], "weighted_degree": round(wdeg[cid], 3),
            "importance": round(score, 4),
            "chapters": {str(k): v for k, v in sorted(ch_presence.get(cid, Counter()).items())},
            "first_ch": min(ch_presence[cid]) if ch_presence.get(cid) else None,
            "physical": [e["id"] for e in evidence if e["type"] == "physical" and e["char"] == cid],
        })
    out_chars.sort(key=lambda c: -c["importance"])
    # main characters: top by importance, at least the S0 "major" ones that are present
    cutoff = sorted((c["importance"] for c in out_chars), reverse=True)[min(7, len(out_chars) - 1)]
    for c in out_chars:
        c["main"] = c["importance"] >= cutoff or c["importance_s0"] == "major"

    graph = {
        "book": {k: bd.info[k] for k in ("id", "slug", "title", "author", "kind", "source", "n_chapters")},
        "chapters": [{"idx": c["idx"], "label": bd.chapter_label(c["idx"]), "p_first": c["p_first"],
                      "p_last": c["p_last"]} for c in bd.chapters],
        "characters": out_chars, "relations": relations, "evidence": evidence,
        "stats": {"evidence": len(evidence), "dropped": dict(dropped), "relations": len(relations),
                  "characters": len(out_chars), "chapters": n_ch},
    }
    (d / "s4_graph.json").write_text(json.dumps(graph, indent=1, ensure_ascii=False), encoding="utf-8")
    return graph
