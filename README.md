# SSBM extraction, index & search

Digitize *Sri Sathya Sai Balavikas* (SSBM) Telugu magazine PDFs into **article-level** archives, index them in SQLite, and search by **catalog** (titles / authors / series) or **full text**.

Many scripts live in the repo root today (layout cleanup can come later). This document is the map: what each piece does, how to set up, how to process editions, and how the UIs fit in.

> **`print_merge/` is unrelated to archive search.** It merges a Canva design/border PDF with a Letter text PDF for print publication. See [print_merge/README.md](print_merge/README.md). Skip that folder unless you are doing print production.

---

## Mental model

```
PDF (PageMaker / Priyaanka–Anu glyph fonts)
        │
        ▼
  extract_ssbm  ──►  decoded page blocks + images
        │                 (anu_decoder + telugu_normalize)
        ▼
  article_builder ──►  archive/<edition_id>/
        │                 edition.json, articles/*.json|md,
        │                 catalog.json, raw_extract.json, images/
        │            (+ catalog_builder, toc_parser, author_tagger)
        ▼
  verify_ocr (optional) ──► qa / verify diffs vs Tesseract
        │
        ▼
  index_ssbm ──►  ssbm_archive.db
        │            editions, articles, catalog_entries
        │            FTS: catalog (P1) + body trigram (P2)
        ▼
  search_ssbm (CLI)  or  search_ui (browser)
  review_ui (fix doubtful extracts)
```

**One-shot path:** `process_archive.py` runs extract → segment/catalog → optional OCR verify → index for every PDF you point it at.

**Edition IDs**

| PDF layout | Example | `edition_id` |
|------------|---------|--------------|
| Legacy flat name | `jan2002.pdf` | `jan2002` |
| Corpus tree | `issues/2026/01.pdf` | `2026-01` |
| Special edition | `issues/2025/special-nov.pdf` | `2025-special-nov` (month empty, title `SSBM Special Nov 2025`) |

The ids match the site's `src/data/issues.json`. `editions.pdf_path` holds the site-relative master path (`issues/2025/04.pdf`).

Outputs land under `archive/<edition_id>/` (gitignored). The SQLite DB defaults to `ssbm_archive.db` in the repo root (also gitignored).

---

## Dual search (why two modes)

| Mode | What it searches | Engine | Good for |
|------|------------------|--------|----------|
| **P1 Catalog** (default) | Headings, authors, series labels | FTS5 `unicode61` on `catalog_entries` | “Find the article titled …” / series / byline |
| **P2 Full text** | Article body | FTS5 **trigram** on body | Words inside the story; better when spaces are missing |

**Scope** (year / decade) filters on `editions.publish_year` — no extra schema. UI values like `2000s` → 2000–2009, `2026` → that year only.

---

## Coverage

All **165** masters under `../ssbmagazine/public/issues` (2002–2026, including the 2005-11, 2020 Gurutarangini and 2025 November specials) are indexed: **4,643 pages, 3,109 contents-page articles, 4,227 catalogue entries** (3,109 headings, 554 series, 564 adult authors). Per-edition numbers are in `archive/quality_report.md` / `.json` (regenerate with `python quality_report.py -d ssbm_archive.db`):

