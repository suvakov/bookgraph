"""Zero-shot baseline in the style of chargraph: whole book -> one JSON (characters + relations).

Iteration 0 is pure zero-shot; iteration k>0 gets the previous JSON and is asked to update it (chargraph's
refinement loop). Output: data/work/<slug>/baseline/zeroshot_<i>.json in chargraph's format.
"""
from __future__ import annotations

import json

from pydantic import BaseModel

from .bookdata import BookData
from .config import Book
from .llm import LLMClient

SYSTEM = """You are a literary analyst specializing in character extraction and relationship mapping.
Analyze the book and return every character and every relationship between characters.

Characters:
- Extract every character mentioned, including minor ones. Give each a unique integer id; no duplicates.
- common_name: the name used most often; names: every way the text refers to them (nicknames, titles).
- main_character: true for the main characters.

Relations:
- Document all interactions, even brief ones. Each pair appears once (check A-B and B-A).
- relation: short descriptors such as family, mother, friends, enemies, lovers, servant, captain.
- weight: 1-10 by frequency, significance and impact on the plot.
- positivity: -1 (mortal enemies) .. 0 (neutral) .. 1 (best friends, family, deep love).

Return JSON only."""

UPDATE = """Below is a previous analysis of this book (JSON). Update it: add missing characters and relations,
fix mistakes, merge duplicates, and verify weights and positivity. Return the complete updated JSON.

PREVIOUS ANALYSIS:
"""


class ZCharacter(BaseModel):
    id: int
    common_name: str
    names: list[str]
    main_character: bool


class ZRelation(BaseModel):
    id1: int
    id2: int
    relation: list[str]
    weight: float
    positivity: float


class ZGraph(BaseModel):
    characters: list[ZCharacter]
    relations: list[ZRelation]


def run_zeroshot(book: Book, iterations: int = 2, models: list[str] | None = None) -> list[dict]:
    bd = BookData(book)
    text = "\n\n".join(bd.render([p["id"]], tagged=False) for p in bd.paragraphs)
    client = LLMClient("baseline_zeroshot", models=models)
    out_dir = book.work_dir / "baseline"
    out_dir.mkdir(parents=True, exist_ok=True)
    prev, results = None, []
    for i in range(iterations):
        user = f"BOOK: {book.title} by {book.author}\n\n{text}"
        if prev is not None:
            user += "\n\n" + UPDATE + json.dumps(prev, ensure_ascii=False)
        res = client.complete([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}], schema=ZGraph)
        prev = res.parsed.model_dump()
        rec = {**prev, "model": res.model, "usage": res.usage, "iteration": i}
        (out_dir / f"zeroshot_{i}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
        results.append(rec)
    return results
