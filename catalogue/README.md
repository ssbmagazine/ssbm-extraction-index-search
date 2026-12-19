# Series and authors catalogue

A browsable list of the magazine's **series** (columns, serials, verse series)
and its **serial authors**, each with their articles across editions in date
order. Every other piece that carries a byline is listed too, without a name,
as an **individual contribution**. It is built from the search index
(`ssbm_archive.db`) and is meant to be shipped by the site as one static JSON
file. It is not search: it answers "show me every instalment of స్వామి కథ" or
"what did this columnist write?".

The list grows by itself: re-run the build after new editions are indexed.
Recurring titles that are not configured yet are found automatically.

## Quick start

From the repo root (`ssbm-extraction-index-search/`):

```bash
python catalogue/build_catalogue.py              # reads ssbm_archive.db, writes catalogue/out/
python catalogue/build_catalogue.py --check      # exit 1 if catalogue.json / stats.json are out of date
python -m unittest discover -s catalogue/tests   # tests (stdlib only)
```

Options: `--db PATH` (another index), `--out DIR`, `--config-dir DIR`,
`--site-issues PATH` (the site's `src/data/issues.json`, used to check edition
ids and to link PDFs in the preview; found automatically next door),
`--pdf-base URL` (prefix for PDF links in the preview), `--no-local` (ignore
`authors.local.json` for the private files too, i.e. what a fresh clone sees), `-q`.

The build only reads the database (opened read-only), needs nothing beyond the
Python standard library (3.9 or later), takes about 10 seconds for ~150 editions
(two passes: public, then with the local file), and gives byte-identical output
for the same inputs (no timestamps, stable ids and ordering). Run it after
`process_archive.py` / `index_ssbm.py`.

**Folder layout.** The index (`ssbm_archive.db`) is git-ignored: copy it into
the repo root (or pass `--db`). The site repo next door
(`../ssbmagazine`, as in the handoff package) is optional. It is used only to
warn about edition ids the site does not list and to link PDFs in the preview;
the public files are byte-identical with or without it, so `--check` also
passes on a fresh clone that has only this repo and the index.

**The public files never depend on `authors.local.json`.** `catalogue.json` and
`stats.json` are built from the committed `series.json` and `authors.json` only,
so a fresh clone (same index, no local file) writes byte-identical files and
`--check` passes there. The local file is used for the private files and as a
safety check. The build stops with an error, and does not touch the public
files, if the local file would keep out someone the committed config names, or
pins a name whose id is in `cleared_ids` (it lists the ids (`a-…`) to take out
of `cleared_ids` in `authors.json`), or if a title the committed config
publishes contains a name pinned there (it lists the article refs for
`withhold_title_refs` in `series.json`). `--check` fails in those cases too.

## Outputs (`catalogue/out/`)

| File | Public? | What it is |
|------|---------|------------|
| `catalogue.json` | yes | Series, the named serial authors and the unnamed individual contributions. Ship this with the site. Budget < 500 KB (about 290 KB for 156 editions). |
| `stats.json` | yes | Counts and diagnostics only (no names, no titles): coverage, skipped articles, protected articles (parent pieces, pieces that name a child in their text and byline-shaped strings in protected text included), named / unnamed pieces, holds, withheld titles, the `running_text_names` setting, why bylines were rejected, file size. |
| `proposals.json` | **no** | Recurring titles not in `series.json`, with their status (see below). Raw titles, so it may contain names. Git-ignored. |
| `authors_review.csv` | **no** | Everyone who is *not* named, with the evidence, for the editor. Contains children's names. Git-ignored; keep it local. |
| `preview.html` | local | Static review page (Telugu font, Series / Authors tabs, links to the local master PDFs at the page). Shows public data only. Git-ignored. |

`--check` compares the two committed files with a fresh build (and runs the
local-file safety check when that file exists), so it also works on a fresh clone.

### `catalogue.json` shape

