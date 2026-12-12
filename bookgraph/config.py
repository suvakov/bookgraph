"""Paths and YAML config loading."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
WORK_DIR = DATA_DIR / "work"
CACHE_DIR = DATA_DIR / "cache"

load_dotenv(ROOT / ".env")
RUNS_CONFIG_DIR = CONFIG_DIR / "runs"
SHARED_INPUTS = ("book.json", "paragraphs.jsonl")  # built once, shared by every run


def current_run() -> str | None:
    """Name of the active run profile (`bookgraph --run NAME`), or None for the main pipeline."""
    return os.environ.get("BOOKGRAPH_RUN") or None


def ssl_context():
    """Verify TLS with the OS trust store (works behind corporate TLS inspection,
    where certifi's bundle lacks the company root CA)."""
    import ssl

    import truststore
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


@dataclass
class Book:
    id: int
    slug: str
    title: str
    author: str
    kind: str = "novel"
    group: str = ""
    narrator: str | None = None
    structure: dict[str, Any] = field(default_factory=dict)

    @property
    def raw_path(self) -> Path:
        return RAW_DIR / f"pg{self.id}.txt"

    @property
    def base_dir(self) -> Path:
        return WORK_DIR / self.slug

    @property
    def work_dir(self) -> Path:
        """Main pipeline: data/work/<slug>. A run profile works in data/work/<slug>/runs/<run>,
        sharing the segmented book with the main pipeline."""
        run = current_run()
        if not run:
            return self.base_dir
        d = self.base_dir / "runs" / run
        d.mkdir(parents=True, exist_ok=True)
        for name in SHARED_INPUTS:
            if not (d / name).exists() and (self.base_dir / name).exists():
                (d / name).symlink_to(Path("..") / ".." / name)
        return d

    def run_dirs(self) -> dict[str, Path]:
        """Finished or partial run profiles for this book: {run name: dir}."""
        root = self.base_dir / "runs"
        return {p.name: p for p in sorted(root.iterdir()) if p.is_dir()} if root.exists() else {}


@lru_cache
def load_books() -> list[Book]:
    data = yaml.safe_load((CONFIG_DIR / "books.yaml").read_text(encoding="utf-8"))
    return [Book(**b) for b in data["books"]]


def get_books(selectors: list[str] | None = None) -> list[Book]:
    """Select books by slug, Gutenberg id or group name; all books if no selector."""
    books = load_books()
    if not selectors or selectors == ["all"]:
        return books
    out = []
    for sel in selectors:
        hits = [b for b in books if sel in (b.slug, str(b.id), b.group)]
        if not hits:
            raise SystemExit(f"Unknown book selector: {sel!r}")
        out.extend(h for h in hits if h not in out)
    return out


def load_models() -> dict[str, Any]:
    return _load_models(current_run())


@lru_cache
def _load_models(run: str | None) -> dict[str, Any]:
    """config/models.yaml, with config/runs/<run>.yaml stage settings laid over it for a run profile."""
    cfg = yaml.safe_load((CONFIG_DIR / "models.yaml").read_text(encoding="utf-8"))
    if run:
        path = RUNS_CONFIG_DIR / f"{run}.yaml"
        if not path.exists():
            raise SystemExit(f"Unknown run profile {run!r}: {path} does not exist")
        over = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for stage, st in (over.get("stages") or {}).items():
            cfg["stages"][stage] = {**cfg["stages"].get(stage, {}), **st}
    return cfg
