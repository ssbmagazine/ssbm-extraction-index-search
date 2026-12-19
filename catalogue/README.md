# Series and authors catalogue

A browsable list of the magazine's **series** (columns, serials, verse series)
and its **authors**, each with their articles across editions in date order.
Every adult the build can tell apart is named; a piece whose author is not
named (a child, someone hidden, a byline too thin to tell who it is) is listed
too, without a name, as an **individual contribution**. It is built from the search index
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
files, if the local file would hide someone the committed config names (it
lists the ids (`a-…`) to add to `hidden_ids` in `authors.json`), or if a title
the committed config publishes contains a name hidden there (it lists the article refs for
`withhold_title_refs` in `series.json`). `--check` fails in those cases too.

## Outputs (`catalogue/out/`)

| File | Public? | What it is |
|------|---------|------------|
| `catalogue.json` | yes | Series, the named authors and the unnamed individual contributions. Ship this with the site. Budget < 500 KB (about 390 KB for 168 editions). |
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
        "authors": ["a-kqffnqpb"]}       // named authors (ids in "authors"), or:
       // "author": null, "contribution": "individual"   someone wrote it; not named
       // (neither key: the index has no byline for this piece)
     ]}
  ],
  "authors": [                           // the named authors (see "Who is named")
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
  name for these pieces. Protected pieces (children's sections and
  competition entries, see "Protected pieces") appear there too, without a
  title.
* Missing keys mean "not known"; the file has one entry per line so diffs stay small.
* Version 2 replaced the `article` field of version 1 with `ref`. Version 3
  named serial authors only (decision D; since 20 Dec 2026 every adult it can
  tell apart, same shape) and added `contributions` and the per-entry
  `authors` / `author` / `contribution` keys. `aid` was added to every entry
  later in version 3 (a new key; nothing removed or renamed).

## Privacy

The magazine prints children's drawings, poems, quiz answers and letters with
their names. **No child's name or child's byline may appear in public output.**
Everyone else is named: contributors declared that their names would be
printed with their pieces (the editor's policy of 20 December 2026, "names
shown", which replaces decision D, under which only serial authors were
named). The editor can still hide anyone who asks (`hidden_ids`).

### Who is named

Every author the build can tell apart is named in `catalogue.json` (status
`public_named` in `stats.json`; `classify()` in `build_catalogue.py`), unless:

* **hidden:** their id is in `hidden_ids` in `authors.json` (the editor's
  opt-out list; ids only, never a name), or a config entry has
  `"visibility": "hidden"`;
* **they may be a child** (`safety_reasons()`): a child marker in a byline
  (తరగతి, విద్యార్థి, ద్వితీయవర్గం, బాలవికాస్ గ్రూప్, an age of 17 or under
  closing the byline, కుమారి as the leading word, చి॥, మాస్టర్ …), or seen
  only in children's pieces (see "Protected pieces"), with **no adult marker
  in any byline**. An adult marker wins over every child signal: శ్రీ /
  శ్రీమతి / డా॥ / కీ॥శే॥ / ఆచార్య / గారు, an adult role word (గురువు,
  సంపాదకులు, కన్వీనర్, ఉపాధ్యాయిని, పేరెంట్, పూర్వ విద్యార్థి …) or an
  organisation (సేవాసమితి …). Role prefixes such as సమర్పణ or సేకరణ are not
  adult markers. A class or an age in running text (a teacher's class,
  `రాముడు 14సం॥ అరణ్య వాసం`, `బాల వికాస్‌లో నా 9సం॥రాల …`) is not a byline;
* **it cannot be told who it is:** only seen in brackets; one bare word in
  every byline (no initials, no second name word); or several places (maybe
  different people; spelling variants count as different places unless
  `place_variants` merges them);
* **held** (see "Holds").

An adult is never kept out because a piece of theirs names a child, and a
named author is credited for each piece except where their byline there is
a child's (a child marker without an adult one) or stands in a children's
piece without an adult marker (`credit_ok`). Spellings that differ only in
honorifics and word order (`<surname> <name>, <town>` and `శ్రీమతి <name>
<surname>`) are merged into one person when they share at least two
distinctive name words, the same initials (or none on one side) and at most
one place (`merge_same_names`).

**Allow-list:** an `authors.json` entry with `"visibility": "public"` is named
when it passes the child checks above; one that fails them is not named, and
the build prints a warning. **Swami (`baba`)** is credited only on the
series marked `"attribution": "baba"` and is never read from a byline, so
the child checks do not apply to him (2008-04's సాయిమాట once tripped the age
pattern on Rama's fourteen years in the forest).

Everyone not named is listed in `authors_review.csv` with the reasons, never
by name in `catalogue.json`. Their pieces appear in `contributions` (and in
their series) with `"author": null, "contribution": "individual"`.

A contents line with more than `max_bylines_per_article` (4) bylines is really
several pieces (a section without its own contents lines), so nobody is
credited with it; it is listed as an individual contribution.

### Holds

A hold keeps out someone who would otherwise be named. All of them work from
committed inputs, so a fresh clone holds the same people:

* **Near spellings of children's names:** an author **without any adult
  marker** whose name closely matches someone seen in a children's piece (a
  byline in its text included) or with a child marker is held, when that
  other spelling has at least `near_protected_min_words` (2) distinctive
  words. A shorter spelling counts too when the child's byline gives a
  place: the author then needs a byline from the same place. "Closely" means
  every distinctive word of the other name is within `near_name_ratio` (0.8)
  of one of theirs; initials are compared only when both names have them.
  An adult (one adult marker is enough) is never held this way.
* **Pinned names:** an entry with visibility `review` in `authors.json`, or
  `hidden` in any config file, and near spellings of it (same test, any
  number of words; a near spelling does not hold an adult either).

Entries in the private `authors.local.json` merge spellings (`review`) or hide
someone (`hidden`), but the public files are built without that file. A local
`hidden` entry therefore needs its ids in `hidden_ids` in `authors.json` too,
or a fresh clone would name the person: the build checks this on every run
and stops with an error that lists the ids to add if a local entry would
hide someone the committed config names.

**Back up `authors.local.json` outside the repo.** It is git-ignored, so it is
not in any clone or in GitHub. The public files do not need it, but the
private review file loses the editor's merges and notes without it.

### Protected pieces

Protected means a **children's piece**: its title is withheld in the
catalogue and nobody is credited by name for it unless their byline there
carries an adult marker. Readers' sections, adults' columns and the pieces
of a parent or a guru are ordinary pieces now.

* series whose `audience` is in `protected_audiences` (`children`): నా బొమ్మ,
  పిల్లలతో ముఖాముఖి, క్విజ్ సమాధానాలు, and the village reports పల్లెసీమలు -
  పిల్లగాలులు, which name the children taking part. (మీ పేజీ, అభిప్రాయ వేదిక,
  స్వామితో నా అనుభవం and కథల పోటీ keep `"audience": "readers"` as a label;
  ఈ నెల బాల is a general biography column.);
* titles matching `protected_title_patterns` (పిల్లల పేజీ, మా బొమ్మకు మీ రచన, …);
* story-competition entries (`కథల పోటీ - 2లో … బహుమతి పొందిన కథ`) found by
  `competition_label_patterns` near the top of the article;
* articles with a child's byline in their first 10 or last 8 lines (a short
  line with a class or an age closing it, or `child_byline_line()`: a class,
  an age up to 17 or a pupil part next to a name, `- <name>, 8వ తరగతి`,
  `<name>, బాలవికాస్ విద్యార్థిని, <town>.`), unless an adult marker opens
  that line (`adult_line()`: `<name>, 8వ తరగతి ఉపాధ్యాయిని` is a teacher);
