"""S0: cast discovery.

1. Deterministic name candidates (capitalised sequences with counts), free.
2. One long-context LLM call over the whole book: canonical names + aliases.
3. Deterministic alias mention counts; ids assigned in order of first mention.

Output: data/work/<slug>/s0_cast.json
"""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field

from .bookdata import BookData
from .config import CONFIG_DIR, Book
from .llm import LLMClient

HONORIFICS = (
    "Mr|Mrs|Miss|Ms|Dr|Sir|Lady|Lord|Captain|Capt|Aunt|Uncle|Madame|Mme|Mademoiselle|Mlle|Monsieur|M"
    "|Father|Mother|Brother|Sister|Prince|Princess|Count|Countess|King|Queen|Duke|Duchess|Colonel"
    "|General|Professor|Judge|Squire|Mistress|Master|Old|Little|Saint|St"
)
_CAND = re.compile(
    rf"\b(?:(?:{HONORIFICS})\.?\s+)?(?:[A-Z][a-zà-ÿ’']+|[A-Z]\.)(?:[\s-]+(?:de |von |van |la |le )?[A-Z][a-zà-ÿ’']+)*"
)
_STOP = set("""I The A An And But Or If In On At To Of For With By From As So Then When What Who Why How
Where There Here This That These Those It Its He She They We You His Her Their Our Your My Me Him
Them Us Oh O Ah Yes No Not Now Well Indeed Chapter CHAPTER Book Part Volume Mr Mrs Miss Sir Lady
Lord God Heaven Christ Christian English French Sunday Monday Tuesday Wednesday Thursday Friday
Saturday January February March April May June July August September October November December
Do Did Does Is Was Were Are Be Been Have Had Has Will Would Shall Should Can Could May Might Must
Let Come Go Good Very Some All Any Every Each One Two Three First Last Never Ever Only Just Even
Still Yet Upon After Before While Though Although Because Since Until Unless Into Out Over Under
Why Perhaps Alas Hush Dear Poor Ay Nay Thou Thee Thy Thine Ye""".split())


_LEAD = set("""But Then And Or So When If The A An Oh Ah O Yes No Now Well Said Poor Dear Why How
What Here There Of To In On At For By With As That This Do Did Let""".split())


def name_candidates(bd: BookData, min_count: int = 3, top: int = 250) -> list[tuple[str, int]]:
    counts: Counter[str] = Counter()
    for p in bd.paragraphs:
        text = p["text"]
        for m in _CAND.finditer(text):
            s = re.sub(r"[’']s$", "", m.group(0).strip())
            if re.match(r"^I[’'](?:ll|m|ve|d)$", s):
                continue
            start = m.start()
            words = s.split()
            while len(words) > 1 and words[0] in _LEAD:
                start += len(words[0]) + 1
                words = words[1:]
            s = " ".join(words)
            # skip sentence-initial single words (likely ordinary capitalised words)
            before = text[max(0, start - 3):start]
            single = " " not in s and "-" not in s
            if single and (start == 0 or re.search(r"[.!?“\"‘]\s*$", before)):
                continue
            if s in _STOP or s.split()[0] in ("The", "A", "An") and len(s.split()) == 1:
                continue
            counts[s] += 1
        if p.get("speaker"):
            counts[p["speaker"].title()] += 1
    return [(n, c) for n, c in counts.most_common(top) if c >= min_count]


class CastMember(BaseModel):
    name: str
    aliases: list[str]
    kind: Literal["person", "animal", "creature", "group", "other"]
    gender: Literal["male", "female", "unknown", "mixed"]
    description: str
    importance: Literal["major", "supporting", "minor"]


class Cast(BaseModel):
    characters: list[CastMember] = Field(description="Every character in the book")


def load_prompt(name: str, **vars: str) -> str:
    text = (CONFIG_DIR / "prompts" / f"{name}.md").read_text(encoding="utf-8")
    for k, v in vars.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("’", "'")).strip()


_HON_RE = re.compile(rf"^(?:{HONORIFICS})\.?\s+")


def is_name(alias: str) -> bool:
    """Proper-name-like alias ('Tink', 'Captain Hook', 'the Never bird') vs. an epithet
    ('mother', 'the boy', 'my little man')."""
    a = alias.strip()
    if re.match(r"^(?:the|The)\s+", a):
        rest = re.sub(r"^(?:the|The)\s+", "", a)
        return bool(rest) and rest[0].isupper()
    return bool(a) and a[0].isupper() and not re.match(r"^(?:My|Our|His|Her|Their|Your|Poor|Dear|Old)\b", a)


def name_pattern(name: str) -> re.Pattern:
    n = re.escape(_norm(name))
    flags = re.I if re.match(r"^(?:the|The)\s", name) else 0  # "the lost boys" / "The Lost Boys"
    return re.compile(r"(?<![\w])" + n + r"(?![\w])", flags)


