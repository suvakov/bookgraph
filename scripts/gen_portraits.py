"""Render character portraits from web/public/data/<slug>/portraits/prompts.json (written by `bookgraph portraits`).

    .venv/bin/python -u scripts/gen_portraits.py peter-pan alice-in-wonderland

FLUX 3.1 through OpenRouter's Images API (~$0.0075 per image, a few seconds each). Needs OPENROUTER_API_KEY
in .env. The provider is pinned with fallbacks off.

Writes <id>.jpg next to prompts.json, plus renders.json with the size, time and cost of every image.
Existing images are skipped, so an interrupted run resumes; --force re-renders. Progress goes to stdout.
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DATA = ROOT / "web" / "public" / "data"
API = "https://openrouter.ai/api/v1/images"
_lock = threading.Lock()


def log(msg: str) -> None:
    with _lock:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def fmt(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m" if h else f"{m}m{s:02d}s"


def jpeg_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) from the first SOF marker of a JPEG, without Pillow."""
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            return None
        marker, seglen = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        i += 2 + seglen
    return None


WEB_LONG_EDGE, WEB_QUALITY = 960, 82  # ~165 KB per portrait instead of the API's ~600 KB


def web_jpeg(data: bytes) -> bytes:
    """Scale to a 960 px long edge and re-encode, so 25 portraits per book stay ~4 MB in the static site."""
    try:
        from PIL import Image
    except ImportError:
        return data
    import io
    im = Image.open(io.BytesIO(data)).convert("RGB")
    k = WEB_LONG_EDGE / max(im.size)
    if k < 1:
        im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=WEB_QUALITY, optimize=True, progressive=True)
    return out.getvalue() if out.tell() < len(data) else data


def load_key() -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("OPENROUTER_API_KEY="):
                key = line.split("=", 1)[1].strip().strip("'\"")
    if not key:
        sys.exit("OPENROUTER_API_KEY missing: set it in .env")
    return key


def render_openrouter(spec: dict, it: dict, key: str) -> tuple[bytes, float]:
    body = {"model": spec["model"], "prompt": it["prompt"], "n": 1, "aspect_ratio": it["aspect_ratio"],
            "response_format": "url", **spec.get("settings", {})}
    if spec.get("provider"):
        body["provider"] = {"only": [spec["provider"]], "allow_fallbacks": False}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
               "X-Title": os.environ.get("OPENROUTER_APP_TITLE", "BookGraph")}
    for attempt in range(4):
        req = urllib.request.Request(API, data=json.dumps(body).encode(), headers=headers)
        try:
            res = json.load(urllib.request.urlopen(req, timeout=300))
            break
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:400]
            if e.code in (429, 500, 502, 503, 504) and attempt < 3:
                log(f"   HTTP {e.code}, retrying in {5 * 2 ** attempt}s: {msg}")
                time.sleep(5 * 2 ** attempt)
                continue
            raise RuntimeError(f"HTTP {e.code}: {msg}") from None
    im = res["data"][0]
    if im.get("url"):
        data = urllib.request.urlopen(im["url"], timeout=120).read()
    else:
        import base64
        data = base64.b64decode(im["b64_json"])
    return data, float((res.get("usage") or {}).get("cost") or 0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("books", nargs="+")
    ap.add_argument("--only", nargs="*", help="character ids to (re)render")
    ap.add_argument("--force", action="store_true", help="re-render existing images")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--reencode", action="store_true", help="only shrink existing images for the web, no rendering")
    a = ap.parse_args()

    if a.reencode:
        for slug in a.books:
            d = WEB_DATA / slug / "portraits"
            rp = d / "renders.json"
            rec = json.loads(rp.read_text()) if rp.exists() else {}
            for f in sorted(d.glob("*.jpg")):
                before = f.read_bytes()
                after = web_jpeg(before)
                f.write_bytes(after)
                if f.stem in rec and (size := jpeg_size(after)):
                    rec[f.stem]["width"], rec[f.stem]["height"] = size
                log(f"{slug}/{f.name}: {len(before) // 1024} KB -> {len(after) // 1024} KB")
            if rec:
                rp.write_text(json.dumps(rec, indent=1), encoding="utf-8")
        return

    jobs, specs = [], {}
    for slug in a.books:
        p = WEB_DATA / slug / "portraits" / "prompts.json"
        if not p.exists():
            sys.exit(f"{p} missing: run `.venv/bin/bookgraph portraits {slug}` first")
        spec = specs[slug] = json.loads(p.read_text(encoding="utf-8"))
        for it in spec["portraits"]:
            if a.only and it["id"] not in a.only:
                continue
            out = p.parent / f"{it['id']}.jpg"
            if out.exists() and not a.force:
                log(f"skip   {slug}/{it['id']} {it['name']} (exists)")
                continue
            jobs.append((slug, spec, it, out))
    if not jobs:
        log("nothing to render")
        return
    log(f"{len(jobs)} portraits to render with {jobs[0][1]['model']}")

    key = load_key()
    records = {slug: json.loads(r.read_text()) if (r := WEB_DATA / slug / "portraits" / "renders.json").exists()
               else {} for slug in specs}
    t0, done, failed, total = time.time(), [0], [], [0.0]

    def one(job):
        slug, spec, it, out = job
        t = time.time()
        try:
            data, cost = render_openrouter(spec, it, key)
        except Exception as e:  # content filter or a hard error: report and go on
            failed.append(f"{slug}/{it['id']} {it['name']}: {e}")
            log(f"   FAILED {slug}/{it['id']} {it['name']}: {e}")
            return
        data = web_jpeg(data)
        out.write_bytes(data)
        size = jpeg_size(data)
        with _lock:
            done[0] += 1
            total[0] += cost
            records[slug][it["id"]] = {"model": spec["model"], "width": size[0] if size else None,
                                       "height": size[1] if size else None, "seconds": round(time.time() - t, 1),
                                       "cost": cost}
            n = done[0]
        left = (time.time() - t0) / n * (len(jobs) - n - len(failed))
        log(f"[{n}/{len(jobs)}] {slug}/{it['id']} {it['name']}: {size[0] if size else '?'}x{size[1] if size else '?'}, "
            f"{time.time() - t:.0f}s, ${cost:.4f} (total ${total[0]:.4f}, about {fmt(left)} left)")

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        list(ex.map(one, jobs))
    for slug, rec in records.items():
        (WEB_DATA / slug / "portraits" / "renders.json").write_text(json.dumps(rec, indent=1), encoding="utf-8")
    log(f"done: {done[0]} rendered, {len(failed)} failed, ${total[0]:.4f}, {fmt(time.time() - t0)}")
    for f in failed:
        log(f"   failed: {f}")


if __name__ == "__main__":
    main()
