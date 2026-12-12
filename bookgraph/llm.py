"""LLM client for OpenAI-compatible APIs (OpenRouter, Ollama, LM Studio).

Features:
- per-stage model list with fallbacks (config/models.yaml)
- SQLite response cache: identical requests are never paid for twice
- per-provider rate limiter (requests/minute) + retries with backoff
- structured output via JSON schema, validated with Pydantic (one repair retry)
- call log with token usage and cost (OpenRouter reports cost per call)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from .config import CACHE_DIR, current_run, load_models, ssl_context

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class ModelUnavailable(LLMError):
    """Model should be skipped in favour of the next fallback."""


# ---------------------------------------------------------------- cache


class ResponseCache:
    def __init__(self, path=None):
        path = path or CACHE_DIR / "llm.sqlite"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS responses (
                key TEXT PRIMARY KEY, model TEXT, content TEXT, usage TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS calls (
                ts REAL, stage TEXT, model TEXT, cached INTEGER, prompt_tokens INTEGER,
                completion_tokens INTEGER, cost REAL, ok INTEGER, note TEXT);
            """
        )

    def get(self, key: str) -> tuple[str, dict] | None:
        with self._lock:
            row = self.db.execute(
                "SELECT content, usage FROM responses WHERE key=?", (key,)
            ).fetchone()
        return (row[0], json.loads(row[1] or "{}")) if row else None

    def put(self, key: str, model: str, content: str, usage: dict) -> None:
        with self._lock:
            self.db.execute(
                "INSERT OR REPLACE INTO responses VALUES (?,?,?,?,?)",
                (key, model, content, json.dumps(usage), time.time()),
            )
            self.db.commit()

    def delete(self, key: str) -> None:
        with self._lock:
            self.db.execute("DELETE FROM responses WHERE key=?", (key,))
            self.db.commit()

    def log_call(self, stage, model, cached, usage, ok=True, note=""):
        with self._lock:
            self.db.execute(
                "INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    time.time(), stage, model, int(cached),
                    usage.get("prompt_tokens"), usage.get("completion_tokens"),
                    usage.get("cost"), int(ok), note,
                ),
            )
            self.db.commit()

    def spend(self) -> list[tuple]:
        """(stage, model, calls, cached, prompt_tokens, completion_tokens, cost)"""
        with self._lock:
            return self.db.execute(
                """SELECT stage, model, COUNT(*), SUM(cached), SUM(prompt_tokens),
                          SUM(completion_tokens), SUM(cost)
                   FROM calls GROUP BY stage, model ORDER BY stage, model"""
            ).fetchall()


# ---------------------------------------------------------------- rate limiting


class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = max(1, per_minute)
        self.times: deque[float] = deque()
        self.lock = threading.Lock()

    def wait(self) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                while self.times and now - self.times[0] > 60:
                    self.times.popleft()
                if len(self.times) < self.per_minute:
                    self.times.append(now)
                    return
                sleep_for = 60 - (now - self.times[0]) + 0.05
            time.sleep(sleep_for)


# ---------------------------------------------------------------- schema helpers


def strict_schema(model: type[BaseModel]) -> dict:
    """Pydantic JSON schema adapted for OpenAI-style strict structured outputs:
    every object gets additionalProperties=false and all properties required."""
    schema = model.model_json_schema()

    def fix(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
            node.pop("default", None)
            for v in node.values():
                fix(v)
        elif isinstance(node, list):
            for v in node:
                fix(v)

    fix(schema)
    return schema


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.S)


def extract_json(text: str) -> str:
    """Strip markdown fences / leading prose around a JSON object."""
    t = _FENCE.sub("", text.strip())
    if t.startswith("{") or t.startswith("["):
        return t
    start, end = t.find("{"), t.rfind("}")
    return t[start : end + 1] if start != -1 and end > start else t


# ---------------------------------------------------------------- client


@dataclass
class Result:
    content: str
    parsed: Any
    model: str
    cached: bool
    usage: dict


_limiters: dict[str, RateLimiter] = {}
_limiters_lock = threading.Lock()