* articles where any byline has a child marker and no adult one;
* every instalment of a recurring title that is about to be auto-included, if
  one of them is protected.

**Only noted, not protected** (`stats.json`: `pieces_naming_a_child_in_text`,
`parent_pieces_protected`): an adult's piece that names a child in its text
(a child's byline further down, `చి॥ <name>` in an event report) and a
parent's piece (`శ్రీమతి <name>, పేరెంట్, <town>`). Their titles and authors
are shown; the bylines with a child marker in their text still keep those
children out.

**`series.json` is the one list of protected sections.** The site's export
(`worker/scripts/export_d1.py` in the site repo) reads the same `audience`,
`protected_audiences`, `protected_title_patterns` and
`competition_label_patterns` from this file, so change them here, not there.

Inside protected pieces the build also looks for bylines that the byline
miner does not take (it needs a role word): `- <name>, <town>.` at the end of
a line, `సమర్పణః <name>` at the end of a line, prize and winners lines
(`మొదటి బహుమతి “<title>” <name>, <town>`, `1. <name>, 2. <name>`), and short
`<name>, <town>` / `<initials>. <name>. <town>.` lines. Nobody is ever credited
from them; they only keep children out (and feed the near-spelling holds). A byline that a piece on the same or
the next page credits to the same person is that piece's own and is skipped.
`stats.json` counts them (`byline_shapes_in_protected_text`).

Protected pieces are listed by edition and page only: their titles are
withheld everywhere. Titles are also withheld if they contain:

* a name that must not be published (see "Names in titles" below);
* the piece's own byline, when its author is kept out of titles (a child, or
  someone hidden);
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

Bylines and credits follow "Who is named" whatever this says. This one
setting in `series.json` decides which other names may stand in a public
title or an auto-discovered series name, the catalogue's only running text:

| Value | Withheld |
|-------|----------|
| `children_and_hidden` (default, names shown) | Children: names seen with a child marker or only in children's pieces, with no adult marker. People hidden in the config (`hidden_ids`, `"visibility": "hidden"`, and `hidden` entries of `authors.local.json`, see the local-file check above). Adults named in a title stay (`<name> గారికి నివాళి`). |
| `children_and_uncleared` | Decision D's setting, kept for old configs: also everyone pinned `review`, held, or never shown to be an adult. |
| `unnamed` | Also every other person the catalogue does not name. |