- **161 indexed-good**: undecoded glyph bytes ≤ 0.05 % of Telugu-font text (median 0.009 %), counting stray quote marks inside words, Anu 6 ళ-vattu read after another consonant (none left), control or private-use characters (glyphs the PDF could not name: 1 left, in 2020-01) and one consonant written three times, X్X్X (none left). Either of the last two more than once per 10,000 Telugu-font characters makes an edition degraded on its own: before December 2026 every Anu 7 edition (2023-04 → 2026-09) had them (ఇప్ప్పుడు for ఇప్పుడు, వ<CR>థా for వృథా, about 1 % of their words), and the report did not see them.
- **4 indexed-degraded**:
  - `2011-01`, `2011-02` and `2011-05`: about 1,000 words each were re-read from collapsed glyphs (see [Collapsed glyphs](#collapsed-glyphs-2011-02-2011-05)); 57–59 % of them are in the word list, the rest are best guesses.
  - `2013-05`: its two cover pages use font subsets no layout decodes (about 1,300 characters are dropped). The contents and articles are fine.
- 380 contents-page articles share their body text with another entry, mostly because two contents entries point to the same page; the report counts them per edition (column **Shared**).
- Contents titles are found on the page they point to in 50–100 % of entries (median 95 %). The lowest rates are in 2016-01 to 2016-03 and 2002-11, where many headings are pictures, not text. The page numbers are still right.

| Era | Text encoding the decoder sees | Notes |
|-----|-------------------------------|-------|
| 2002–2022, 2023-01, 2023-03 | Anu 6 layout, MacRoman glyph names | contents on page 1 (2002-01: back page; 2005-11: last page, then pages 1–2) |
| 2011-01, 2011-02, 2011-05 | Anu 6, Windows-1252 ToUnicode | the PDF folds 10 different glyph slots into one "•" (the printed page shows the same wrong glyph); `glyph_repair.py` re-reads each affected word with the shipped word list. Reported as **indexed-degraded** because this is a heuristic |
| 2013-05, 2020-06, most of 2022 → 2026 | as the layout rows | two cover pages before the contents page (PDF page 3): printed page + 2 = PDF page, read from the page folios. 2023-08, 2024-08, 2025-01 and 2025-03 have no cover pages |
| 2023-04 → 2026 | Anu 7 layout (incl. anonymised `TT…O00` subsets, 2023-08 symbol-font private-use code points) | the `TT…O00` subsets name the ్పు glyph `/applelogo` and ృ `/DEL` at low codes; PyMuPDF has no Unicode value for either and reports the bare code (a control character, even a tab or line break), so `extract_ssbm.fix_nameless_glyphs` maps them by glyph name before decoding (about 1,000 characters in 16 editions) |

---

## Setup

### Requirements

- Python **3.10+** (3.11 used in development)
- [Tesseract](https://github.com/tesseract-ocr/tesseract) with **Telugu + English** data — only needed if you run OCR verify (not required for extract/index/search alone)

### Install

```bash
cd ssbm-extraction-index-search
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

`requirements.txt` currently lists: `pymupdf`, `flask`, `pytesseract`, `Pillow`.

### Decoder tables (not in git)

`anu_decoder.py` loads the Anu 6 / Anu 7 glyph tables from **`telugu-encoder/u2a7mappings.json`** (keys `unicode2Anu6`, `unicode2Anu6_vattu`, `unicode2Anu6_gunintam`, the same three for Anu 7, `isLeftVattu`, `anu7_misc`). The tables derive from the converter of the third-party *Unicode Text Converter Telugu* ([vignesh-seven/telugu-encoder](https://github.com/vignesh-seven/telugu-encoder), `app.js`), extended for both Anu fonts. Upstream does not ship this JSON, and there is no script that regenerates it from `app.js` (upstream has one Unicode-to-glyph table, the JSON has six), so treat it as a project data file: ask the project lead for it (it is kept with the project's handoff archive, outside git) and copy it into a checkout of the upstream repo at `telugu-encoder/`, or pass `mappings_path=` to `AnuToUnicodeDecoder`. It is not vendored: `telugu-encoder/` is git-ignored. Slots the tables lack or get wrong for this magazine are fixed in `anu_decoder.py` itself.

That file is the only thing a fresh clone needs from outside git. The frozen word list for 2011-02/05 (`glyph_vocab.tsv`) and the series list (`series_catalog.json`) are committed. The masters (`../ssbmagazine/public/issues`), `archive/` and `ssbm_archive.db` are local: the masters are provided, the rest is built by `process_archive.py`. Without the masters, `golden/test_golden.py` runs the unit checks and skips the PDF checks.

For OCR verify on Windows, install Tesseract and either put `tel.traineddata` / `eng.traineddata` where Tesseract expects them, or use a local `tessdata/` directory (the verify path can honor `TESSDATA_PREFIX`).

### Optional sibling corpus

`process_archive.py` defaults `--pdf-dir` to:

`../ssbmagazine/public/issues`

if that folder exists (year folders with `MM.pdf`). Otherwise pass `--pdf-dir` explicitly.

---

## How to process magazines

### Recommended: batch via `process_archive.py`

```bash
# All PDFs under a directory (flat *.pdf or YYYY/MM.pdf)
python process_archive.py --pdf-dir "C:\path\to\issues" --out archive -d ssbm_archive.db

# Only one year
python process_archive.py --pdf-dir "C:\path\to\issues" --year 2002 --out archive -d ssbm_archive.db

# Specific files
python process_archive.py --pdf jan2002.pdf --pdf feb2002.pdf --out archive -d ssbm_archive.db

# Faster ingest (skip Tesseract)
python process_archive.py --pdf-dir "...\issues" --year 2026 --no-verify --force -d ssbm_archive.db

# Re-run OCR verify only on an existing archive folder
python process_archive.py --verify-only archive/2026-01
```

Useful flags:

| Flag | Meaning |
|------|---------|
| `--force` | Re-extract even if `edition.json` already exists |
| `--resegment` | Rebuild articles + catalogue from existing `raw_extract.json` files and re-index (no PDF extraction; after contents-parser or catalogue changes) |
| `--no-verify` | Skip OCR QA pass |
| `--year YYYY` | Filter discovered PDFs to that calendar year |
| `-d` / `--database` | SQLite path |
| `--out` | Archive root (default `archive`) |

After a batch, check `archive/batch_summary.json` and each edition’s `qa_report.json`, then run `python quality_report.py -d <db>`.

Extraction of different eras can run in parallel (one process per year range, each with its own throwaway `-d`), but **index into the real database from one process at a time**: e.g. extract in parallel, then `python process_archive.py --resegment -d ssbm_archive.next.db` sequentially, check `quality_report.md`, and replace `ssbm_archive.db` with a rename.

### Adding a new edition

1. Put the master at `../ssbmagazine/public/issues/YYYY/MM.pdf` (or `YYYY/special-<name>.pdf`), the same path the site uses.
2. `python process_archive.py --pdf ../ssbmagazine/public/issues/YYYY/MM.pdf --no-verify -d ssbm_archive.db`
3. `python quality_report.py -d ssbm_archive.db` and look at the edition's row. Things to check:
   - **Layout** should be `anu6/macroman` or `anu7/macroman` (see `decode.fonts` in `raw_extract.json` for each font's choice). A leftover rate above ~0.3 % or an "undecodable font" note means a new font or slot; see *Layout detection* below.
   - **Title match** below ~70 % or few articles: open the contents page (`toc_pages`) and compare with `archive/<id>/articles/*.md`. `page_offset` should be 2 when two cover pages come before the contents page.
4. `python golden/test_golden.py` still passes.

---

## Layout detection

`layout_detect.py` decides per font (keyed by font name **and** subset tag, because one PDF can embed two different subsets under the same name) how to read it, from the text itself rather than the font name:

1. English fonts (Times, Arial, …, or text that is plain ASCII) are kept as they are; dingbat fonts and filler runs (`1234567890…` rulers) are dropped.
2. Every other font is decoded with each candidate (`anu6`/`anu7` × MacRoman/Windows-1252 source) and scored by leftover non-Telugu characters (a curly quote inside a Telugu word counts too) plus impossible sign sequences. The lowest score wins; small fonts follow the edition's main choice. Neighbouring spans of one font in one PyMuPDF line are scored as one text, as they are decoded: a span that starts with a vowel sign (దృ split into ద and a span starting with ృ, 2025-special-nov p25) would otherwise look impossible.
3. A font that no candidate decodes (score ≥ 0.15, at least 12 characters) is marked `undecodable` and its text is left out (reported per page as `undecodable_chars`). There is no OCR fallback.

Before decoding, `extract_ssbm.py` joins glyph runs that PyMuPDF splits (same baseline, overlapping, running on to the right) and same-font neighbours, so multi-byte glyph sequences are not cut. Pieces on the same baseline that start further left (masthead halves, side-by-side poem lines) stay separate lines, and a visible gap becomes a space. Slots missing from the converter tables are added in `anu_decoder.py` (`overrides` / `anu7_overrides`), each with the word it was confirmed on against a rendered page, for example:

- Anu 7: `™VA` = హో (హోమము, మహోన్నత), `G` = `+`, consonant bodies typed without their second glyph (`ý` ల, `u` బ, `U` ఖ, `¿` క, `d` స), a leftover `T` after a consonant = ు, `¤` after a virama = aspiration (సెల్ఫ్). `ð` is the ్పు glyph and `ë` the ్ష్మ glyph alone: the converter table keys them with their base consonant (`ప్పు`, `క్ష్మ`), which gave ఇప్ప్పుడు and లక్క్ష్మి (958 and 11 times in the Anu 7 editions).
- Anu 6: `þ` = `×`, `_È¤` = డ్డ (బిడ్డ, చెడ్డ, అడ్డం; it used to come out as డిన), stray talakattu ticks between two letters are dropped (దగ్గర, భక్తి).
- Anu 6 `¤` is both ళ-vattu and డ-vattu (the two look alike in print): after ళ it stays ళ్ళ (కళ్ళు, వెళ్ళు), after any other consonant it is డ-vattu (బాధపడ్డాడు, రోడ్డు, రెడ్డి, బోర్డు, షిర్డి, కోఆర్డినేటర్, వరల్డ్). About 1,600 words per full rebuild used to come out as X్ళ, which is valid Unicode and so was invisible to the leftover count; any X్ళ (X ≠ ళ) left in Anu 6 output now counts as a leftover (`qa_metrics.misread_vattu`, `misread_vattu` in the quality report).
- A visible pollu before a closing quote, digit or sign is kept (‘బాలవికాస్’, క్విజ్’; it used to come out as ‘బాలవికాస’).

### Collapsed glyphs (2011-02, 2011-05)

`glyph_repair.py` decodes every word containing "•" with each candidate byte and keeps the reading with the lowest cost: foreign characters inside the word (Latin, Latin-1, a curly quote), impossible sign sequences, the byte's prior frequency, a character 5-gram model of the magazine's Telugu, and a bonus when the whole word is attested. Both the model and the bonus come from **`glyph_vocab.tsv`**, a frozen word list (words seen in at least 3 cleanly decoded editions; pages of children's columns, village and event reports such as `పల్లెసీమలు - పిల్లగాలులు` and competition results do not count, so a child's name printed there cannot reach 3 editions on its own). Names are kept out of it by these rules: a word is left out when more than 10 % of its uses are in name lines (contents bylines, right-aligned lines, `– name` lines and other short lines that start with an honorific or a dash), or more than 20 % for a word in 30 or more editions (a prolific contributor's surname is common too; `సత్యసాయి` and `బాబా` stay); when it is a word of a name in the private `catalogue/authors.local.json` (private merges and the people the editor hides; the file is read when present, and the committed list was built with it); when it was ever printed in a name line without an adult honorific (it may be a child's name) and appears in fewer than 10 editions; or when it was ever printed next to a child marker in body text (up to four words before a class, a group such as `ద్వితీయ వర్గం`, a "student" mention, also spelled `విద్యార్ధి`, the plurals `విద్యార్థులు` / `విద్యార్థినులు`, `బాలిక` / `బాలుడు`, or an age such as `9 సం॥`, up to four after `చి॥`, `చిరంజీవి`, a standalone `కుమారి`, `Chi.`, `Kum.`, `Master`, a winners or prizes label (`విజేతలు`, `బహుమతులు`, `... విభాగంలో`) or `బాలుడు :` / `బాలిక :`; a word there also counts without a ZWNJ tail or a common ending such as `లు`, `కు`, `గారు`) and appears in fewer than 30 editions. The list holds single words only, never a full name; some given names that are also everyday words stay. It is committed with the code, so the result does not depend on which database is present. Rebuild it only after a decoder change, from a fresh archive: `python glyph_repair.py --build-vocab` (it skips 2011-02/05 and any edition that itself needed the repair), then re-extract 2011-01, 2011-02, 2011-05 and 2020-06. The name-line counts include 2011-02/05, whose repaired text depends on the list, so one rebuild after another can flip a single word in and out; the committed list is the state with it left out. In a simulation that collapses the same bytes in clean 2008-12, 2011-03 and 2012-02 text (run with an earlier list of about 25,000 words; the current one has 23,460), 96–97 % of the affected words come back exactly with the edition held out of the word list (70–74 % without any word list).

## Contents pages → articles

`toc_parser.py` finds the contents page (front pages first, then back pages; it follows the entry numbering onto further pages) and reads it in these forms:

- `N. title …… page`, `N.` / title / page, title and page in two columns (columns are put back in entry-number order), entry numbers printed without a dot;
- tables with a byline column (`N.` / title / author / page) — decided once per edition so names never end up in titles; bylines glued to a title after `శ్రీ`, `శ్రీమతి`, `డా.` … are split off (not when `శ్రీ` starts a deity's name);
- page-number-first tables without entry numbers (2014-11).

Printed page numbers are turned into PDF pages with the offset read from the page folios and checked by finding each title on its page. The older 2002–2005 parser still runs as a fallback and is used only when it finds clearly more titles.

**Bylines and privacy.** The editors' rule for anything public ("names shown", 20 December 2026, replacing decision D under which only serial authors were named): contributors declared that their names would be printed, so names and bylines are shown; only a clear child's name or byline is hidden (a class, an age of 17 or under or student wording in byline position, a children's section, a competition entry), plus anyone the editor hides (`hidden_ids` in `catalogue/authors.json`). An adult marker (an honorific, `గారు`, an adult role) wins over a child marker. That rule belongs to the steps that make public data (`catalogue/`, the site's export); the database here is local. This index only decides which names may be passed on at all: every author name passes one gate (`author_tagger.is_publishable_author`), for contents bylines and page-derived names (right-aligned lines, `– name` lines) alike:

- it is tagged and catalogued only when it starts with an adult honorific (`శ్రీ`, `శ్రీమతి`, `డా.`, `Smt.`, `Dr.` …; `శ్రీ సత్యసాయి…` and `Sri Sathya Sai…` do not count) or is the name of an adult contents-page byline of the same edition;
- never when the name, or the line printed right under it, shows a child marker (`చి॥`, `Chi.`, `Master`, a class, group, age or "student"; `కుమారి` / `Kum.` only as the leading word, since adult given names end in -కుమారి; a former student, పూర్వ విద్యార్థి/ని, and a హెడ్‌మాస్టర్ are adults);
- never when it matches a contents-page byline without an adult honorific;
- never in a children's column (`మీ పేజి`, `జూనియర్స్ …`, `బాలవికాస్ విద్యార్థి …`, …): those articles get no authors at all.

Contents-page bylines are kept in memory only and never written to an output file. This is a heuristic and it errs on the side of leaving adult names out. The page text itself (full-text search) still contains every printed name. Names in running text (event reports and the like) are left to the public export: `ssbmagazine/worker/scripts/export_d1.py` always scrubs children's names and the people `catalogue/authors.local.json` hides, and keeps other adults (organisers, judges, parents) as `series.json`'s `running_text_names` (`children_and_hidden`) says; its `--running-text-adults keep|blank` switch overrides that for a local run.

### Step-by-step (same pipeline, manual)

Use this when debugging one stage:

```bash
# 1) Glyph decode + page structure
python extract_ssbm.py path\to\edition.pdf -o raw.json

# 2) TOC → articles + catalog (normally done inside process_archive
#    via article_builder.export_edition_archive — no separate CLI)

# 3) Index an archive edition folder into SQLite
python index_ssbm.py archive/jan2002 -d ssbm_archive.db

# 4) Optional OCR verify
python verify_ocr.py archive/jan2002
```

---

## Search

### CLI — `search_ssbm.py`

```bash
# Catalog (P1) — default
python search_ssbm.py "స్వామి" -d ssbm_archive.db

# Full text (P2)
python search_ssbm.py "స్వామి" --mode fulltext -d ssbm_archive.db

# Exact word (stricter)
python search_ssbm.py "ప్రేమ" --exact

# Catalog kind filter
python search_ssbm.py "గురు" --kind heading
```

Year scope exists on the DB API / HTML UI; the CLI focuses on mode, kind, and exact match (extend later if needed).

### Browser UI — `search_ui.py`

Dev Flask app over the same DB:

```bash
python search_ui.py -d ssbm_archive.db --port 5056
```

Open **http://127.0.0.1:5056/**

- Tabs: **Catalog (P1)** vs **Full text (P2)**
- **Scope:** all years, decades (`2000s`, `2020s`), or a single year
- **Catalog kind:** heading / author / series
- **Exact word** checkbox

This is a **local research UI**, not a production website.

### Review UI — `review_ui.py`

Separate Flask app for articles flagged for review (side-by-side page image vs extract):

```bash
python review_ui.py -d ssbm_archive.db --archive archive --port 5055
```

Open **http://127.0.0.1:5055/** — use when QA flags / review queues need human correction. Independent of `search_ui.py`. PDF previews resolve the site-relative `pdf_path` (`issues/YYYY/MM.pdf`) against `../ssbmagazine/public`.

---

## Root scripts (who does what)

| File | Role |
|------|------|
| **`process_archive.py`** | **Main entry** — batch PDF → archive → DB |
| **`extract_ssbm.py`** | PDF text/layout extract; calls decoder |
| **`anu_decoder.py`** | Anu/Priyaanka-style glyph → Unicode Telugu |
| **`layout_detect.py`** | Per-font choice of decode layout/source from content statistics |
| **`glyph_repair.py`** | Re-reads text whose glyphs the PDF collapsed into one character (2011-02/05) with the frozen word list `glyph_vocab.tsv` |
| **`priyaanka_decoder.py`** | Older/alternate Priyaanka mapping (legacy; extract path centers on Anu) |
| **`telugu_normalize.py`** | Post-decode cleanup (matras, spaces, composition) |
| **`toc_parser.py`** | Table-of-contents → article spine |
| **`article_builder.py`** | Build articles + front matter; write `archive/<id>/` |
| **`catalog_builder.py`** | P1 catalog rows (heading / author / series) |
| **`author_tagger.py`** | Heuristic author detection on layout |
| **`series_catalog.json`** / **`series_aliases.json`** | Extensible series name lists |
| **`qa_metrics.py`** | Latin-leftover / split-matra style QA signals |
| **`quality_report.py`** | Per-edition status report (`archive/quality_report.json` / `.md`) |
| **`verify_ocr.py`** | Tesseract tel+eng verify against extract (QA only) |
| **`index_ssbm.py`** | Load archive edition into SQLite + FTS |
| **`db_manager.py`** | Schema, FTS, search helpers (`SSBMDatabase`) |
| **`search_ssbm.py`** | CLI search |
| **`search_ui.py`** | Browser search (P1/P2 + scope) |
| **`review_ui.py`** | Browser review queue |
| **`golden/test_golden.py`** | Regression checks for known decode/search bugs |

Supporting / generated (usually **not** in git):

| Path | Role |
|------|------|
| `archive/` | Per-edition JSON/MD/images/QA |
| `ssbm_archive.db` | Search index |
| `extracted_jsons/`, `extracted_txts/` | Older ad-hoc extract dumps |
| `tessdata/` | Local OCR language data |
| `*.pdf` | Source editions (keep outside git) |

---

## Archive folder shape

After a successful process:

```
archive/2026-01/
  edition.json          # id, title, year/month, pdf_path, flags
  raw_extract.json      # full page/block extract + detected fonts
  catalog.json          # P1 entries
  qa_report.json        # extract QA (+ verify if run)
  articles/
    00_front_matter.json|.md
    01_<title>.json|.md
    ...
  images/
    p001_img002.png
    ...
```

---

## Typical workflows

**A. Ingest a few known-good early editions, then search**

```bash
pip install -r requirements.txt
python process_archive.py --pdf-dir ".\issues_sample" --year 2002 --no-verify -d ssbm_archive.db
python search_ui.py -d ssbm_archive.db --port 5056
```

**B. Re-index after fixing decoder (no need to keep old DB)**

```bash
# delete or rename ssbm_archive.db if you want a clean index
python process_archive.py --pdf-dir "...\issues" --year 2002 --force --no-verify -d ssbm_archive.db
```

**C. Print production (separate)**

```bash
pip install pymupdf numpy
python print_merge/merge_border_text.py design.pdf text.pdf -o out.pdf
```

Details, facing pads, and contents-page layouts: [print_merge/README.md](print_merge/README.md).

---

## Tests

```bash
python golden/test_golden.py            # everything (about 1–2 minutes)
python golden/test_golden.py 2025-04    # unit checks + jan/feb 2002 + one era fixture
```

- **Unit checks** (no PDFs): decoder slots (Anu 7 `0x8F` = ృ, `యీ`, హో, `+`, consonant bodies, ు tail, `ð` = ్పు, the nameless `/applelogo` and `/DEL` glyphs; Anu 6 `×`, డ్డ, డ-vattu after any consonant but ళ (ళ్ళ stays), pollu before a closing quote, stray ticks; private-use code points), layout scoring (also a glyph cluster split over two spans), inner-quote, X్ళ, control-character and X్X్X leftovers, collapsed-glyph repair on real 2011-05 words (run twice: same result), the word list leaving byline names, child-marked words, common words mostly printed in bylines and denied names out, and not counting children's sections (synthetic editions, placeholder names), same-baseline merging, contents parsing (byline column, page-first, glued bylines, a number printed twice), the author privacy gate and child markers (leading కుమారి, former students, head masters), junk author lines, children's columns, special-edition ids.
- **jan/feb 2002**: the original decode / contents / normaliser regressions (skipped when the masters are not there).
- **One edition per era** (`ERA_FIXTURES`): read from `../ssbmagazine/public/issues`, skipped when the master is not there. Each checks the chosen layout, leftover rate, contents entries (titles and PDF start pages only, never names), page offset and contents pages, a few words from the text (Anu 6 డ-vattu: పడ్డాడు, రోడ్డు, కోఆర్డినేటర్; Anu 7 ఇప్పుడు, అప్పుడు, వృథా, ఏళ్ళున్నప్పుడు), that no X్ళ, X్X్X or control character next to a Telugu letter is left, and that every tagged author passes the privacy gate.

A fresh clone needs only `telugu-encoder/u2a7mappings.json` (third-party, not in git; see Setup) for the unit checks; the PDF checks skip when the masters are missing.

---

## What we are not doing yet

- Rewiring root scripts into `src/` packages (planned later)
- Production deployment of the Flask UIs
- OCR for text in undecodable fonts (2013-05 cover pages); the text is dropped and reported instead
- Telling children's bylines from adults' beyond the honorific and child-marker rules above

When in doubt: start from **`process_archive.py`** for ingest and **`search_ui.py`** for exploration; treat everything else as a stage you only call when debugging that stage.
