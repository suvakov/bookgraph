"""Corpus statistics (from data/work/<slug>/book.json + paragraphs.jsonl)."""
from __future__ import annotations

import json
import math

from .config import Book

CHUNK_TOKENS = 3000  # planned S1 chunk size, for the call estimate


def book_stats(book: Book) -> dict:
    info = json.loads((book.work_dir / "book.json").read_text(encoding="utf-8"))
    words = 0
    kinds: dict[str, int] = {}
    with open(book.work_dir / "paragraphs.jsonl", encoding="utf-8") as fh:
        for line in fh:
            p = json.loads(line)
            words += len(p["text"].split())
            kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
    ch_tokens = [c["tokens"] for c in info["chapters"]]
    # chunks never cross chapters
    chunks = sum(max(1, math.ceil(t / CHUNK_TOKENS)) for t in ch_tokens)
    return {
        "slug": book.slug, "id": book.id, "title": book.title, "group": book.group,
        "chapters": info["n_chapters"], "paragraphs": info["n_paragraphs"], "words": words,
        "tokens": info["n_tokens"], "max_ch_tokens": max(ch_tokens),
        "chunks": chunks, "kinds": kinds,
    }


def stats_table(books: list[Book]) -> str:
    rows = [book_stats(b) for b in books if (b.work_dir / "book.json").exists()]
    hdr = ("| Book | PG id | Group | Chapters | Paragraphs | Words | Tokens | Largest chapter (tok) | "
           f"S1 chunks (~{CHUNK_TOKENS // 1000}k) |")
    sep = "|---|---:|---|---:|---:|---:|---:|---:|---:|"
    lines = [hdr, sep]
    for r in rows:
        lines.append(
            f"| {r['title']} | {r['id']} | {r['group']} | {r['chapters']} | {r['paragraphs']:,} | "
            f"{r['words']:,} | {r['tokens']:,} | {r['max_ch_tokens']:,} | {r['chunks']} |")
    tot = {k: sum(r[k] for r in rows) for k in ("chapters", "paragraphs", "words", "tokens", "chunks")}
    lines.append(
        f"| **Total ({len(rows)} books)** | | | {tot['chapters']:,} | {tot['paragraphs']:,} | "
        f"{tot['words']:,} | {tot['tokens']:,} | | {tot['chunks']:,} |")
    return "\n".join(lines)
