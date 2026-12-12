"""Method description for the web app's "How this was made" page: per stage, the models in order (primary,
then fallbacks) with provider and price, call settings, the system prompts, the JSON schemas the model must
answer in, and the fixed parameters. Built from the live config and code, so it can't drift from what runs.

Written to web/public/data/method.json by `bookgraph export` (one file for all books).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .config import CONFIG_DIR, load_models

# stage -> (models.yaml stage, prompt files, schema classes "module:Class", what the user message holds)
STAGES = {
    "s0": ("s0_cast", ["s0_cast"], ["s0_cast:Cast"],
           "The whole book as numbered paragraphs (up to ~1M tokens) and the narrator, if there is one."),
    "s1": ("s1_extract", ["s1_extract"], ["s1_extract:Extraction"],
           "One chunk of ~3,000 tokens with paragraph ids, the two paragraphs before it for context, and the "
           "cast list (characters named nearby plus all main characters) with aliases."),
    "s2": (None, [], [], None),
    "s3": ("s3_resolve", ["s3_resolve"], ["s3_resolve:Decisions"],
           "A batch of unresolved names, each with the passages it appears in and the candidate characters."),
    "s4": (None, [], [], None),
    "s5": ("s5_synthesize", ["s5_relation", "s5_character"],
           ["s5_synthesize:RelationSynthesis", "s5_synthesize:CharacterSynthesis"],
           "For a pair: up to 45 verified evidence items (quote, kind, chapter, sentiment) with their ids, spread "
           "over the book. For a character: their evidence, physical descriptions and main relationships."),
    "s6": ("s6_refine", ["s6_refine_global"], ["s6_refine:Corrections"],
           "The whole book as numbered paragraphs plus the current draft graph (characters, relationships with "
           "types and labels). The model answers with patches, not a rewritten graph."),
    "portraits": ("portrait_prompt", ["portrait", "portrait_review"],
                  ["portraits:PortraitPrompt", "portraits:PortraitReview"],
                  "A character's role, summary and the physical descriptions quoted from the book (with chapters); "
                  "the reviewer gets the finished prompt and the same quotes."),
}


def _prices() -> dict[str, str]:
    """'model@provider' -> '0.05 / 0.20' from the trailing comments in models.yaml."""
    out = {}
    for line in (CONFIG_DIR / "models.yaml").read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*-\s*(\S+:\S+)\s*#\s*(free|[\d.]+\s*/\s*[\d.]+)", line)
        if m:
            out[m.group(1).split(":", 1)[1]] = m.group(2).replace(" ", "")
    return out


def _model(spec: str, prices: dict, role: str) -> dict:
    from .export import model_label
    body = spec.split(":", 1)[1]
    mid, _, provider = body.partition("@")
    price = prices.get(body) or ("free" if mid.endswith(":free") else None)
    if price and price != "free":
        i, o = price.split("/")
        price = f"${i} in / ${o} out per M tokens"
    return {"label": model_label(spec), "id": mid, "provider": provider or None, "role": role, "price": price}


def _settings(cfg: dict, defaults: dict) -> dict:
    extra = cfg.get("extra", {})
    reasoning = extra.get("reasoning")
    if reasoning == {"enabled": False}:
        reasoning = "off"
    elif isinstance(reasoning, dict) and "effort" in reasoning:
        reasoning = f"effort {reasoning['effort']}"
    return {"max_tokens": cfg.get("max_tokens", defaults.get("max_tokens")),
            "temperature": defaults.get("temperature"), "reasoning": reasoning,
            "timeout_s": defaults.get("timeout_s"), "retries": defaults.get("max_retries"),
            "structured_output": "JSON schema, strict"}


def _schema(ref: str) -> dict:
    import importlib
    mod, cls = ref.split(":")
    c = getattr(importlib.import_module(f"bookgraph.{mod}"), cls)
    return {"name": cls, "schema": c.model_json_schema()}


def _params() -> dict[str, list[list[str]]]:
    from .s2_verify import FUZZY_MIN
    from .s5_synthesize import MAX_EVIDENCE
    return {
        "s1": [["Chunk size", "~3,000 tokens of whole paragraphs, never crossing a chapter"],
               ["Context", "2 preceding paragraphs (read-only) and the cast named in the last 3 chunks"],
               ["Every item needs", "a paragraph id and a verbatim quote"]],
        "s2": [["Exact", "quote found verbatim in the cited paragraph (quotes, dashes, case and spaces normalized)"],
               ["Fuzzy", f"partial-ratio similarity ≥ {FUZZY_MIN}% within the cited paragraph"],
               ["Stitched", "the quote's pieces found in order, with a dialogue tag left out"],
               ["Relocated", "found in another paragraph of the same chunk: the paragraph id is corrected"],
               ["Otherwise", "unverified: the item is dropped"]],
        "s3": [["Rule-based first", "exact alias, honorific-stripped and surname matches need no model"],
               ["Model decides", "only names left ambiguous, with their passages in front of it"]],
        "s4": [["Pair weight", "log(1 + distinct chunk × kind episodes), scaled to 0-1"],
               ["Sentiment", "mean of the item sentiments, per direction and per chapter"],
               ["Communities", "Louvain on the weighted graph"],
               ["Importance", "presence, mentions and weighted degree"]],
        "s5": [["Pairs", "every pair with at least 2 episodes; main characters get a portrait text"],
               ["Evidence shown", f"up to {MAX_EVIDENCE} items, spread over the book"],
               ["Citations", "every sentence must cite [e…] ids; ids not in the input are removed"],
               ["Main cast", "at most 25 characters get a written profile"]],
        "s6": [["Rounds", "up to 2; each round's fixes are applied before the next"],
               ["Verification", "every patch quote is checked like S2; unverified patches are dropped"],
               ["Removals", "kept only as marked doubts, never deleted"]],
        "portraits": [["Prompt", "only lasting traits stated in the book; final-chapter details only if nothing earlier"],
                      ["Review", "a second model rewrites prompts with caricature, sexualised or graphic content"]],
    }


def build_method() -> dict:
    cfg = load_models()
    defaults, prices, params = cfg.get("defaults", {}), _prices(), _params()
    out = {}
    for sid, (stage, prompts, schemas, user) in STAGES.items():
        entry: dict = {"params": params.get(sid, []), "input": user}
        if stage:
            sc = cfg["stages"][stage]
            entry["models"] = [_model(m, prices, "primary" if i == 0 else "fallback") for i, m in enumerate(sc["models"])]
            entry["settings"] = _settings(sc, defaults)
            if sid == "portraits":
                rc = cfg["stages"]["portrait_review"]
                entry["review_models"] = [_model(m, prices, "reviewer") for m in rc["models"]]
                entry["review_settings"] = _settings(rc, defaults)
        entry["prompts"] = [{"name": f"{p}.md", "text": (CONFIG_DIR / "prompts" / f"{p}.md").read_text(encoding="utf-8")}
                            for p in prompts]
        entry["schemas"] = [_schema(s) for s in schemas]
        out[sid] = entry
    return {"stages": out, "routing": "OpenRouter, each model pinned by hand to its cheapest provider "
                                      "that supports strict JSON schemas; no automatic fallback to other providers."}


def write_method(dest: Path) -> None:
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(build_method(), ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(dest)
