"""Load segmented book data and split it into extraction chunks."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import cached_property

from .config import Book


@dataclass
class Chunk:
    id: str
    ch: int
    pids: list[str]
    context_pids: list[str]  # preceding paragraphs shown for context only
    tokens: int


class BookData:
    def __init__(self, book: Book):
        self.book = book
        d = book.work_dir
        if not (d / "book.json").exists():
            raise SystemExit(f"{book.slug}: not built yet (run `bookgraph build {book.slug}`)")
        self.info = json.loads((d / "book.json").read_text(encoding="utf-8"))
        with open(d / "paragraphs.jsonl", encoding="utf-8") as fh:
            self.paragraphs = [json.loads(line) for line in fh]
        self.by_id = {p["id"]: p for p in self.paragraphs}

    @property
    def chapters(self) -> list[dict]:
        return self.info["chapters"]

    def chapter_label(self, idx: int) -> str:
        c = self.chapters[idx]
        parts = [x for x in (c.get("volume"), c.get("part"), c["label"]) if x]
        label = " / ".join(parts)
        return f"{label} — {c['title']}" if c.get("title") and c["title"] not in c["label"] else label

    def render(self, pids: list[str], tagged: bool = True) -> str:
        out = []
        for pid in pids:
            p = self.by_id[pid]
            text = p["text"]
            if p["kind"] == "speech":
                text = f"{p['speaker']}: {text}"
            elif p["kind"] == "stage":
                text = f"[Stage direction] {text}"
            out.append(f"[{pid}] {text}" if tagged else text)
        return "\n\n".join(out)

    def full_text(self) -> str:
        """Plain text with chapter headings (for whole-book prompts)."""
        out, cur = [], None
        for p in self.paragraphs:
            if p["ch"] != cur:
                cur = p["ch"]
                out.append(f"\n## {self.chapter_label(cur)}\n")
            out.append(self.render([p["id"]], tagged=False))
        return "\n\n".join(out)

    @cached_property
    def total_tokens(self) -> int:
        return sum(p["tokens"] for p in self.paragraphs)

    def chunks(self, target_tokens: int = 3000, context_paragraphs: int = 2) -> list[Chunk]:
        """Chunks of whole paragraphs, never crossing chapters, balanced in size."""
        out: list[Chunk] = []
        by_ch: dict[int, list[dict]] = {}
        for p in self.paragraphs:
            by_ch.setdefault(p["ch"], []).append(p)
        for ch, ps in by_ch.items():
            total = sum(p["tokens"] for p in ps)
            n = max(1, math.ceil(total / target_tokens))
            per = total / n
            cur: list[dict] = []
            acc = 0
            groups = []
            for p in ps:
                if cur and acc + p["tokens"] / 2 > per * (len(groups) + 1):
                    groups.append(cur)
                    cur = []
                cur.append(p)
                acc += p["tokens"]
            if cur:
                groups.append(cur)
            prev: list[dict] = []
            for g in groups:
                out.append(Chunk(
                    id=f"k{len(out) + 1:04d}", ch=ch, pids=[p["id"] for p in g],
                    context_pids=[p["id"] for p in prev[-context_paragraphs:]] if context_paragraphs else [],
                    tokens=sum(p["tokens"] for p in g)))
                prev = g
        return out
