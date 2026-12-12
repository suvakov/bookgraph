"""Run the whole pipeline on many books, a few at a time, with progress on stdout.

    .venv/bin/python -u scripts/run_corpus.py                 # every book without an export yet
    .venv/bin/python -u scripts/run_corpus.py dracula moby-dick --parallel 2

Per book: s0 s1 s2 s3 s4 s5 s6, s5 --revise, export, portraits (prompts), gen_portraits, export.
Every stage is resumable or cached, so a rerun after a failure picks up where it stopped. A failed stage stops
that book only. Before each book the OpenRouter balance is checked; below --min-credits no new book starts.
Smallest books go first, so problems show up early and cheaply. Writes data/work/run_corpus.json.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bookgraph.config import load_books  # noqa: E402  (also loads .env)

BIN = str(ROOT / ".venv" / "bin" / "bookgraph")
PY = str(ROOT / ".venv" / "bin" / "python")
_lock = threading.Lock()
stop = threading.Event()


def log(msg: str) -> None:
    with _lock:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def credits_left() -> float | None:
    try:
        req = urllib.request.Request("https://openrouter.ai/api/v1/credits",
                                     headers={"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"]})
        d = json.load(urllib.request.urlopen(req, timeout=30))["data"]
        return d["total_credits"] - d["total_usage"]
    except Exception:
        return None


def stages(slug: str, s1_workers: int) -> list[tuple[str, list[str]]]:
    return [("s0", [BIN, "s0", slug]), ("s1", [BIN, "s1", slug, "--workers", str(s1_workers)]),
            ("s2", [BIN, "s2", slug]), ("s3", [BIN, "s3", slug]), ("s4", [BIN, "s4", slug]),
            ("s5", [BIN, "s5", slug, "--workers", "6"]), ("s6", [BIN, "s6", slug]),
            ("s5-revise", [BIN, "s5", slug, "--revise", "--workers", "6"]), ("export", [BIN, "export", slug]),
            ("portrait-prompts", [BIN, "portraits", slug]),
            ("portraits", [PY, "-u", str(ROOT / "scripts" / "gen_portraits.py"), slug]),
            ("export-final", [BIN, "export", slug])]


def run_book(slug: str, s1_workers: int, min_credits: float, summary: dict) -> None:
    if stop.is_set():
        return
    c = credits_left()
    if c is not None and c < min_credits:
        log(f"{slug}: NOT STARTED, only ${c:.2f} of OpenRouter credit left (minimum ${min_credits})")
        stop.set()
        summary[slug] = {"status": "skipped: low credit"}
        return
    log(f"{slug}: start (credit ${c:.2f})" if c is not None else f"{slug}: start")
    t0, rec = time.time(), {"stages": {}}
    for name, cmd in stages(slug, s1_workers):
        t = time.time()
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        out = [l for l in (p.stdout + p.stderr).strip().splitlines() if l.strip()]
        tail = [l for l in out if not l.startswith("[") or "done:" in l or "FAILED" in l][-4:] or out[-2:]
        rec["stages"][name] = {"seconds": round(time.time() - t), "ok": p.returncode == 0}
        for line in tail:
            log(f"{slug}: {name:<16} {line.strip()[:220]}")
        log(f"{slug}: {name:<16} {'ok' if p.returncode == 0 else 'FAILED'} in {time.time() - t:.0f}s")
        if p.returncode != 0:
            rec["status"] = f"failed at {name}"
            rec["error"] = "\n".join(out[-15:])
            break
    else:
        rec["status"] = "done"
    rec["minutes"] = round((time.time() - t0) / 60, 1)
    summary[slug] = rec
    log(f"{slug}: {rec['status'].upper()} in {rec['minutes']} min")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("books", nargs="*")
    ap.add_argument("--parallel", type=int, default=3)
    ap.add_argument("--s1-workers", type=int, default=6)
    ap.add_argument("--min-credits", type=float, default=1.5)
    a = ap.parse_args()

    books = load_books()
    if a.books:
        books = [b for b in books if b.slug in a.books]
    else:
        books = [b for b in books if not (ROOT / "web" / "public" / "data" / b.slug / "graph.json").exists()]
    size = {b.slug: (b.work_dir / "paragraphs.jsonl").stat().st_size for b in books}
    order = sorted(size, key=size.get)
    c0 = credits_left()
    log(f"{len(order)} books, smallest first: {', '.join(order)}")
    log(f"OpenRouter credit at start: ${c0:.2f}" if c0 is not None else "OpenRouter credit unknown")

    summary: dict = {}
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.parallel) as ex:
        list(ex.map(lambda s: run_book(s, a.s1_workers, a.min_credits, summary), order))
    c1 = credits_left()
    spent = round(c0 - c1, 4) if c0 is not None and c1 is not None else None
    (ROOT / "data" / "work" / "run_corpus.json").write_text(
        json.dumps({"books": summary, "spent": spent, "hours": round((time.time() - t0) / 3600, 2)}, indent=1))
    log(f"all done in {(time.time() - t0) / 60:.0f} min, spent ${spent}" if spent is not None else "all done")
    for slug in order:
        log(f"   {slug:<22} {summary.get(slug, {}).get('status', 'not run')}")


if __name__ == "__main__":
    main()
