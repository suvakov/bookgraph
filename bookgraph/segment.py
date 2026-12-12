"""Clean a Gutenberg text and segment it into chapters and paragraphs with stable IDs.

Output (data/work/<slug>/):
  book.json         metadata + chapter list
  paragraphs.jsonl  one paragraph per line: {id, ch, kind, text, speaker?, tokens}

Every downstream claim cites paragraph IDs (p00001...), so these IDs must stay stable:
re-running `build` on the same raw file gives the same IDs.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .config import Book

ROMAN = r"[IVXLCDM]+"
NUM = rf"(?:{ROMAN}|\d+)"

DEFAULT_STRUCTURE = {
    # chapter-level heading (one line)
    "heading": rf"^(?:CHAPTER|Chapter)\s+{NUM}\b.*$",
    # part-level heading (BOOK/PART), may be null
    "part": rf"^(?:BOOK|Book|PART|Part)\b.*$",
    # optional level above parts (Les Misérables: VOLUME > BOOK > CHAPTER)
    "volume": None,
    # standalone sections treated as chapters
    "extra": r"^(?:PRELUDE|FINALE|THE PREFACE|PREFACE|PROLOGUE|THE PROLOGUE|EPILOGUE|Epilogue|"
             r"CONCLUSION|ETYMOLOGY|EXTRACTS.*|INTRODUCTION|AFTERWORD)\.?$",
    "start_at": None,          # regex (multiline) of the first line of real text
    "start_occurrence": 1,     # use the n-th match (when the TOC repeats the heading)
    "end_at": None,            # regex of first line after the narrative (appendix etc.)
    "titles": True,            # take a short line after a chapter heading as its title
    # a chapter heading is real (not a table-of-contents entry) only if at least this
    # many characters of text follow it before the next heading
    "min_chars": 300,
}

KIND_DEFAULTS = {
    "play": {
        "heading": rf"^SCENE\s+{ROMAN}\b.*$",
        "part": rf"^ACT\s+{ROMAN}\b.*$",
        "extra": r"^(?:THE PROLOGUE|PROLOGUE|Dramatis Person(?:æ|ae))\.?$",
        "titles": False,
    },
    "collection": {
        # story titles: "I. A SCANDAL IN BOHEMIA"
        "part": rf"^{ROMAN}\.\s+[A-Z][A-Z’'\- ,]+$",
        # numbered sections inside a story: "I."
        "heading": rf"^{ROMAN}\.$",
        "extra": None,
    },
}


@dataclass
class Chapter:
    idx: int
    label: str
    part: str | None = None
    volume: str | None = None
    title: str | None = None
    paragraphs: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------- cleaning


def gutenberg_body(text: str) -> str:
    """Text between the *** START OF ... *** and *** END OF ... *** markers."""
    start = re.search(r"^\*\*\* ?START OF.*?\*\*\*\s*$", text, re.M)
    end = re.search(r"^\*\*\* ?END OF.*?\*\*\*\s*$", text, re.M)
    body = text[start.end() if start else 0 : end.start() if end else len(text)]
    return body.replace("\r\n", "\n").replace("﻿", "")


def strip_illustrations(text: str, keep: re.Pattern) -> str:
    """Remove [Illustration ...] blocks (with nested brackets). If a block contains a
    line that looks like a heading (some editions put 'Chapter I.' inside the
    illustration caption), that heading line is kept."""
    out, i = [], 0
    while True:
        j = text.find("[Illustration", i)
        if j == -1:
            out.append(text[i:])
            break
        out.append(text[i:j])
        depth, k = 0, j
        while k < len(text):
            if text[k] == "[":
                depth += 1
            elif text[k] == "]":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        block = text[j + 1 : k]
        for line in block.split("\n"):
            line = line.strip().rstrip("]")
            if keep.match(line):
                out.append("\n\n" + line + "\n\n")
        i = k + 1
    return "".join(out)


def split_blocks(text: str) -> list[str]:
    """Blank-line separated blocks, inner line breaks preserved."""
    return [b for b in re.split(r"\n[ \t]*\n", text) if b.strip()]


def unwrap(block: str) -> str:
    lines = [ln.strip() for ln in block.split("\n")]
    return re.sub(r"[ \t]+", " ", " ".join(ln for ln in lines if ln)).strip()


# ---------------------------------------------------------------- structure


def _compile(s: dict) -> dict[str, re.Pattern | None]:
    return {k: re.compile(s[k]) if s.get(k) else None for k in ("heading", "part", "extra", "volume")}


def structure_for(book: Book) -> dict:
    s = dict(DEFAULT_STRUCTURE)
    s.update(KIND_DEFAULTS.get(book.kind, {}))
    s.update(book.structure or {})
    return s


def classify(line: str, pats: dict) -> str | None:
    if pats["volume"] is not None and pats["volume"].match(line):
        return "volume"
    if pats["part"] is not None and pats["part"].match(line):
        return "part"
    if pats["heading"].match(line):
        return "chapter"
    if pats["extra"] is not None and pats["extra"].match(line):
        return "chapter"
    return None


def title_from_label(label: str) -> str | None:
    """The heading line can carry the title: "CHAPTER 1. Loomings.", "CHAPTER I—M. MYRIEL"."""
    m = re.match(rf"^(?:CHAPTER|Chapter|SCENE)\s+{NUM}\b\.?\s*[.—:-]?\s*(.+)$", label)
    return m.group(1).strip() if m and re.search(r"[A-Za-z]", m.group(1)) else None


def is_listy(block: str, any_heading: re.Pattern) -> bool:
    """TOC / list of illustrations: most lines indented or heading-like or page-numbered."""
    lines = [ln for ln in block.split("\n") if ln.strip()]
    if len(lines) < 2:
        return False
    listy = sum(
        1 for ln in lines
        if ln.startswith("  ") or any_heading.match(ln.strip()) or re.search(r"\s{3,}\d+\s*$", ln)
    )
    return listy / len(lines) >= 0.5


_TITLE_BAD_START = tuple("“‘\"'_([—-")


def looks_like_title(block: str) -> bool:
    t = unwrap(block)
    return (
        len(block.strip().split("\n")) <= 2
        and 0 < len(t) <= 70
        and not t.startswith(_TITLE_BAD_START)
        and not t.endswith(("?", "!", ",", ";", ":", "”", "’"))
        and (t[0].isupper() or t[0].isdigit())
        and len(t.split()) <= 12
    )


def segment(book: Book, raw: str) -> list[Chapter]:
    s = structure_for(book)
    pats = _compile(s)
    min_chars = s["min_chars"]

    body = gutenberg_body(raw)
    any_heading = re.compile("|".join(p.pattern for p in pats.values() if p is not None))
    body = strip_illustrations(body, any_heading)

    if s.get("start_at"):
        ms = list(re.finditer(s["start_at"], body, re.M))
        m = ms[s.get("start_occurrence", 1) - 1] if len(ms) >= s.get("start_occurrence", 1) else None
        if not m:
            raise ValueError(f"{book.slug}: start_at {s['start_at']!r} not found")
        body = body[m.start():]
    if s.get("end_at"):
        m = re.search(s["end_at"], body, re.M)
        if m:
            body = body[: m.start()]

    blocks = split_blocks(body)
    # tag blocks: heading kinds are single-line blocks matching a heading pattern
    tagged: list[tuple[str | None, str]] = []
    for b in blocks:
        lines = b.strip().split("\n")
        first = lines[0].strip()
        # heading alone or with a one-line title; a title wrapped over up to 3 lines only when it is
        # all capitals (Don Quixote: "CHAPTER II." / "WHICH TREATS OF THE FIRST SALLY ... FROM" / "HOME")
        short = len(lines) <= 2 or (len(lines) <= 4 and all(ln.strip().isupper() for ln in lines[1:]))
        kind = classify(first, pats) if short else None
        if kind and "\n" in b.strip():
            # heading + title on the next line in the same block: split
            head, rest = b.strip().split("\n", 1)
            tagged.append((kind, head.strip()))
            tagged.append(("title?", rest.strip()))
        else:
            tagged.append((kind, b))

    # chars of prose following each heading until the next heading of any kind
    # (list-like blocks such as tables of contents don't count as prose)
    HEAD = ("volume", "part", "chapter")
    n = len(tagged)
    follow = [0] * n
    acc = 0
    for i in range(n - 1, -1, -1):
        kind, b = tagged[i]
        if kind in HEAD:
            follow[i] = acc
            acc = 0
        elif not is_listy(b, any_heading):
            acc += len(b)

    # a volume/part heading is real if substantial text or a real chapter follows soon
    def real_heading(i: int) -> bool:
        kind = tagged[i][0]
        if kind == "chapter":
            return follow[i] >= min_chars
        if kind in ("volume", "part"):
            if follow[i] >= min_chars:
                return True
            for j in range(i + 1, min(n, i + 5)):
                k = tagged[j][0]
                if k == "chapter":
                    return real_heading(j)
                if k == kind or (kind == "part" and k == "volume"):
                    return False
            return False
        return False

    first_real = next((i for i in range(n) if tagged[i][0] in HEAD and real_heading(i)), None)
    if first_real is None:
        raise ValueError(f"{book.slug}: no chapter headings found; add structure overrides in books.yaml")

    chapters: list[Chapter] = []
    volume: str | None = None
    part: str | None = None
    cur: Chapter | None = None
    expect = None  # what a following short line would be the title of: "chapter" | "part" | "volume"
    for i in range(first_real, n):
        kind, b = tagged[i]
        if kind in HEAD:
            if not real_heading(i):
                continue  # stray TOC-like heading inside the text: drop
            label = unwrap(b)
            if kind == "volume":
                volume, part, cur = label, None, None
            elif kind == "part":
                part, cur = label, None  # text right after a part heading -> implicit chapter
            else:
                cur = Chapter(idx=len(chapters), label=label, part=part, volume=volume,
                              title=title_from_label(label))
                chapters.append(cur)
            expect = None if (kind == "chapter" and cur.title) else kind
            continue
        if expect and looks_like_title(b) and (expect != "chapter" or s["titles"]):
            t = unwrap(b)
            if expect == "chapter":
                cur.title = t
            elif expect == "part":
                part = f"{part} {t}"
            else:
                volume = f"{volume} {t}"
            expect = None
            continue
        expect = None
        if cur is None:
            cur = Chapter(idx=len(chapters), label=part or volume or "Front", part=part, volume=volume)
            chapters.append(cur)
        cur.paragraphs.extend(make_paragraphs(b, book.kind))

    if book.kind == "play":
        assign_speakers(chapters)
    return [c for c in chapters if c.paragraphs]


_SPEAKER = re.compile(r"^([A-Z][A-Z’'\.\- ]{1,40}[A-Z])\.$")


_INLINE_SPEAKER = re.compile(r"^([A-Z][A-Z’'\- ]{1,40}[A-Z])\.\s+(.+)$")


def assign_speakers(chapters: list[Chapter]) -> None:
    """Plays: a verse block without a speaker tag (e.g. after a stage direction) is
    spoken by the previous speaker; 'ROMEO. Nurse, ...' carries an inline tag."""
    for ch in chapters:
        if ch.label.startswith("Dramatis"):
            for p in ch.paragraphs:
                p["kind"] = "cast_list"  # useful input for cast discovery (S0)
            continue
        last = None
        for p in ch.paragraphs:
            if p["kind"] == "speech":
                last = p["speaker"]
            elif p["kind"] == "text":
                m = _INLINE_SPEAKER.match(p["text"])
                if m:
                    p.update(kind="speech", speaker=m.group(1).strip(), text=m.group(2))
                    last = p["speaker"]
                elif last:
                    p.update(kind="speech", speaker=last, speaker_inferred=True)


def make_paragraphs(block: str, kind: str) -> list[dict]:
    lines = [ln for ln in block.strip("\n").split("\n")]
    if kind == "play":
        first = lines[0].strip()
        m = _SPEAKER.match(first)
        if m and len(lines) > 1:
            return [{"kind": "speech", "speaker": m.group(1).strip(), "text": unwrap("\n".join(lines[1:]))}]
        if lines[0].startswith(" ") or first.startswith(("[", "Enter", "Exit", "Exeunt")):
            return [{"kind": "stage", "text": unwrap(block)}]
    text = unwrap(block)
    if re.fullmatch(r"[\*\s\.]+", text):  # "* * * * *" separators
        return []
    return [{"kind": "text", "text": text}]


# ---------------------------------------------------------------- build


_enc = None


def count_tokens(text: str) -> int:
    global _enc
    if _enc is None:
        import tiktoken
        _enc = tiktoken.get_encoding("o200k_base")
    return len(_enc.encode(text, disallowed_special=()))


MAX_PARA_TOKENS = 320  # longer paragraphs are split into sentence groups for finer evidence
_ABBREVS = {"mr", "mrs", "ms", "dr", "st", "m", "mme", "mlle", "no", "vs", "messrs", "capt", "col",
            "gen", "rev", "prof", "sir", "lt", "sgt", "jr", "sr", "co", "p.m", "a.m", "i.e", "e.g"}
_SENT_END = re.compile(r"[.!?][”’\"')_\]]*\s+(?=[“‘\"'(_A-Z])")


def split_sentences(text: str) -> list[str]:
    out, last = [], 0
    for m in _SENT_END.finditer(text):
        if text[m.start()] == ".":
            word = re.search(r"([\w.]+)$", text[last:m.start()])
            w = word.group(1).lower() if word else ""
            if w in _ABBREVS or (len(w) == 1 and w.isalpha()):  # Mr. / initials "J. M. Barrie"
                continue
        end = m.end() - len(m.group(0)) + len(m.group(0).rstrip())
        out.append(text[last:end].strip())
        last = m.end()
    out.append(text[last:].strip())
    return [x for x in out if x]


def split_long(p: dict) -> list[dict]:
    """Split a paragraph over MAX_PARA_TOKENS into pieces of whole sentences.
    Pieces after the first carry cont=True (same source paragraph, for the reader view)."""
    if count_tokens(p["text"]) <= MAX_PARA_TOKENS:
        return [p]
    pieces, buf, buf_tok = [], [], 0
    target = MAX_PARA_TOKENS * 0.75
    for sent in split_sentences(p["text"]):
        t = count_tokens(sent)
        if buf and buf_tok + t > target:
            pieces.append(" ".join(buf))
            buf, buf_tok = [], 0
        buf.append(sent)
        buf_tok += t
    if buf:
        pieces.append(" ".join(buf))
    return [dict(p, text=t, **({"cont": True} if i else {})) for i, t in enumerate(pieces)]


def build_book(book: Book) -> dict:
    raw = book.raw_path.read_text(encoding="utf-8")
    chapters = segment(book, raw)
    out_dir = book.work_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    pid = 0
    ch_meta = []
    total_tokens = 0
    with open(out_dir / "paragraphs.jsonl", "w", encoding="utf-8") as fh:
        for ch in chapters:
            first = pid + 1
            ch_tokens = 0
            n_par = 0
            for p in ch.paragraphs:
                for piece in split_long(p):
                    pid += 1
                    n_par += 1
                    tok = count_tokens(piece["text"])
                    ch_tokens += tok
                    rec = {"id": f"p{pid:05d}", "ch": ch.idx, **piece, "tokens": tok}
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            total_tokens += ch_tokens
            ch_meta.append({
                "idx": ch.idx, "id": f"ch{ch.idx:03d}", "volume": ch.volume, "part": ch.part, "label": ch.label,
                "title": ch.title, "p_first": f"p{first:05d}", "p_last": f"p{pid:05d}",
                "n_paragraphs": n_par, "tokens": ch_tokens,
            })

    info = {
        "id": book.id, "slug": book.slug, "title": book.title, "author": book.author,
        "kind": book.kind, "group": book.group, "narrator": book.narrator,
        "source": f"https://www.gutenberg.org/ebooks/{book.id}",
        "n_chapters": len(ch_meta), "n_paragraphs": pid, "n_tokens": total_tokens,
        "chapters": ch_meta,
    }
    (out_dir / "book.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    return info
