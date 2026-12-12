"""Portrait prompts for the profiled characters of a book.

Reads the exported graph (web/public/data/<slug>/graph.json), condenses each profiled character's stated appearance
into a visual prompt with a cheap LLM, adds a per-book illustration style, and writes
web/public/data/<slug>/portraits/prompts.json. Step 2 (scripts/gen_portraits.py) renders them with FLUX 3.1 through OpenRouter.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel

from .config import Book
from .export import WEB_DATA
from .llm import LLMClient
from .s0_cast import load_prompt

# One style per book keeps the cast consistent. Generic period styles only: no artist or studio names.
STYLE = {
    "default": "storybook illustration, watercolour and pen-and-ink, soft muted colours, fine linework, "
               "plain warm paper texture, gentle lighting",
    "peter-pan": "Edwardian storybook illustration, watercolour and pen-and-ink, soft muted colours, "
                 "fine linework, warm paper texture, gentle lighting",
    "alice-in-wonderland": "Victorian storybook illustration, watercolour over detailed pen-and-ink crosshatching, "
                           "soft muted colours, warm paper texture, gentle lighting",
}


class PortraitPrompt(BaseModel):
    prompt: str
    background: str
    stated_details: int


class PortraitReview(BaseModel):
    ok: bool
    problems: str = ""
    prompt: str
    background: str


def _strip_cites(text: str) -> str:
    return re.sub(r"\s*\[e\d+\](\[e\d+\])*", "", text or "").strip()


# Dated or derogatory words from the source text, replaced before and after prompting.
WORD_FIX = {r"\bmidget-like\b": "very small", r"\bmidgets?\b": "very small person", r"\bredskins?\b": "tribe members",
            r"\bpiccaninn(y|ies)\b": "tribe",
            # "skeleton leaves" are lacy dried leaves; image models paint a ribcage
            r"\bskeleton leaves\b": "lacy dried leaves", r"\bskeleton leaf\b": "lacy dried leaf",
            # image APIs refuse undressed figures (FLUX blocked the Peter Pan mermaids as adult content)
            r"\b(bare-(shouldered|chested|breasted)|naked|nude)\b": "modestly dressed"}

# How scripts/gen_portraits.py renders the prompts: FLUX 3.1 on OpenRouter, provider pinned.
RENDER = {"backend": "openrouter", "model": "black-forest-labs/flux-3-1-image", "provider": "black-forest-labs",
          "settings": {"resolution": "1K", "quality": "low", "output_format": "jpeg"},
          "price_per_image": 0.0075}


def neutral(text: str) -> str:
    for pat, rep in WORD_FIX.items():
        text = re.sub(pat, rep, text, flags=re.I)
    return text


def character_brief(c: dict, ev: dict, last_ch: int) -> str:
    traits = [ev[i] for i in c.get("physical", []) if i in ev and not ev[i].get("temporary")]
    # Paint the character as they are for most of the story: drop details from the final chapter
    # (Wendy grown up) unless that is all the text gives.
    earlier = [e for e in traits if e["ch"] < last_ch]
    lasting = list(dict.fromkeys(neutral(e["trait"]) for e in (earlier or traits)))[:20]
    return "\n".join([
        f"NAME: {neutral(c['name'])}",
        f"KIND: {c['kind']}, gender {c['gender']}",
        f"ROLE: {neutral(c.get('role') or c['description'])}",
        f"SUMMARY: {neutral(_strip_cites(c.get('summary'))) or '-'}",
        "STATED DETAILS:\n" + ("\n".join(f"- {t}" for t in lasting) or "- none"),
    ])


def split_prompt(full: str) -> tuple[str, str]:
    """'<subject> Background: <bg>. Style: <style>.' -> (subject, bg)."""
    body = full.split(" Style:")[0]
    subject, _, bg = body.partition(" Background: ")
    return subject.strip(), bg.strip().rstrip(".")


def review_prompt(client: LLMClient, system: str, book: Book, it: dict, style: str) -> bool:
    """Second model checks one prompt for caricature and unsafe content; rewrites it in place if flagged."""
    subject, bg = split_prompt(it["prompt"])
    msg = f"BOOK: {book.title} by {book.author}\nCHARACTER: {it['name']}\n\nPROMPT: {subject}\nBACKGROUND: {bg}"
    try:
        r = client.complete([{"role": "system", "content": system}, {"role": "user", "content": msg}],
                            schema=PortraitReview).parsed
    except Exception as e:  # keep the prompt unreviewed; `--review-only` retries it later
        print(f"   review failed for {it['id']} {it['name']}: {str(e)[:200]}")
        return False
    it["reviewed"] = True
    if r.ok:
        return False
    it["prompt"] = neutral(f"{r.prompt} Background: {r.background.rstrip('.')}. Style: {style}.")
    it["review"] = r.problems
    return True


def build_prompts(book: Book, workers: int = 6, only: list[str] | None = None, review_only: bool = False) -> dict:
    """Write portraits/prompts.json: one image prompt per profiled character, each checked by a second model.

    only:        regenerate just these character ids and keep the other prompts as they are.
    review_only: keep every prompt and only run the review on prompts that have not been reviewed yet.
    The result's "changed" lists ids whose prompt the review rewrote (re-render those).
    """
    g = json.loads((WEB_DATA / book.slug / "graph.json").read_text(encoding="utf-8"))
    ev = {e["id"]: e for e in g["evidence"]}
    last_ch = len(g["chapters"]) - 1
    chars = [c for c in g["characters"] if c.get("role")]  # the S5-profiled characters
    client = LLMClient("portrait_prompt")
    system = load_prompt("portrait")
    reviewer, review_system = LLMClient("portrait_review"), load_prompt("portrait_review")
    style = STYLE.get(book.slug, STYLE["default"])

    def one(c: dict) -> dict:
        msg = f"BOOK: {book.title} by {book.author}\n\n{character_brief(c, ev, last_ch)}"
        r = client.complete([{"role": "system", "content": system}, {"role": "user", "content": msg}],
                            schema=PortraitPrompt)
        p = r.parsed
        square = c["kind"] in ("animal", "creature") or c["kind"] == "group"
        return {"id": c["id"], "name": c["name"], "kind": c["kind"],
                "prompt": neutral(f"{p.prompt} Background: {p.background}. Style: {style}."),
                "stated_details": p.stated_details, "aspect_ratio": "1:1" if square else "4:5"}

    d = WEB_DATA / book.slug / "portraits"
    kept = {}
    if (only or review_only) and (d / "prompts.json").exists():
        kept = {p["id"]: p for p in json.loads((d / "prompts.json").read_text(encoding="utf-8"))["portraits"]}
    todo = [c for c in chars if not kept or c["id"] not in kept or (only and c["id"] in only)]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        fresh = {x["id"]: x for x in ex.map(one, todo)}
    items = [fresh.get(c["id"]) or kept[c["id"]] for c in chars]
    pending = [it for it in items if it["id"] in fresh or not it.get("reviewed")]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        flags = list(ex.map(lambda it: review_prompt(reviewer, review_system, book, it, style), pending))
    changed = [it["id"] for it, f in zip(pending, flags) if f]
    out = {"book": book.slug, "style": style, **RENDER, "portraits": items}
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "prompts.json.tmp"
    tmp.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(d / "prompts.json")
    return {**out, "changed": changed, "fresh": sorted(fresh)}
