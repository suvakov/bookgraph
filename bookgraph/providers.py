"""List OpenRouter provider endpoints for every model in config/models.yaml, cheapest first,
so the provider can be pinned manually (`model@tag`).

Cost per call is estimated with the stage's measured average input/output tokens (from the call
log), so output-heavy stages rank providers by output price.
"""
from __future__ import annotations

import os
import sqlite3

import httpx

from .config import CACHE_DIR, load_models, ssl_context

API = "https://openrouter.ai/api/v1/models/{model}/endpoints"
DEFAULT_MIX = (4000, 2000)  # prompt, completion tokens per call when nothing is logged yet


def stage_mix() -> dict[str, tuple[float, float]]:
    db = CACHE_DIR / "llm.sqlite"
    if not db.exists():
        return {}
    rows = sqlite3.connect(str(db)).execute(
        "SELECT stage, AVG(prompt_tokens), AVG(completion_tokens) FROM calls "
        "WHERE cached=0 AND ok=1 AND prompt_tokens>0 GROUP BY stage").fetchall()
    return {st: (pt, ct) for st, pt, ct in rows}


def endpoints(model: str, client: httpx.Client) -> list[dict]:
    r = client.get(API.format(model=model))
    r.raise_for_status()
    return r.json()["data"]["endpoints"]


def report(stages: list[str] | None = None) -> str:
    cfg = load_models()
    mix = stage_mix()
    key = os.environ.get("OPENROUTER_API_KEY", "")
    out = []
    with httpx.Client(headers={"Authorization": f"Bearer {key}"}, timeout=30, verify=ssl_context()) as cl:
        for st, conf in cfg["stages"].items():
            if stages and st not in stages:
                continue
            pt, ct = mix.get(st, DEFAULT_MIX)
            needs_reasoning = "reasoning" in (conf.get("extra") or {})
            out.append(f"\n## {st}  (avg call: {pt:,.0f} in / {ct:,.0f} out tokens)")
            for spec in conf["models"]:
                if not spec.startswith("openrouter:"):
                    continue
                model, _, pinned = spec.split(":", 1)[1].partition("@")
                try:
                    eps = endpoints(model, cl)
                except httpx.HTTPError as e:
                    out.append(f"  {spec}: cannot list endpoints ({e})")
                    continue
                rows = []
                for e in eps:
                    p = e["pricing"]
                    sp = set(e.get("supported_parameters") or [])
                    ok = "structured_outputs" in sp and (not needs_reasoning or "reasoning" in sp) \
                        and e.get("status", 0) == 0
                    cost = (pt * float(p["prompt"]) + ct * float(p["completion"])) * 1000
                    rows.append((not ok, cost, e, p))
                rows.sort(key=lambda r: (r[0], r[1]))
                out.append(f"  {spec}" + ("" if pinned else "   <-- NOT PINNED"))
                for bad, cost, e, p in rows[:6]:
                    mark = "*" if e.get("tag") == pinned else " "
                    out.append(
                        f"   {mark} {e.get('tag', '?'):<28} ${cost:7.4f}/1k calls  in {float(p['prompt'])*1e6:.3f}"
                        f"  out {float(p['completion'])*1e6:.3f}  ctx {e.get('context_length')}"
                        f"{'  (missing required params / down)' if bad else ''}")
                best_ok = next((r for r in rows if not r[0]), None)
                if best_ok and best_ok[2].get("tag") != pinned:
                    out.append(f"     suggestion: {spec.split('@')[0]}@{best_ok[2].get('tag')}")
    return "\n".join(out)