```jsonc
{
  "version": 3,
  "source": {"editions": 156, "articles": 2953, "first": "2002-01", "last": "2026-09"},
  "series": [
    {"id": "swami-katha", "name": "స్వామి కథ", "gloss": "Swami's story",
     "kind": "serial story",            // series | column | serial story
     "audience": "readers",              // only for protected sections (see Privacy)
     "source": "auto",                   // only for auto-discovered series
     "count": 45, "editions": 45, "first": "2002-01", "last": "2005-12",
     "entries": [
       {"edition": "2002-05", "year": 2002, "month": 5,
        "ref": "tnbtkrpmgb", "aid": "2002-05-a16", "page": 17,
        "title": "…",                    // only when it differs from the series name
        "part": 5,                       // only when a part number was printed
        "authors": ["a-kqffnqpb"]}       // named serial authors (ids in "authors"), or:
       // "author": null, "contribution": "individual"   someone wrote it; not named
       // (neither key: the index has no byline for this piece)
     ]}
  ],
  "authors": [                           // serial authors only (see "Who is named")
    {"id": "baba", "name": "భగవాన్ శ్రీ సత్యసాయి బాబా", "gloss": "…",
     "place": "…", "aliases": ["…"], "roles": ["presented", "written"],
     "count": 83, "editions": 46, "first": "2002-01", "last": "2005-12",
     "entries": [
       {"edition": "…", "year": 2002, "month": 1, "ref": "…", "page": 3,
        "series": "sai-mata", "title": "…", "part": 2, "role": "written"}
     ]}
  ],
  "contributions": [                     // every other bylined piece, no names
    {"id": "individual", "author": null, "contribution": "individual",
     "count": 621, "editions": 144, "first": "2002-01", "last": "2026-09",
     "entries": [
       {"edition": "…", "year": 2010, "month": 4, "ref": "…", "page": 30,
        "title": "…", "series": "…", "part": 2,
        "author": null, "contribution": "individual"}
     ]}
  ]
}
```

* `edition` matches the site's edition ids (`2002-01`, `2020-special-gurutarangini`);
  `month` is missing for special editions. `page` is the start page in the master PDF.
* `ref` is an opaque article reference: the first 10 hex digits of
  `sha1("<edition id>/<article id>")` (UTF-8), where the article id is
  `articles.id` in the index, with each hex digit `0-9a-f` mapped to the letters
  `bcdfghjklmnpqrst` (so a ref has no digits that could pass for a phone number,
  and no vowels). The raw ids are not published because the indexer builds them
  from the title, so they would leak withheld titles. Join with the search index
  by computing the same value (`article_ref()` in `build_catalogue.py`).
* `aid` is the article's public id on the site (`<edition id>-aNN`): the id the
  site's D1 export gives the article, for its article view
  (`GET /api/article/<aid>`, `ssbmagazine/worker/README.md`, "Article view").
  The rule lives in the site repo (`public_article_ids()` in
  `worker/scripts/export_d1.py`); `export_article_ids()` here is a copy:
  per edition, the articles are counted from `01` (at least two digits:
  `a07`, `a100`) in the order of the index's `articles_body_fts` rowid (the
  indexer's insert order; an article missing there comes last), then
  `articles.rowid`. `tests/test_article_ids.py` checks the two agree on the
  real index (it needs the site repo next to this one, or `SSBM_SITE_REPO`,
  and the index, or `SSBM_ARCHIVE_DB`; skipped otherwise). The id is positional,
  not derived from the title, so it leaks nothing; but re-indexing an edition
  (the indexer deletes and re-inserts its articles) can renumber it, so build
  the catalogue and the site's export from the same database. The site's
  export skips editions that are not in its `issues.json`: an `aid` there
  resolves only once the edition is on the site.
* Entries are in date order (year, month, then page). Special editions sort
  after the monthly editions of their year.
* `role` codes: `written` (రచన), `presented` (సమర్పణ), `collected` (సేకరణ),
  `compiled` (సంకలనం), `translated` (అనువాదం), `illustrated` (చిత్రాలు).
* `contribution: "individual"` with `author: null` is the neutral marker for a
  piece whose author is not named. The site chooses the label (for example
  a Telugu heading for "individual contributions"); the data never carries a
  name for these pieces. Protected pieces (children's and readers' sections,
  competition entries) appear there too, without a title.
