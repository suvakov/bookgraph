"""Evaluation: compare systems against hand-checked gold sets.

Systems (whatever exists for a book):
  chargraph-0 / chargraph-9   chargraph's published Peter Pan JSONs (zero-shot / after 9 refine rounds)
  zeroshot-0 / zeroshot-1     the same method re-run with a current model (bookgraph.baseline)
  pipeline-draft              S4 graph + S5 synthesis (before the whole-book review)
  pipeline                    final export (S4 + S5 + S6 review + revised S5)

Metrics
  characters   precision / recall after alias matching; duplicates (two predicted entries for one gold
               character) count as false positives; `optional` gold names are ignored.
  relations    recall over gold pairs (all, tier 1); precision@K over the K strongest predicted pairs
               (K = number of gold relations), exact against gold and "judged" (non-gold pairs checked by an
               LLM judge for a real, direct relationship in the book).
  types        lenient type accuracy on recalled gold pairs (any overlap with the gold types);
               wrong family claims = predicted parent/sibling/spouse types the gold does not have.
  evidence     (pipeline only) a judge reads the cited paragraph and says if it supports the evidence claim.
Output: eval/report.md + eval/results.json
"""
from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

from .bookdata import BookData
from .config import ROOT, Book
from .llm import LLMClient

EVAL = ROOT / "eval"
FAMILY = {"parent_child", "siblings", "spouses"}

# Free-text relation descriptors (chargraph, zero-shot) -> S5 relation types.
DESCRIPTOR_RULES = [
    (r"mother|father|son\b|daughter|parent|child|mum|mama|papa", "parent_child"),
    (r"brother|sister|sibling|twin", "siblings"),
    (r"husband|wife|spouse|married|marriage", "spouses"),
    (r"fianc|engaged|betrothed", "engaged"),
    (r"love|lover|romant|sweetheart|crush|admir|kiss|flirt", "romantic"),
    (r"grand|uncle|aunt|cousin|nephew|niece|relative|family|kin", "family_other"),
    (r"friend|companion|playmate|comrade", "friends"),
    (r"ally|allies|alliance|protect|rescue|help", "allies"),
    (r"rival|jealous|compet", "rivals"),
    (r"enem|foe|nemesis|hostil|antagon|adversar|kill|murder|captor|captive|fight|hate|threat|victim|prisoner"
     r"|conflict|dislike|execut|abuse|accus|attack|quarrel|persecut|oppress", "enemies"),
    (r"argu|disput|bicker|insult", "rivals"),
    (r"order|obey|command|summon|court\b|trial|judge|herald", "leader_follower"),
    (r"nursing|nurses|cares? for|caring|adopt", "parent_child"),
    (r"servant|master|maid|nurse|employ|serv|butler|footman|herald|bo'?sun|cook|pet owner", "master_servant"),
    (r"leader|captain|chief|follower|crew|member|subject|command|king|queen|princess|band|tribe|led", "leader_follower"),
    (r"mentor|teacher|pupil|student|guide|advis|tutor", "mentor_student"),
    (r"\bpet\b|owner|dog of|cat of", "owner_pet"),
    (r"acquaint|neighbou?r|visitor|guest|host|meet|encounter|conversation|stranger|witness|acquainted", "acquaintances"),
]


def descriptor_types(descs: list[str]) -> set[str]:
    out = set()
    for d in descs:
        for pat, t in DESCRIPTOR_RULES:
            if re.search(rf"\b(?:{pat})", d.lower()):
                out.add(t)
    return out or {"other"}


FACT_TYPES = {"parent_of": "parent_child", "grandparent_of": "family_other", "sibling_of": "siblings",
              "spouse_of": "spouses", "engaged_to": "engaged", "romantic": "romantic", "relative_of": "family_other",
              "friend_of": "friends", "enemy_of": "enemies", "leader_of": "leader_follower",
              "member_of": "leader_follower", "serves": "master_servant", "pet_of": "owner_pet",
              "mentor_of": "mentor_student", "lives_with": "other", "other": "other"}


