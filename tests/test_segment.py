"""Segmentation tests: a synthetic book, plus chapter-count regressions on the real
corpus (skipped for books not downloaded yet)."""
import pytest

from bookgraph.config import Book, get_books
from bookgraph.segment import segment

SYNTH = """Header junk
*** START OF THE PROJECT GUTENBERG EBOOK TEST ***

CONTENTS

   CHAPTER I.     The Beginning
   CHAPTER II.    The End

[Illustration: a picture
  [_Copyright 1900_]

CHAPTER I.]

The Beginning

""" + ("Elizabeth met Mr. Darcy at the ball. " * 12) + """

“How do you do?” said he.

* * * * *

CHAPTER II.

""" + ("They married in the spring. " * 15) + """

*** END OF THE PROJECT GUTENBERG EBOOK TEST ***
"""


def test_synthetic_book():
    book = Book(id=0, slug="synth", title="T", author="A")
    chs = segment(book, SYNTH)
    assert [c.label for c in chs] == ["CHAPTER I.", "CHAPTER II."]
    assert chs[0].title == "The Beginning"
    texts = [p["text"] for p in chs[0].paragraphs]
    assert texts[1] == "“How do you do?” said he."
    assert not any("Illustration" in t or "* *" in t for t in texts)
    assert len(chs[1].paragraphs) == 1


EXPECTED_CHAPTERS = {
    "pride-and-prejudice": 61, "frankenstein": 28, "moby-dick": 136, "alice-in-wonderland": 12,
    "sherlock-holmes": 14, "dracula": 27, "tale-of-two-cities": 45, "romeo-and-juliet": 27,
    "middlemarch": 88, "dorian-gray": 21, "tom-sawyer": 36, "peter-pan": 17, "the-idiot": 50,
    # les-miserables: 367 since wrapped all-caps titles count as headings (V.5.iv was merged into V.5.iii);
    # the exported web data was built before that and still has 366.
    "anna-karenina": 239, "les-miserables": 367,
    "crime-and-punishment": 41, "count-of-monte-cristo": 117, "war-and-peace": 365,
    "don-quixote": 129, "odyssey": 24,   # Don Quixote: 52 + 74 chapters, Volume II title, dedication, preface
}


@pytest.mark.parametrize("slug", sorted(EXPECTED_CHAPTERS))
def test_corpus_chapter_counts(slug):
    book = get_books([slug])[0]
    if not book.raw_path.exists():
        pytest.skip("not downloaded (run `bookgraph fetch`)")
    chs = segment(book, book.raw_path.read_text(encoding="utf-8"))
    assert len(chs) == EXPECTED_CHAPTERS[slug]
    assert all(c.paragraphs for c in chs)


def test_split_sentences_abbreviations():
    from bookgraph.segment import split_sentences
    assert split_sentences("“Yes,” said Mr. Darcy. She left. St. Clair came. By J. M. Barrie.") == [
        "“Yes,” said Mr. Darcy.", "She left.", "St. Clair came.", "By J. M. Barrie."]


def test_split_long_paragraph():
    from bookgraph.segment import MAX_PARA_TOKENS, count_tokens, split_long
    text = " ".join(f"Sentence number {i} is about Mr. Darcy and Elizabeth." for i in range(120))
    pieces = split_long({"kind": "text", "text": text})
    assert len(pieces) > 1 and not pieces[0].get("cont") and all(p["cont"] for p in pieces[1:])
    assert all(count_tokens(p["text"]) <= MAX_PARA_TOKENS for p in pieces)
    assert " ".join(p["text"] for p in pieces) == text
