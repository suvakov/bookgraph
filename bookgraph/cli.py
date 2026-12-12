"""Command line entry point: `bookgraph <command> [books...]`."""
from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="bookgraph")
    p.add_argument("--run", help="run profile from config/runs/<RUN>.yaml: its models, and its own work dir "
                                 "data/work/<slug>/runs/<RUN>/ (scored next to the main pipeline by `eval`)")
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="download books from Project Gutenberg")
    f.add_argument("books", nargs="*", help="slug / id / group (default: all)")
    f.add_argument("--force", action="store_true")

    b = sub.add_parser("build", help="clean + segment books into paragraphs/chapters")
    b.add_argument("books", nargs="*")

    s = sub.add_parser("stats", help="corpus statistics table")
    s.add_argument("books", nargs="*")
    s.add_argument("--md", help="also write the table to this markdown file")

    s0 = sub.add_parser("s0", help="S0 cast discovery (one long-context LLM call per book)")
    s0.add_argument("books", nargs="*")
    s0.add_argument("--force", action="store_true", help="re-run normalisation / ignore saved output")

    s1 = sub.add_parser("s1", help="S1 chunk extraction (resumable)")
    s1.add_argument("books", nargs="*")
    s1.add_argument("--limit", type=int, help="only the first N chunks")
    s1.add_argument("--workers", type=int, default=4)

    s2 = sub.add_parser("s2", help="S2 quote verification (no LLM)")
    s2.add_argument("books", nargs="*")

    s3 = sub.add_parser("s3", help="S3 entity resolution of characters found in S1 but not in the cast")
    s3.add_argument("books", nargs="*")
    s3.add_argument("--force", action="store_true")

    s4 = sub.add_parser("s4", help="S4 aggregate evidence into a weighted graph (no LLM)")
    s4.add_argument("books", nargs="*")

    s5 = sub.add_parser("s5", help="S5 relationship + character synthesis with citations")
    s5.add_argument("books", nargs="*")
    s5.add_argument("--workers", type=int, default=4)
    s5.add_argument("--revise", action="store_true", help="only re-synthesize relations corrected by S6")

    s6 = sub.add_parser("s6", help="S6 whole-book review of the draft graph (patches with quotes)")
    s6.add_argument("books", nargs="*")
    s6.add_argument("--rounds", type=int, default=2)

    ex = sub.add_parser("export", help="merge S4-S6 into web/public/data/<slug>/ for the web app")
    ex.add_argument("books", nargs="*")

    ev = sub.add_parser("eval", help="evaluation against eval/gold/*.yaml -> eval/report.md")
    ev.add_argument("books", nargs="*")

    zs = sub.add_parser("baseline", help="chargraph-style zero-shot baseline (whole book -> one JSON)")
    zs.add_argument("books", nargs="*")
    zs.add_argument("--iterations", type=int, default=2)

    po = sub.add_parser("portraits", help="portrait prompts -> web/public/data/<slug>/portraits/prompts.json "
                                          "(render with scripts/gen_portraits.py)")
    po.add_argument("books", nargs="*")
    po.add_argument("--only", nargs="*", help="regenerate only these character ids, keep the other prompts")
    po.add_argument("--review-only", action="store_true", help="only run the caricature/safety review on unreviewed prompts")

    pv = sub.add_parser("providers", help="OpenRouter providers per configured model, cheapest first")
    pv.add_argument("stages", nargs="*")

    rv = sub.add_parser("review", help="write data/work/<slug>/review.md from S0-S2 output")
    rv.add_argument("books", nargs="*")

    t = sub.add_parser("llm-test", help="one structured call to check the API key + models")
    t.add_argument("--stage", default="smoke")

    sub.add_parser("spend", help="LLM calls, tokens and cost so far (from the cache log)")

    a = p.parse_args(argv)
    if a.run:
        import os
        os.environ["BOOKGRAPH_RUN"] = a.run
    from .config import get_books

    if a.cmd == "fetch":
        from .fetch import fetch_all
        fetch_all(get_books(a.books), force=a.force)
    elif a.cmd == "build":
        from .segment import build_book
        for book in get_books(a.books):
            info = build_book(book)
            print(f"{book.slug:<22} {info['n_chapters']:>4} chapters  {info['n_paragraphs']:>6} paragraphs"
                  f"  {info['n_tokens']:>8,} tokens")
    elif a.cmd == "stats":
        from .stats import stats_table
        table = stats_table(get_books(a.books))
        print(table)
        if a.md:
            with open(a.md, "w", encoding="utf-8") as fh:
                fh.write(table + "\n")
    elif a.cmd == "s0":
        from .s0_cast import run_s0
        for book in get_books(a.books):
            d = run_s0(book, force=a.force)
            print(f"{book.slug:<22} {len(d['characters']):>4} characters  ({d['model']})")
    elif a.cmd == "s1":
        from .s1_extract import run_s1
        for book in get_books(a.books):
            r = run_s1(book, limit=a.limit, workers=a.workers)
            print(f"{book.slug:<22} chunks={r['chunks']} new={r['new']} cached={r['cached']} "
                  f"failures={len(r['failures'])}")
            for cid, err in r["failures"]:
                print(f"   {cid}: {err}")
    elif a.cmd == "s2":
        from .s2_verify import run_s2
        for book in get_books(a.books):
            r = run_s2(book)
            print(f"{book.slug:<22} verified={r['verified_rate']} in_cited={r['exact_or_fuzzy_in_cited_para']} "
                  f"items={r['items'].get('all')} bad_refs={r['bad_refs']} cost=${r['cost']}")
    elif a.cmd == "s3":
        from .s3_resolve import run_s3
        for book in get_books(a.books):
            d = run_s3(book, force=a.force)
            added = sum(1 for c in d["characters"] if c.get("source") == "s3")
            print(f"{book.slug:<22} characters={len(d['characters'])} added={added} refs={len(d['ref_map'])}")
    elif a.cmd == "s4":
        from .s4_aggregate import run_s4
        for book in get_books(a.books):
            g = run_s4(book)
            print(f"{book.slug:<22} characters={len(g['characters'])} relations={len(g['relations'])} "
                  f"evidence={len(g['evidence'])}")
    elif a.cmd == "s5":
        from .s5_synthesize import run_s5, run_s5_revise
        for book in get_books(a.books):
            d = run_s5_revise(book, workers=a.workers) if a.revise else run_s5(book, workers=a.workers)
            print(f"{book.slug:<22} relations={len(d['relations'])} characters={len(d['characters'])} "
                  f"errors={len(d['errors'])} invalid_citations={d['invalid_citations']}")
    elif a.cmd == "s6":
        from .s6_refine import run_s6
        for book in get_books(a.books):
            r = run_s6(book, rounds=a.rounds)
            for i, x in enumerate(r["rounds"]):
                print(f"{book.slug:<22} round {i + 1}: corrections={x['n']} verified={x['verified']} "
                      f"noop={x['noop']} ({x['model']})")
    elif a.cmd == "export":
        from .export import export_book
        for book in get_books(a.books):
            e = export_book(book)
            print(f"{book.slug:<22} characters={e['characters']} relations={e['relations']} "
                  f"evidence={e['evidence']} chapters={e['chapters']}")
    elif a.cmd == "eval":
        from .evaluate import run_eval
        res = run_eval(get_books(a.books))
        for slug, r in res.items():
            for name, x in r["systems"].items():
                print(f"{slug:<22} {name:<15} chars P={x['characters']['precision']:.2f} R={x['characters']['recall']:.2f}"
                      f"  rel R={x['relations']['recall']:.2f} P@K={x['relations']['precision_at_k']:.2f}"
                      f" judged={x['relations']['precision_judged']:.2f} types={x['relations']['type_accuracy']:.2f}")
        print("-> eval/report.md")
    elif a.cmd == "baseline":
        from .baseline import run_zeroshot
        for book in get_books(a.books):
            r = run_zeroshot(book, iterations=a.iterations)
            print(f"{book.slug:<22} " + "  ".join(f"it{x['iteration']}: {len(x['characters'])} chars "
                                                  f"{len(x['relations'])} rels" for x in r))
    elif a.cmd == "portraits":
        from .portraits import build_prompts
        for book in get_books(a.books):
            d = build_prompts(book, only=a.only, review_only=a.review_only)
            print(f"{book.slug:<22} prompts={len(d['portraits'])} "
                  f"stated details per prompt={sum(x['stated_details'] for x in d['portraits']) / max(1, len(d['portraits'])):.1f} "
                  f"rewritten by review={len(d['changed'])}" + (f" ({' '.join(d['changed'])})" if d["changed"] else ""))
    elif a.cmd == "providers":
        from .providers import report
        print(report(a.stages or None))
    elif a.cmd == "review":
        from .review import write_review
        for book in get_books(a.books):
            write_review(book)
            print(f"{book.slug:<22} -> {book.work_dir / 'review.md'}")
    elif a.cmd == "llm-test":
        _llm_test(a.stage)
    elif a.cmd == "spend":
        from .llm import ResponseCache
        rows = ResponseCache().spend()
        print(f"{'stage':<14} {'model':<50} {'calls':>6} {'cached':>6} {'in':>10} {'out':>9} {'cost $':>9}")
        for st, m, n, c, pt, ct, cost in rows:
            print(f"{st:<14} {m:<50} {n:>6} {c or 0:>6} {pt or 0:>10,} {ct or 0:>9,} {cost or 0:>9.4f}")


def _llm_test(stage: str) -> None:
    from pydantic import BaseModel

    from .llm import LLMClient, LLMError

    class Character(BaseModel):
        name: str
        relation_to_elizabeth: str

    class Cast(BaseModel):
        characters: list[Character]

    msgs = [
        {"role": "system", "content": "You extract characters from text. Reply with JSON only."},
        {"role": "user", "content": (
            "List the characters and their relation to Elizabeth:\n\n"
            "Mr. Bennet was among the earliest of those who waited on Mr. Bingley. "
            "Elizabeth, his second daughter, observed him; Jane, her elder sister, said nothing.")},
    ]
    try:
        r = LLMClient(stage).complete(msgs, schema=Cast)
    except LLMError as e:
        sys.exit(f"LLM test failed: {e}")
    print(f"model: {r.model}  cached: {r.cached}  usage: {r.usage}")
    print(json.dumps(r.parsed.model_dump(), indent=2))


if __name__ == "__main__":
    main()