Single bare words and spellings shorter than six letters are never used for
this (too common). The site's export reads the same setting for names in
article text (`children_and_hidden` keeps adults there too); change it here
and both follow.

Auto-discovered series names are checked the same way before they are
published (see below). The index's article ids never reach public output
(`ref` above; `aid` is the site's positional id, not the index's).

### Rules for the config files

Both `series.json` and `authors.json` are committed to a **public** repo.

* **Never put a child's name in any config file or test.** Children are
  excluded by default; there is nothing to configure for them.
* `authors.json` holds the allow-list, merges for people who are named, and
  `hidden_ids` (ids only). `cleared_ids` and `hold_ids` (decision D's lists)
  are refused. Private merges and notes go in `authors.local.json`
  (git-ignored, same format); its entries are `review` (merge only) or
  `hidden`, never `public`, and cannot reuse an id from `authors.json`. The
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
| `protected_audiences` | Audiences treated as protected: `["children"]` (names shown; decision D also had `readers`). |
| `running_text_names` | `children_and_hidden` (default), `children_and_uncleared` (decision D's) or `unnamed`: see "Names in titles". |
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
| `near_name_ratio`, `near_protected_min_words` | Near-spelling holds (0.8; 2 words for names seen in protected pieces). |
| `max_bylines_per_article` | A contents line with more bylines than this credits nobody (4). |
| `similar_threshold` | For "possibly the same person" hints in the review file. |
| `byline_mining` | Also read `రచన :` / `సమర్పణః` / `సేకరణ :` … lines in the first and last lines of each article body. |
| `name_fixes`, `initial_variants`, `place_variants` | Decoder repairs; `ఎమ్.` = `ఎం.`, `యస్.` = `ఎస్.`; `హైదరాబాదు` → `హైదరాబాద్`. |

`hidden_ids` (top level): the people the editor hides (someone who asked not
to be named; see "Who is named"); copy an id (`a-…`) from the review file or
the build's error. Never write a name there. `cleared_ids` and `hold_ids`
(decision D's lists) are refused; `serial_min_editions`,
`serial_min_instalments` and `require_adult_marker` are no longer read.

Each entry in `authors` (and in `authors.local.json`):

| Key | Meaning |
|-----|---------|
| `id` | Stable ASCII id. Unconfigured authors get `a-<hash of the name>` (8 letters, see `ref`); copy that id when you add them here. |
| `name`, `gloss`, `place` | Display name, optional gloss and place. |
| `aliases` | Other spellings: a string, or `{"name": …, "place": …}` to merge only bylines from that place (useful for common first names). Honorifics, spacing and initial variants are ignored. |
| `visibility` | `public` (allow-list; still subject to the child-safety checks), `hidden` (never name), `review` (keep in the review file), or `auto` / missing (the rules decide; named unless held, a possible child, or in `hidden_ids`). In `authors.local.json` only `review` (default) and `hidden`. |
| `entries` | `attributed_series_only`: list only articles in series with a matching `attribution`. |
| `note` | Free text. |

**Swami (`baba`)**: "- బాబా" at the foot of a page is usually a filler quote, not
authorship (`stats.json` counts them as `baba_filler_quotes_ignored`). Swami is therefore credited only on the
series marked `"attribution": "baba"` (సాయిమాట, స్వామి సూక్తులు, వాక్యవిభూతి).

To hide someone who asks: add their `a-…` id to `hidden_ids` (and, for
private notes, a `hidden` entry in `authors.local.json`). To name an adult the
rules leave in review (one bare word, two places …): add them to
`authors.json` with their `a-…` id (or a new id), the name, and
`"visibility": "public"` (the child checks still apply). To merge two
spellings of someone who is named, add an entry with `aliases` to
`authors.json` (keep the id that is already published); private merges go in
`authors.local.json` as `review` entries.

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
* Some adults are still not named (72 in review on 20 Dec 2026): bylines with
  two different places, a single bare word in every byline, only seen in
  brackets, seen only in children's pieces without an adult marker (or a
  near spelling of a child's name, without one), or a byline with a long
  role and address ("…, బాలవికాస్ గురువు, <village>, <district>") that the
  parser rejects as a phrase. `authors_review.csv` gives the reason for each;
  the editor can name people through the allow-list, as long as the child
  checks pass.
* The child's-name check on titles is a heuristic. It withholds a few ordinary
  titles whose rare word happens to stand near a mention of a child, and it
  cannot see a child's name that is a common word (in more than
  `child_context_max_articles` articles) or that is printed far from any
  mention of a child.
* Names are compared by spelling. A one-word name such as a common first name
  is the same id wherever it occurs, so one child's byline can hold an adult
  with the same one-word spelling (and one-word names are never named anyway).