def norm(s: str) -> str:
    s = s.lower().replace("’", "'").strip()
    s = re.sub(r"^the\s+", "", s)
    s = re.sub(r"[^\w' -]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- loading systems


def load_gold(slug: str) -> dict | None:
    p = EVAL / "gold" / f"{slug}.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None


def sys_chargraph(path: Path) -> dict:
    d = json.loads(path.read_text(encoding="utf-8"))
    chars = [{"id": str(int(c["id"])), "name": c["common_name"], "names": [c["common_name"], *c.get("names", [])]}
             for c in d["characters"]]
    rels = [{"a": str(int(r["id1"])), "b": str(int(r["id2"])), "types": descriptor_types(r["relation"]),
             "weight": r["weight"]} for r in d["relations"]]
    return {"characters": chars, "relations": rels}


def sys_pipeline_draft(book: Book, d: Path | None = None) -> dict:
    d = d or book.base_dir
    g = json.loads((d / "s4_graph.json").read_text(encoding="utf-8"))
    syn = json.loads((d / "s5_synthesis.json").read_text(encoding="utf-8"))
    chars = [{"id": c["id"], "name": c["name"], "names": [c["name"], *c["aliases"]]} for c in g["characters"]]
    rels = []
    for r in g["relations"]:
        s = syn["relations"].get(f"{r['a']}-{r['b']}")
        types = set(s["types"]) if s else {FACT_TYPES.get(f.split(":")[0], "other") for f in r["facts"]}
        rels.append({"a": r["a"], "b": r["b"], "types": types, "weight": r["weight"]})
    return {"characters": chars, "relations": rels}


def sys_pipeline(slug: str, export_dir: Path | None = None) -> dict | None:
    p = (export_dir or ROOT / "web" / "public" / "data") / slug / "graph.json"
    if not p.exists():
        return None
    g = json.loads(p.read_text(encoding="utf-8"))
    chars = [{"id": c["id"], "name": c["name"], "names": [c["name"], *c["aliases"]]} for c in g["characters"]]
    rels = []
    for r in g["relations"]:
        types = set(r["types"]) or {FACT_TYPES.get(f.split(" ")[1], "other") for f in r["facts"]}
        # review-added relations have weight 0: rank them just below the weakest extracted relation
        rels.append({"a": r["a"], "b": r["b"], "types": types or set(), "weight": r["weight"] or 1e-3})
    return {"characters": chars, "relations": rels, "bundle": g}


def systems_for(book: Book) -> dict[str, dict]:
    out = {}
    if book.slug == "peter-pan":
        for i in (0, 9):
            p = EVAL / "baselines" / "chargraph" / f"peter_{i}.json"
            if p.exists():
                out[f"chargraph-{i}"] = sys_chargraph(p)
    for i in (0, 1):
        p = book.work_dir / "baseline" / f"zeroshot_{i}.json"
        if p.exists():
            out[f"zeroshot-{i}"] = sys_chargraph(p)
    if (book.base_dir / "s5_synthesis.json").exists():
        out["pipeline-draft"] = sys_pipeline_draft(book)
    if (p := sys_pipeline(book.slug)) is not None:
        out["pipeline"] = p
    for run, d in book.run_dirs().items():  # same pipeline, other models: config/runs/<run>.yaml
        if (d / "s5_synthesis.json").exists() and (d / "s4_graph.json").exists():
            out[f"pipeline-draft@{run}"] = sys_pipeline_draft(book, d)
        if (p := sys_pipeline(book.slug, d / "export")) is not None:
            out[f"pipeline@{run}"] = p
    return out


# ---------------------------------------------------------------- matching


class GoldIndex:
    def __init__(self, gold: dict):
        self.names = [c["name"] for c in gold["characters"]]
        self.exact: dict[str, str] = {}
        self.alias: dict[str, str] = {}
        for c in gold["characters"]:
            self.exact[norm(c["name"])] = c["name"]
            for a in c.get("aliases", []):
                self.alias.setdefault(norm(a), c["name"])
        self.optional = {norm(n) for n in gold.get("optional", [])}
        self.groups = {c["name"] for c in gold["characters"] if c.get("group")}

    def resolve(self, names: list[str]) -> str | None:
        """gold name, "__optional__", or None (false positive)."""
        ns = [norm(n) for n in names if n]
        for n in ns[:1]:
            if n in self.exact:
                return self.exact[n]
            if n in self.alias:
                return self.alias[n]
        for n in ns:
            if n in self.exact:
                return self.exact[n]
        for n in ns:
            if n in self.alias:
                return self.alias[n]
        if any(n in self.optional for n in ns):
            return "__optional__"
        return None

    def ref(self, name: str) -> str:
        """Resolve a name used inside the gold relations (canonical, alias or optional)."""
        n = norm(name)
        if n in self.exact:
            return self.exact[n]
        if n in self.alias:
            return self.alias[n]
        if n in self.optional:
            return f"__opt__{n}"
        raise ValueError(f"gold relation uses unknown name {name!r}")


def evaluate_system(gold: dict, gi: GoldIndex, sysd: dict, judge_cache: dict, book: Book) -> dict:
    # --- characters
    mapping, used, tp, fp, dup, fp_names = {}, set(), 0, 0, 0, []
    for c in sysd["characters"]:
        g = gi.resolve(c["names"])
        mapping[c["id"]] = g
        if g == "__optional__":
            continue
        if g is None:
            fp += 1
            fp_names.append(c["name"])
        elif g in used:
            dup += 1
            fp_names.append(f"{c['name']} (duplicate of {g})")
        else:
            used.add(g)
            tp += 1
    n_gold = len(gi.names)
    ind = [n for n in gi.names if n not in gi.groups]
    char = {"predicted": len(sysd["characters"]), "precision": tp / max(1, tp + fp + dup), "recall": tp / n_gold,
            "recall_individuals": sum(1 for n in ind if n in used) / max(1, len(ind)),
            "optional": sum(1 for v in mapping.values() if v == "__optional__"),
            "duplicates": dup, "false_positives": fp_names, "missed": sorted(set(gi.names) - used)}

    # --- relations
    def ends(x) -> set[str]:
        return {gi.ref(n) for n in (x if isinstance(x, list) else [x])}

    gold_rels = []
    for r in gold["relations"]:
        A, B = ends(r["a"]), ends(r["b"])
        gold_rels.append({**r, "pairs": {frozenset((x, y)) for x in A for y in B if x != y}})
    gold_pairs = set().union(*(r["pairs"] for r in gold_rels))
    cname = {c["id"]: c["name"] for c in sysd["characters"]}
    pred: dict[frozenset, dict] = {}
    for r in sysd["relations"]:
        a, b = mapping.get(r["a"]), mapping.get(r["b"])
        if not a or not b or a == b:
            key = None
        else:
            key = frozenset((a, b))
        k = key or frozenset((f"?{r['a']}", f"?{r['b']}"))
        if k not in pred or r["weight"] > pred[k]["weight"]:
            pred[k] = {**r, "key": key, "pa": a or cname.get(r["a"], r["a"]), "pb": b or cname.get(r["b"], r["b"])}
    pred_pairs = {k for k, v in pred.items() if v["key"]}

    found, type_ok, type_n, missed = [], 0, 0, []
    for r in gold_rels:
        hit = next((p for p in r["pairs"] if p in pred_pairs), None)
        if hit:
            found.append(r)
            pt = pred[hit]["types"] - {"other"} if pred[hit]["types"] - {"other"} else pred[hit]["types"]
            if pt:
                type_n += 1
                type_ok += bool(pt & set(r["types"]))
        else:
            missed.append(f"{r['a']} – {r['b']}")
    tier1 = [r for r in gold_rels if r.get("tier") == 1]
    ind_rels = [{**r, "pairs": {p for p in r["pairs"] if not p & gi.groups}} for r in gold_rels]
    ind_rels = [r for r in ind_rels if r["pairs"]]
    ind_found = sum(1 for r in ind_rels if r["pairs"] & pred_pairs)
    rel = {"predicted": len(sysd["relations"]), "recall": len(found) / len(gold_rels),
           "recall_individuals": ind_found / max(1, len(ind_rels)), "n_individual_relations": len(ind_rels),
           "recall_tier1": sum(1 for r in found if r.get("tier") == 1) / max(1, len(tier1)),
           "type_accuracy": type_ok / max(1, type_n), "missed": missed}

    # wrong family claims: predicted family type on a pair whose gold types lack it (or not in gold at all)
    gold_types = {}
    for r in gold_rels:
        for p in r["pairs"]:
            gold_types.setdefault(p, set()).update(r["types"])
    wrong_fam, fam_claims = [], 0
    for k, v in pred.items():
        fam = v["types"] & FAMILY
        if not fam or not v["key"]:
            continue
        fam_claims += 1
        if not fam <= gold_types.get(k, set()):
            wrong_fam.append(f"{v['pa']} – {v['pb']}: {', '.join(sorted(fam))}")
    rel["family_claims"] = fam_claims
    rel["wrong_family"] = wrong_fam

    # precision@K (strongest K predicted pairs; pairs touching optional characters are skipped)
    K = len(gold_rels)
    ranked = sorted(pred.values(), key=lambda v: -v["weight"])
    top = [v for v in ranked if "__optional__" not in (v["pa"], v["pb"])][:K]
    exact = [v for v in top if v["key"] in gold_pairs]
    rest = [v for v in top if v["key"] not in gold_pairs]
    verdicts = judge_pairs(book, [v for v in rest if v["key"]], judge_cache)
    judged_ok = len(exact) + sum(1 for v in rest if v["key"] and verdicts.get(v["key"]))
    rel["precision_at_k"] = len(exact) / max(1, len(top))
    rel["precision_judged"] = judged_ok / max(1, len(top))
    rel["k"] = len(top)
    rel["judged_wrong"] = [f"{v['pa']} – {v['pb']}" + ("" if v["key"] else " (character not in gold)")
                           for v in rest if not (v["key"] and verdicts.get(v["key"]))]
    return {"characters": char, "relations": rel}


# ---------------------------------------------------------------- LLM judge


class PairVerdict(BaseModel):
    pair: int
    verdict: Literal["yes", "no"]


class PairVerdicts(BaseModel):
    verdicts: list[PairVerdict]


def judge_pairs(book: Book, items: list[dict], cache: dict) -> dict[frozenset, bool]:
    todo = [v for v in items if v["key"] not in cache]
    if todo:
        lines = "\n".join(f"{i}. {v['pa']} — {v['pb']}" for i, v in enumerate(todo))
        msg = (f"Book: {book.title} by {book.author}.\nFor each numbered pair of characters, answer yes if the two "
               f"have a real, direct relationship or interaction in this book (they meet, talk, act on each other, "
               f"or are family/members of the same household or group), otherwise no.\n\n{lines}\n\nReturn JSON.")
        res = LLMClient("s6_judge").complete([{"role": "user", "content": msg}], schema=PairVerdicts)
        for x in res.parsed.verdicts:
            if 0 <= x.pair < len(todo):
                cache[todo[x.pair]["key"]] = x.verdict == "yes"
    return {v["key"]: cache.get(v["key"], False) for v in items}


class EvVerdict(BaseModel):
    item: int
    verdict: Literal["supported", "partly", "unsupported"]
    reason: str


class EvVerdicts(BaseModel):
    verdicts: list[EvVerdict]


def evidence_precision(book: Book, bundle: dict, n: int = 50, seed: int = 7) -> dict:
    bd = BookData(book)
    names = {c["id"]: c["name"] for c in bundle["characters"]}
    # Sample from all extracted items (stable across S5/S6 re-runs), then skip the ones shown as disputed.
    pool = sorted((e for e in bundle["evidence"] if e["type"] in ("interaction", "fact")), key=lambda e: e["id"])
    sample = [e for e in random.Random(seed).sample(pool, min(n, len(pool))) if not e.get("disputed")]
    claims = []
    for i, e in enumerate(sample):
        claim = (f"{names[e['a']]} → {names[e['b']]} ({e['kind']}): {e['description']}" if e["type"] == "interaction"
                 else f"{names[e['src']]} is {e['relation']} {names[e['dst']]}")
        idx = bd.paragraphs.index(bd.by_id[e["para"]])
        ctx = bd.render([p["id"] for p in bd.paragraphs[max(0, idx - 1): idx + 1]], tagged=False)
        claims.append(f"[{i}] CLAIM: {claim}\nQUOTE: \"{e['quote']}\"\nTEXT: {ctx}")
    out = []
    for k in range(0, len(claims), 10):
        msg = (f"Book: {book.title}. Each item has a claim extracted from the text, the quote it cites, and the "
               f"text around it. Judge whether the text supports the claim, including who does what to whom and the "
               f"direction. 'partly' = right characters but the description over-reaches or is slightly off.\n\n"
               + "\n\n".join(claims[k:k + 10]) + "\n\nReturn JSON with one verdict per item.")
        res = LLMClient("s6_judge").complete([{"role": "user", "content": msg}], schema=EvVerdicts)
        out += [v.model_dump() | {"item": v.item} for v in res.parsed.verdicts]
    by = {v["item"]: v for v in out}
    verdicts = [by.get(i, {"verdict": "unsupported", "reason": "no verdict"}) for i in range(len(sample))]
    s = sum(v["verdict"] == "supported" for v in verdicts)
    p = sum(v["verdict"] == "partly" for v in verdicts)
    return {"n": len(sample), "supported": s, "partly": p, "unsupported": len(sample) - s - p,
            "precision": s / max(1, len(sample)), "precision_lenient": (s + p) / max(1, len(sample)),
            "examples_unsupported": [{"id": sample[i]["id"], "claim": claims[i].split("\n")[0], "reason": v["reason"]}
                                     for i, v in enumerate(verdicts) if v["verdict"] == "unsupported"][:8],
            "items": [{"id": sample[i]["id"], "verdict": v["verdict"], "reason": v["reason"],
                       "claim": claims[i].split("\n")[0].split("CLAIM: ", 1)[-1], "quote": sample[i]["quote"]}
                      for i, v in enumerate(verdicts)]}


# ---------------------------------------------------------------- report


def run_eval(books: list[Book]) -> dict:
    results = {}
    for book in books:
        gold = load_gold(book.slug)
        if not gold:
            continue
        gi = GoldIndex(gold)
        judge_cache: dict = {}
        res = {"gold": {"characters": len(gi.names), "relations": len(gold["relations"]),
                        "tier1": sum(1 for r in gold["relations"] if r.get("tier") == 1)}, "systems": {}}
        systems = systems_for(book)
        for name, sysd in systems.items():
            res["systems"][name] = evaluate_system(gold, gi, sysd, judge_cache, book)
        res["evidence"] = {name: evidence_precision(book, sysd["bundle"]) for name, sysd in systems.items()
                           if name == "pipeline" or name.startswith("pipeline@")}
        res["quote_verification"] = {}
        for name, d in [("pipeline", book.base_dir)] + [(f"pipeline@{r}", d) for r, d in book.run_dirs().items()]:
            if (s2 := d / "s2_report.json").exists():
                res["quote_verification"][name] = json.loads(s2.read_text(encoding="utf-8")).get("verified_rate", {}).get("all")
        results[book.slug] = res
    (EVAL / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False, default=list), encoding="utf-8")
    (EVAL / "report.md").write_text(render_report(results), encoding="utf-8")
    return results


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def render_report(results: dict) -> str:
    out = ["# Evaluation", "",
           "Gold sets: `eval/gold/<slug>.yaml` (drafted from knowledge of the books, to be corrected by hand). "
           "Relation precision@K uses the K strongest predicted pairs (K = gold size); \"judged\" also accepts "
           "non-gold pairs that an LLM judge (Claude Haiku) confirms as a real relationship. Type accuracy is "
           "lenient (any overlap with the gold types).", ""]
    for slug, r in results.items():
        g = r["gold"]
        out += [f"## {slug}", "", f"Gold: {g['characters']} characters, {g['relations']} relations ({g['tier1']} tier 1).", "",
                "| system | chars P | chars R | chars R (individuals) | dup | rel recall | rel recall (individuals) | tier-1 recall | P@K | P@K judged | type acc | wrong family |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for name, s in r["systems"].items():
            c, rl = s["characters"], s["relations"]
            out.append(f"| {name} | {pct(c['precision'])} | {pct(c['recall'])} | {pct(c['recall_individuals'])} | {c['duplicates']} | "
                       f"{pct(rl['recall'])} | {pct(rl['recall_individuals'])} | "
                       f"{pct(rl['recall_tier1'])} | {pct(rl['precision_at_k'])} | {pct(rl['precision_judged'])} | "
                       f"{pct(rl['type_accuracy'])} | {len(rl['wrong_family'])}/{rl['family_claims']} |")
        out.append("")
        if r.get("evidence"):
            out += ["**Evidence** (sampled items judged against the cited text; S2 = share of quotes found verbatim "
                    "or approximately in the book)", "",
                    "| system | sampled | supported | supported or partly | S2 quotes verified |", "|---|---|---|---|---|"]
            for name, e in r["evidence"].items():
                qv = r.get("quote_verification", {}).get(name)
                out.append(f"| {name} | {e['n']} | {pct(e['precision'])} | {pct(e['precision_lenient'])} | "
                           f"{pct(qv) if qv is not None else '-'} |")
            out.append("")
        out += ["<details><summary>Details per system</summary>", ""]
        for name, s in r["systems"].items():
            c, rl = s["characters"], s["relations"]
            out += [f"**{name}**", "",
                    f"- missed characters: {', '.join(c['missed']) or '-'}",
                    f"- false-positive characters: {', '.join(c['false_positives'][:25]) or '-'}",
                    f"- missed relations: {', '.join(rl['missed']) or '-'}",
                    f"- wrong family claims: {', '.join(rl['wrong_family']) or '-'}",
                    f"- top-K pairs judged wrong: {', '.join(rl['judged_wrong']) or '-'}", ""]
        for name, e in (r.get("evidence") or {}).items():
            out += [f"**Unsupported evidence examples ({name})**", ""]
            out += [f"- {x['id']}: {x['claim']} — {x['reason']}" for x in e["examples_unsupported"]] or ["- none"]
            out.append("")
        out += ["</details>", ""]
    return "\n".join(out)