* Missing keys mean "not known"; the file has one entry per line so diffs stay small.
* Version 2 replaced the `article` field of version 1 with `ref`. Version 3
  names serial authors only and added `contributions` and the per-entry
  `authors` / `author` / `contribution` keys. `aid` was added to every entry
  later in version 3 (a new key; nothing removed or renamed).

## Privacy

The magazine prints children's drawings, poems, quiz answers and letters with
their names. **No child's name or byline may appear in public output.** The
editor's decision (D) goes further: **only serial authors are named**, adults
who write a recurring column or series. Everyone else's pieces are listed
without a name, as individual contributions. When in doubt, nobody is named.

### Who is named

An author is named in `catalogue.json` in exactly two cases.

1. **Allow-list:** `authors.json` lists them with `"visibility": "public"`, and
   they still pass the child-safety checks below (no child marker, never in a
   protected piece, no byline in the text of one). An allow-list entry that
   fails them is not named; the build prints a warning.
2. **Serial author** (the rules, `classify()` in `build_catalogue.py`), when all
   of these hold:
   * **adult signal:** an adult marker in at least one byline, the contents
     byline included: శ్రీ / శ్రీమతి / డా॥ / కీ॥శే॥ / ఆచార్య / గారు, an adult role
     word (గురువు, సంపాదకులు, కన్వీనర్ …) or an organisation (సేవాసమితి …).
     Role prefixes such as సమర్పణ or సేకరణ are not adult markers;
   * **serial:** credited in at least `serial_min_editions` (3) editions outside
     protected pieces, **or** with instalments in at least
     `serial_min_instalments` (2) editions of one configured series (from
     `series.json`, published, not a protected section);
   * **child safety:** no child marker in any byline (తరగతి, విద్యార్థి,
     ద్వితీయవర్గం, బాలవికాస్ గ్రూప్, ages, కుమారి, చి॥, మాస్టర్ …), never in a
     protected piece, and no byline in the text of a protected piece (see
     "Protected pieces": the prize line of a competition, "- <name>, <town>."
     under a readers' letter);
   * **no doubt about who it is:** not only seen in brackets; at least one
     byline with initials or a second name word (one bare word, even with an
     honorific and a place, is not enough: `శ్రీమతి <name>, <town>` in every
     byline is not named); and one place only (the first part of the place that
     is not a role or a note: `ఉదాహరణపురం, … జిల్లా` = `ఉదాహరణపురం`; spelling
     variants count as different places unless `place_variants` merges them);
   * **not held** (see "Holds");
   * **cleared:** their id is in `cleared_ids` in `authors.json`. The rules
     only propose: someone who meets everything above but is not on the list
     is held (`not_cleared` in `stats.json`), and the build prints their ids in
     a warning (names and evidence in `authors_review.csv`). The editor adds
     an id once they have looked at the person. The build also warns about
     ids on the list that it does not name (held, no longer serial, or spelt
     differently after a new index): take them out or merge the spelling. The list holds ids that
     `catalogue.json` names anyway, so it reveals nothing more. Being on it
     does not override the checks above: a cleared author who later appears
     in a protected piece, or comes close to a protected name, is not named.
     (The list was first filled with the authors these rules named on
     2026-12-19, for the editor to review.)

Everyone else is listed in `authors_review.csv` with the reasons, never by name
in `catalogue.json`. Their pieces appear in `contributions` (and in their series)
with `"author": null, "contribution": "individual"`.

A contents line with more than `max_bylines_per_article` (4) bylines is really
several pieces (a section without its own contents lines), so nobody is
credited with it; it is listed as an individual contribution.

### Holds

A hold keeps out someone who would otherwise be named. All of them work from
committed inputs, so a fresh clone holds the same people:

* **Not cleared:** the id is not in `cleared_ids` (see above). Nobody has to
  be listed to be kept out, so the committed files never say who the editor
  has *not* cleared. (An id is a short hash of one spelling of a name, `a-…`,
  see `ref` for the letters: anyone who can guess a spelling can compute it,
  which is why there is no list of held ids any more.)
* **Near spellings of protected names:** a serial author whose name closely
  matches someone seen in a protected piece (a byline in its text included)
  or with a child marker is held, when that other spelling has at least
  `near_protected_min_words` (2) distinctive words (a single first name is
  too common to tell who it is). A shorter spelling counts too when the
  protected byline itself gives a place: the serial author then needs a
  byline from the same place and, if the protected byline has an honorific,
  the same honorific (`శ్రీమతి <name>, <town>` in a readers' page holds
  `శ్రీమతి <initial>. <name> <surname>, <town>`). "Closely" means every
  distinctive word of the other name is within `near_name_ratio` (0.8) of one
  of theirs. Initials are not compared unless both names have them: different
  initials mean different people, a missing initial could be either, so it
  holds. This needs only the index. It is cautious: it can hold an adult who
  only shares a name with someone protected. Such a person cannot be named
  through the allow-list either while the protected appearance is theirs;
  merge the spellings in `authors.local.json` if they are different people.
* **Pinned names:** an entry with visibility `review` or `hidden` in a config
  file, and near spellings of it (same test, any number of words).

Entries in the private `authors.local.json` are pins too, but the public files
are built without that file. A local pin needs nothing committed as long as
its ids are not in `cleared_ids` (then a fresh clone does not name them
either): the build checks this on every run and stops with an error that lists
the ids if a local pin would hold someone the committed config names or has an
id in `cleared_ids`.

**Back up `authors.local.json` outside the repo.** It is git-ignored, so it is
not in any clone or in GitHub. The public files do not need it, but the
private review file loses the editor's merges and notes without it.

### Protected pieces

* series with `"audience": "children"` or `"readers"` (మీ పేజీ, నా బొమ్మ,
  ఈ నెల బాల, అభిప్రాయ వేదిక, స్వామితో నా అనుభవం, కథల పోటీ, పిల్లలతో ముఖాముఖి,
  క్విజ్ సమాధానాలు, and the village reports పల్లెసీమలు - పిల్లగాలులు, which name
  the children taking part);
* titles matching `protected_title_patterns` (పిల్లల పేజీ, మా బొమ్మకు మీ రచన, …);
* story-competition entries (`కథల పోటీ - 2లో … బహుమతి పొందిన కథ`) found by
  `competition_label_patterns` near the top of the article;
* articles with a class, age or pupil mention in a byline in their first 10
  or last 8 lines: a short line with a class (`7వ తరగతి`, `ఏడవ తరగతి`,
  `VII తరగతి`, `8th class`, `5 క్లాసు`) or an age (`10 సం॥`), or a line
  that reads as a child's byline (`child_byline_line()`: a class, an age up
  to 18 or a pupil part of its own next to a name, `- <name>, 8వ తరగతి`,
  `<name> (10 ఏళ్ళు)`, `<name>, బాలవికాస్ విద్యార్థిని, <town>.`; `పూర్వ
  విద్యార్థి`, a former pupil, is an adult);
