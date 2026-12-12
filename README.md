# BookGraph

**Character networks from classic novels: every relationship is backed by quotes checked against the text.**

Two years ago I ran a small experiment, [chargraph](https://github.com/suvakov/chargraph), to see how good LLMs are at
extracting information about characters when given an entire book in a single prompt. Here I vibe coded its
extension: a pipeline that extracts characters, their relationships and how those relationships change over the
story, focusing on cheap models available through [OpenRouter](https://openrouter.ai). Instead of trusting one big
answer, the book is read in small passages, every claim has to come with a quote, and every quote is checked against
the original text. A free long-context model then reads the whole book again to review the draft graph. A full
novel costs a few tens of cents, and the results can be explored in a static web app: the network of each book, the
evidence behind every relationship read in context, and network measures compared across the whole collection.

---

[Live demo](https://suvakov.github.io/bookgraph/) · [How it works](#how-it-works) · [Models and costs](#models-and-costs) · [Evaluation](#evaluation) · [Run it yourself](#run-it-yourself)

[![BookGraph: the character network of Pride and Prejudice with Elizabeth Bennet selected](docs/screenshot.jpg)](https://suvakov.github.io/bookgraph/)

## Highlights

- **20 books** from Project Gutenberg, from *Romeo and Juliet* (25k words) to *War and Peace* (560k words).
- **Grounded:** about 99.8% of quotes are found in the book verbatim or approximately; the rest are dropped.
- **Cheap:** about $0.30 per book for the text pipeline, plus about $0.20 for 25 character portraits.
- **More complete than zero-shot:** on *Peter Pan* relation recall goes from 50% (chargraph) to 97%, with no false
  family relations.
- **Spoiler-safe:** cut the graph, its weights and evidence at any chapter.
- **Network analysis:** degree distribution, clustering, communities and centrality per book, and a page that
  compares all books.

## How it works

```
book ─▶ S0 cast ─▶ S1 extract ─▶ S2 verify ─▶ S3 resolve ─▶ S4 aggregate ─▶ S5 synthesize ─▶ S6 review ─▶ web app
        whole book   ~3k-token      quotes vs     names →        weighted        cited           whole book,
        one call     passages       the text      characters     graph           summaries       patches
```

| Step | What happens |
|---|---|
| **Segment** | Gutenberg boilerplate is removed; chapters (and parts, books, volumes) are detected, and every paragraph gets a stable id (`p00304`) that all later claims cite. |
| **S0 Cast** | A long-context model reads the whole book once and lists the characters with their aliases. |
| **S1 Extract** | The book is cut into ~3,000-token passages (plus two paragraphs of context). For each one the model returns who is present, interactions, stated facts (*X is Y's sister*) and physical traits, each with a paragraph id and a verbatim quote. |
| **S2 Verify** | No LLM. Each quote is looked up in the cited paragraph: exact, fuzzy (≥ 90% similar), stitched from pieces, or found elsewhere in the same passage. Unverified items are dropped. |
| **S3 Resolve** | Names that S1 found outside the cast are matched to cast members or added as new characters: rules first, then an LLM for the rest. |
| **S4 Aggregate** | No LLM. Evidence becomes a weighted graph: interaction episodes, sentiment, relation facts, importance, and timelines per chapter. Communities by Louvain. |
| **S5 Synthesize** | For every relationship and main character, a summary in which each sentence cites evidence ids; citations are checked against the evidence shown to the model. |
| **S6 Review** | A long-context model reads the whole book plus the draft graph and returns *patches* (add character, add relation, fix relation, merge characters). Each patch needs a quote, verified like S2. Two rounds; removals are only kept as doubts. Corrected relations are re-synthesized. |
| **Portraits** | A model turns the stated physical details into an image prompt, a second model reviews it for caricature and unsafe wording, and FLUX 3.1 paints it in one style per book. |

A family relation is kept only when a stated fact from the text backs it, so make-believe and caretaking roles
(Wendy as the lost boys' "mother") are not turned into kinship.

## Models and costs

Every model is pinned by hand to the cheapest OpenRouter provider that supports strict JSON schemas, with fallbacks
off at the provider level; the next model in the list is the explicit fallback.

| Step | Model | Provider | $ per M tokens (in / out) | Fallback |
|---|---|---|---|---|
| S0 Cast | Nemotron 3.5 Super VL | nvidia | free | Claude Haiku 5.5 (google-vertex, 0.10 / 0.50) |
| S1 Extract | DeepSeek V4.1 Flash | baidu/fp8 | 0.05 / 0.20 | DeepSeek V4.1 Flash (deepinfra, 0.112 / 0.336), then Claude Haiku 5.5 |
| S2 Verify | no LLM | | | |
| S3 Resolve | DeepSeek V4.1 Flash | baidu/fp8 | 0.05 / 0.20 | Claude Haiku 5.5 |
| S4 Aggregate | no LLM | | | |
| S5 Synthesize | DeepSeek V4.1 Flash | baidu/fp8 | 0.05 / 0.20 | Claude Haiku 5.5 |
| S6 Review | Nemotron 3.5 Super VL | nvidia | free | Claude Haiku 5.5 |
| Portrait prompt | DeepSeek V4.1 Flash | baidu/fp8 | 0.05 / 0.20 | |
| Portrait review | Claude Haiku 5.5 | google-vertex | 0.10 / 0.50 | |
| Portrait image | FLUX 3.1 (1K, quality `low`) | black-forest-labs | $0.0075 per image | |

The free Nemotron model is rate-limited and sometimes runs out of output tokens on very long books; then the paid
Claude Haiku fallback takes over for that call, which is the main reason costs vary between books of similar length.

**Cost per book** (generated by `scripts/cost_report.py`; S0, S1, S6 and images are exact per-call costs reported by
OpenRouter, S3, S5 and portrait prompts are estimated from the call log):

<!-- costs:start -->
| Book | Words | Characters | Relationships | Quotes | Text pipeline (S0–S6) | Portrait prompts | Images | Total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Romeo and Juliet | 24,652 | 43 | 93 | 844 | $0.06 | $0.01 | $0.19 | $0.25 |
| Alice's Adventures in Wonderland | 26,315 | 44 | 83 | 624 | $0.08 | $0.01 | $0.19 | $0.27 |
| Peter Pan | 47,033 | 46 | 139 | 1,156 | $0.16 | $0.01 | $0.19 | $0.36 |
| The Adventures of Tom Sawyer | 69,746 | 92 | 105 | 1,212 | $0.08 | $0.01 | $0.19 | $0.27 |
| Frankenstein | 74,908 | 55 | 86 | 931 | $0.21 | $0.01 | $0.17 | $0.40 |
| The Picture of Dorian Gray | 78,886 | 73 | 87 | 1,672 | $0.09 | $0.01 | $0.19 | $0.29 |
| The Adventures of Sherlock Holmes | 104,347 | 123 | 191 | 1,926 | $0.35 | $0.01 | $0.19 | $0.55 |
| Pride and Prejudice | 121,581 | 69 | 195 | 2,385 | $0.14 | $0.01 | $0.19 | $0.34 |
| A Tale of Two Cities | 135,411 | 122 | 213 | 2,296 | $0.15 | $0.01 | $0.19 | $0.35 |
| The Odyssey | 136,143 | 276 | 412 | 1,949 | $0.15 | $0.01 | $0.19 | $0.35 |
| Dracula | 160,269 | 79 | 146 | 2,067 | $0.28 | $0.01 | $0.19 | $0.47 |
| Crime and Punishment | 202,613 | 152 | 207 | 3,158 | $0.20 | $0.01 | $0.19 | $0.40 |
| Moby Dick | 207,792 | 136 | 201 | 1,934 | $0.17 | $0.01 | $0.19 | $0.37 |
| The Idiot | 241,440 | 155 | 319 | 4,125 | $0.27 | $0.01 | $0.19 | $0.46 |
| Middlemarch | 315,925 | 184 | 431 | 5,082 | $0.63 | $0.01 | $0.19 | $0.83 |
| Anna Karenina | 349,199 | 462 | 610 | 6,642 | $0.79 | $0.01 | $0.19 | $0.98 |
| Don Quixote | 403,628 | 407 | 633 | 5,334 | $0.38 | $0.01 | $0.19 | $0.58 |
| The Count of Monte Cristo | 459,812 | 255 | 553 | 8,918 | $0.52 | $0.01 | $0.19 | $0.72 |
| Les Misérables | 556,865 | 503 | 611 | 5,793 | $0.47 | $0.01 | $0.19 | $0.67 |
| War and Peace | 561,677 | 844 | 1423 | 8,848 | $0.64 | $0.01 | $0.19 | $0.84 |
| **Average** | 213,912 | 206 | 336 | 3,344 | **$0.29** | **$0.01** | **$0.19** | **$0.49** |
| **Total (20 books)** | 4,278,242 | 4,120 | 6,738 | 66,896 | $5.82 | $0.19 | $3.73 | $9.75 |

By step, all books: S0 $0.33, S1 $3.44, S3 $0.20, S5 $0.90, S6 $0.96. Claude Haiku stood in for the free model on at least one whole-book call (S0 or S6) for 7 of the 20 books (Alice's Adventures in Wonderland, Peter Pan, Frankenstein, The Adventures of Sherlock Holmes, Dracula, Middlemarch, Anna Karenina). The table counts the final run of each book; failed attempts and development reruns added about 15% on top.
<!-- costs:end -->

## Evaluation

`bookgraph eval` scores the output against hand-checked gold sets for *Peter Pan* and *Alice in Wonderland*
([eval/gold/](eval/gold/)), next to chargraph's published Peter Pan result and a chargraph-style zero-shot run with a
current free model (the whole book in one prompt). Full tables: [eval/report.md](eval/report.md).

| Book | System | Character recall | Relation recall | Key-relation recall | Type accuracy | Wrong family claims |
|---|---|---:|---:|---:|---:|---:|
| Peter Pan | chargraph (Gemini 2.0 Flash, zero-shot) | 76% | 50% | 65% | 97% | 0 / 12 |
| Peter Pan | zero-shot, Nemotron 3.5 Super | 87% | 76% | 77% | 95% | 14 / 26 |
| Peter Pan | **BookGraph** | **97%** | **97%** | **100%** | **98%** | **0 / 13** |
| Alice | zero-shot, Nemotron 3.5 Super | 91% | 91% | 100% | 67% | 0 / 4 |
| Alice | **BookGraph** | **100%** | **98%** | **100%** | **98%** | **0 / 3** |

Evidence check: 49 sampled evidence items per book were judged against the cited text by a different model family
(Claude Haiku). Supported or partly supported: 98% on both books; fully supported: 80% (Peter Pan) and 88% (Alice).
Zero-shot answers have no evidence that could be checked.

## The web app

A static site with no server, database or tracking: everything is precomputed into JSON files.

- **Library:** one card per book with portraits and network measures (mean degree, clustering, modularity).
- **Graph:** live physics layout (Cytoscape.js + d3-force). Node colour = community, size = importance,
  shape = person / group / animal; line colour = sentiment, width = interaction weight, dashed = family. Filters for
  weight, main characters, relation type and **"read up to" chapter**.
- **Character and relationship panels:** summaries whose every sentence links to evidence, each direction's attitude,
  a per-chapter timeline with turning points, stated facts, and all evidence filterable by kind (✓ verbatim,
  ≈ approximate).
- **Reader:** opens the chapter at the cited paragraph with the quote highlighted.
- **Analysis tab:** degree distribution (histogram and log-log tail), clustering against degree, community sizes,
  centrality table, each measure against the corpus median.
- **Compare:** all books on any two network measures, with preset views (cast against length, small world, hubs...).
- **How this was made (ⓘ):** for every step the models that ran for this book, their providers and prices, call
  settings, and the full system prompts and JSON schemas.
- Light and dark themes, phone layout, and a shareable URL for every view.

## Repository layout

| Path | Contents |
|---|---|
| [`bookgraph/`](bookgraph/) | Python package and `bookgraph` CLI: Gutenberg download and segmentation, one module per pipeline step (`s0_cast.py` … `s6_refine.py`), the LLM client (OpenRouter, SQLite cache, retries, model fallback, Pydantic-validated JSON), network measures, export for the web app, evaluation. |
| [`config/`](config/) | `books.yaml` (the 20 books, with per-book chapter-format overrides), `books_top100.yaml` (the 100 most downloaded Gutenberg books, a candidate list), `models.yaml` (model, provider and settings per step), `prompts/` (all system prompts). |
| [`eval/`](eval/) | Gold sets, chargraph's published Peter Pan JSONs, the evaluation report and raw results. |
| [`scripts/`](scripts/) | `run_corpus.py` (whole pipeline for many books in parallel), `gen_portraits.py` (image rendering), `cost_report.py` (the cost table above). |
| [`tests/`](tests/) | pytest suite (segmentation, quote verification, export, network measures…). |
| [`web/`](web/) | The web app: `src/` (plain JavaScript, no framework), `public/data/` (precomputed data: `index.json`, `method.json`, and per book `graph.json`, chapter text in `ch/`, portraits). |
| [`docs/`](docs/) | Screenshot for this README. |
| [`.github/workflows/`](.github/workflows/) | Builds `web/` and publishes it to GitHub Pages. |

Not in the repository (re-creatable): `data/raw/` (downloaded texts), `data/work/` (intermediate files of every
step), `data/cache/` (LLM response cache and call log), `archive/` (processed books kept aside, such as Butler's translation
of the Odyssey), `.env` (API key).

## Run it yourself

Requirements: Python 3.11+, Node 20.19+ and an [OpenRouter API key](https://openrouter.ai/settings/keys).

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env                      # put your OpenRouter key in .env
```

**Process a book.** Add it to `config/books.yaml` (Gutenberg id and a slug), then:

```bash
.venv/bin/bookgraph fetch my-book         # download from Project Gutenberg
.venv/bin/bookgraph build my-book         # clean, split into chapters and paragraphs
.venv/bin/bookgraph stats my-book         # check the chapter count before spending anything
.venv/bin/python -u scripts/run_corpus.py my-book
```

`run_corpus.py` runs every step, portraits included, and adds the book to the web app. Every step is cached or
resumable, so a rerun after a failure continues where it stopped. Several books run in parallel with
`--parallel N`, and no new book starts when the OpenRouter balance falls below `--min-credits`.

<details>
<summary>Individual commands</summary>

```bash
.venv/bin/bookgraph s0 peter-pan          # cast -> data/work/<slug>/s0_cast.json
.venv/bin/bookgraph s1 peter-pan          # passage extraction (resumable) -> s1_extract.jsonl
.venv/bin/bookgraph s2 peter-pan          # quote verification -> s2_evidence.jsonl
.venv/bin/bookgraph s3 peter-pan          # name resolution -> s3_characters.json
.venv/bin/bookgraph s4 peter-pan          # weighted graph -> s4_graph.json
.venv/bin/bookgraph s5 peter-pan          # cited summaries -> s5_synthesis.json
.venv/bin/bookgraph s6 peter-pan          # whole-book review -> s6_refined.json
.venv/bin/bookgraph s5 --revise peter-pan # re-synthesize the relations S6 corrected
.venv/bin/bookgraph export peter-pan      # -> web/public/data/<slug>/
.venv/bin/bookgraph portraits peter-pan   # portrait prompts + review
.venv/bin/python -u scripts/gen_portraits.py peter-pan   # render the images
.venv/bin/bookgraph eval peter-pan alice-in-wonderland   # -> eval/report.md
.venv/bin/bookgraph providers s1_extract  # OpenRouter endpoints per configured model, cheapest first
.venv/bin/bookgraph spend                 # calls, tokens and $ so far
.venv/bin/python -m pytest -q
```

Books can be selected by slug, Gutenberg id or group (`top10`, `top100`).
</details>

**Web app:**

```bash
cd web
npm install
npm run dev                               # http://localhost:5173
npm run build                             # static site in web/dist/
```

HTTPS goes through the operating system's trust store (`truststore`), so the client also works behind corporate
TLS inspection.

## Credits

Book texts from [Project Gutenberg](https://www.gutenberg.org) (public domain in the USA). Built with
[Cytoscape.js](https://js.cytoscape.org), [d3-force](https://d3js.org/d3-force), [Vite](https://vite.dev),
[RapidFuzz](https://github.com/rapidfuzz/RapidFuzz) and [Pydantic](https://docs.pydantic.dev). Models through
[OpenRouter](https://openrouter.ai).
