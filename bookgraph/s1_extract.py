"""S1: per-chunk extraction of presence, interactions, facts and physical descriptions,
each tied to a paragraph ID and a verbatim quote.

Output: data/work/<slug>/s1_extract.jsonl (one record per chunk; resumable)
"""
from __future__ import annotations

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Literal, Optional

from pydantic import BaseModel
from tqdm import tqdm

from .bookdata import BookData, Chunk
from .config import Book
from .llm import LLMClient, LLMError
from .s0_cast import _norm, load_prompt, name_pattern


class Presence(BaseModel):
    char: str
    paras: list[str]


class Interaction(BaseModel):
    a: str
    b: str
    kind: Literal["dialogue", "action", "letter", "thought", "mention"]
    description: str
    para: str
    quote: str
    sentiment_a_to_b: float
    sentiment_b_to_a: Optional[float]


class Fact(BaseModel):
    a: str
    b: str
    relation: str
    para: str
    quote: str


class Physical(BaseModel):
    char: str
    trait: str
    temporary: bool
    para: str
    quote: str


class NewCharacter(BaseModel):
    ref: str
    name: str
    kind: Literal["person", "animal", "creature", "group", "other"]
    description: str


class Extraction(BaseModel):
    present: list[Presence]
    interactions: list[Interaction]
    facts: list[Fact]
    physical: list[Physical]
    new_characters: list[NewCharacter]


def load_cast(book: Book) -> dict:
    path = book.work_dir / "s0_cast.json"
    if not path.exists():
        raise SystemExit(f"{book.slug}: run S0 first")
    return json.loads(path.read_text(encoding="utf-8"))


class CastIndex:
    def __init__(self, cast: dict):
        self.chars = cast["characters"]
        self.by_id = {c["id"]: c for c in self.chars}
        # names + multi-word epithets ("her sister", "a Dodo") decide which characters are relevant
        self.patterns = {c["id"]: [name_pattern(n) for n in
                                   [c["name"], *c["aliases"], *[e for e in c.get("epithets", [])
                                                                if len(e.split()) >= 2]] if len(n) > 1]
                         for c in self.chars}
        self.speakers = {c["id"]: {_norm(n).upper() for n in [c["name"], *c["aliases"]]} for c in self.chars}

    def named_in(self, bd: BookData, pids: list[str]) -> set[str]:
        text = _norm(" ".join(bd.by_id[p]["text"] for p in pids))
        spk = {bd.by_id[p].get("speaker") for p in pids} - {None}
        return {cid for cid, pats in self.patterns.items()
                if any(p.search(text) for p in pats) or self.speakers[cid] & spk}

    def render(self, ids: list[str]) -> str:
        lines = []
        for cid in ids:
            c = self.by_id[cid]
            parts = [f"{cid} | {c['name']}"]
            if c["aliases"]:
                parts.append("also: " + "; ".join(c["aliases"][:8]))
            if c.get("epithets"):
                parts.append("epithets: " + "; ".join(c["epithets"][:4]))
            parts.append(f"{c['kind']}, {c['gender']}")
            parts.append(c["description"])
            lines.append(" | ".join(parts))
        return "\n".join(lines)


def relevant_cast(idx: CastIndex, bd: BookData, chunks: list[Chunk], i: int) -> list[str]:
    """Characters named in this chunk or the two before it, plus all major characters."""
    k = chunks[i]
    window = [p for j in range(max(0, i - 2), i) for p in chunks[j].pids] + k.context_pids + k.pids
    ids = idx.named_in(bd, window)
    ids |= {c["id"] for c in idx.chars if c["importance"] == "major"}
    return sorted(ids)


def build_messages(book: Book, bd: BookData, idx: CastIndex, chunks: list[Chunk], i: int) -> list[dict]:
    k = chunks[i]
    narrator = next((c for c in idx.chars if book.narrator and
                     (c["name"] == book.narrator or book.narrator in c["aliases"])), None)
    narrator_rule = ""
    if book.narrator:
        ref = narrator["id"] if narrator else f"NEW:{book.narrator}"
        narrator_rule = (f"\n\nThe first-person narrator (\"I\" outside quoted dialogue) is {book.narrator} "
                         f"({ref}).")
    system = load_prompt("s1_extract", narrator_rule=narrator_rule)
    parts = [f"BOOK: {book.title} by {book.author}",
             f"CHAPTER: {bd.chapter_label(k.ch)}",
             "CAST:\n" + idx.render(relevant_cast(idx, bd, chunks, i))]
    if k.context_pids:
        parts.append("CONTEXT (do not cite):\n" + bd.render(k.context_pids))
    parts.append("TEXT:\n" + bd.render(k.pids))
    return [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(parts)}]


def signature() -> str:
    """Changes whenever the S1 prompt or output schema changes."""
    blob = load_prompt("s1_extract") + json.dumps(Extraction.model_json_schema(), sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def run_s1(book: Book, models: list[str] | None = None, limit: int | None = None,
           workers: int = 4, out_name: str = "s1_extract.jsonl", only: list[str] | None = None) -> dict:
    bd = BookData(book)
    idx = CastIndex(load_cast(book))
    chunks = bd.chunks()
    todo = [i for i, k in enumerate(chunks) if (only is None or k.id in only)]
    if limit:
        todo = todo[:limit]
    out_path = book.work_dir / out_name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sig = signature()
    done = {}
    if out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r.get("sig") == sig:  # results from an older prompt/schema are redone
                done[r["chunk"]] = r
        # keep only current-signature records
        with open(out_path, "w", encoding="utf-8") as fh:
            for r in done.values():
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    pending = [i for i in todo if chunks[i].id not in done]
    client = LLMClient("s1_extract", models=models)
    lock = threading.Lock()
    failures = []

    def work(i: int) -> None:
        k = chunks[i]
        msgs = build_messages(book, bd, idx, chunks, i)
        try:
            res = client.complete(msgs, schema=Extraction)
        except LLMError as e:
            failures.append((k.id, str(e)[:300]))
            return
        rec = {"chunk": k.id, "sig": sig, "ch": k.ch, "pids": k.pids, "model": res.model, "usage": res.usage,
               "result": res.parsed.model_dump()}
        with lock, open(out_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(work, i) for i in pending]
        for _ in tqdm(as_completed(futs), total=len(futs), desc=f"S1 {book.slug}", leave=False):
            pass
    return {"chunks": len(todo), "new": len(pending) - len(failures), "cached": len(todo) - len(pending),
            "failures": failures}