def alias_stats(bd: BookData, names: list[str]) -> tuple[int, str | None]:
    """Mentions of any of the names (whole words) and the first paragraph id mentioning one."""
    pats = [name_pattern(n) for n in names if len(n) > 1]
    upper = {_norm(n).upper() for n in names}
    total, first = 0, None
    for p in bd.paragraphs:
        t = _norm(p["text"])
        hits = sum(len(pt.findall(t)) for pt in pats)
        if p.get("speaker") in upper:
            hits += 1
        if hits and first is None:
            first = p["id"]
        total += hits
    return total, first


def normalize_cast(bd: BookData, members: list[dict]) -> tuple[list[dict], list[str]]:
    """Derive short names, split names/epithets, drop shared aliases, count mentions."""
    chars = []
    for m in members:
        aliases = [a.strip() for a in dict.fromkeys(m["aliases"]) if a.strip() and a.strip() != m["name"]]
        chars.append({**m, "aliases": aliases})

    # derived short forms of the canonical name: "Wendy Darling" -> "Wendy"; "Captain Hook" -> "Hook".
    # A word that also occurs in lowercase in the book is an ordinary word ("Great", "Lean"): skipped.
    lower_words = {w for p in bd.paragraphs for w in re.findall(r"\b[a-z][a-z'’-]+\b", p["text"])}

    def derived(c: dict) -> list[str]:
        n = c["name"]
        if c["kind"] not in ("person", "animal", "creature") or not is_name(n) or n.lower().startswith("the "):
            return []
        out = []
        stripped = _HON_RE.sub("", n)
        if stripped != n and " " not in stripped:
            out.append(stripped)
        words = stripped.split()
        if len(words) >= 2 and not words[0].endswith(".") and not re.search(r"[’']s?$", words[0]):
            out.append(words[0])
        return [w for w in out if w.lower() not in lower_words]

    owners: dict[str, set[int]] = {}
    for i, c in enumerate(chars):
        for n in [c["name"], *c["aliases"]]:
            owners.setdefault(n.lower(), set()).add(i)
    candidates = {i: derived(c) for i, c in enumerate(chars)}
    derived_owners: dict[str, set[int]] = {}
    for i, ds in candidates.items():
        for d in ds:
            derived_owners.setdefault(d.lower(), set()).add(i)
    for i, ds in candidates.items():
        for d in dict.fromkeys(ds):
            k = d.lower()
            if derived_owners[k] == {i} and owners.get(k, {i}) == {i} and d not in chars[i]["aliases"] \
                    and d != chars[i]["name"]:
                chars[i]["aliases"].append(d)
                owners.setdefault(k, set()).add(i)

    ambiguous = sorted({k for k, v in owners.items() if len(v) > 1})
    out = []
    for c in chars:
        aliases = [a for a in c["aliases"] if a.lower() not in ambiguous]
        names = [a for a in aliases if is_name(a)]
        epithets = [a for a in aliases if not is_name(a)]
        mentions, first = alias_stats(bd, [c["name"], *names])
        if mentions == 0:
            # described rather than named ("her sister"): keep if an epithet occurs in the text
            ep_mentions, first = alias_stats(bd, [e for e in epithets if len(e.split()) >= 2])
            if ep_mentions == 0:
                continue  # never mentioned at all: likely hallucinated or not a character
        out.append({**c, "aliases": names, "epithets": epithets, "mentions": mentions, "first_pid": first})
    return out, ambiguous


def run_s0(book: Book, force: bool = False, models: list[str] | None = None,
           out_name: str = "s0_cast.json") -> dict:
    out_path = book.work_dir / out_name
    if out_path.exists() and not force:
        return json.loads(out_path.read_text(encoding="utf-8"))
    bd = BookData(book)
    cands = name_candidates(bd)
    narrator_hint = (f"This book has a first-person narrator: {book.narrator}." if book.narrator else "")
    system = load_prompt("s0_cast", narrator_hint=narrator_hint)
    user = (
        f"BOOK: {book.title} by {book.author}\n\n=== FULL TEXT ===\n{bd.full_text()}\n=== END OF TEXT ===\n\n"
        "NAME CANDIDATES (automatic, noisy): "
        + "; ".join(f"{n} ({c})" for n, c in cands)
    )
    res = LLMClient("s0_cast", models=models).complete(
        [{"role": "system", "content": system}, {"role": "user", "content": user}], schema=Cast)
    cast: Cast = res.parsed

    chars, ambiguous = normalize_cast(bd, [m.model_dump() for m in cast.characters])
    # order by first mention, then assign ids
    chars.sort(key=lambda c: (c["first_pid"], -c["mentions"]))
    for i, c in enumerate(chars, 1):
        c["id"] = f"c{i:03d}"
    data = {
        "book": book.slug, "model": res.model, "usage": res.usage,
        "candidates": cands, "ambiguous_aliases": ambiguous,
        "characters": [{"id": c.pop("id"), **c} for c in chars],
    }
    out_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data