* articles where any byline has a child marker;
* **pieces that name a child in their text**: a child's byline further down
  the text (a page of several poems with a child's among them), or a child's
  honorific before a name anywhere (`చి॥ <name>`, `కు॥ <name>`: an event report
  listing the children who took part, a teacher's memoir). These may be an
  adult's own piece, so they are protected in every way but one: they are
  withheld (no title, nobody named for them), do not count towards the serial
  rule, and the bylines with a child marker in their text keep those people
  out, but the piece's own byline is not taken for a child's, so its author can
  still be named for other pieces (`pieces_naming_a_child_in_text` in
  `stats.json`). Prose that mentions a class or an age (`<name> మూడవ తరగతి
  చదువుతున్నాడు`, `12 సం॥లు తపస్సు`) is not a byline;
* a parent's piece: a byline with పేరెంట్ as one of its parts
  (`శ్రీమతి <name>, పేరెంట్, <town>`), which is about their child;
* every instalment of a recurring title that is about to be auto-included, if
  one of them is protected.

**`series.json` is the one list of protected sections.** The site's export
(`worker/scripts/export_d1.py` in the site repo) reads the same `audience`,
`protected_title_patterns` and `competition_label_patterns` from this file, so
change them here, not there.

Inside protected pieces the build also looks for bylines that the byline
miner does not take (it needs a role word): `- <name>, <town>.` at the end of
a line, `సమర్పణః <name>` at the end of a line, prize and winners lines
(`మొదటి బహుమతి “<title>” <name>, <town>`, `1. <name>, 2. <name>`), and short
`<name>, <town>` / `<initials>. <name>. <town>.` lines. Nobody is ever credited
from them; they only keep the person out (and feed the near-spelling holds).
The search also picks up prose, which is harmless here. A byline that a piece
on the same or the next page credits to the same person is that piece's own
(the end of an article often spills onto the next page) and is skipped.
`stats.json` counts them (`byline_shapes_in_protected_text`: `kept`, and
`neighbours_own` for the skipped ones).

Protected pieces are listed by edition and page only: their titles are
withheld everywhere, and nobody is named for them. Titles are also withheld if
they contain:

* a name that must not be published (see "Names in titles" below);
* the piece's own byline, unless its author is named;
* a class/age/group marker or a child honorific (చి., కుమారి);
* a byline (`సమర్పణ : …`) or undecoded glyphs;
* a child's name: a word of the title that is rare in the archive (in at most
  `child_context_max_articles` (5) articles) and stands within
  `child_context_window` (5) words of a mention of a child in the text
  (`మా అబ్బాయి`, `మనవరాలు`, `4వ గ్రూపులో`, `7వ తరగతి`, `10 సం॥`, `చి॥` …).
  Heading lines do not count;
* or the article's ref is listed in `withhold_title_refs`.

`stats.json` counts every withheld title (`title_redactions`).

### Names in titles (`running_text_names`)

Bylines and credits follow decision D whatever this says. This one setting in
`series.json` decides which other names may stand in a public title or an
auto-discovered series name, the catalogue's only running text:

| Value | Withheld |
|-------|----------|
| `children_and_uncleared` (default, pending the editor's decision on organisers, judges and parents) | Children: names seen with a child marker, in a protected piece (or its text), or of anyone never shown to be an adult. Adults who are not cleared: serial authors not in `cleared_ids`, review / hidden pins, near-spelling holds, and every name in `authors.local.json` (see the local-file check above). Other adults named in a title stay (`<name> గారికి నివాళి`). |
| `unnamed` | Also every other adult with a byline who is not a named serial author. |

Single bare words and spellings shorter than six letters are never used for
this (too common). Tighten it by setting `"running_text_names": "unnamed"`.
The site's export decides names in article text itself; when the editor
decides, change both together.

Auto-discovered series names are checked the same way before they are
published (see below). The index's article ids never reach public output
(`ref` above; `aid` is the site's positional id, not the index's).

### Rules for the config files

Both `series.json` and `authors.json` are committed to a **public** repo.

* **Never put a child's name in any config file or test.** Children are
  excluded by default; there is nothing to configure for them.
* `authors.json` holds only the allow-list, merges for people the rules name,
  and `cleared_ids`. Merges and notes for adults who are not cleared go in
  `authors.local.json` (git-ignored, same format). Its entries are always kept
  in review (or hidden), never named, and cannot reuse an id from
  `authors.json`; to name someone, move their entry to `authors.json`. The
  build prints a warning when an `authors.json` entry ends up not named.
* `authors_review.csv`, `proposals.json` and `authors.local.json` are git-ignored.
  Do not commit or share them.
* Phone numbers, e-mail and UPI ids are stripped from every author string.

## Editing `series.json`

`settings` (all optional):

| Key | Meaning |
|-----|---------|
| `proposal_min_editions` | A recurring unconfigured title is listed in `proposals.json` from this many editions (2). |
| `auto_include_min_editions` | …and published automatically (as `kind: auto_include_kind`) from this many (4)… |
| `auto_include_max_gap_editions` | …if that many come back with at most this many archived editions between them (6). A real series returns soon; a title reused years later does not. Months missing from the archive do not count. |
| `seasonal_max_month_spread` | Titles that come back at the same time each year (festivals, reprints) are not auto-included (1 month). |
| `series_min_editions` | A configured series is published once it has instalments in this many editions (2); until then it is listed in `stats.json` as `configured_waiting_for_instalments` (a one-off such as సంక్షిప్త రామాయణం is not a series yet). |
| `protected_audiences` | Audiences treated as protected (`children`, `readers`). |
| `running_text_names` | `children_and_uncleared` (default) or `unnamed`: see "Names in titles". |
| `child_context_window`, `child_context_max_articles` | The child's-name check on titles (5 words, 5 articles). |
| `withhold_title_refs` | Article refs whose titles are never published. The build lists the refs to add when a name in `authors.local.json` is in a public title. Refs point at articles, not people, but they are not secret either: the title can be read in the PDF. |
| `skip_titles`, `skip_article_id_prefixes` | Never catalogued: front/back matter and `00_full_edition` (the whole-edition fallback the indexer writes when an edition has no table of contents). |
| `never_series` | Titles that must never be auto-included (running headers such as శతజయంతి ఉత్సవ ప్రత్యేక సంచిక). |
| `tag_words` | Genre tags stripped from titles when they follow a separator or are in brackets: `స్వామి కథ ..... (సీరియల్)`. |
| `part_patterns` | Regexes with named groups `base` and `part` for part numbers: `స్వామి కథ - 5`, `… (3)`, `… 12వ భాగం`, `… భాగం 7`, `12. ఓం శ్రీ …`, `3 (రామాయణ రహస్యాలు)`. The first that matches wins. |
| `title_fixes` | Regex repairs applied to titles before matching (decoder glitches; `గ్రూప్ - 2` → `గ్రూప్ 2` so a Balvikas group is not read as part 2). |
| `protected_title_patterns` | Regexes for children's / readers' pieces outside configured sections. |
| `competition_label_patterns`, `competition_label_head_lines` | Story-competition labels, searched in the first lines (14) of an article; on a shared page the label goes to the story whose heading is next to it. |

Each entry in `series`:

| Key | Meaning |
|-----|---------|
| `id` | Stable ASCII id used in URLs. Never change it once published. |
| `name`, `gloss` | Telugu display name; optional short English gloss. |
| `kind` | `series` (numbered or verse-by-verse), `column` (recurring section), `serial story`. |
| `aliases` | Other spellings. Matching ignores spaces, ZWNJ/ZWJ and punctuation, so `బొమ్మలకథ` = `బొమ్మల కథ` needs no alias. An alias also matches `alias … subtitle` (`బొమ్మల కథ .. పరాధికారము…`, `ఎడ్యుకేర్ - పంచభూతాలు`); the subtitle becomes the entry title, unless it is only a role word (`సాయిమాట - సమర్పణ`). An entry title that only repeats the series name with other spacing, dots or filler (`భగవాన్ ... దివ్య ...సోపానాలు`) is dropped. |
| `patterns` | Regexes for series whose instalments have their own titles (prayers, Ashtottaram names, Ramayana). Tried on the title as printed, then with spaces and punctuation removed (`శ్రీ ...మహా భారత కథలు` also matches `మహాభారత`). The full title becomes the entry title, unless the regex has a named group `title` (the entry title) or `part` (the part number). |
| `member_titles` | Exact titles that belong to the series (instalments printed under a series label, e.g. గాంధీ under మన చారిత్రక పురుషులు). |
| `layout_labels` | Series labels found printed above the heading by the layout scan (`catalog_entries`, source `layout_above_heading`). |
| `exclude` | Regexes that keep a title out of this series whatever else matches (`క్విజ్` keeps రామాయణం క్విజ్ out of రామాయణం). |
| `db_series` | Values of `articles.series` from the indexer to accept (optional; unused today). |
| `audience` | `general` (default), `children` or `readers` (protected, see Privacy). |
| `attribution` | `baba`: every article in the series is credited to Swami (see below). |
| `hidden` | `true` keeps the series out of `catalogue.json`. |
| `note` | Free text for editors. |

A pattern, member title or layout label can also be an object that limits it
to some editions or pages:

```json
{"pattern": "ప్రార్థన$", "max_page": 9}
{"title": "గాంధీ", "from": "2002-01", "to": "2003-12"}
```

`from` / `to` take `YYYY` or `YYYY-MM` (inclusive; `"to": "2003"` includes that
year's special editions). The keys are `pattern`, `title` and `label`.

Matching order per article: exact alias (then the same with a final long/short
vowel and థ/ధ ignored, when that points to only one series), alias + subtitle
(longest alias first), pattern (as printed, then spacing-insensitive), member
title, layout label, `db_series`. Then auto-discovery runs on what is left.

### Auto-discovery and proposals

Unmatched titles are grouped by their spacing-insensitive key, also ignoring a
final long/short vowel and థ/ధ (`మాటల గారడి` = `మాటలగారడీ`). Groups seen in at
least `proposal_min_editions` editions are listed in `proposals.json` with a
status:

| Status | Meaning |
|--------|---------|
| `auto-included` | Published with id `auto-<hash of the key>` (8 letters, see `ref`). |
| `blocked-privacy` | Would qualify, but an instalment is protected, or the title has a child or class marker, looks like a readers' section, or contains the name of an unpublished author. Never published automatically. |
| `proposed` | Seen in fewer than `auto_include_min_editions` editions. |
| `scattered` | Enough editions, but never close together (the same title reused). |
| `seasonal` | Comes back at the same time each year (festival pieces, reprints). |
| `blocked` | Listed in `never_series`. |

Undecoded (garbled) titles are never grouped. To promote a proposal, copy it
into `series.json` and **keep its `auto-…` id** (or the old id is lost from
links), then add aliases, kind, gloss, audience. Check a `blocked-privacy`
entry carefully before promoting it.

## Editing `authors.json`

`settings` (see "Who is named" and "Holds"):

| Key | Meaning |
|-----|---------|
| `serial_min_editions` | A serial author is credited in at least this many editions outside protected pieces (3)… (`auto_publish_min_editions` is read as the old name.) |
| `serial_min_instalments` | …or has instalments in at least this many editions of one configured series (2). |
| `require_adult_marker` | Serial authors need an adult marker in a byline (true). |
| `near_name_ratio`, `near_protected_min_words` | Near-spelling holds (0.8; 2 words for names seen in protected pieces). |
| `max_bylines_per_article` | A contents line with more bylines than this credits nobody (4). |
| `similar_threshold` | For "possibly the same person" hints in the review file. |
| `byline_mining` | Also read `రచన :` / `సమర్పణః` / `సేకరణ :` … lines in the first and last lines of each article body. |
| `name_fixes`, `initial_variants`, `place_variants` | Decoder repairs; `ఎమ్.` = `ఎం.`, `యస్.` = `ఎస్.`; `హైదరాబాదు` → `హైదరాబాద్`. |

`cleared_ids` (top level): the serial authors the editor has cleared (see
"Who is named"); copy an id from the build's warning or the review file. Never
write a name there. `hold_ids` (the old way round) is refused.

Each entry in `authors` (and in `authors.local.json`):

| Key | Meaning |
|-----|---------|
| `id` | Stable ASCII id. Unconfigured authors get `a-<hash of the name>` (8 letters, see `ref`); copy that id when you add them here. |
| `name`, `gloss`, `place` | Display name, optional gloss and place. |
| `aliases` | Other spellings: a string, or `{"name": …, "place": …}` to merge only bylines from that place (useful for common first names). Honorifics, spacing and initial variants are ignored. |
| `visibility` | `public` (allow-list; still subject to the child-safety checks), `hidden` (never name), `review` (keep in the review file), or `auto` / missing (the rules decide, and the id must be in `cleared_ids`). In `authors.local.json` only `review` (default) and `hidden`. |
| `entries` | `attributed_series_only`: list only articles in series with a matching `attribution`. |
| `note` | Free text. |

**Swami (`baba`)**: "- బాబా" at the foot of a page is usually a filler quote, not
authorship (`stats.json` counts them as `baba_filler_quotes_ignored`). Swami is therefore credited only on the
series marked `"attribution": "baba"` (సాయిమాట, స్వామి సూక్తులు, వాక్యవిభూతి).

To name a serial author the build lists as `not_cleared`: add their `a-…` id
to `cleared_ids`. To name someone the rules do not (not serial, no honorific
…): add them to `authors.json` with their `a-…` id (or a new id), the name, and
`"visibility": "public"` (only for an adult the editor has cleared; someone
seen in a protected piece cannot be named this way). To merge two spellings of
someone who is named, add an entry with `aliases` to `authors.json` (keep the
id that is already published); of someone who is not cleared, to
`authors.local.json` (nothing to commit, as long as the ids are not in
`cleared_ids`).

## Author pipeline, briefly

1. Bylines come from `articles.authors_json`, `catalog_entries` (kind `author`)
   and, if enabled, byline lines mined from the body.
2. Each string is cleaned: role prefixes (`సమర్పణ :` → `presented`, also when
   repeated or when the colon was lost after a role word that is never a name),
   honorifics, `name, place` split, class/age markers recorded, decoder repairs,
   contacts removed.
3. Junk is rejected with a reason: undecoded glyphs, repeated characters, page
   notes and answers (`(జవాబులు చివరి పేజీలో)`, `తరువాయి …`), section labels
   (`వినోదం`), a bare role word (`సమర్పణ`), article or series titles, phrases and
   sentences, places on their own, anonymous bylines (`ఒక సాయిసోదరి`). They are
   listed at the end of the review file.
4. Articles that start on the same page share the page text in the index, so a
   byline can land on the wrong one. The build gives it to the article whose
   heading is the last one above the byline, when every heading can be found.
5. Names are merged by key (spacing, ZWNJ, honorifics and initial variants
   ignored) and by the aliases in the config, then classified (see Privacy).

## Known limitations

* The 2002–05 index renders పేజీ as పేరు (`మీ పేరు` = మీ పేజీ, `గురువుల పేరు`
  = గురువుల పేజీ); the updated decoder writes పేజి. All three spellings are
  configured (and tested), so the protected sections stay protected before and
  after the index is rebuilt. Some names still carry decoder damage the repairs
  cannot undo (`ఆచార్యి.వి.`).
* Most articles have no byline in the index (about 70 % for 2002–05); bylines
  printed as images or in undecoded display fonts are not seen.
* Bylines are attached per article as the extractor found them; shared-page
  repairs help, but some may still sit on a neighbouring article (counted in
  `stats.json` as `shared_page_bylines_unresolved`).
* Series assignment is by title. A series whose instalments have unrelated
  titles needs `patterns`, `member_titles` or `layout_labels`.
* The class/age and group checks on titles are deliberately broad: a Balvikas
  group label (`బాలవికాస్ క్లాస్ (గ్రూప్ 2)`) is withheld like a child's class.
* Editions with undecoded titles cannot be placed in series until the decoder
  covers them; `stats.json` reports `articles_with_undecoded_titles`.
* Naming is deliberately cautious. Some recurring adult contributors are not
  named: one appearance in a readers' section, a story competition or the
  village reports (also a byline in their text, or a near spelling of one),
  bylines with two different places, no honorific in any byline, a single
  bare word in every byline, or a byline with a long role and address
  ("…, బాలవికాస్ గురువు, <village>, <district>") that the parser rejects as a
  phrase. `authors_review.csv` gives the reason for each; the editor can clear
  people through the allow-list, except for the protected-section rule.
* The child's-name check on titles is a heuristic. It withholds a few ordinary
  titles whose rare word happens to stand near a mention of a child, and it
  cannot see a child's name that is a common word (in more than
  `child_context_max_articles` articles) or that is printed far from any
  mention of a child.
* Names are compared by spelling. A one-word name such as a common first name
  is the same id wherever it occurs, so one child's byline can hold an adult
  with the same one-word spelling (and one-word names are never named anyway).
