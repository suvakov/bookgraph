"""Cost per book, split into the text pipeline and the character portraits, as Markdown tables for the README.

    .venv/bin/python scripts/cost_report.py

Exact costs (OpenRouter reports the cost of every call) come from each book's work files: S0 cast, S1
extraction, S6 review, and the image renders. S5 and the portrait prompts store no per-book cost, so they
are estimated as calls x the average cost per call of the pinned model in the call log (data/cache/llm.sqlite).
S3 batches many name decisions per call, so its logged total is split in proportion to each book's decisions. Books are read from web/public/data/index.json.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bookgraph.config import get_books  # noqa: E402
from bookgraph.export import model_label  # noqa: E402

WEB = ROOT / "web" / "public" / "data"


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def logged(stage: str, model_like: str) -> tuple[int, float]:
    con = sqlite3.connect(ROOT / "data" / "cache" / "llm.sqlite")
    n, c = con.execute("SELECT COUNT(*), SUM(cost) FROM calls WHERE stage=? AND model LIKE ? AND cached=0 AND ok=1",
                       (stage, f"%{model_like}%")).fetchone()
    return n or 0, c or 0.0


def avg_cost(stage: str, model_like: str) -> float:
    n, c = logged(stage, model_like)
    return c / n if n else 0.0


def cost(u) -> float:
    return float((u or {}).get("cost") or 0)


def book_row(slug: str, per_call: dict) -> dict:
    book = get_books([slug])[0]
    d = book.base_dir
    s0 = load(d / "s0_cast.json") or {}
    s1 = [json.loads(x) for x in (d / "s1_extract.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    s3 = load(d / "s3_characters.json") or {}
    s5 = load(d / "s5_synthesis.json") or {}
    s5r = load(d / "s5_revised.json") or {}
    s6 = load(d / "s6_refine_log.json") or {}
    prompts = load(WEB / slug / "portraits" / "prompts.json") or {"portraits": []}
    renders = load(WEB / slug / "portraits" / "renders.json") or {}
    g = load(WEB / slug / "graph.json")

    s5_calls = sum(len(x.get(k, {})) for x in (s5, s5r) for k in ("relations", "characters"))
    n_prompts = len(prompts["portraits"])
    fallbacks = sorted({model_label(m) for m in [s0.get("model")] + [r.get("model") for r in s6.get("rounds", [])]
                        if m and "haiku" in m})
    text = {
        "s0": cost(s0.get("usage")),
        "s1": sum(cost(r.get("usage")) for r in s1),
        "s3": len(s3.get("decisions", [])) * per_call["s3_per_decision"],
        "s5": s5_calls * per_call["s5"],
        "s6": sum(cost(r.get("usage")) for r in s6.get("rounds", [])),
    }
    return {
        "title": g["book"]["title"].split(";")[0], "words": g["book"].get("n_words", 0),
        "characters": len(g["characters"]), "relations": len(g["relations"]), "quotes": len(g["evidence"]),
        "text": text, "text_total": sum(text.values()),
        "prompts": n_prompts * (per_call["prompt"] + per_call["review"]),
        "images": sum(r.get("cost", 0) for r in renders.values()), "n_images": len(renders),
        "fallback": ", ".join(f"S0/S6 {f}" for f in fallbacks) if fallbacks else "",
    }


def main() -> None:
    idx = load(WEB / "index.json")
    decisions = sum(len((load(get_books([b["slug"]])[0].base_dir / "s3_characters.json") or {}).get("decisions", []))
                    for b in idx["books"])
    per_call = {"s3_per_decision": logged("s3_resolve", "deepseek-v4.1-flash@baidu")[1] / max(decisions, 1),
                "s5": avg_cost("s5_synthesize", "deepseek-v4.1-flash@baidu"),
                "prompt": avg_cost("portrait_prompt", "deepseek-v4.1-flash@baidu"),
                "review": avg_cost("portrait_review", "claude-haiku-5.5")}
    rows = sorted((book_row(b["slug"], per_call) for b in idx["books"]), key=lambda r: r["words"])
    m = lambda x: f"${x:.2f}"  # noqa: E731
    print("| Book | Words | Characters | Relationships | Quotes | Text pipeline (S0–S6) | Portrait prompts | Images | Total |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        print(f"| {r['title']} | {r['words']:,} | {r['characters']} | {r['relations']} | {r['quotes']:,} | "
              f"{m(r['text_total'])} | {m(r['prompts'])} | {m(r['images'])} | {m(r['text_total'] + r['prompts'] + r['images'])} |")
    n = len(rows)
    S = lambda k: sum(r[k] for r in rows)  # noqa: E731
    tw, tt, tp, ti = S("words"), S("text_total"), S("prompts"), S("images")
    print(f"| **Average** | {tw // n:,} | {S('characters') // n} | {S('relations') // n} | {S('quotes') // n:,} | "
          f"**{m(tt / n)}** | **{m(tp / n)}** | **{m(ti / n)}** | **{m((tt + tp + ti) / n)}** |")
    print(f"| **Total ({n} books)** | {tw:,} | {S('characters'):,} | {S('relations'):,} | {S('quotes'):,} | "
          f"{m(tt)} | {m(tp)} | {m(ti)} | {m(tt + tp + ti)} |")
    print()
    print(f"Text pipeline per 100k words: {m(tt / tw * 1e5)}. Images: {S('n_images')} portraits for {m(ti)}.")
    stage = {k: sum(r["text"][k] for r in rows) for k in ("s0", "s1", "s3", "s5", "s6")}
    print("By stage (all books):", ", ".join(f"{k.upper()} {m(v)}" for k, v in stage.items()))
    fb = [f"{r['title']} ({r['fallback']})" for r in rows if r["fallback"]]
    print("Paid fallback used:", "; ".join(fb) if fb else "none")


if __name__ == "__main__":
    main()
