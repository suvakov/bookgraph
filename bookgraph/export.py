"""Export: merge S4 graph + S5 synthesis + S6 review into the static web app's data files.

web/public/data/index.json              library: one entry per exported book
web/public/data/<slug>/graph.json       characters, relations, evidence (everything the UI needs)
web/public/data/<slug>/ch/<idx>.json    paragraphs of one chapter (loaded lazily by the reader)

Merge rules:
- S6 fixes override the S5 label / types / sentiment; the S5 values are kept under `original`.
- S6 patch quotes become evidence items of type "review" (ids r0001...), so they are browsable.
- S6 removals are not applied; they appear as `doubts` on the relation.
- Facts that S5 marked as disputed stay in the evidence list with `disputed` set (shown struck out).
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from .bookdata import BookData
from .config import ROOT, Book, current_run, load_models
from .s4_aggregate import SYMMETRIC
from .s5_synthesize import family_guard

WEB_DATA = ROOT / "web" / "public" / "data"
_SPECIAL = {"deepseek": "DeepSeek", "vl": "VL", "gpt": "GPT", "glm": "GLM"}


def model_label(spec: str) -> str:
    """'openrouter:deepseek/deepseek-v4.1-flash@baidu/fp8' -> 'DeepSeek V4.1 Flash'."""
    name = spec.split(":", 1)[-1].split("@", 1)[0].split("/")[-1]
    free = name.endswith(":free")
    words = name.removesuffix(":free").split("-")
    out = " ".join(_SPECIAL.get(w, w.upper() if w[:1] == "v" and w[1:2].isdigit() else w.capitalize()) for w in words)
    return out + (" (free)" if free else "")


def _models_used(specs) -> list[dict]:
    """Distinct models with how many calls each made, most used first."""
    counts: dict[str, int] = {}
    for m in specs:
        if m:
            counts[model_label(m)] = counts.get(model_label(m), 0) + 1
    return [{"model": m, "calls": n} for m, n in sorted(counts.items(), key=lambda kv: -kv[1])]


def pipeline_info(book: Book) -> dict:
    """What each stage did for this book, with the models that actually ran and their cost (for the app's
    "How this was made" page)."""
    d = book.work_dir
    cost = lambda u: float((u or {}).get("cost") or 0)  # noqa: E731
    s0 = _load(d / "s0_cast.json") or {}
    s1 = [json.loads(line) for line in (d / "s1_extract.jsonl").read_text(encoding="utf-8").splitlines()
          if line.strip()] if (d / "s1_extract.jsonl").exists() else []
    s2 = _load(d / "s2_report.json") or {}
    s3 = _load(d / "s3_characters.json") or {}
    s5 = _load(d / "s5_synthesis.json") or {}
    s5r = _load(d / "s5_revised.json") or {}
    s6 = _load(d / "s6_refine_log.json") or {}
    items = s2.get("items", {}).get("all", {})
    n_items = sum(items.values())
    stages = [
        {"id": "s0", "models": _models_used([s0.get("model")]), "cost": cost(s0.get("usage")),
         "stats": {"cast": len(s0.get("characters", []))}},
        {"id": "s1", "models": _models_used(r.get("model") for r in s1), "cost": sum(cost(r.get("usage")) for r in s1),
         "stats": {"chunks": len(s1), "items": n_items}},
        {"id": "s2", "models": [], "cost": 0.0,
         "stats": {"items": n_items, "exact": items.get("exact", 0),
                   "verified": round(sum(v for k, v in items.items() if k != "unverified") / n_items, 4) if n_items else None}},
        {"id": "s3", "models": [{"model": model_label(load_models()["stages"]["s3_resolve"]["models"][0]),
                                 "calls": len(s3.get("decisions", []))}] if s3.get("decisions") else [], "cost": None,
         "stats": {"characters": len(s3.get("characters", [])), "decisions": len(s3.get("decisions", []))}},
        {"id": "s4", "models": [], "cost": 0.0, "stats": {}},
        {"id": "s5", "models": _models_used([v.get("model") for v in s5.get("relations", {}).values()]
                                            + [v.get("model") for v in s5r.get("relations", {}).values()]),
         "cost": None, "stats": {"relations": len(s5.get("relations", {})), "revised": len(s5r.get("relations", {}))}},
        {"id": "s6", "models": _models_used(r.get("model") for r in s6.get("rounds", [])),
         "cost": sum(cost(r.get("usage")) for r in s6.get("rounds", [])),
         "stats": {"rounds": len(s6.get("rounds", [])), "fixes": sum(r.get("verified", 0) for r in s6.get("rounds", []))}},
    ]
    known = [s["cost"] for s in stages if s["cost"] is not None]
    return {"stages": stages, "cost_known": round(sum(known), 4) + float(s2.get("cost") or 0)}


def eval_summary(slug: str) -> dict | None:
    """Scores against the hand-made gold set (eval/results.json), main pipeline vs the best zero-shot baseline."""
    res = _load(ROOT / "eval" / "results.json")
    if not res or slug not in res:
        return None
    r = res[slug]
    def pick(name):
        s = r["systems"].get(name)
        if not s:
            return None
        ev = (r.get("evidence") or {}).get(name) or {}
        return {"char_precision": s["characters"]["precision"], "char_recall": s["characters"]["recall"],
                "rel_recall": s["relations"]["recall"], "type_accuracy": s["relations"].get("type_accuracy"),
                "precision_at_k": s["relations"].get("precision_at_k"), "evidence_supported": ev.get("precision")}
    base = [k for k in r["systems"] if k.startswith(("zeroshot", "chargraph"))]
    best = max(base, key=lambda k: r["systems"][k]["relations"]["recall"], default=None)
    return {"gold": r["gold"], "pipeline": pick("pipeline"), "baseline": pick(best) if best else None,
            "baseline_name": best}


def _load(p: Path) -> dict | None:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _louvain(nodes: list[str], edges: dict[tuple[str, str], float], resolution: float) -> dict[str, str]:
    """Louvain modularity (local moves + aggregation), deterministic in node order."""
    part = {n: n for n in nodes}
    cur_nodes, cur_edges = list(nodes), dict(edges)
    member = {n: [n] for n in nodes}  # super-node -> original nodes
    while True:
        adj: dict[str, dict[str, float]] = {n: {} for n in cur_nodes}
        for (u, v), w in cur_edges.items():
            adj[u][v] = adj[u].get(v, 0) + w
            if u != v:
                adj[v][u] = adj[v].get(u, 0) + w
        k = {n: sum(adj[n].values()) + adj[n].get(n, 0) for n in cur_nodes}
        m2 = sum(k.values())
        if m2 == 0:
            break
        com = {n: n for n in cur_nodes}
        tot = dict(k)
        moved_any, improved = False, True
        while improved:
            improved = False
            for n in cur_nodes:
                c0 = com[n]
                links: dict[str, float] = {}
                for j, w in adj[n].items():
                    if j != n:
                        links[com[j]] = links.get(com[j], 0) + w
                tot[c0] -= k[n]
                best, gain = c0, links.get(c0, 0) - resolution * tot[c0] * k[n] / m2
                for c, w in links.items():
                    g = w - resolution * tot[c] * k[n] / m2
                    if g > gain + 1e-12:
                        best, gain = c, g
                tot[best] += k[n]
                if best != c0:
                    com[n], improved, moved_any = best, True, True
        if not moved_any:
            break
        new_member: dict[str, list[str]] = {}
        for n in cur_nodes:
            new_member.setdefault(com[n], []).extend(member[n])
        new_edges: dict[tuple[str, str], float] = {}
        for (u, v), w in cur_edges.items():
            a, b = sorted((com[u], com[v]))
            new_edges[(a, b)] = new_edges.get((a, b), 0) + w
        member = new_member
        cur_nodes = [n for n in dict.fromkeys(com[n] for n in cur_nodes)]
        cur_edges = new_edges
    for c, ms in member.items():
        for n in ms:
            part[n] = c
    return part


def communities(chars: list[dict], rels: list[dict], resolution: float = 1.0) -> dict[str, int]:
    """Louvain communities on relation weights. 0 = largest; -1 = no ties (or a community of one)."""
    order = [c["id"] for c in sorted(chars, key=lambda c: -c["importance"])]
    known = set(order)
    edges = {tuple(sorted((r["a"], r["b"]))): r["weight"] for r in rels
             if r["weight"] > 0 and r["a"] in known and r["b"] in known}
    part = _louvain(order, edges, resolution)
    sizes: dict[str, int] = {}
    for c in part.values():
        sizes[c] = sizes.get(c, 0) + 1
    first = {}
    for n in order:
        first.setdefault(part[n], order.index(n))
    rank = {c: i for i, c in enumerate(sorted(sizes, key=lambda c: (-sizes[c], first[c])))}
    return {n: (rank[part[n]] if sizes[part[n]] > 1 else -1) for n in order}


def build_bundle(book: Book) -> dict:
    d = book.work_dir
    g = _load(d / "s4_graph.json")
    if g is None:
        raise FileNotFoundError(f"{book.slug}: run s4 first")
    syn = _load(d / "s5_synthesis.json") or {"relations": {}, "characters": {}}
    s5_types = {k: v["types"] for k, v in syn["relations"].items()}  # before the review-informed re-synthesis
    revised = _load(d / "s5_revised.json")
    if revised:  # S5 re-run with the S6 corrections in the prompt
        syn["relations"] = {**syn["relations"], **{k: {**v, "revised": True} for k, v in revised["relations"].items()}}
    s6 = _load(d / "s6_refined.json")
    bd = BookData(book)
    meta = json.loads((d / "book.json").read_text(encoding="utf-8"))
    n_ch = len(meta["chapters"])
    pid_ch = {p["id"]: p["ch"] for p in bd.paragraphs}

    evidence = [dict(e) for e in g["evidence"]]
    for e in evidence:
        e.pop("chunk", None)
    ev_by_id = {e["id"]: e for e in evidence}
    for key, s in syn["relations"].items():
        for x in s.get("disputed", []):
            if x["evidence"] in ev_by_id:
                ev_by_id[x["evidence"]]["disputed"] = x["reason"]

    # ---- characters
    chars = []
    for c in g["characters"]:
        s = syn["characters"].get(c["id"], {})
        per_ch = [0] * n_ch
        for k, v in c["chapters"].items():
            per_ch[int(k)] = v
        chars.append({
            "id": c["id"], "name": c["name"], "aliases": c["aliases"], "epithets": c.get("epithets", []),
            "kind": c["kind"], "gender": c.get("gender"), "description": c["description"],
            "importance": round(c["importance"], 4), "main": c["main"], "mentions": c["mentions"],
            "presence": c["presence"], "degree": c["degree"], "first_ch": c["first_ch"], "chapters": per_ch,
            "physical": c["physical"], "source": c.get("source", "s0"),
            "role": s.get("role"), "summary": s.get("summary"), "traits": s.get("traits", []),
            "appearance": s.get("appearance"),
        })
    ids = {c["id"] for c in chars}

    # ---- relations
    rels: dict[str, dict] = {}
    for r in g["relations"]:
        key = f"{r['a']}-{r['b']}"
        s = syn["relations"].get(key, {})
        facts = sorted({f"{x} {e['rel_type']} {y}" for e in (ev_by_id[i] for i in r["evidence"])
                        if e["type"] == "fact" and "disputed" not in e and e["rel_type"] != "other"
                        for x, y in [sorted((e["a"], e["b"])) if e["rel_type"] in SYMMETRIC else (e["a"], e["b"])]})
        rels[key] = {
            "id": key, "a": r["a"], "b": r["b"], "weight": round(r["weight"], 4), "episodes": r["episodes"],
            "kinds": r["kinds"], "sentiment": r["sentiment"], "sentiment_ab": r["sentiment_ab"],
            "sentiment_ba": r["sentiment_ba"], "first_ch": r["first_ch"], "last_ch": r["last_ch"],
            "timeline": r["timeline"], "evidence": list(r["evidence"]), "facts": facts,
            "types": s.get("types", []), "label": s.get("label"), "summary": s.get("summary"),
            "a_to_b": s.get("a_to_b"), "b_to_a": s.get("b_to_a"), "arc": s.get("arc", []),
            "confidence": s.get("confidence"), "source": "pipeline", "review": None,
        }

    # ---- S6 review
    n_review = 0
    added_chars = []
    if s6:
        for c in s6["cast"]:
            if c.get("source") == "s6" and c["id"] not in ids:
                added_chars.append(c)
                ids.add(c["id"])
                chars.append({"id": c["id"], "name": c["name"], "aliases": [], "epithets": [], "kind": "person",
                              "gender": None, "description": c["description"], "importance": 0.0, "main": False,
                              "mentions": 0, "presence": 0, "degree": 0, "first_ch": pid_ch.get(c["evidence"]["para"], 0),
                              "chapters": [0] * n_ch, "physical": [], "source": "s6", "role": None,
                              "summary": None, "traits": [], "appearance": None})

        def review_ev(p: dict, a: str, b: str, op: str) -> str:
            nonlocal n_review
            n_review += 1
            rid = f"r{n_review:04d}"
            evidence.append({"id": rid, "type": "review", "op": op, "ch": pid_ch.get(p["para"], 0),
                             "para": p["para"], "quote": p["quote"], "status": "exact", "a": a, "b": b,
                             "description": p["reason"]})
            return rid

        for key, r in s6["relations"].items():
            if not r.get("patches"):
                continue
            if r["a"] not in ids or r["b"] not in ids:
                continue
            k2 = key if key in rels else f"{r['b']}-{r['a']}"
            rids = [review_ev(p, r["a"], r["b"], p["op"]) for p in r["patches"]]
            if k2 in rels:
                x = rels[k2]
                x["review"] = {"original": {"label": x["label"], "types": x["types"], "sentiment": x["sentiment"],
                                            "facts": x["facts"]}, "evidence": rids}
                x["label"], x["types"], x["sentiment"] = r["label"], r["types"], r["sentiment"]
                x["facts"] = []  # the reviewed label/types supersede the extracted facts
            else:
                chs = [pid_ch.get(p["para"], 0) for p in r["patches"]]
                rels[key] = {"id": key, "a": r["a"], "b": r["b"], "weight": 0.0, "episodes": 0, "kinds": {},
                             "sentiment": r["sentiment"], "sentiment_ab": None, "sentiment_ba": None,
                             "first_ch": min(chs), "last_ch": max(chs), "timeline": [], "evidence": [],
                             "facts": [], "types": r["types"], "label": r["label"], "summary": None,
                             "a_to_b": None, "b_to_a": None, "arc": [], "confidence": None,
                             "source": "review", "review": {"original": None, "evidence": rids}}
        for dbt in s6.get("doubts", []):
            for k2 in (f"{dbt['a']}-{dbt['b']}", f"{dbt['b']}-{dbt['a']}"):
                if k2 in rels:
                    rid = review_ev(dbt, dbt["a"], dbt["b"], "remove_relation")
                    rels[k2].setdefault("doubts", []).append({"reason": dbt["reason"], "evidence": rid})

    # Final family check over every relation (S5 types, S6 corrections and review-added relations alike).
    disputed_ids = {e["id"] for e in evidence if e.get("disputed")}
    for r in rels.values():
        facts = [ev_by_id[i] for i in r["evidence"] if ev_by_id[i]["type"] == "fact"]
        r["types"], dropped = family_guard(r["types"], facts, disputed_ids)
        backed = any(f.get("rel_type") == "parent_of" and f["id"] not in disputed_ids for f in facts)
        if "parent_child" in s5_types.get(r["id"], []) and "parent_child" not in r["types"] and backed:
            # The review may not remove a parent link that S5 assigned and undisputed text facts state.
            r["types"] = ["parent_child"] + [t for t in r["types"] if t not in ("acquaintances", "other")]
            dropped = dropped + ["kept parent_child: stated by undisputed facts; the review's removal was not applied"]
        notes = list(dict.fromkeys(syn["relations"].get(r["id"], {}).get("type_checks", []) + dropped))
        if notes:
            r["type_checks"] = notes

    comm = communities(chars, list(rels.values()))
    for c in chars:
        c["community"] = comm.get(c["id"], -1)

    chapters = [{"idx": c["idx"], "label": c["label"], "title": c.get("title"), "p_first": c["p_first"],
                 "p_last": c["p_last"], "n_paragraphs": c["n_paragraphs"]} for c in meta["chapters"]]
    return {
        "book": {**g["book"], "title": book.title, "author": book.author,  # books.yaml wins over older stage files
                 "n_paragraphs": meta["n_paragraphs"], "n_tokens": meta["n_tokens"]},
        "chapters": chapters,
        "characters": sorted(chars, key=lambda c: -c["importance"]),
        "relations": sorted(rels.values(), key=lambda r: -r["weight"]),
        "evidence": evidence,
        "stats": {**g["stats"], "review_items": n_review, "reviewed_relations":
                  sum(1 for r in rels.values() if r["review"]), "added_characters": len(added_chars)},
    }


def export_book(book: Book, out: Path | None = None) -> dict:
    """Main pipeline -> web/public/data/<slug>/; a run profile -> data/work/<slug>/runs/<run>/export/<slug>/
    (scored by `bookgraph eval`, kept out of the web app)."""
    if out is None:
        out = book.work_dir / "export" if current_run() else WEB_DATA
    bundle = build_bundle(book)
    from .network import network_stats
    bundle["network"] = network_stats(bundle["characters"], bundle["relations"])
    words = 0
    with open(book.work_dir / "paragraphs.jsonl", encoding="utf-8") as fh:
        for line in fh:
            words += len(json.loads(line).get("text", "").split())
    bundle["book"]["n_words"] = words
    pdir = out / book.slug / "portraits"  # images (scripts/gen_portraits.py)
    pmeta = _load(pdir / "prompts.json") or {}
    prompts = {p["id"]: p for p in pmeta.get("portraits", [])}
    renders = _load(pdir / "renders.json") or {}  # size, time and cost per image (scripts/gen_portraits.py)
    for c in bundle["characters"]:
        if (pdir / f"{c['id']}.jpg").exists():
            c["portrait"] = f"portraits/{c['id']}.jpg"
            if c["id"] in prompts:
                p = {**prompts[c["id"]], **{k: v for k, v in renders.get(c["id"], {}).items() if k != "model"}}
                c["portrait_meta"] = {k: p[k] for k in ("prompt", "stated_details", "aspect_ratio", "width", "height",
                                                        "seed", "cost", "review") if p.get(k) is not None}
    if any(c.get("portrait") for c in bundle["characters"]):
        used = [r for cid, r in renders.items() if r.get("model") == pmeta.get("model")]
        bundle["portraits"] = {
            **{k: pmeta.get(k) for k in ("backend", "model", "provider", "settings", "steps", "price_per_image", "style")
               if pmeta.get(k) is not None},
            "count": sum(1 for c in bundle["characters"] if c.get("portrait")),
            "cost": round(sum(r.get("cost") or 0 for r in used), 4) if used else None,
            "prompt_model": model_label(load_models()["stages"]["portrait_prompt"]["models"][0])}
    if not current_run():
        bundle["pipeline"] = pipeline_info(book)
        bundle["eval"] = eval_summary(book.slug)
    bd = BookData(book)
    bdir = out / book.slug
    if (bdir / "ch").exists():
        shutil.rmtree(bdir / "ch")
    (bdir / "ch").mkdir(parents=True)
    (bdir / "graph.json").write_text(json.dumps(bundle, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    by_ch: dict[int, list] = {}
    for p in bd.paragraphs:
        row = {"id": p["id"], "text": p["text"]}
        if p.get("kind", "text") != "text":
            row["kind"] = p["kind"]
        if p.get("speaker"):
            row["speaker"] = p["speaker"]
        by_ch.setdefault(p["ch"], []).append(row)
    for ch, rows in by_ch.items():
        (bdir / "ch" / f"{ch}.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")),
                                                encoding="utf-8")
    entry = {"slug": book.slug, "id": bundle["book"]["id"], "title": bundle["book"]["title"],
             "author": bundle["book"]["author"], "kind": bundle["book"]["kind"],
             "chapters": len(bundle["chapters"]), "characters": len(bundle["characters"]),
             "relations": len(bundle["relations"]), "evidence": len(bundle["evidence"]),
             "top": [c["name"] for c in bundle["characters"][:6]],
             "covers": [c["portrait"] for c in bundle["characters"] if c.get("portrait")][:5],
             "words": bundle["book"]["n_words"], "group": book.group or None,
             "network": {k: v for k, v in bundle["network"].items()
                         if k not in ("node_stats", "degree_hist", "community_sizes")}}
    idx_path = out / "index.json"
    # Several books may export at once (scripts/run_corpus.py): serialize the read-modify-write.
    import fcntl
    with open(out / ".index.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        idx = _load(idx_path) or {"books": []}
        idx["books"] = [b for b in idx["books"] if b["slug"] != book.slug] + [entry]
        idx["books"].sort(key=lambda b: re.sub(r"^(a|an|the)\s+", "", b["title"].lower()))
        tmp = idx_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(idx_path)
        from .method import write_method
        write_method(out / "method.json")   # models, prompts and schemas per stage, shared by all books
    return entry
