"""Download plain-text books from Project Gutenberg (politely, once).

Gutenberg forbids crawling the main site; fetching a handful of individual files with a
delay is fine. Files are cached in data/raw/ and never re-downloaded unless --force.
"""
from __future__ import annotations

import json
import time

import httpx

from .config import RAW_DIR, Book, ssl_context

URLS = [
    "https://www.gutenberg.org/cache/epub/{id}/pg{id}.txt",
    "https://www.gutenberg.org/ebooks/{id}.txt.utf-8",
]
GUTENDEX = "https://gutendex.com/books/{id}"
HEADERS = {"User-Agent": "BookGraph/0.1 (research; character network analysis)"}
DELAY_S = 3.0


def fetch_book(book: Book, client: httpx.Client, force: bool = False) -> str:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if book.raw_path.exists() and not force:
        return "cached"
    last = ""
    for tpl in URLS:
        url = tpl.format(id=book.id)
        try:
            r = client.get(url, follow_redirects=True)
        except httpx.HTTPError as e:
            last = f"{url}: {e}"
            continue
        if r.status_code == 200 and len(r.content) > 10_000:
            text = r.content.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
            if "*** START OF" not in text:
                last = f"{url}: no Gutenberg START marker"
                continue
            book.raw_path.write_text(text, encoding="utf-8")
            _fetch_meta(book, client)
            return f"downloaded {len(text):,} chars"
        last = f"{url}: HTTP {r.status_code}"
    raise RuntimeError(f"Could not download {book.slug} ({book.id}): {last}")


def _fetch_meta(book: Book, client: httpx.Client) -> None:
    """Gutendex metadata (subjects, authors, download count). Optional."""
    try:
        r = client.get(GUTENDEX.format(id=book.id), follow_redirects=True, timeout=30)
        if r.status_code == 200:
            meta = r.json()
            meta.pop("formats", None)
            (RAW_DIR / f"pg{book.id}.meta.json").write_text(
                json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    except (httpx.HTTPError, ValueError):
        pass


def fetch_all(books: list[Book], force: bool = False) -> None:
    with httpx.Client(headers=HEADERS, timeout=60, verify=ssl_context()) as client:
        for i, b in enumerate(books):
            status = fetch_book(b, client, force)
            print(f"{b.id:>6}  {b.slug:<22} {status}")
            if status != "cached" and i < len(books) - 1:
                time.sleep(DELAY_S)