class LLMClient:
    def __init__(self, stage: str, cache: ResponseCache | None = None,
                 transport: httpx.BaseTransport | None = None, models: list[str] | None = None):
        cfg = load_models()
        if stage not in cfg["stages"]:
            raise KeyError(f"Stage {stage!r} not in config/models.yaml")
        self.stage = stage
        run = current_run()
        self.log_stage = f"{stage}@{run}" if run else stage  # `bookgraph spend` shows run costs apart
        self.defaults = cfg.get("defaults", {})
        self.providers = cfg["providers"]
        st = cfg["stages"][stage]
        self.models: list[str] = models or st["models"]
        # extra request fields for this stage, e.g. {"reasoning": {"effort": "low"}}
        self.extra: dict = st.get("extra", {}) or {}
        self.stage_max_tokens = st.get("max_tokens")
        self.stage_temperature = st.get("temperature")
        self.cache = cache or ResponseCache()
        self.http = httpx.Client(transport=transport, timeout=self.defaults.get("timeout_s", 300),
                                 verify=ssl_context())

    # -- provider plumbing
    def _provider(self, spec: str) -> tuple[str, str, dict, RateLimiter]:
        prov_name, model = spec.split(":", 1)
        model = model.split("@", 1)[0]  # "@provider-tag" pins an OpenRouter provider
        prov = self.providers[prov_name]
        base_url = prov.get("base_url") or os.environ.get(prov.get("base_url_env", ""), "")
        if not base_url:
            raise ModelUnavailable(f"No base_url configured for provider {prov_name}")
        key = prov.get("api_key") or os.environ.get(prov.get("api_key_env", ""), "")
        if not key:
            raise LLMError(
                f"Missing API key: set {prov.get('api_key_env')} in .env (see .env.example)"
            )
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if prov_name == "openrouter":
            headers["X-Title"] = os.environ.get("OPENROUTER_APP_TITLE", "BookGraph")
        # free models share a strict per-minute quota; paid models get a separate, higher one
        free = model.endswith(":free") or model.startswith("openrouter/free")
        lim_key = f"{prov_name}:{'free' if free else 'paid'}"
        rpm = prov.get("requests_per_minute_free", 20) if free else prov.get("requests_per_minute", 20)
        with _limiters_lock:
            lim = _limiters.setdefault(lim_key, RateLimiter(rpm))
        return model, base_url.rstrip("/") + "/chat/completions", headers, lim

    @staticmethod
    def cache_key(model: str, payload: dict) -> str:
        blob = json.dumps({"model": model, **payload}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode()).hexdigest()

    def _post(self, url, headers, body, limiter) -> dict:
        retries = self.defaults.get("max_retries", 6)
        last = ""
        for attempt in range(retries):
            limiter.wait()
            try:
                r = self.http.post(url, headers=headers, json=body)
            except httpx.TransportError as e:
                time.sleep(min(60, 2 ** attempt * 2))
                last = str(e)
                continue
            text = r.text
            if r.status_code == 200:
                try:
                    data = r.json()
                except json.JSONDecodeError:
                    # OpenRouter sends whitespace as keep-alive while the model works; a cut-off upstream call
                    # leaves a 200 with only that whitespace (seen on The Odyssey's S6). Retry like a 5xx.
                    last = f"HTTP 200 with no JSON body ({len(text)} chars: {text.strip()[:200]!r})"
                    time.sleep(min(60, 2 ** attempt * 2))
                    continue
                if "error" in data and not data.get("choices"):
                    last = json.dumps(data["error"])[:500]
                    time.sleep(min(60, 2 ** attempt * 2))
                    continue
                return data
            last = f"HTTP {r.status_code}: {text[:500]}"
            low = text.lower()
            if r.status_code in (400, 404) and ("model" in low or "endpoint" in low):
                raise ModelUnavailable(last)
            if r.status_code == 429 and ("per-day" in low or "per day" in low or "daily" in low):
                raise ModelUnavailable("daily quota exhausted: " + last)
            if r.status_code in (401, 402, 403):
                raise LLMError(last)  # bad key / no credits: don't hammer
            if r.status_code == 429 or r.status_code >= 500:
                wait = float(r.headers.get("retry-after", 0) or 0) or min(90, 2 ** attempt * 5)
                time.sleep(wait)
                continue
            raise LLMError(last)
        raise ModelUnavailable(f"giving up after {retries} attempts: {last}")

    # -- public API
    def complete(
        self,
        messages: list[dict],
        schema: type[T] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        use_cache: bool = True,
    ) -> Result:
        if temperature is None:
            temperature = self.stage_temperature if self.stage_temperature is not None \
                else self.defaults.get("temperature", 0.2)
        max_tokens = max_tokens or self.stage_max_tokens or self.defaults.get("max_tokens", 8000)
        errors = []
        for spec in self.models:
            try:
                return self._complete_one(spec, messages, schema, temperature, max_tokens, use_cache)
            except ModelUnavailable as e:
                errors.append(f"{spec}: {e}")
                self.cache.log_call(self.log_stage, spec, False, {}, ok=False, note=str(e)[:300])
        raise LLMError("All models failed for stage %s:\n  %s" % (self.stage, "\n  ".join(errors)))

    def _complete_one(self, spec, messages, schema, temperature, max_tokens, use_cache) -> Result:
        model, url, headers, limiter = self._provider(spec)
        body: dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            **self.extra,
        }
        if any(model.startswith(p) for p in self.defaults.get("no_temperature", [])):
            del body["temperature"]
        if schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "strict": True, "schema": strict_schema(schema)},
            }
        key = self.cache_key(spec, body)

        if use_cache and (hit := self.cache.get(key)):
            content, usage = hit
            parsed = self._parse(content, schema)
            if parsed is not None or schema is None:
                self.cache.log_call(self.log_stage, spec, True, {})
                return Result(content, parsed, spec, True, usage)
            self.cache.delete(key)  # cached but no longer valid against schema

        req = dict(body, model=model)
        if spec.startswith("openrouter:"):
            req["usage"] = {"include": True}  # ask OpenRouter to report cost per call
            req["provider"] = provider_routing(spec)
        data = self._post(url, headers, req, limiter)
        content, usage = self._content(data), data.get("usage", {}) or {}
        usage["provider"] = data.get("provider")
        parsed = self._parse(content, schema)

        if schema is not None and parsed is None:
            # one repair attempt: show the model its output and the validation error
            err = self._validation_error(content, schema)
            repair = dict(req, messages=messages + [
                {"role": "assistant", "content": content[:20000]},
                {"role": "user", "content": f"That output is not valid JSON for the schema: {err}\n"
                                            "Return ONLY the corrected JSON object."},
            ])
            data = self._post(url, headers, repair, limiter)
            content = self._content(data)
            usage = _add_usage(usage, data.get("usage", {}) or {})
            parsed = self._parse(content, schema)
            if parsed is None:
                self.cache.log_call(self.log_stage, spec, False, usage, ok=False, note="schema-invalid")
                raise ModelUnavailable("invalid structured output after repair: "
                                       + self._validation_error(content, schema)[:300])

        self.cache.put(key, spec, content, usage)
        self.cache.log_call(self.log_stage, spec, False, usage)
        return Result(content, parsed, spec, False, usage)

    @staticmethod
    def _content(data: dict) -> str:
        try:
            choice = data["choices"][0]
            content = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError):
            raise ModelUnavailable(f"unexpected response shape: {json.dumps(data)[:300]}")
        finish = choice.get("finish_reason") or choice.get("native_finish_reason")
        if finish == "length" or not content.strip():
            u = data.get("usage") or {}
            reasoning = (u.get("completion_tokens_details") or {}).get("reasoning_tokens")
            raise ModelUnavailable(
                f"no usable output (finish_reason={finish}, completion_tokens={u.get('completion_tokens')}, "
                f"reasoning_tokens={reasoning}, content_chars={len(content)}); "
                "raise max_tokens or lower reasoning effort for this stage")
        return content

    @staticmethod
    def _parse(content: str, schema):
        if schema is None:
            return content
        try:
            return schema.model_validate_json(extract_json(content))
        except (ValidationError, ValueError):
            return None

    @staticmethod
    def _validation_error(content: str, schema) -> str:
        try:
            schema.model_validate_json(extract_json(content))
            return ""
        except (ValidationError, ValueError) as e:
            return str(e)[:1500]


def provider_routing(spec: str) -> dict:
    """OpenRouter provider routing. "model@tag" pins one provider endpoint (chosen manually as the
    cheapest, see `bookgraph providers`) with no silent fallback to pricier providers; the next
    spec in the stage's list is the explicit fallback. Unpinned specs are routed by price."""
    if "@" in spec:
        tag = spec.split("@", 1)[1]
        return {"order": [tag], "allow_fallbacks": False, "require_parameters": True}
    return {"sort": "price", "require_parameters": True}


def _add_usage(a: dict, b: dict) -> dict:
    out = dict(a)
    for k in ("prompt_tokens", "completion_tokens", "total_tokens", "cost"):
        if k in b:
            out[k] = (out.get(k) or 0) + (b[k] or 0)
    return out
