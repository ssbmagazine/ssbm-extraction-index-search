# Decoding the magazine's legacy Telugu fonts

How the extractor turns the text layer of an SSBM master PDF into Unicode
Telugu, and what to do when an edition arrives in a font, layout or export
that the decoder does not know yet. Everything here is checked against the
code on branch `rebuild` (December 2026); file and function names are given as
`file.py:function`.

Read this before you touch `anu_decoder.py`, `layout_detect.py` or the
decoding parts of `extract_ssbm.py`. For the end-to-end steps of adding an
edition (site, PDFs, search, catalogue, deploy) see the main `README.md` here
and `worker/README.md` in the site repo.

Contents:

1. [Why the text needs decoding](#1-why-the-text-needs-decoding)
2. [Eras seen so far](#2-eras-seen-so-far)
3. [The pipeline, step by step](#3-the-pipeline-step-by-step)
4. [Procedure: a new font, slot or era](#4-procedure-a-new-font-slot-or-era)
5. [Known quirks and where they are fixed](#5-known-quirks-and-where-they-are-fixed)
6. [Appendix: diagnostic tools](#6-appendix-diagnostic-tools)

---

## 1. Why the text needs decoding

The magazine was typeset in PageMaker with the **Anu** family of Telugu fonts
(Priyaanka for body text, Kranthi, Brahma, Jyothi, RamanaBrush, Deepika and
many more for display). These fonts predate Unicode Telugu: each glyph sits
in a Latin code slot, and one printed akshara is often several glyphs (a
consonant body, a vowel sign, a subscript consonant, a ra-vattu typed before
its consonant). The PDF text layer therefore holds Latin-1 "junk" such as
`|ü⁄≈£î+{≤eTT`, which reads as పుకుంటాము only through the font's glyph table.

Three facts drive the whole design:

* **Two glyph layouts.** "Anu 6" (2002 to early 2023) and "Anu 7" (from
  2023-04) put many glyphs in different slots, **under the same font names**:
  Priyaanka is Anu 6 in 2007 and Anu 7 in 2025. Font names are not evidence.
* **Two ways the PDF spells a byte.** For nearly every master PyMuPDF
  returns the MacRoman character of each glyph's byte (`source = "macroman"`),
  whether the font is a Type 1 subset with glyph names or a Type0 /
  Identity-H subset with a ToUnicode map. Two 2011 masters yield the
  Windows-1252 character instead (`source = "cp1252"`). The glyph tables are keyed by the
  Windows-1252 spelling, so MacRoman text is transcoded first.
* **Some exports hide or damage the bytes.** Anonymised subsets (`TT2B71O00`,
  `CIDFont+F4`), symbol-encoded subsets (private-use code points), glyphs
  with no Unicode name (reported as control characters), and one export that
  folds ten different slots into a single "•".

The decoder therefore decides **per font** which layout and source read it
best, from the text itself, and counts every way a wrong reading can show.

## 2. Eras seen so far

From the decode plans recorded in `archive/<id>/raw_extract.json`
(`decode.fonts`) for the 156 masters indexed in December 2026:

| Editions | Layout / source | Fonts | Notes |
|---|---|---|---|
| 2002-01 → 2023-03 (123 editions) | `anu6` / `macroman` | Priyaanka, PriyaankaBold; display fonts Kranthi, RamanaBrush, Jyothi, Brahma, BapuBrush, Deepika, Prabhava, Pragathi, PragathiSpecial, Vasantha, Ajantha, Dharani, Pridhvi, Pallavi, Anupama, Gowthami, Ravali, Neelima, Kalaanjali and others | all decode with the same Anu 6 tables |
| 2011-02, 2011-05 | `anu6` / `cp1252` | Type0 / Identity-H subsets with a Windows-1252 ToUnicode map | ten slots collapsed into "•"; re-read by `glyph_repair.py`; reported **indexed-degraded** |
| 2013-05 | `anu6` / `macroman` | plus three cover-page subsets (Priyaanka, PriyaankaBold, Kranthi) from another machine | no layout decodes them: about 1,300 characters dropped and reported; **indexed-degraded** |
| 2020-06, 2020 special (Gurutarangini) | `anu6` / `macroman` | named fonts plus one anonymised `TT…O00` subset read as `anu6` / `cp1252` | 2020-06 has a few collapsed words too |
| 2023-04 → 2026-09 (31 editions) | `anu7` / `macroman` | only anonymised `TT…O00` subsets: 2023-04 to 2023-07, 2023-10, 2025-03, 2025-08; symbol-encoded `CIDFont+F…` subsets: 2023-08; named fonts (Priyaanka, Brahma, Kranthi …) in the Anu 7 layout: 2023-11 onwards; 2025 November special mixes both | glyphs without a Unicode name (`/applelogo`, `/DEL`): about 1,000 characters in 16 editions |

Every master so far has a real text layer (no scanned editions). The months
still missing (2008–2010, most of 2014–2022, most of 2024 …) are expected to
follow the same eras, but that is a guess: run the census (tool A) on every
new master before trusting it.

## 3. The pipeline, step by step

```
master PDF
  │  PyMuPDF page.get_text("dict")                 extract_ssbm.py:extract_pdf_to_structured_text
  ├─ fix_nameless_glyphs        /applelogo, /DEL   extract_ssbm.py:fix_nameless_glyphs
  ├─ page_font_keys             name#SUBSET keys   extract_ssbm.py:page_font_keys
  ├─ plan_edition_fonts → classify_fonts           extract_ssbm.py / layout_detect.py
  │     one plan per font: anu (layout, source) | latin | drop | undecodable
  ├─ per block: merge_line_runs (rejoin split glyph runs)
  │     per run: decode_span → AnuToUnicodeDecoder.decode
  │                          or glyph_repair.decode_collapsed (cp1252 + "•")
  ├─ normalize_telugu_text                         telugu_normalize.py
  ├─ QA counters per Anu run (leftover, invalid, X్ళ, control, X్X్X)
  └─ raw_extract.json  (decode.fonts, decode.telugu_runs, page_qa)
        → toc_parser / article_builder / catalog_builder → index_ssbm → ssbm_archive.db
        → quality_report.py (per-edition status)
```

### 3.1 Reading the text layer

`extract_pdf_to_structured_text` reads every page once with
`page.get_text("dict")` (blocks → lines → spans, each span with its font name,
size, bbox and text). What PyMuPDF puts in `span["text"]` depends on how the
PDF names the glyphs:

* **MacRoman spelling** (nearly every master: Type 1 subsets with glyph
  names, the anonymised `TT…O00` subsets included, and the Type0 /
  Identity-H subsets with a ToUnicode map of 2023-08 and most editions from
  2025-04): each glyph comes out as the MacRoman character of its byte
  (`|`, `ü`, `⁄`, `≈`).
* **Windows-1252 spelling** (2011-02, 2011-05, and one subset each in 2020-06
  and the 2020 special): the characters are already the Windows-1252
  spelling.
* **Symbol-encoded subsets** (2023-08 `CIDFont+F…`): byte N arrives as the
  private-use code point U+F000 + N. `anu_decoder.py:pua_to_cp1252` (and the
  same rule inside `transcode_from_macroman`) folds it back to the byte.
* **Look-alike code points.** For a few MacRoman glyph names PyMuPDF returns a
  twin code point (Greek Δ for ∆ INCREMENT, Ω OHM for Ω, Greek μ for µ MICRO,
  ∙ for ·). `anu_decoder.py:_PDF_CHAR_FIXUPS` maps them back so the byte is
  found. The µ case matters: 0xB5 is the Anu 7 closing quote.
* **Glyphs without a Unicode name.** The anonymised `TT…O00` subsets put their
  glyphs at low codes and name each one in the font's `/Encoding
  /Differences`. Two names have no Unicode value, so PyMuPDF reports the bare
  code (a control character, even a tab or line break that splits the word):
  `/applelogo` (MacRoman 0xF0, the Anu 7 ్పు glyph) and `/DEL` (0x7F, ృ).
  `extract_ssbm.py:fix_nameless_glyphs` reads the Differences array
  (`font_differences`) and rewrites those codes to what PyMuPDF reports for
  the same glyphs in a plain MacRoman font (`_NAMELESS_GLYPHS`:
  `applelogo` → U+F8FF, `DEL` → U+007F). Only codes below 0x20 are
  remapped, and a code two same-named subsets disagree on is left alone. The
  count is recorded as `decode.nameless_glyphs_mapped`.

### 3.2 Font keys

Spans carry only the base font name, but one PDF can embed two different
subsets under the same name with different encodings (2013-05: cover pages
from another machine). `page_font_keys` builds keys of the form
`Priyaanka#GMINNG` from the subset tag whenever the tag is unique for that
name on the page, and every later step works on those keys.

### 3.3 Choosing a layout per font

`extract_ssbm.py:plan_edition_fonts` groups the text by font key (neighbouring
spans of one font in one PyMuPDF line are joined first, because PyMuPDF can
split a glyph cluster over two spans: దృ as ద plus a span starting with ృ)
and calls `layout_detect.py:classify_fonts`, which works like this:

1. **Name hints** (`font_kind_hint`): `DROP_FONT_HINTS` (dingbats; the text is
   ornaments) → `drop`; `LATIN_FONT_HINTS` (Times, Arial, Helvetica, Courier …)
   → `latin`, kept as typed; `ANU_FONT_HINTS` (priyaanka, brahma, kranthi,
   jyothi, deepika, anu …) → a prior that the font is Telugu. Any other name
   is `unknown` and judged by content alone.
2. Filler runs are ignored (`is_filler_text`: `1234567890…` rulers, repeated
   place holders).
3. A sample of up to ~6,000 characters is decoded with **every candidate**
   (`anu6`, `anu7`) × (`macroman`, `cp1252`) and scored by `decode_quality`:
   `score = (leftover + 2 × invalid) / characters`, where *leftover* counts
   characters that must not survive a correct decode (`LEFTOVER_RE`: Latin
   letters, Latin-1, Greek, math and similar; plus a curly quote between two
   Telugu letters, `INNER_QUOTE_RE`) and *invalid* counts impossible
   sequences (`_INVALID`: two vowel signs in a row, virama before a vowel sign
   or anusvara, a vowel sign or virama starting a word). The lowest score
   wins; ties prefer `macroman`, then `anu6`.
4. Decision:
   * the share of non-ASCII characters in the raw text is below 0.08 and the
     name is not an Anu name → English (`latin`, "ascii-like content");
   * best score below `UNDECODABLE_SCORE` (0.15) with some Telugu → `anu` with
     that layout and source;
   * an Anu-named font with best score ≥ 0.15 and at least `MIN_JUDGED_CHARS`
     (12) characters → `undecodable`: its text is **left out** and counted
     per page as `undecodable_chars` (there is no OCR fallback);
   * **an unknown-named font that no candidate decodes stays `latin`** ("no
     layout decodes cleanly") and its raw bytes go into the text as they are.
     This is the most dangerous outcome for a new font: watch for it in the
     census.
5. **Edition prior** (`_apply_edition_prior`): a font with fewer than 400
   characters takes the edition's dominant (layout, source) unless its own
   pick scores more than 0.03 better. A 20-character display line cannot
   choose a layout reliably on its own; the body font can.

The result is stored in `raw_extract.json` as `decode.fonts` (font, kind,
layout, source, score, chars, reason) and `decode.dominant_layout` /
`dominant_source`.

### 3.4 The glyph tables

`anu_decoder.py:AnuToUnicodeDecoder` loads `telugu-encoder/u2a7mappings.json`
(not in git; see the README's "Decoder tables"). It holds Unicode → glyph
tables in three parts per layout: `unicode2Anu6` (97 entries, single signs
and letters), `unicode2Anu6_vattu` (41, subscript consonants) and
`unicode2Anu6_gunintam` (615, consonant + vowel combinations), and the same
three for Anu 7 (97 / 40 / 513). `isLeftVattu` and `anu7_misc` are in the file
but not used by the decoder.

`_build_engine` reverses them into glyph-string → `{text, type}` maps:

* type `base` (from the first table; vowel signs ా … ౌ in it become
  `vowelsign`), `vattu`, `gunintam`;
* Telugu digits are skipped;
* collisions: చ and జ win over the archaic ౘ / ౙ, and `^Î:` is not read as ధః.

`_inject_overrides` then adds or replaces entries from two dicts in the code:
`overrides` (Anu 6) and `anu7_overrides` (Anu 7). **All corrections live
there, in git, each with the word and edition it was confirmed on.** Do not
edit `u2a7mappings.json`: it is a third-party file outside git, so an edit
there is lost on the next machine. Keys are sorted longest first, and
matching is greedy (longest key at each position, `max_len` 5–6 characters).

### 3.5 What `decode()` does with a run

`AnuToUnicodeDecoder.decode(text, layout, source)`:

1. **Spell the bytes the table's way.** `source="macroman"` →
   `transcode_from_macroman` (each character → its MacRoman byte → the
   Windows-1252 character of that byte; look-alikes and private-use codes
   handled as in 3.1). `source="cp1252"` → only the private-use fold.
2. **Anu 7 pre-fixes:** 0x8F is the vocalic-R sign ృ (folded onto the table's
   own 0x7F slot), 0xAD becomes `TT`, `Å£` is protected for the post-fix.
3. **Greedy glyph matching** with a small state machine (variables `e`, `n`,
   `s`, `v`, `o` in the code). What each entry type does:

   | type | meaning | use it for |
   |---|---|---|
   | `base` | written where it stands, after any pending vowel sign or ra-vattu | punctuation, digits, signs (`×`, `+`, `-`), independent vowels, full aksharas that end a cluster |
   | `gunintam` | starts a new akshara: its consonant goes out now, its vowel signs wait until the subscripts typed after it are written; a trailing virama in the text means an explicit pollu | a consonant body, alone or with its vowel (`ý` = ల, `™VA` = హో) |
   | `vowelsign` | a dependent vowel sign typed as its own glyph; waits for the next non-subscript glyph | `Ö` = ూ tail, `ù` = ొ, `å` = ౖ |
   | `vattu` | a subscript typed after its base: written at once as virama + text; the text may include the vowel the glyph carries (`ð` = `పు` gives ్పు) | subscript consonants |
   | `vattu` with text `ర` | ra-vattu, typed before its consonant: held and written after the next consonant body | ra-vattu glyphs |

   An unmatched character is copied through (it then shows up as a
   leftover). A pending explicit pollu before another consonant becomes
   virama + ZWNJ (`కోఆర్డినేటర్‌గా`); before a quote, digit or sign it stays a
   visible pollu (`‘బాలవికాస్’`, 2004-04 p20).
4. **Layout post-fixes.** Anu 7: `Å£` → క, `{` → ట, `¤` after a consonant (a
   virama may sit between) is the aspiration stroke (ర్బ¤ → ర్భ, సెల్ప్¤ →
   సెల్ఫ్; `_ANU7_ASPIRATE`), a left-over `T` after a cluster is the ు tail
   (`_ANU7_U_TAIL`) and after a virama a typo that is dropped
   (`_ANU7_DEAD_TAIL`), `క్ష్ష్మ` → `క్ష్మ`. Anu 6: stray talakattu ticks
   between two letters are dropped (`_ANU6_STRAY_TICK`; `Î` before a virama
   is kept, it can be an aspiration stroke).
5. **Reordering left-over prefix glyphs:** `¿` (ే), `Ã` (ె) and `„`
   (ra-vattu) typed before their cluster, and in Anu 6 `¢` (ra-vattu before
   `రాష్ట్రాల`, `స్త్రీ`); then consonant + vowel sign + virama + consonant
   is reordered to consonant + virama + consonant + vowel sign. `Ð` → `-`.
6. `telugu_normalize.py:normalize_telugu_text` (3.6), then in Anu 6
   `fix_anu6_da_vattu` (3.7).

`decode()` is deterministic and cheap; the census and leftover tools in the
appendix call it directly.

### 3.6 Normalisation

`telugu_normalize.py:normalize_telugu_text` runs on every decoded run and
again on every block: NFC, then (until stable) a space between a consonant and
its virama (`లక్ష ్మమ్మ`), a vowel sign typed before a trailing subscript and
split by a space (`లక్షి ్మ` → `లక్ష్మి`), and a space before a vowel sign.
`_WORD_FIXES` holds whole-word repairs (`సంరాత` → `సంగీత`); prefer a glyph
fix in the decoder over a word fix here.

### 3.7 Repairs after decoding

* **Anu 6 ళ / డ subscript** (`anu_decoder.py:fix_anu6_da_vattu`). Anu 6 types
  the ళ-vattu and the డ-vattu with one glyph (`¤`); they look alike in print.
  After ళ it stays ళ్ళ (కళ్ళు, వెళ్ళు); after any other consonant it is the
  డ-vattu (బాధపడ్డాడు, రోడ్డు, బోర్డు, కోఆర్డినేటర్, వరల్డ్). About 1,600
  words per full rebuild used to come out as X్ళ.
* **Collapsed glyphs** (`glyph_repair.py`, called from
  `extract_ssbm.py:decode_span` when a font's source is `cp1252` and the run
  contains "•"). Every word with "•" is decoded with each candidate byte
  (`_CANDIDATE_COUNTS`: the slots the 2011 export collapsed, with their
  frequency in clean text of the same era) and the cheapest reading wins:
  foreign characters (weight 10), impossible sequences (6), the byte's prior
  (1), a character 5-gram model (0.5) and a bonus for a word attested in
  `glyph_vocab.tsv` (2 × log(1 + count)). The word list is frozen and
  committed, built only from cleanly decoded editions, with name-like words,
  child-marked words and private names kept out (README, "Collapsed
  glyphs"). The counts are in `decode.collapsed_repair`; an edition with
  more than 20 re-read words is reported **indexed-degraded** because this is
  a heuristic.

### 3.8 Quality counters

Per decoded Anu run, `extract_ssbm.py` adds up (`decode.telugu_runs` in
`raw_extract.json`):

| counter | what it catches | defined in |
|---|---|---|
| `leftover` | characters that should not survive (`LEFTOVER_RE`, `INNER_QUOTE_RE`) plus the three below | `layout_detect.py:decode_quality` |
| `invalid` | impossible sign sequences | `layout_detect.py:_INVALID` |
| `misread_vattu` | Anu 6 X్ళ with X ≠ ళ (valid Unicode, so invisible otherwise) | `qa_metrics.py:misread_vattu` |
| `control` | control or private-use characters: glyphs the PDF could not name | `layout_detect.py:CONTROL_RE` |
| `tripled` | one consonant three times, X్X్X (a subscript decoded with its base) | `layout_detect.py:_TRIPLED`, `qa_metrics.py:tripled_consonants` |

`leftover_rate = leftover / characters` and `top_leftovers` (the 20 most
frequent offending characters) are what you look at first. The page-level
`qa_metrics.py:analyze_text_glyphs` counts similar things on the final page
text (`qa_summary` in `raw_extract.json`).

`quality_report.py:edition_quality` turns them into a status (thresholds at
the top of the file):

| rule | limit |
|---|---|
| leftover rate | > 0.5 % → degraded (`MAX_LEFTOVER_RATE`) |
| invalid rate | > 0.5 % (`MAX_INVALID_RATE`) |
| control characters, X్X్X | more than 1 per 10,000 Telugu-run characters (`MAX_CONTROL_RATE`, `MAX_TRIPLED_RATE`) |
| text in undecodable fonts | > 2 % (`MAX_UNDECODABLE_SHARE`) |
| collapsed words re-read | > 20 (`MAX_REPAIRED_WORDS`) |
| contents / segmentation | fewer than 4 articles, < 60 % of text in articles, contents titles found on < 50 % of their pages, contents not parsed |

The golden era checks are stricter: leftover rate ≤ 0.2 % unless a fixture
says otherwise, and no X్ళ, control character or X్X్X at all. In December
2026 the 153 good editions had a median leftover rate of 0.009 % and a maximum
of 0.05 %; treat anything above 0.05 % in a new edition as a gap to explain.

**OCR verify** (`verify_ocr.py`, optional, run by `process_archive.py` unless
`--no-verify`) renders each page, runs Tesseract `tel+eng` (it uses
`tessdata/` in this repo when `eng.traineddata` is there) and compares the
amount of Telugu with the decoded page: `coverage_low` when OCR sees more than
40 Telugu characters and the decode has less than 55 % of that amount. It is a
check only; nothing from OCR goes into the index.

## 4. Procedure: a new font, slot or era

Work in a scratch folder and a throwaway database until the gates pass; touch
`archive/` and `ssbm_archive.db` only at the end (4.11).

```bash
cd ssbm-extraction-index-search
S=$(mktemp -d)                        # scratch: tools, renders, trial archive
PDF=../ssbmagazine/public/issues/2027/01.pdf
# save the tools of section 6 into "$S" (font_census.py, leftovers.py, ...)
```

Never run `python extract_ssbm.py "$PDF"` without `-o`: it writes
`<master>_extracted.json` next to the master.

### 4.1 Census: what is in the PDF and how is each font read?

```bash
PYTHONPATH=. python "$S/font_census.py" "$PDF"
```

It lists the embedded fonts and, per font key, the plan
(`kind layout/source score chars reason`) with the four candidate scores.
Then a trial ingest into scratch:

```bash
python process_archive.py --pdf "$PDF" --no-verify --force --out "$S/archive" -d "$S/trial.db"
python quality_report.py -d "$S/trial.db" --archive "$S/archive" --pdf-dir "$S/none" --out "$S/qr"
cat "$S/qr/quality_report.md"
python -c "import json,sys; d=json.load(open(sys.argv[1]))['decode']; print(d['dominant_layout'], d['dominant_source'], d['telugu_runs'])" "$S/archive/2027-01/raw_extract.json"
```

Read the census like this:

| what you see | what it means | go to |
|---|---|---|
| every Telugu font `anu`, one candidate ≈ 0, the others 0.2–0.4; leftover rate ≤ 0.05 % | a known layout; nothing to do | 4.10 |
| right layout chosen, but `leftover` > 0.05 % or a few recurring `top_leftovers` | missing or wrong slots | 4.2, 4.3 |
| `control` > 0 | glyphs without a Unicode name | 4.4 |
| `tripled` or `misread_vattu` > 0 | a subscript read wrongly but as valid Unicode | 4.3 |
| a font `undecodable`, or an unknown-named font `latin` with reason "no layout decodes cleanly" and real text | a new encoding (or a damaged subset) | 4.3 if one candidate is close (0.02–0.15), else 4.5 |
| source `cp1252` and "•" in the raw text, `collapsed_repair` in `decode` | collapsed slots | 4.7 |
| raw span text already contains Telugu letters (U+0C00–U+0C7F) | a Unicode font, not Anu | 4.6 |
| almost no text, `undecodable_chars` or OCR `coverage_low` on most pages | a scan or outlined text | 4.8 |

**Telling the family.** Only the scores do. The wrong Anu layout scores
around 0.2–0.4 on body text (2007-04 Priyaanka: `anu6/macroman` 0.0,
`anu7/macroman` 0.26), the wrong source about as badly. Two raw samples from
the unit checks show the difference (MacRoman spelling):

```text
Anu 6:  N ã¨`«º™ê~Ú ÉÏÅqHÍãπ      → శ్రీ సత్యసాయి బాలవికాస్
Anu 7:  kÕsTT+ e+<˚ »>∑<äTZs¡T+   → సాయిం వందే జగద్గురుం
```

Anu 7 text is full of `T` (the ు tail), `+` (anusvara) and `e` (the వ body;
`eT` is మ). The glyph chart (tool D) settles it:
if a new font draws the same glyph at almost every code as a known Priyaanka
subset of the era, it is that layout plus a few overrides.

### 4.2 Find what is missing

```bash
PYTHONPATH=. python "$S/leftovers.py" "$PDF" 20
```

For each offending character (most frequent first) it prints up to three
examples: page, font key, layout, the decoded word, and `key-text`, the raw
run in the **Windows-1252 spelling the tables use**. Keys you add must be in
that spelling: for a MacRoman font take the characters from `key-text` (or
`AnuToUnicodeDecoder().transcode_from_macroman(raw)`), never the raw PyMuPDF
characters. The tool calls `decode()` directly, so collapsed "•" words are
shown unrepaired.

### 4.3 Confirm each slot against the printed page, then add it

For every candidate slot:

1. **See the printed word.** Dump the page and render it:
   ```bash
   PYTHONPATH=. python "$S/evidence.py" "$PDF" 7 Priyaanka "$S/p7.png"
   open "$S/p7.png"
   ```
   Each line shows `font layout/source 'raw' -> decoded`. Read the printed
   word on the render. Tesseract can give a hint for longer lines
   (`TESSDATA_PREFIX=tessdata tesseract "$S/p7.png" - -l tel`), but it
   misreads display fonts: the page, read by eye, is the authority.
2. **See the glyph itself.** `PYTHONPATH=. python "$S/glyph_chart.py" "$PDF"
   Priyaanka "$S/chart.png"` draws every glyph of the embedded font,
   labelled with its table byte (hex) and Windows-1252 character. Compare with
   a known font of the same era to spot moved slots. It works for Type 1 /
   CFF subsets (most masters); Type0 / Identity-H TrueType subsets (2011-02,
   2011-05, 2023-08 and most editions from 2025-04; the census prints the
   font type and encoding) have no usable character map and give an empty chart, so use the page
   renders, or chart the same font from a master that embeds it as Type 1.
3. **Decide the role** (see the table in 3.5): a whole sign (`base`), a
   consonant body (`gunintam`), a separate vowel sign (`vowelsign`), a
   subscript (`vattu`; text without the virama), a ra-vattu (`vattu` with
   text `ర`), or a multi-glyph sequence (a longer key; the longest match wins,
   e.g. `™VA` = హో, `sTÖ` = యీ, `_È¤` = డ్డ).
4. **Check what the table says now** and what else uses that key:
   ```bash
   python - <<'EOF'
   from anu_decoder import AnuToUnicodeDecoder
   d = AnuToUnicodeDecoder()
   m = d.engines["anu7"]["mapping"]            # or "anu6"
   print(m.get("ð"))                            # current reading of one key
   print([(k, v) for k, v in m.items() if v["text"] in ("పు", "ప్పు")])
   EOF
   ```
5. **Add the override** to `overrides` (Anu 6) or `anu7_overrides` (Anu 7) in
   `anu_decoder.py:_inject_overrides`, with a comment naming the word, the
   edition and the page where you confirmed it, like the existing entries.
   Never add a slot you have not seen printed. Do not re-add the three Anu 6
   overrides removed earlier (`w` → రా, `l` → ి, `b` → ్లీ): the table
   already maps them to గీ, జి, లీ, and the overrides had turned సుగ్రీవుడు
   into సురావ్రుడు and పేజి into పేరు across the archive.
6. **Context-dependent glyphs** (one glyph, two readings, as the Anu 6 `¤`)
   cannot be a table entry. Fix them in a post-step of `decode()` (as
   `fix_anu6_da_vattu`, `_ANU7_ASPIRATE`, `_ANU7_U_TAIL`) and test both
   readings.
7. **A misreading that is valid Unicode hides from the leftover rate.** If you
   find one (X్ళ, X్X్X and control characters were such cases), add a
   counter the way commit 5c666b2 did: a finder in `qa_metrics.py`, its count
   in `layout_detect.py:decode_quality` and the `anu_stats` of
   `extract_pdf_to_structured_text`, a threshold in `quality_report.py`, and a
   golden check.
8. Add a unit check (4.9), re-run tools A and B on the edition, and repeat
   until the leftovers are explained.

### 4.4 Glyphs without a Unicode name

Symptom: `control` > 0, words split by tabs or line breaks, characters such
as `\x0b` or `\r` inside Telugu words. Find the glyph names at low codes:

```bash
python - "$PDF" <<'EOF'
import sys
from collections import Counter
import pymupdf as fitz
from extract_ssbm import font_differences
doc = fitz.open(sys.argv[1]); low = Counter(); seen = set()
for page in doc:
    for xref, *_ in page.get_fonts(full=True):
        if xref not in seen:
            seen.add(xref)
            low.update(name for code, name in font_differences(doc, xref).items() if code < 0x20)
print(low.most_common(30))
EOF
```

Most names there are ordinary MacRoman glyph names (`lessequal`, `integral`,
`summation` …) that PyMuPDF already resolves. A name PyMuPDF cannot resolve
(like `applelogo` and `DEL`) needs an entry in
`extract_ssbm.py:_NAMELESS_GLYPHS`: name → the character PyMuPDF reports for
that glyph in a plain MacRoman font, which is
`bytes([<MacRoman code of the glyph>]).decode("mac_roman")` (0xF0 →
U+F8FF, 0x7F → U+007F). Then confirm the decoded word on the page (4.3) and
add a unit check like `anu7 nameless ్పు` in `golden/test_golden.py`.

### 4.5 A genuinely new encoding (a third layout)

Not needed so far. If a font family is neither Anu 6 nor Anu 7 (every
candidate ≥ 0.15 on clean body text, and the glyph chart differs wholesale):

1. Build its glyph-string → Unicode table from glyph evidence (charts and
   printed words, 4.3), in the same three parts (base / vattu / gunintam) or
   directly as `{key: {"text", "type"}}`. Keep it in a committed file of this
   repo, not in `u2a7mappings.json`.
2. Add the layout name to `anu_decoder.py:LAYOUTS`, build its engine in
   `__init__` (`self.engines[...]`), and give `decode()` its layout-specific
   pre- and post-steps. `classify_fonts` tries every name in `LAYOUTS`, so
   the scoring picks it up; review the tie-break in `classify_fonts`
   (`macroman` first, then `anu6`).
3. Add the family's font names to `layout_detect.py:ANU_FONT_HINTS` so short
   runs are not passed through as English.
4. Fixtures (4.9) and the regression run (4.11) as for any decoder change.

### 4.6 A Unicode Telugu text layer

Not seen yet, and **not handled**: a font whose text is already Unicode
Telugu is classified as `anu` (it scores 0 with every candidate) and decoded,
which damages its punctuation (a curly quote “ becomes `Ò` in Anu 6 or `్బ`
in Anu 7; checked with `classify_fonts` on Unicode sample text). Raw Anu text
never contains Telugu code points, so the fix is simple: in
`classify_fonts`, give a font whose raw sample is mostly U+0C00–U+0C7F its
own kind (pass through, normalise only) and teach `decode_span` to keep it;
add a unit check with Unicode text and curly quotes.

### 4.7 Collapsed glyph slots

The 2011-02/05 export maps every slot that is undefined in Windows-1252 to
one "•"; the printed page shows the same wrong glyph, so neither the text
nor OCR has the byte. `glyph_repair.py` re-reads these words automatically
(3.7) and the edition is reported degraded. Before accepting that, **look for
another copy of the same edition** (other old uploads or printer bundles):
a MacRoman export of the same pages decodes cleanly. If the new edition is
the only copy:

* the repair runs without any change; check `decode.collapsed_repair`
  (`tokens`, `attested`, `unresolved`) and read a page or two;
* if its byte set differs from `_CANDIDATE_COUNTS`, add the new byte with a
  frequency counted in clean text of the same era;
* rebuild `glyph_vocab.tsv` only after a decoder change, from a fresh
  archive, with the private `catalogue/authors.local.json` present:
  `python glyph_repair.py --build-vocab` (it leaves out 2011-02, 2011-05 and
  every edition whose own words were repaired; `--exclude <id>` leaves out
  more), then re-extract 2011-02, 2011-05 and 2020-06. The privacy rules of
  the list are in the README.

### 4.8 A scan, or text drawn as outlines

There is no OCR path in extraction. Signs: the census finds almost no text,
pages have `undecodable_chars`, or OCR verify flags `coverage_low` on most
pages. First look for another copy with a text layer. If there is none, the
edition can still go on the site (the PDF needs no text layer), and it is
left out of search, or indexed with whatever text exists and reported as
degraded. An OCR route (Tesseract `tel` with the data in `tessdata/`) would be
new work: it must mark its text as OCR, skip the glyph decoder, and be
excluded from `glyph_vocab.tsv`.

### 4.9 Golden fixtures

`golden/test_golden.py` has three layers:

* **Unit checks** (`unit_checks`): one line per slot or rule. Write the raw
  text in the Windows-1252 spelling and decode it with `source="cp1252"`, or
  in MacRoman spelling with the default source, and compare with the
  expected Unicode:
  ```python
  eq("anu7 ప్పు", dec.decode("nsTTq|ü\uf0f0&ÉT", layout="anu7"), "అయినప్పుడు")
  ```
  Use words, never names. For a post-step, test both readings (ళ్ళ stays,
  X్ళ becomes X్డ).
* **jan/feb 2002** (`GOLDEN_EXPECTATIONS`, masters `jan2002.pdf` /
  `feb2002.pdf` in the repo root, not in git).
* **One edition per era** (`ERA_FIXTURES`, read from
  `../ssbmagazine/public/issues`, skipped when the master is missing). Add
  one for every new font family, export type or contents layout:

  ```python
  "2027-01": {  # what is new about this era, in one line
      "pdf": "2027/01.pdf",
      "layout": ("anu7", "macroman"),      # expected dominant (layout, source)
      "max_leftover_rate": 0.002,          # optional; 0.002 is the default
      "min_entries": 12,                   # contents entries at least
      "page_offset": 2,                    # PDF page = printed page + offset
      "toc_pages_include": [3],            # optional
      "parser": "page_first",              # optional: v2 | page_first | legacy
      "entries": {1: ("<title as printed>", 4)},   # contents no. → (title, PDF start page)
      "body_contains": ["ఇప్పుడు"],        # words the fix must produce
      "body_excludes": ["ప్ప్పు"],         # forms it must not
  },
  ```

  Titles only, never bylines or names. Every era fixture also fails on any
  X్ళ, control character or X్X్X in the article text and on an author tag
  that fails the privacy gate.

Run `python golden/test_golden.py` (everything, a minute or two) or
`python golden/test_golden.py 2027-01` (unit checks, the 2002 PDFs and that
fixture). It exits 1 on any failure and writes `golden/last_run.json`
(git-ignored).

### 4.10 What proves a font works

For the new edition (trial database first):

* every Telugu font is `anu` with the expected layout; no `undecodable`; no
  unknown-named `latin` font with "no layout decodes cleanly" and more than a
  few dozen characters;
* `telugu_runs.leftover_rate` ≤ 0.05 % (like the rest of the archive), and
  every remaining `top_leftovers` entry explained (a real quote next to a
  letter, an English word inside a Telugu font);
* `control`, `tripled`, `misread_vattu` = 0; `invalid_rate` well under 0.5 %;
* the quality report says **indexed-good**;
* a page read side by side with its render shows no wrong aksharas (read at
  least one body page and one display-font page);
* optional: OCR verify without `coverage_low`
  (`python process_archive.py --verify-only "$S/archive/<id>"`);
* `python golden/test_golden.py` passes, including the new fixture.

### 4.11 Keep the earlier eras from regressing

Any change to `anu_decoder.py`, `layout_detect.py`, `extract_ssbm.py`,
`telugu_normalize.py` or `glyph_repair.py` affects every edition. Before it is
committed:

1. `python golden/test_golden.py` passes (all eras).
2. Re-extract everything into a **new** database; keep the old one:
   ```bash
   cp ssbm_archive.db ssbm_archive.before-<change>.backup.db   # git-ignored name pattern
   python process_archive.py --force --no-verify -d ssbm_archive.next.db
   python quality_report.py -d ssbm_archive.next.db
   git diff --stat archive/quality_report.json archive/quality_report.md
   ```
   `process_archive.py` without `--pdf` takes every master under
   `../ssbmagazine/public/issues`. Extraction of different years can run in
   parallel (`--year`, each with its own throwaway `-d`), but index into one
   database from one process at a time (README, "How to process magazines").
3. Compare the reports: `status_counts` must not lose any `indexed-good`
   edition; the totals `misread_vattu`, `control_chars`, `tripled_consonants`
   must not grow; per edition, no leftover rate may rise noticeably.
4. Compare the text itself, old database against new (tool E):
   ```bash
   python "$S/db_word_diff.py" ssbm_archive.before-<change>.backup.db ssbm_archive.next.db
   ```
   It lists the editions whose pages changed and the words lost and gained.
   Every lost word must be a broken form and every gained word its repair
   (for the ్పు fix: `అప్ప్పుడు` lost, `అప్పుడు` gained). A change in an era
   you did not mean to touch is a regression. The output is page text, so it
   can contain names: keep it local.
5. Then make `ssbm_archive.next.db` the real one (`mv`), and rebuild what
   depends on it: catalogue, D1 export, and the site's search data.

### 4.12 Month names and other text the pipeline matches

Decoding is not the only place that knows printed Telugu:

* `toc_parser.py:_MONTHS` (running headers and page-folio stripping) has
  జనవరి … డిసెంబరు with -ర్ and -రు endings and ఏప్రియల్, but not జులై,
  ఆగష్టు, డిశంబర్ or డిశంబరు. If a new edition prints one of these in its
  running header and its page offset comes out wrong, add the spelling there.
* the site's cover builder (`scripts/covers/config.py` in the site repo) has
  its own `MONTH_VARIANTS` and their Anu 6 glyph codes `MONTH_ANU6`; a new
  spelling needs both (the file refuses to load otherwise).
* `toc_parser.py:TOC_MARKERS` / `TOC_MARKERS_MODERN` find the contents page
  (విషయాలు, ఈ సంచికలో, విషయం, పేజి …). A new heading wording needs a marker.

## 5. Known quirks and where they are fixed

| Quirk | Seen in | Symptom before the fix | Fix | Where |
|---|---|---|---|---|
| Same font names, different layout | Priyaanka & co. in Anu 6 (≤ 2023-03) and Anu 7 (2023-11 →) | whole edition garbled | per-font scoring | `layout_detect.py:classify_fonts` |
| Anonymised font names | `TT…O00` (2020-06, 2020 special, 2023-04 → 07, 2023-10, 2025-03, 2025-08), `CIDFont+F…` (2023-08) | no name hint | content scoring; edition prior for small fonts | `classify_fonts`, `_apply_edition_prior` |
| Symbol-encoded subsets | 2023-08 | private-use U+F0xx characters | fold to bytes | `anu_decoder.py:pua_to_cp1252`, `transcode_from_macroman` |
| Look-alike code points from PyMuPDF | MacRoman masters | Δ, Ω, μ, ∙ left over | map to the MacRoman twins | `anu_decoder.py:_PDF_CHAR_FIXUPS` |
| Anu 7 closing quote is byte 0xB5, reported as Greek μ | Anu 7 | `μ` after quoted words | μ → µ, which the Anu 7 table reads as ’ | `_PDF_CHAR_FIXUPS`; still `μ` when the quote was typed in an English font (one place in 2025-special-nov p55) |
| Glyphs named `/applelogo` (్పు) and `/DEL` (ృ) | 16 Anu 7 editions, about 1,000 characters | control characters, split words (వ⏎థా) | map by glyph name before decoding | `extract_ssbm.py:fix_nameless_glyphs`, `_NAMELESS_GLYPHS` |
| Anu 7 `ð` (్పు) and `ë` (్ష్మ) keyed with their base in the converter table | Anu 7 | ఇప్ప్పుడు, లక్క్ష్మి (958 and 11 words) | override as subscripts; `క్ష్ష్మ` post-fix; X్X్X counter | `anu7_overrides`, `decode()`, `qa_metrics.py:tripled_consonants` |
| Anu 7 0x8F is ృ, not a space | Anu 7 | కృతజ్ఞత broken | fold 0x8F onto 0x7F | `decode()` |
| Anu 7 slots missing from the table | 2023–2026 | Latin leftovers | `Ö` ూ, backtick `-`, `sTÖ` యీ, `™VA` హో, `G` +, bodies `ý` ల, `u` బ, `U` ఖ, `¿` క, `d` స | `anu7_overrides` |
| Anu 7 aspiration stroke `¤` typed separately | Anu 7 | ర్బ¤, సెల్ప్¤ | merge into the aspirated consonant | `_ANU7_ASPIRATE` |
| Anu 7 `T` is the ు tail; after a virama a typo | Anu 7 | కొడుకుకT, బాలవికాస్T | ు after a cluster, dropped after a virama | `_ANU7_U_TAIL`, `_ANU7_DEAD_TAIL` |
| Anu 6 `¤` is both ళ-vattu and డ-vattu | all Anu 6 | బాధపడ్ళాడు (about 1,600 words per rebuild) | డ after any consonant but ళ; X్ళ counted | `fix_anu6_da_vattu`, `qa_metrics.py:misread_vattu` |
| Anu 6 `_È¤` is డ్డ | 2008-11 and others | బిడిన | override | `overrides` |
| Anu 6 `þ` is × | 2006-05 | `9 þ 12` | override | `overrides` |
| Anu 6 slots found in the corpus audit | 2002–2022 | Latin leftovers | `ä›` క, `Ý` ్హ, `å` ౖ, plus `q¶` మీ, `ù` ొ, `ƒ…` భ, `Ç` హ, `«` త, `°` / `µ` ు, `w…` ష / షి / షీ | `overrides` |
| Talakattu tick typed twice | Anu 6 | దÈగ్గర, భ›క్తు | drop a tick between two letters | `_ANU6_STRAY_TICK` |
| Prefix glyphs (ే, ె, ra-vattu) typed before the cluster | both | sign before the consonant | reorder regexes; Anu 6 `¢` ra-vattu | `decode()` |
| Explicit pollu before a closing quote | 2004-04 p20 | ‘బాలవికాస’ | keep the pollu before non-Telugu | `decode()` (`o` flag) |
| Converter-table collisions | both | ౘ / ౙ instead of చ / జ; ధః | collision rules | `_build_engine` |
| Earlier bad overrides | 2002–05 index | సురావ్రుడు, పేరు for పేజి | removed; do not re-add | comment in `_inject_overrides` |
| Collapsed slots "•" | 2011-02, 2011-05 (and a few words in 2020-06) | `భల’క్తుడు` | word-list repair; edition degraded | `glyph_repair.py`, `glyph_vocab.tsv` |
| Cover subsets no layout reads | 2013-05 (about 1,300 characters) | garbage on the cover pages | marked `undecodable`, dropped and reported | `classify_fonts`, `page_qa.undecodable_chars` |
| Two subsets with one name and different encodings | 2013-05 | one font read with the other's layout | subset tag in the font key | `extract_ssbm.py:page_font_keys` |
| PyMuPDF splits a glyph run into many "lines"; text drawn twice for a shadow | 2013-05 covers, 2002 mastheads | broken or doubled words | rejoin on the same baseline; drop the duplicate | `extract_ssbm.py:merge_line_runs` |
| A glyph cluster split over two spans | 2025-special-nov p25 | heading font taken for English | judge neighbouring spans as one text | `plan_edition_fonts` |
| Fillers | PageMaker grids | `1234567890…`, `bbbbbbbb` in the text | dropped | `layout_detect.py:is_filler_text` |
| Dingbat fonts | many | ornament letters in the text | dropped | `DROP_FONT_HINTS` |
| Spaces inside clusters | both | `లక్ష ్మ`, `లక్షి ్మ` | normaliser | `telugu_normalize.py` |
| Header and footer bands | all | running headers in the text | blocks entirely above 12 % or below 92 % of the page height are dropped | `extract_pdf_to_structured_text(header_ratio, footer_ratio)` |
| Month spelled several ways | all | header / folio not recognised; cover month not found | spelling lists | `toc_parser.py:_MONTHS` (lacks జులై, ఆగష్టు, డిశంబర్, డిశంబరు); site `scripts/covers/config.py` |
| A Unicode Telugu font would be decoded as Anu | not seen yet | damaged quotes | not handled (4.6) | `classify_fonts` |
| An unknown font no layout reads is kept as "English" | five small fonts (about 50 characters each) in 2011-02, 2011-07, 2012-11, 2023-11, 2025-special-nov | raw Latin-1 bytes in the text | none yet; watch the census | `classify_fonts` |

`priyaanka_decoder.py` is an older decoder that nothing imports; the
extraction path uses `anu_decoder.py` only.

## 6. Appendix: diagnostic tools

Small read-only scripts used for the work above. Save each one into a
scratch folder (`$S`) and run it **from the repo root** with `PYTHONPATH=.` so
it imports the repo's modules (tool E needs only the standard library). They
print to the terminal and write nothing except the PNG you ask for. Their
output can contain page text, so keep it out of commits and bug reports.

### Tool A: `font_census.py` (fonts and decode plans)

```python
"""Fonts of one master and the decode plan of each font key (read-only).

    PYTHONPATH=. python font_census.py <pdf>
"""
import sys

import pymupdf as fitz

from anu_decoder import AnuToUnicodeDecoder
from extract_ssbm import fix_nameless_glyphs, page_font_keys, plan_edition_fonts

doc = fitz.open(sys.argv[1])
dec = AnuToUnicodeDecoder()
pages = [doc[i].get_text("dict") for i in range(len(doc))]
fixed = fix_nameless_glyphs(doc, pages)
keys = [page_font_keys(doc[i]) for i in range(len(doc))]
plans = plan_edition_fonts(pages, dec, keys)

fonts = {}
for i in range(len(doc)):
    for xref, ext, ftype, name, ref, enc, *_ in doc[i].get_fonts(full=True):
        fonts.setdefault(name, (ftype, enc))
print(f"{sys.argv[1]}: {len(doc)} pages, nameless glyphs mapped: {fixed}")
for name, (ftype, enc) in sorted(fonts.items()):
    print(f"  font {name:40s} {ftype:10s} {enc}")
for key, p in sorted(plans.items(), key=lambda kv: -kv[1]["chars"]):
    print(f"  plan {key:40s} {p['kind']:12s} {p['layout']}/{p['source']} "
          f"score={p['score']} chars={p['chars']} ({p['reason']})")
    for c in p.get("candidates") or []:
        print(f"       candidate {c['layout']}/{c['source']}: score={c['score']} leftover={c['leftover_rate']}")
```

### Tool B: `leftovers.py` (what the tables miss)

```python
"""Most frequent undecoded characters of one master, with examples (read-only).

    PYTHONPATH=. python leftovers.py <pdf> [how_many]
Calls decode() directly: collapsed "•" words are shown unrepaired.
"""
import sys
from collections import Counter, defaultdict

import pymupdf as fitz

from anu_decoder import AnuToUnicodeDecoder
from extract_ssbm import fix_nameless_glyphs, merge_line_runs, page_font_keys, plan_edition_fonts
from layout_detect import CONTROL_RE, INNER_QUOTE_RE, LEFTOVER_RE
from qa_metrics import misread_vattu, tripled_consonants

doc = fitz.open(sys.argv[1])
dec = AnuToUnicodeDecoder()
pages = [doc[i].get_text("dict") for i in range(len(doc))]
fix_nameless_glyphs(doc, pages)
keys = [page_font_keys(doc[i]) for i in range(len(doc))]
plans = plan_edition_fonts(pages, dec, keys)
bad, examples = Counter(), defaultdict(list)
for pno, pd in enumerate(pages, 1):
    for block in pd["blocks"]:
        for mline in merge_line_runs(block.get("lines", []), keys[pno - 1]):
            for key, raw in mline["runs"]:
                p = plans.get(key) or {}
                if p.get("kind") != "anu":
                    continue
                out = dec.decode(raw, p["layout"], p["source"])
                hits = (LEFTOVER_RE.findall(out) + INNER_QUOTE_RE.findall(out) + CONTROL_RE.findall(out)
                        + (misread_vattu(out) if p["layout"] == "anu6" else []) + tripled_consonants(out))
                for h in hits:
                    bad[h] += 1
                    if len(examples[h]) < 3:
                        spelled = raw if p["source"] == "cp1252" else dec.transcode_from_macroman(raw)
                        word = next((w for w in out.split() if h in w), out)
                        examples[h].append(f"p{pno} {key} {p['layout']}: {word!r}  key-text={spelled[:60]!a}")
for h, n in bad.most_common(int(sys.argv[2]) if len(sys.argv) > 2 else 15):
    print(f"{n:5d} {h!a}")
    for e in examples[h]:
        print("        ", e)
```

### Tool C: `evidence.py` (raw run → decoded, plus a page render)

```python
"""Raw and decoded text of one font on one page, and a 200 dpi render (read-only).

    PYTHONPATH=. python evidence.py <pdf> <page> <font-name-part> <out.png>
"""
import sys

import pymupdf as fitz

from anu_decoder import AnuToUnicodeDecoder
from extract_ssbm import fix_nameless_glyphs, page_font_keys, plan_edition_fonts, span_font_key

pdf, pno, font_part, png = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
doc = fitz.open(pdf)
dec = AnuToUnicodeDecoder()
pages = [doc[i].get_text("dict") for i in range(len(doc))]
fix_nameless_glyphs(doc, pages)
keys = [page_font_keys(doc[i]) for i in range(len(doc))]
plans = plan_edition_fonts(pages, dec, keys)
for block in pages[pno - 1]["blocks"]:
    for line in block.get("lines", []):
        for span in line["spans"]:
            key = span_font_key(span, keys[pno - 1])
            p = plans.get(key) or {}
            if font_part in key and p.get("layout"):
                print(f"{key} {p['layout']}/{p['source']} {span['text']!r} -> "
                      f"{dec.decode(span['text'], p['layout'], p['source'])}")
doc[pno - 1].get_pixmap(dpi=200).save(png)
print("rendered", png)
```

### Tool D: `glyph_chart.py` (every glyph of an embedded font)

```python
"""Chart of the glyphs of one embedded font, labelled with their table byte (read-only).

    PYTHONPATH=. python glyph_chart.py <pdf> <font-name-part> <out.png>
Works for Type 1 / CFF subsets; Identity-H TrueType subsets have no usable char map.
"""
import sys

import pymupdf as fitz

from anu_decoder import AnuToUnicodeDecoder

pdf, font_part, png = sys.argv[1], sys.argv[2], sys.argv[3]
src = fitz.open(pdf)
dec = AnuToUnicodeDecoder()
xref = next(f[0] for page in src for f in page.get_fonts(full=True) if font_part in f[3])
basename, ext, ftype, buf = src.extract_font(xref)
font = fitz.Font(fontbuffer=buf)
chars = [chr(c) for c in range(0x20, 0x2700) if not 0x7F <= c < 0xA0 and font.has_glyph(c)]
cells = sorted((dec.transcode_from_macroman(c), c) for c in chars)
print(basename, ext, len(cells), "glyphs")
cols, cw, ch = 12, 60, 70
out = fitz.open()
page = out.new_page(width=cols * cw, height=((len(cells) + cols - 1) // cols) * ch + 10)
page.insert_font(fontname="F0", fontbuffer=buf)
for i, (key, c) in enumerate(cells):
    x, y = (i % cols) * cw + 5, (i // cols) * ch + 40
    page.insert_text((x, y), c, fontname="F0", fontsize=28)
    page.insert_text((x, y + 22), f"{ord(key):02X} {key!a}"[:14], fontname="helv", fontsize=6)
page.get_pixmap(dpi=110).save(png)
print("chart", png)
```

### Tool E: `db_word_diff.py` (text before and after a change)

```python
"""Pages and words that differ between two search databases (read-only).

    python db_word_diff.py <old.db> <new.db> [edition_id ...]
"""
import sqlite3
import sys
from collections import Counter

old, new, only = sys.argv[1], sys.argv[2], set(sys.argv[3:])


def pages(db):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = con.execute("SELECT edition_id, page_number, full_text FROM pages").fetchall()
    con.close()
    return {(e, p): t or "" for e, p, t in rows if not only or e in only}


a, b = pages(old), pages(new)
lost, gained, changed = Counter(), Counter(), Counter()
for k in sorted(set(a) | set(b)):
    if a.get(k, "") != b.get(k, ""):
        changed[k[0]] += 1
        wa, wb = Counter(a.get(k, "").split()), Counter(b.get(k, "").split())
        lost.update(wa - wb)
        gained.update(wb - wa)
print("editions with changed pages:", len(changed), sorted(changed.items()))
print("words lost  :", lost.most_common(30))
print("words gained:", gained.most_common(30))
```
