#!/usr/bin/env python3
"""Build the browsable series / authors catalogue from ssbm_archive.db.

    python catalogue/build_catalogue.py                 # default paths
    python catalogue/build_catalogue.py --db other.db   # another index
    python catalogue/build_catalogue.py --check         # exit 1 if the public files are stale

Reads the index read-only and writes, under catalogue/out/:

  catalogue.json      public catalogue: series, the serial authors who are
                      named, and every other bylined piece as an unnamed
                      "individual contribution"; small and deterministic so
                      the site can ship it as a static file
  stats.json          public counts and diagnostics (no names, no titles)
  proposals.json      recurring titles not in series.json, auto-included above
                      the configured threshold unless a privacy check blocks
                      them (private: raw titles)
  authors_review.csv  every author NOT named, with evidence (private)
  preview.html        static review page with Series / Authors tabs (local)

The two public files are built from the committed config only (series.json,
authors.json), so a fresh clone without the private authors.local.json gives
byte-identical output. The local file is used for the private files, and as a
check: if it would keep out (hide) someone the committed config names, the
build stops and prints the ids to add to "hidden_ids" in authors.json (or the
article refs to add to "withhold_title_refs" in series.json).

Names are shown (20 Dec 2026, replacing decision D): contributors declared
that their names would be printed, so every author the rules can tell apart
is named, unless they may be a child or the editor hides them (classify).

Run it again whenever new editions are indexed; ids and ordering are stable.
"""
from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from normalise import (  # noqa: E402
    ADULT_ROLE_WORDS,
    CHILD_PATTERNS,
    AuthorMention,
    TitleParts,
    apply_fixes,
    child_marker_spans,
    child_markers_in_text,
    clean_lines,
    clean_subtitle,
    clean_text,
    compile_fixes,
    compile_part_patterns,
    looks_like_mojibake,
    norm_key,
    parse_author,
    prefix_remainder,
    role_word_only,
    starts_with_role,
    strip_contacts,
    similar,
    split_title,
    unwrap_parens,
)

SCHEMA_VERSION = 3
PUBLIC_SIZE_BUDGET = 500 * 1024
# Committed with the repo (public). Everything else in out/ is git-ignored.
PUBLIC_FILES = ("catalogue.json", "stats.json")
PRIVATE_FILES = ("proposals.json", "authors_review.csv", "preview.html")
LOCAL_AUTHORS = "authors.local.json"
# Marker for a bylined piece whose author is not named (decision D).
INDIVIDUAL = "individual"
# A table of contents that lists more bylines than this for one article is
# really several pieces (a section without its own contents lines): nobody
# is credited with it.
DEFAULT_MAX_BYLINES = 4
# Words dropped before deciding that an entry title only repeats the series name.
_TITLE_FILLER = ("శ్రీ", "భగవాన్", "శ్రీమద్")
DEFAULT_SKIP_PREFIXES = ("00_front_matter", "00_full_edition", "99_back_matter")
DEFAULT_COMPETITION_LABELS = [
    r"కథల\s*పోటీ.{0,60}(?:బహుమతి|ప్రచురణ|ఎన్నుకొ|ఎంపిక)",
    r"పోటీ.{0,40}బహుమతి\s*పొందిన",
]
REPO = os.path.dirname(HERE)
DEFAULT_DB = os.path.join(REPO, "ssbm_archive.db")
DEFAULT_SITE_ISSUES = os.path.join(
    os.path.dirname(REPO), "ssbmagazine", "src", "data", "issues.json"
)

ROLE_LABELS_TE = {
    "written": "రచన",
    "presented": "సమర్పణ",
    "collected": "సేకరణ",
    "compiled": "సంకలనం",
    "translated": "అనువాదం",
    "illustrated": "చిత్రాలు",
}

_BYLINE_LINE = re.compile(
    r"^\s*[-–—]?\s*(?:రచన|రచయిత|సమర్పణ|సేకరణ|సంకలనం|కూర్పు|అనువాదం|అనువాదము|చిత్రం|చిత్రాలు|బొమ్మలు)"
    r"\s*[:ఃః]+\s*\S.{0,90}$"
)
# A school class: "7వ తరగతి", "ఏడవ తరగతి", "VII తరగతి", "8th class", "5 క్లాసు".
_ORDINAL = (
    r"(?:ఒకటవ|ఒకటో|మొదటి|రెండవ|రెండో|మూడవ|మూడో|నాల్గవ|నాలుగవ|నాలుగో|నాల్గో|ఐదవ|ఐదో|అయిదవ|"
    r"ఆరవ|ఆరో|ఏడవ|ఏడో|ఎనిమిదవ|ఎనిమిదో|తొమ్మిదవ|తొమ్మిదో|పదవ|పదో|పదకొండవ|పన్నెండవ)"
)
_CLASS_WORD = r"\s*(?:తరగతి|క్లాసు|క్లాస్|class|std)"
_CLASS_DIGITS = r"(?<!\d)\d{1,2}\s*(?:వ\.?|th|st|nd|rd)?" + _CLASS_WORD
_CLASS_SPELLED = (
    r"(?:" + _ORDINAL + r"|(?<![A-Za-z])(?:XII|XI|IX|X|VIII|VII|VI|IV|V|III|II|I)\s*(?:వ|th|st|nd|rd)?)"
    + _CLASS_WORD
)
_CLASS = r"(?:" + _CLASS_DIGITS + r"|" + _CLASS_SPELLED + r")"
# A pupil: "విద్యార్థి", "బాలవికాస్ గ్రూప్ 3 విద్యార్థిని". A former pupil
# ("పూర్వ (బాలవికాస్) విద్యార్థి") is an adult.
_STUDENT = (
    r"(?<!పూర్వ)(?<!పూర్వ )(?<!పూర్వబాలవికాస్)(?<!పూర్వ బాలవికాస్)(?<!పూర్వబాలవికాస్ )(?<!పూర్వ బాలవికాస్ )"
    r"(?:బాలవికాస్\s*)?(?:(?:గ్రూప్|గ్రూపు|group)\s*[-–]?\s*\d\s*)?విద్యార్థి(?:ని)?(?![\u0c00-\u0c7f])"
)
# Class / age mentions in the byline zone of a body (the first 10 and last 8
# lines, short ones) -> children's piece. Bylines abbreviate ages ("10 సం॥");
# a spelled-out "8 సంవత్సరాలు" is prose. A spelled-out class only at the end
# of a part: "<name> మూడవ తరగతి చదువుతున్నాడు" (a story) is not a byline.
_BODY_CHILD = [
    re.compile(_CLASS_DIGITS, re.I),
    # an age closing a byline ("<name>, 9 సం॥"), not "రాముడు 14సం॥ అరణ్య వాసం"
    # or "బాల వికాస్‌లో నా 9సం॥రాల" (years in Balvikas)
    re.compile(r"(?:^|[,(]\s*)(?:1[0-8]|[1-9])\s*(?:సం॥|సంll|సం\.)\s*\)?\s*[,.]?\s*$"),
    re.compile(_CLASS_SPELLED + r"(?=\s*(?:$|[,.;)]|విద్యార్థి))", re.I),
]
# One comma / bracket part of a line that is only a child's class, age or
# pupil mention: "8వ తరగతి", "(10 ఏళ్ళు)", "బాలవికాస్ గ్రూప్ 2 విద్యార్థిని".
# A group alone is not ("(గ్రూప్ 1, 2, 3 పిల్లలకు)" is a note for gurus).
# Ages up to 18 only ("60 సం॥లు" next to a name is an adult).
_CHILD_PART = re.compile(
    r"(?:బాలవికాస్\s*)?(?:" + _CLASS + r"(?:\s*" + _STUDENT + r")?|" + _STUDENT
    + r"|(?<!\d)(?:1[0-8]|[1-9])\s*(?:సం॥|సంll|సం\.|సంవత్సరాలు|ఏళ్ళు|ఏళ్లు)(?:లు)?)",
    re.I,
)
# "<name> విద్యార్థిని": a name of up to three words, then the pupil part
# ("ఒక బీద విద్యార్థిని", "మా బాలవికాస్ విద్యార్థి" are prose: _NOT_NAME_WORDS).
_NAMED_PUPIL = re.compile(r"^(?P<n>(?:\S+\s+){1,3}?)" + _STUDENT + r"$", re.I)
_NOT_NAME_WORDS = frozenset(
    "ఒక ఒక్క ప్రతి ఆ ఈ మా మన నా మీ సహ మంచి బీద పేద ఉత్తమ ఆదర్శ బాలవికాస్ గ్రూప్ గ్రూపు".split()
)
_LINE_PARTS = re.compile(r"[,()]")
_LETTER = re.compile(r"[\u0c00-\u0c7fA-Za-z]")
# A child's honorific before a name anywhere in the text ("చి॥ <name>",
# "కు॥ <name>"): the piece names a child. "కుమారి" and "మాస్టర్" are not used
# here: in running text they are also "daughter" and "headmaster".
_CHILD_NAMED = re.compile(
    r"(?:^|(?<=[\s(\[,:;\-–—.]))(?:చి|కు)\s*(?:॥|ll)\s*(?=[\u0c00-\u0c7f])"
    r"|(?:^|(?<=[\s(\[,:;\-–—]))చి\.\s*(?=[\u0c00-\u0c7f])"
)
# Why a piece is protected when it is (or may be) an adult's piece that names
# a child in its text: an event report listing the children who took part,
# a teacher's memoir, a page of several poems with a child's among them. Such
# a piece is withheld like every protected piece (no title, nobody named for
# it, it does not count towards the serial rule, bylines in its text keep
# people out), but its own byline is not taken for a child's: it does not
# stop its author from being named for other pieces (see safety_reasons).
WHY_CHILD_NAMED = "names a child in its text"
WHY_CHILD_BYLINE_IN_TEXT = "a child's byline inside its text"
WHY_RECURRING_NAMES_CHILD = "recurring title also used for a piece that names a child"
WHY_PARENT = "signed by a parent (a piece about their child)"
# Names shown (20 Dec 2026): these are adults' pieces. They are not
# protected (their titles and authors are shown); the reason is only noted.
TEXT_ONLY_REASONS = frozenset({WHY_CHILD_NAMED, WHY_CHILD_BYLINE_IN_TEXT, WHY_RECURRING_NAMES_CHILD, WHY_PARENT})
# A parent's piece about their own child ("శ్రీమతి <name>, పేరెంట్, <town>"):
# the child is named in it, so it is protected like a children's piece. The
# role must be a part of a comma-separated byline of its own ("పేరెంట్స్ పేజి",
# a column for parents, is not a byline).
_PARENT_ROLE = re.compile(r"^(?:బాలవికాస్\s*)?(?:పేరెంట్|పేరెంట్స్|parents?)$", re.I)
# Words that speak about a child: the writer's son, daughter or grandchild,
# a Balvikas group or a school class (with CHILD_PATTERNS and the child
# honorifics). A rare word of the title that also stands within
# child_context_window words of one is taken for the child's name, and the
# title is withheld (see child_context_words).
_CHILD_CONTEXT = re.compile(
    r"మా\s*(?:అబ్బాయి|అమ్మాయి|పాప|బాబు|బిడ్డ|పిల్ల|కుమారు|కుమార్తె|కూతురు|కొడుకు|మనవ|మనుమ)"
    r"|మనవడు|మనవడి|మనవరాలు|మనవరాలి|మనుమడు|మనుమరాలు"
    r"|గ్రూప(?:ు|్)\s*లో|తరగతి|విద్యార్థి|పేరెంట్"
)
# Words for the child-context and rare-word checks: runs of Telugu / Latin
# letters and digits (the same characters norm_key keeps).
_WORD = re.compile(r"[\u0c00-\u0c7fA-Za-z0-9]+")
# Bylines inside protected pieces that mine_bylines does not take (it needs a
# role word). They only keep people from being named (see protected_text_bylines).
_TEXT_DASH_BYLINE = re.compile(r"(?:^|\s)[-–—]\s*(?P<b>[^-–—\s][^-–—]{2,90})$")
_TEXT_ROLE_BYLINE = re.compile(
    r"(?:^|\s)(?P<b>(?:రచన|రచయిత|సమర్పణ|సేకరణ|సంకలనం|కూర్పు|చిత్రం|చిత్రాలు|బొమ్మలు)\s*[:ఃః]+\s*\S.{0,90})$"
)
_TEXT_PRIZE_LINE = re.compile(
    r"(?:మొదటి|రెండవ|రెండో|మూడవ|మూడో|నాల్గవ|ప్రథమ|ద్వితీయ|తృతీయ|ప్రోత్సాహక|కన్సొలేషన్)\s*"
    r"(?:బహుమతి|బహుమతులు|స్థానం)\S*\s*[:ఃః\-–—]?\s*(?P<b>\S.{2,120})$"
)
_TEXT_NUMBERED = re.compile(r"^\(?\d{1,2}\s*[.)]\s*(?P<b>[^,]{3,45},.{2,60})$")
_TEXT_LIST_ITEM = re.compile(r"(?:^|(?<=[\s,;]))\(?\d{1,2}\s*[.)]\s*")
_TEXT_COMMA_LINE = re.compile(r"^(?P<b>[^,!?:;]{3,45},[^!?:;]{2,50})$")
# "<initials> <name>. <town>." (the comma printed as a full stop)
_TEXT_INITIALS_LINE = re.compile(
    r"^(?P<n>(?:[^\s.,]{1,4}\.\s*){1,4}[^\s.,]{2,}(?:\s+[^\s.,]{2,})?)\s*[.,]\s*"
    r"(?P<p>[^\s.,]{3,}(?:\s+[^\s.,]{3,})?)\.?$"
)
_QUOTED = re.compile(r"[“\"‘'][^”\"’']{1,80}[”\"’']")
_TRAILING_NOTE = re.compile(r"\s*\([^)]*\)?\s*$")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass(eq=False)
class Edition:
    id: str
    year: int | None
    month: int | None
    title: str
    order: tuple


@dataclass(eq=False)
class Article:
    edition: Edition
    id: str
    title: str
    start_page: int | None
    db_series: str
    authors: list[str]
    author_sources: list[dict]
    body: str
    tp: TitleParts | None = None
    end_page: int | None = None
    series_id: str | None = None
    match: str = ""  # exact / prefix / pattern / member / layout / auto
    entry_title: str | None = None
    part: int | None = None
    protected: bool = False
    protected_why: list[str] = field(default_factory=list)
    mentions: list[AuthorMention] = field(default_factory=list)
    mention_sources: list[str] = field(default_factory=list)
    credits: list[str] = field(default_factory=list)  # author ids, named or not
    crowded: int = 0  # bylines dropped because there were too many (see collect_mentions)
    crowded_keys: list[str] = field(default_factory=list)  # their name keys (not weak)
    aid: str | None = None  # public article id of the D1 export (export_article_ids)
    child_context: frozenset | None = None  # words close to a mention of a child (lazy)

    @property
    def order(self) -> tuple:
        return (self.edition.order, self.start_page or 0, self.id)

    @property
    def bylined(self) -> bool:
        """Someone is credited with this piece (named or not)."""
        return bool(self.credits or self.crowded)

    @property
    def child_piece(self) -> bool:
        """Protected as a children's / readers' piece, not only because its
        text names a child (TEXT_ONLY_REASONS)."""
        return any(w not in TEXT_ONLY_REASONS for w in self.protected_why)


@dataclass
class Rule:
    """A pattern / member title / layout label, optionally limited to a range
    of editions ("from" / "to": "YYYY" or "YYYY-MM", inclusive) and to articles
    starting on or before "max_page"."""

    value: object  # compiled regex (patterns) or comparison key
    lo: tuple | None = None
    hi: tuple | None = None
    max_page: int | None = None

    def applies(self, art: Article) -> bool:
        o = art.edition.order[:2]
        if self.lo and o < self.lo:
            return False
        if self.hi and o > self.hi:
            return False
        if self.max_page is not None and (art.start_page is None or art.start_page > self.max_page):
            return False
        return True


@dataclass
class Series:
    id: str
    name: str
    kind: str
    gloss: str = ""
    audience: str = "general"
    attribution: str = ""
    hidden: bool = False
    source: str = "config"
    alias_keys: list[str] = field(default_factory=list)
    patterns: list[Rule] = field(default_factory=list)
    members: list[Rule] = field(default_factory=list)
    layouts: list[Rule] = field(default_factory=list)
    exclude: list[re.Pattern] = field(default_factory=list)
    db_series_keys: set = field(default_factory=set)
    articles: list[Article] = field(default_factory=list)


@dataclass(eq=False)
class Group:
    """Unconfigured title seen in several editions (a series candidate)."""

    key: str
    id: str
    name: str
    arts: list[Article]
    eds: list[Edition]
    variants: Counter
    status: str = "proposed"
    reason: str = ""


@dataclass
class Author:
    id: str
    key: str
    cfg: dict | None = None
    mentions: list[tuple[Article, AuthorMention]] = field(default_factory=list)
    status: str = ""  # public (allow-list) / public_named / review / hidden
    reasons: list[str] = field(default_factory=list)
    # Why someone who otherwise qualifies is not named: near_protected_name,
    # near_pinned_name, pinned, allow_list_unsafe.
    hold: str = ""
    # Bylines found in the text of protected pieces (protected_text_bylines):
    # they never credit anyone, they only keep the person from being named.
    in_protected_text: list[tuple[Article, AuthorMention]] = field(default_factory=list)


@dataclass
class PublishRules:
    """Names shown: every author is named unless they may be a child, are
    hidden, or cannot be told apart. See classify()."""

    hidden_ids: frozenset = frozenset()  # authors.json: people the editor hides
    near_ratio: float = 0.8
    near_min_words: int = 2


# Names in titles and auto-discovered series names ("running text" of the
# catalogue; bylines and credits follow classify() whatever this says). One
# switch, settings.running_text_names in series.json:
#   children_and_hidden     (names shown, 20 Dec 2026) children's names (child
#                           markers, child context, anyone seen only in
#                           children's pieces with no adult marker) and the
#                           people hidden in the config are withheld; adults
#                           named in a title stay.
#   children_and_uncleared  decision D's setting: also withholds names of
#                           people pinned for review, held, or never shown
#                           to be an adult.
#   unnamed                 also withhold a title that names any other person
#                           the catalogue does not name.
RUNNING_TEXT_POLICIES = ("children_and_hidden", "children_and_uncleared", "unnamed")
DEFAULT_RUNNING_TEXT_POLICY = "children_and_hidden"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# Hex digit -> consonant: public hash ids never contain digits (no runs that
# look like a phone number) or vowels (no accidental words).
_HASH_LETTERS = str.maketrans("0123456789abcdef", "bcdfghjklmnpqrst")


def short_hash(s: str, n: int = 8) -> str:
    """First n hex digits of sha1(s), each mapped 0-9a-f -> bcdfghjklmnpqrst."""
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:n].translate(_HASH_LETTERS)


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def edition_order(eid: str, year, month) -> tuple:
    m = re.match(r"^(\d{4})-(\d{2})$", eid)
    if year is None and m:
        year = int(m.group(1))
    if month is None and m:
        month = int(m.group(2))
    return (year or 0, month if month is not None else 99, eid)


def edition_bound(v, upper: bool) -> tuple | None:
    """"2003" / "2003-07" -> comparable (year, month) bound, inclusive."""
    if v in (None, ""):
        return None
    m = re.fullmatch(r"(\d{4})(?:-(\d{2}))?", str(v))
    if not m:
        raise SystemExit(f"series.json: bad edition bound {v!r} (use YYYY or YYYY-MM)")
    y = int(m.group(1))
    if m.group(2):
        return (y, int(m.group(2)))
    return (y, 99) if upper else (y, 0)


def parse_rules(items, field_name: str, make) -> list[Rule]:
    out = []
    for it in items or []:
        if isinstance(it, str):
            it = {field_name: it}
        if not isinstance(it, dict) or not it.get(field_name):
            raise SystemExit(f"series.json: expected a string or an object with {field_name!r}: {it!r}")
        mp = it.get("max_page")
        out.append(
            Rule(
                value=make(it[field_name]),
                lo=edition_bound(it.get("from"), False),
                hi=edition_bound(it.get("to"), True),
                max_page=int(mp) if mp is not None else None,
            )
        )
    return out


def mostly(counter: Counter) -> str:
    """Most common value; ties -> longer, then lexicographically smaller."""
    if not counter:
        return ""
    return sorted(counter.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))[0][0]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def open_db(path: str) -> sqlite3.Connection:
    if not os.path.exists(path):
        raise SystemExit(f"database not found: {path}")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def load_editions(con) -> dict[str, Edition]:
    out = {}
    for r in con.execute(
        "SELECT id, title, publish_year, publish_month FROM editions"
    ):
        y, mth = r["publish_year"], r["publish_month"]
        out[r["id"]] = Edition(
            id=r["id"],
            year=y,
            month=mth,
            title=r["title"] or "",
            order=edition_order(r["id"], y, mth),
        )
        if out[r["id"]].year is None:
            out[r["id"]].year = out[r["id"]].order[0] or None
        if out[r["id"]].month is None and out[r["id"]].order[1] != 99:
            out[r["id"]].month = out[r["id"]].order[1]
    return out


def load_articles(con, editions: dict[str, Edition]) -> list[Article]:
    arts = []
    for r in con.execute(
        "SELECT id, edition_id, title, start_page, end_page, series, authors_json, "
        "author_sources_json, body FROM articles"
    ):
        ed = editions.get(r["edition_id"])
        if ed is None:
            continue
        try:
            authors = json.loads(r["authors_json"] or "[]") or []
        except ValueError:
            authors = []
        try:
            sources = json.loads(r["author_sources_json"] or "[]") or []
        except ValueError:
            sources = []
        arts.append(
            Article(
                edition=ed,
                id=r["id"],
                title=r["title"] or "",
                start_page=r["start_page"],
                end_page=r["end_page"],
                db_series=r["series"] or "",
                authors=[a for a in authors if isinstance(a, str)],
                author_sources=[s for s in sources if isinstance(s, dict)],
                body=r["body"] or "",
            )
        )
    arts.sort(key=lambda a: a.order)
    return arts


def export_article_ids(con) -> dict[tuple[str, str], str]:
    """(edition id, article id) -> the public article id the site's D1 export
    gives the article ("<edition id>-aNN", /api/article/<id>).

    A copy of the ONE rule in ssbmagazine/worker/scripts/export_d1.py
    (public_article_ids): per edition, count the articles from 01 (at
    least two digits: "a07", "a100") in the order of the articles_body_fts
    rowid (the indexer's insert order; an article missing there comes
    last), then articles.rowid. tests/test_article_ids.py checks the two
    agree on the real index. The ids are positional: re-indexing an
    edition can renumber its articles, so an aid holds for the index the
    catalogue was built from (and the export made from the same index)."""
    try:
        order = {
            (r[1], r[2]): r[0]
            for r in con.execute("SELECT rowid, edition_id, article_id FROM articles_body_fts")
        }
    except sqlite3.Error:
        order = {}
    rows = sorted(
        (tuple(r) for r in con.execute("SELECT rowid, edition_id, id FROM articles")),
        key=lambda r: (r[1], order.get((r[1], r[2]), 10**12), r[0]),
    )
    out: dict[tuple[str, str], str] = {}
    count: Counter = Counter()
    for _, edition_id, article_id in rows:
        count[edition_id] += 1
        out[(edition_id, article_id)] = f"{edition_id}-a{count[edition_id]:02d}"
    return out


def load_catalog_entries(con) -> tuple[dict, dict]:
    """(edition, article) -> layout series labels / extra author strings."""
    labels: dict = defaultdict(list)
    authors: dict = defaultdict(list)
    try:
        rows = con.execute(
            "SELECT edition_id, article_id, kind, text, source FROM catalog_entries "
            "WHERE article_id IS NOT NULL ORDER BY id"
        ).fetchall()
    except sqlite3.Error:
        return labels, authors
    for r in rows:
        k = (r["edition_id"], r["article_id"])
        if r["kind"] == "series" and r["source"] == "layout_above_heading":
            labels[k].append(r["text"] or "")
        elif r["kind"] == "author":
            authors[k].append((r["text"] or "", r["source"] or "catalog"))
    return labels, authors


def load_site_issues(path: str | None) -> dict[str, dict]:
    if not path or not os.path.exists(path):
        return {}
    try:
        data = load_json(path)
    except (OSError, ValueError):
        return {}
    items = data if isinstance(data, list) else data.get("issues", [])
    return {it["id"]: it for it in items if isinstance(it, dict) and "id" in it}


# ---------------------------------------------------------------------------
# Series
# ---------------------------------------------------------------------------


class SeriesMatcher:
    def __init__(self, cfg: dict):
        st = cfg.get("settings", {})
        self.settings = st
        self.part_patterns = compile_part_patterns(st.get("part_patterns"))
        self.tag_words = st.get("tag_words") or None
        self.title_fixes = compile_fixes(st.get("title_fixes"))
        self.protected_audiences = set(st.get("protected_audiences") or ["children", "readers"])
        self.protected_title_res = [
            re.compile(p) for p in st.get("protected_title_patterns") or []
        ]
        self.skip_titles = {norm_key(t) for t in st.get("skip_titles") or []}
        self.skip_prefixes = tuple(st.get("skip_article_id_prefixes") or DEFAULT_SKIP_PREFIXES)
        self.never_series = {loose_key(norm_key(t)) for t in st.get("never_series") or []}
        self.competition_res = [
            re.compile(p)
            for p in (
                st.get("competition_label_patterns")
                if st.get("competition_label_patterns") is not None
                else DEFAULT_COMPETITION_LABELS
            )
        ]
        self.series: dict[str, Series] = {}
        self.alias_index: list[tuple[str, str]] = []  # (key, series id), longest first
        seen_ids = set()
        for s in cfg.get("series") or []:
            sid = s["id"]
            if sid in seen_ids:
                raise SystemExit(f"series.json: duplicate id {sid}")
            seen_ids.add(sid)
            ser = Series(
                id=sid,
                name=s["name"],
                kind=s.get("kind", "column"),
                gloss=s.get("gloss", ""),
                audience=s.get("audience", "general"),
                attribution=s.get("attribution", ""),
                hidden=bool(s.get("hidden", False)),
            )
            keys = {norm_key(self.title(s["name"]).base)}
            for a in s.get("aliases") or []:
                keys.add(norm_key(self.title(a).base))
            ser.alias_keys = sorted(k for k in keys if k)
            ser.patterns = parse_rules(s.get("patterns"), "pattern", re.compile)
            ser.members = parse_rules(
                s.get("member_titles"), "title", lambda t: norm_key(self.title(t).base)
            )
            ser.layouts = parse_rules(s.get("layout_labels"), "label", norm_key)
            ser.exclude = [re.compile(p) for p in s.get("exclude") or []]
            ser.db_series_keys = {norm_key(t) for t in s.get("db_series") or []}
            self.series[sid] = ser
            for k in ser.alias_keys:
                self.alias_index.append((k, sid))
        # longest alias first so "పల్లెసీమలు-పిల్లగాలులు" beats "పల్లెసీమలు"
        self.alias_index.sort(key=lambda kv: (-len(kv[0]), kv[0], kv[1]))
        dup = Counter(k for k, _ in self.alias_index)
        clash = [k for k, n in dup.items() if n > 1]
        if clash:
            raise SystemExit(f"series.json: alias used by two series: {clash}")
        # Fallback for decoder spelling drift (final long/short vowel, థ/ధ):
        # only keys that point to exactly one series are used.
        loose: dict[str, set[str]] = defaultdict(set)
        for k, sid in self.alias_index:
            loose[loose_key(k)].add(sid)
        self.loose_index = {k: next(iter(v)) for k, v in loose.items() if len(v) == 1}

    def title(self, raw: str) -> TitleParts:
        return split_title(
            apply_fixes(clean_text(raw), self.title_fixes),
            self.part_patterns,
            self.tag_words,
        )

    def skip(self, art: Article) -> bool:
        return art.id.startswith(self.skip_prefixes) or norm_key(art.title) in self.skip_titles

    def match(self, art: Article, labels: list[str]) -> None:
        tp = art.tp
        key = tp.key
        texts = (tp.text, norm_key(tp.text))
        vetoed = {
            sid for sid, ser in self.series.items()
            if any(rx.search(t) for rx in ser.exclude for t in texts)
        }
        # 1. exact alias
        for k, sid in self.alias_index:
            if key == k and sid not in vetoed:
                self._assign(art, sid, "exact", None, tp.part)
                return
        sid = self.loose_index.get(loose_key(key)) if key else None
        if sid and sid not in vetoed:
            self._assign(art, sid, "exact", None, tp.part)
            return
        # 2. alias + separator + subtitle
        for k, sid in self.alias_index:
            if sid in vetoed:
                continue
            rem = prefix_remainder(tp.base, k)
            if rem is None:
                continue
            sub = clean_subtitle(rem, self.part_patterns, self.tag_words)
            part = tp.part if tp.part is not None else sub.part
            self._assign(art, sid, "prefix", sub.base or None, part)
            return
        # 3. regex patterns: on the title as printed, then on the
        #    spacing/punctuation-free key ("మహా భారత" also matches మహాభారత)
        for sid in sorted(set(self.series) - vetoed):
            for rule in self.series[sid].patterns:
                if not rule.applies(art):
                    continue
                m = rule.value.search(tp.base) or rule.value.search(tp.text)
                if m:
                    # optional named groups: (?P<title>…) is the entry title,
                    # (?P<part>\d+) the part number
                    title, part = tp.base, tp.part
                    gd = m.groupdict()
                    sub = (gd.get("title") or "").strip()
                    if norm_key(sub):
                        st = clean_subtitle(sub, self.part_patterns, self.tag_words)
                        title, part = st.base, (part if part is not None else st.part)
                    if (gd.get("part") or "").isdigit():
                        part = part if part is not None else int(gd["part"])
                        if not norm_key(sub):
                            title = None  # only a number after the series name
                    self._assign(art, sid, "pattern", title, part)
                    return
        tkeys = (key, norm_key(tp.text))
        for sid in sorted(set(self.series) - vetoed):
            for rule in self.series[sid].patterns:
                if rule.applies(art) and any(k and rule.value.search(k) for k in tkeys):
                    self._assign(art, sid, "pattern", tp.base, tp.part)
                    return
        # 4. explicit member titles (instalments printed under a series label)
        for sid in sorted(set(self.series) - vetoed):
            for rule in self.series[sid].members:
                if key and key == rule.value and rule.applies(art):
                    self._assign(art, sid, "member", tp.base, tp.part)
                    return
        # 5. series label printed above the heading (from the layout scan)
        label_keys = {norm_key(t) for t in labels}
        for sid in sorted(set(self.series) - vetoed):
            for rule in self.series[sid].layouts:
                if rule.value in label_keys and rule.applies(art):
                    self._assign(art, sid, "layout", tp.base, tp.part)
                    return
        # 6. series column set by the indexer, if configured
        dbk = norm_key(art.db_series)
        if dbk:
            for sid in sorted(set(self.series) - vetoed):
                if dbk in self.series[sid].db_series_keys:
                    self._assign(art, sid, "db_series", tp.base, tp.part)
                    return

    def _assign(self, art: Article, sid: str, how: str, title: str | None, part):
        ser = self.series[sid]
        art.series_id = sid
        art.match = how
        art.part = part
        title = unwrap_parens(title) if title else title
        if (
            not title
            or norm_key(title) == norm_key(ser.name)
            or norm_key(title) in ser.alias_keys
            or repeats_series_name(title, ser)
            or role_word_only(title)  # "సాయిమాట - సమర్పణ" -> "సమర్పణ"
        ):
            art.entry_title = None
        else:
            art.entry_title = title
        ser.articles.append(art)


def repeats_series_name(title: str, ser: Series) -> bool:
    """True if an entry title only repeats the series name with other spacing,
    dots or filler ("భగవాన్ ... దివ్య ...సోపానాలు" in దివ్యవైభవ సోపానాలు): every
    word of it is part of the series name or one alias, and together the words
    cover at least half of that name."""
    filler = {norm_key(w) for w in _TITLE_FILLER}
    words = [norm_key(w) for w in re.split(r"[\s.…\-–—:,;|()]+", clean_text(title))]
    words = [w for w in words if w and w not in filler]
    if not words:
        return True
    joined = "".join(words)
    for nk in [norm_key(ser.name)] + list(ser.alias_keys):
        if nk and all(w in nk for w in words) and 2 * len(joined) >= len(nk):
            return True
    return False


def find_groups(
    matcher: SeriesMatcher, unmatched: list[Article], all_editions: list[Edition]
) -> list[Group]:
    """Group unmatched titles that recur in several editions. Nothing is
    assigned here: whether a group is auto-included is decided later by
    ``finalise_groups``, after the privacy checks."""
    st = matcher.settings
    pmin = int(st.get("proposal_min_editions", 2))
    amin = int(st.get("auto_include_min_editions", 4))
    spread_max = int(st.get("seasonal_max_month_spread", 1))
    max_gap = int(st.get("auto_include_max_gap_editions", 6))
    position = {e.id: i for i, e in enumerate(sorted(all_editions, key=lambda e: e.order))}
    by_key: dict[str, list[Article]] = defaultdict(list)
    for a in unmatched:
        if looks_like_mojibake(a.tp.text):
            continue  # undecoded legacy-font title: never name a series after it
        k = loose_key(a.tp.key)
        if len(k) >= 3 and re.search(r"[^\W\d_]", k):
            by_key[k].append(a)
    groups = []
    for k in sorted(by_key):
        arts = sorted(by_key[k], key=lambda a: a.order)
        eds = sorted({a.edition for a in arts}, key=lambda e: e.order)
        if len(eds) < pmin:
            continue
        g = Group(
            key=k,
            id="auto-" + short_hash(k),
            name=mostly(Counter(a.tp.base for a in arts)),
            arts=arts,
            eds=eds,
            variants=Counter(a.tp.text for a in arts),
        )
        months = [e.month for e in eds]
        seasonal = (
            len(eds) >= 2
            and None not in months
            and None not in (eds[0].year, eds[-1].year)
            and _circular_spread(months) <= spread_max
            and (eds[-1].year * 12 + eds[-1].month) - (eds[0].year * 12 + eds[0].month) >= 10
        )
        run = longest_run([position[e.id] for e in eds], max_gap)
        if k in matcher.never_series:
            g.status, g.reason = "blocked", "listed in settings.never_series"
        elif seasonal:
            g.status, g.reason = "seasonal", "same time of year across years (festival or reprint?); not auto-included"
        elif len(eds) >= amin and run >= amin:
            g.status, g.reason = "eligible", f"in {len(eds)} editions, {run} of them close together"
        elif len(eds) >= amin:
            g.status, g.reason = (
                "scattered",
                f"in {len(eds)} editions but never {amin} with at most {max_gap} archived editions "
                "between them (the same title reused?); not auto-included",
            )
        else:
            g.status, g.reason = "proposed", f"in {len(eds)} editions (auto-include needs {amin})"
        groups.append(g)
    return groups


def group_privacy(g: Group, matcher: SeriesMatcher, child_res, redact_keys) -> list[str]:
    """Reasons why a recurring title must not become a public series name."""
    why = []
    texts = [g.name] + sorted(g.variants)
    if any(a.protected for a in g.arts):
        why.append("an instalment is a protected (children's / readers') piece")
    if any(rx.search(t) for t in texts for rx in matcher.protected_title_res):
        why.append("title looks like a children's / readers' section")
    if any(child_markers_in_text(t, child_res) for t in texts):
        why.append("title has a class / age / child marker")
    keys = {g.key} | {norm_key(t) for t in texts}
    if any(rk in tk for rk in redact_keys for tk in keys):
        why.append("title contains the name of an unpublished author")
    return why


def finalise_groups(groups: list[Group], matcher: SeriesMatcher, child_res, redact_keys) -> None:
    kind = matcher.settings.get("auto_include_kind", "column")
    for g in groups:
        if g.status != "eligible":
            continue
        why = group_privacy(g, matcher, child_res, redact_keys)
        if why:
            g.status, g.reason = "blocked-privacy", "; ".join(why)
            continue
        g.status = "auto-included"
        ser = Series(
            id=g.id, name=g.name, kind=kind, source="auto",
            alias_keys=sorted({a.tp.key for a in g.arts}),
        )
        matcher.series[g.id] = ser
        for a in g.arts:
            matcher._assign(a, g.id, "auto", None, a.tp.part)


def longest_run(positions: list[int], max_gap: int) -> int:
    """Most appearances in a row where each comes back within ``max_gap``
    archived editions of the previous one (a real series returns soon; a
    reused title does not). Positions count the editions in the archive, so
    months missing from the archive do not break a run."""
    best = cur = 0
    prev = None
    for p in sorted(set(positions)):
        cur = cur + 1 if prev is not None and p - prev <= max_gap else 1
        best = max(best, cur)
        prev = p
    return best


def loose_key(key: str) -> str:
    """Grouping key for auto-discovery: also ignores common spelling variants
    (final long/short vowel: గారడి = గారడీ; థ/ధ: గాథలు = గాధలు)."""
    key = key.replace("ధ", "థ")
    return re.sub(r"[ీ]$", "ి", re.sub(r"[ూ]$", "ు", key))


def _circular_spread(months: list[int]) -> int:
    """Smallest arc (in months) covering all months on a 12-month circle."""
    ms = sorted(set(m % 12 for m in months))
    if len(ms) <= 1:
        return 0
    gaps = [(ms[(i + 1) % len(ms)] - ms[i]) % 12 for i in range(len(ms))]
    return 12 - max(gaps)


# ---------------------------------------------------------------------------
# Authors
# ---------------------------------------------------------------------------


class AuthorResolver:
    def __init__(self, cfg: dict, known_titles: set[str]):
        st = cfg.get("settings", {})
        self.settings = st
        self.name_fixes = compile_fixes(st.get("name_fixes"))
        self.initial_variants = st.get("initial_variants") or {}
        self.place_variants = st.get("place_variants") or {}
        self.known_titles = known_titles
        self.child_res = [re.compile(p, re.I) for p in CHILD_PATTERNS]
        self.configured: dict[str, dict] = {}
        self.alias: list[tuple[str, str, str]] = []  # (name key, place key or "", id)
        for a in cfg.get("authors") or []:
            aid = a["id"]
            if aid in self.configured:
                raise SystemExit(f"authors.json: duplicate id {aid}")
            self.configured[aid] = a
            names = [{"name": a["name"]}] + [
                x if isinstance(x, dict) else {"name": x} for x in a.get("aliases") or []
            ]
            for n in names:
                k = self.parse(n["name"], check_titles=False).key
                pk = norm_key(self._place(n.get("place", "")))
                if k:
                    self.alias.append((k, pk, aid))
        self.alias.sort(key=lambda t: (t[0], 0 if t[1] else 1, t[1], t[2]))

    def _place(self, p: str) -> str:
        for a, b in self.place_variants.items():
            if norm_key(p) == norm_key(a):
                return b
        return p

    def parse(self, raw: str, check_titles: bool = True) -> AuthorMention:
        return parse_author(
            raw,
            name_fixes=self.name_fixes,
            initial_variants=self.initial_variants,
            place_variants=self.place_variants,
            known_titles=self.known_titles if check_titles else None,
            child_patterns=self.child_res,
        )

    def resolve(self, m: AuthorMention) -> str:
        pk = norm_key(m.place)
        for k, apk, aid in self.alias:
            if k == m.key and (not apk or apk == pk):
                return aid
        return "a-" + short_hash(m.key)


def mine_bylines(body: str, head: int, tail: int) -> list[str]:
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    zone = lines[:head] + (lines[-tail:] if len(lines) > head else [])
    out = []
    for ln in zone:
        if _BYLINE_LINE.match(ln) and ln not in out:
            out.append(ln)
    return out


def text_words(s: str) -> list[str]:
    """Words of a text as comparison keys (see _WORD), in order."""
    return _WORD.findall(clean_text(s).lower())


def child_context_words(body: str, window: int, title: str = "") -> frozenset:
    """Words close to a mention of a child: up to ``window`` words before and
    after "మా అబ్బాయి", "మనవరాలు", "4వ గ్రూపులో", "7వ తరగతి", "10 సం॥", "చి॥" …,
    where a child's name stands ("మా అబ్బాయి <surname> <name> … 4వ గ్రూపులో").
    Lines run on into the next one. Heading lines (half or more of their
    words are title words, also when printed again or over two lines) do not
    count: every title word stands there."""
    tw = set(text_words(title))
    text = ""
    words: list[tuple[int, int, str, bool]] = []  # start, end, word, on a heading line
    for ln in clean_lines(body):
        base = len(text)
        lw = [(base + m.start(), base + m.end(), m.group(0).lower()) for m in _WORD.finditer(ln)]
        sk = bool(lw) and 2 * sum(w in tw for _, _, w in lw) >= len(lw)
        words += [(s, e, w, sk) for s, e, w in lw]
        text += ln + " "
    spans = sorted([m.span() for m in _CHILD_CONTEXT.finditer(text)] + child_marker_spans(text))
    starts = [w[0] for w in words]
    ends = [w[1] for w in words]
    out: set[str] = set()
    for s, e in spans:
        first = bisect.bisect_right(ends, s)  # first word that ends after s
        last = bisect.bisect_left(starts, e) - 1  # last word that starts before e
        for _, _, w, sk in words[max(0, first - window): max(first, last) + window + 1]:
            if not sk and len(w) >= 3:
                out.add(w)
    return frozenset(out)


def child_byline_line(ln: str, prev: str = "") -> bool:
    """A line (clean_text-ed) that reads as a child's byline, wherever it
    stands: a class, age or pupil part of its own next to a name ("- <name>,
    8వ తరగతి", "<name>, ఏడవ తరగతి, <school>", "<name> (10 ఏళ్ళు)", "<name>
    బాలవికాస్ విద్యార్థిని, <town>."), on a short line (at most 75
    characters) of short parts (at most 6 words each). A pupil part without
    a class or group number comes after the name: first on the line it
    counts only when the line before is short and ends in a comma ("<name>,"
    / "బాలవికాస్ విద్యార్థి, <town>"); "<name> విద్యార్థిని" counts first on
    a line of at most 60 characters, or with a group number. Prose that
    mentions a class, an age or a pupil ("పదవ తరగతిలో …", "12 సం॥లు
    తపస్సు", a subscription "1 సం॥ రూ.240", "ఒక బీద విద్యార్థిని, …",
    "ఒకప్పటి / బాలవికాస్ విద్యార్థి, ప్రస్తుతం …") is not."""
    if len(ln) > 75:
        return False
    parts = [p.strip(" .-–—:;!?'\"‘’“”") for p in _LINE_PARTS.split(ln)]
    parts = [p for p in parts if p]
    if len(parts) < 2 or any(len(p.split()) > 6 for p in parts):
        return False
    name_before = prev.endswith(",") and len(prev) <= 45
    for i, p in enumerate(parts):
        m = _NAMED_PUPIL.match(p)
        if (
            m and not set(m.group("n").split()) & _NOT_NAME_WORDS
            and ((i == 0 and len(ln) <= 60) or re.search(r"\d", p))
        ):
            return True
        if (
            _CHILD_PART.fullmatch(p)
            and (i > 0 or name_before or re.search(_CLASS, p, re.I) or re.search(r"\d", p))
            and any(_LETTER.search(q) and not _CHILD_PART.fullmatch(q) for j, q in enumerate(parts) if j != i)
        ):
            return True
    return False


# An adult marker opening a byline line wins over a child marker on it:
# a title of address before the name (not "శ్రీ సత్యసాయి ..." or a name that
# begins with "శ్రీ"), "గారు" after it, or an adult role among its parts.
_ADULT_OPEN = re.compile(
    r"^[\s\-–—(\[]*(?:(?:సేకరణ|సమర్పణ|రచన|కూర్పు)\s*[:ః\-–]{1,2}\s*)?"
    r"(?:శ్రీమతి|శ్రీ|డా\s*॥|డా\.|డాక్టర్|ప్రొఫెసర్|Sri|Shri|Smt|Dr|Mrs|Mr|Prof)(?![\u0c00-\u0c7fA-Za-z])\.?\s*"
    r"(?!సత్య|సాయి)",
    re.I,
)
_ADULT_ROLE_PART = re.compile(
    r"^(?:బాలవికాస్\s*)?(?:గురువు|గురువులు|గురుమాత|కన్వీనర్|కన్వీనరు|కోఆర్డినేటర్|కో-ఆర్డినేటర్|సంపాదకులు|ఉపాధ్యాయ\S*"
    r"|ప్రధానోపాధ్యాయ\S*|టీచర్|పేరెంట్\S*|parents?|పూర్వ\s*విద్యార్[థధ]ి\S*|guru|convenor|convener|teacher)"
    r"(?![\u0c00-\u0c7fA-Za-z])",
    re.I,
)


def adult_line(ln: str) -> bool:
    """Does an adult marker open this byline-like line (see _ADULT_OPEN)?"""
    if _ADULT_OPEN.match(ln):
        return True
    parts = [p.strip(" .-–—:;()[]") for p in re.split(r"[,;(]", ln.strip().lstrip("-–—([ "))]
    if parts and re.search(r"గార(?:ు|ి)(?![\u0c00-\u0c7f])", parts[0]):
        return True
    return any(_ADULT_ROLE_PART.match(p) for p in parts[1:4] if p)


def body_child_signals(body: str) -> tuple[bool, bool, bool]:
    """(child byline in the byline zone, child byline elsewhere in the text,
    child honorific before a name anywhere). The byline zone is the first 10
    and the last 8 lines: there a short line with a class / age / pupil
    mention (_BODY_CHILD) or a child_byline_line means the piece is a
    child's. Elsewhere it may be one piece among several on a merged page,
    and "చి॥ <name>" in running text is an adult writing about a child: see
    TEXT_ONLY_REASONS."""
    lines = clean_lines(body)
    n = len(lines)
    zone_hit = mid_hit = named_hit = False
    for i, ln in enumerate(lines):
        in_zone = i < 10 or i >= n - 8
        if in_zone and len(ln) <= 45 and any(rx.search(ln) for rx in _BODY_CHILD) and not adult_line(ln):
            zone_hit = True
        elif child_byline_line(ln, lines[i - 1] if i else "") and not adult_line(ln):
            if in_zone:
                zone_hit = True
            else:
                mid_hit = True
        if not named_hit and _CHILD_NAMED.search(ln):
            named_hit = True
    return zone_hit, mid_hit, named_hit


def parent_byline(a: Article, cat_raw: list[str]) -> bool:
    """The piece is signed by a parent ("<name>, పేరెంట్, <town>"): in a
    byline of the index or in a short line at the top or the end."""

    def signed(s: str) -> bool:
        parts = [p.strip(" .-–—:;()") for p in clean_text(s).split(",")]
        return len(parts) >= 2 and any(_PARENT_ROLE.match(p) for p in parts[1:])

    lines = [ln.strip() for ln in a.body.splitlines() if ln.strip()]
    zone = [ln for ln in lines[:10] + lines[-8:] if len(ln) <= 70]
    return any(signed(s or "") for s in a.authors + cat_raw + zone)


def protected_text_bylines(lines: list[str]) -> list[str]:
    """Byline-shaped strings anywhere in the text of a protected piece: a
    dash byline ("- <name>, <town>."), a role byline at the end of a line
    ("సమర్పణః <name>"), a prize or winners line ("మొదటి బహుమతి “<title>”
    <name>, <town>", "1. <name>, <town>") and a short "<name>, <town>" line.
    The parser rejects what is not a name; what is left never credits
    anyone, it only keeps the person from being named."""
    out: list[str] = []
    for raw in lines:
        ln = clean_text(raw)
        if not ln:
            continue
        cands = []
        for rx in (_TEXT_DASH_BYLINE, _TEXT_ROLE_BYLINE, _TEXT_PRIZE_LINE):
            m = rx.search(ln)
            if m:
                cands.append(m.group("b"))
        items = _TEXT_LIST_ITEM.split(ln) if len(ln) <= 160 else []
        if len(items) > 2:  # "1. <name>, 2. <name>, 3. …" on one line
            cands += [it.strip(" ,;") for it in items[1:]]
        else:
            for rx in (_TEXT_NUMBERED, _TEXT_COMMA_LINE):
                m = rx.match(ln)
                if m:
                    cands.append(m.group("b"))
        m = _TEXT_INITIALS_LINE.match(ln)
        if m:
            cands.append(f"{m.group('n')}, {m.group('p')}")
        for c in cands:
            c = _TRAILING_NOTE.sub("", _QUOTED.sub(" ", c)).strip(" .-–—:")
            if c and c not in out:
                out.append(c)
    return out


def collect_mentions(
    arts: list[Article],
    resolver: AuthorResolver,
    cat_authors: dict,
    stats: Counter,
) -> list[tuple[Article, AuthorMention, str]]:
    bm = resolver.settings.get("byline_mining") or {}
    mining = bm.get("enabled", True)
    head, tail = int(bm.get("head_lines", 14)), int(bm.get("tail_lines", 8))
    max_bylines = int(resolver.settings.get("max_bylines_per_article", DEFAULT_MAX_BYLINES))
    rejected: list[tuple[Article, AuthorMention, str]] = []
    for a in arts:
        raw: list[tuple[str, str]] = []
        src_by_name = {s.get("name"): s.get("source", "") for s in a.author_sources}
        for s in a.authors:
            raw.append((s, src_by_name.get(s) or "authors_json"))
        for s, src in cat_authors.get((a.edition.id, a.id), []):
            raw.append((s, "catalog_" + src))
        if mining:
            for s in mine_bylines(a.body, head, tail):
                raw.append((s, "body_byline"))
        merged: dict[str, AuthorMention] = {}
        msrc: dict[str, set] = defaultdict(set)
        for s, src in raw:
            m = resolver.parse(s)
            stats["mentions_raw"] += 1
            if m.junk:
                rejected.append((a, m, src))
                continue
            prev = merged.get(m.key)
            if prev is None:
                merged[m.key] = m
            else:
                prev.role = prev.role or m.role
                prev.place = prev.place or m.place
                prev.adult_markers = sorted(set(prev.adult_markers) | set(m.adult_markers))
                prev.child_markers = sorted(set(prev.child_markers) | set(m.child_markers))
                prev.parenthesised = prev.parenthesised and m.parenthesised
                prev.weak = prev.weak and m.weak
                prev.org = prev.org or m.org
                if len(m.name) > len(prev.name):
                    prev.name = m.name
            msrc[m.key].add(src)
        if max_bylines and len(merged) > max_bylines:
            # Several pieces under one contents line: crediting all of them
            # with it would be wrong, so nobody is. Child markers still
            # protect the piece, and the names are still withheld in titles.
            a.crowded = len(merged)
            a.crowded_keys = sorted(k for k, m in merged.items() if not m.weak)
            if any(m.child_markers for m in merged.values()):
                protect(a, "byline has a class/age/child marker")
            stats["articles_with_too_many_bylines"] += 1
            stats["bylines_on_those_articles"] += len(merged)
            continue
        for k in sorted(merged):
            a.mentions.append(merged[k])
            a.mention_sources.append(",".join(sorted(msrc[k])))
            if "body_byline" in msrc[k] and len(msrc[k]) == 1:
                stats["mentions_from_body_bylines_only"] += 1
    return rejected


def page_groups(arts: list[Article]) -> list[list[Article]]:
    """Articles grouped by (edition, start page), in a stable order."""
    groups: dict[tuple, list[Article]] = defaultdict(list)
    for a in arts:
        if a.start_page is not None:
            groups[(a.edition.id, a.start_page)].append(a)
    return [groups[k] for k in sorted(groups)]


def heading_positions(g: list[Article]) -> tuple[list[str], list[str], dict | None]:
    """Lines of the shared page text and, for each article in the group, the
    line where its heading starts. None if a heading cannot be placed."""
    body = max((a.body for a in g), key=len)
    lines = body.splitlines()
    line_keys = [norm_key(ln) for ln in lines]
    pos: dict[int, int] = {}
    for gi, a in enumerate(g):
        tks = {a.tp.key, norm_key(a.tp.text)}
        for i, lk in enumerate(line_keys):
            if any(len(tk) >= 3 and lk.startswith(tk) for tk in tks):
                pos[gi] = i
                break
    if len(pos) < len(g) or len(set(pos.values())) < len(g):
        return lines, line_keys, None
    return lines, line_keys, pos


def resolve_shared_pages(arts: list[Article], stats: Counter) -> None:
    """Articles that start on the same page share the page text, so a byline
    found there may be attached to the wrong one (or to all of them). Give
    each byline to the article whose heading is the last one above it — only
    when every heading in the group can be located; otherwise leave it as is."""
    for g in page_groups(arts):
        if len(g) < 2:
            continue
        found: dict[str, tuple[AuthorMention, str]] = {}
        for a in g:
            for m, src in zip(a.mentions, a.mention_sources):
                found.setdefault(m.key, (m, src))
        if not found:
            continue
        _, line_keys, pos = heading_positions(g)
        if pos is None:
            stats["shared_page_bylines_ambiguous"] += len(found)
            continue
        for k in sorted(found):
            hits = [i for i, lk in enumerate(line_keys) if k in lk]
            above = [(p, gi) for gi, p in pos.items() if hits and p <= hits[0]]
            if not above:
                stats["shared_page_bylines_ambiguous"] += 1
                continue
            owner = max(above)[1]
            changed = False
            for gi, a in enumerate(g):
                has = any(m.key == k for m in a.mentions)
                if gi == owner and not has:
                    m, src = found[k]
                    a.mentions.append(m)
                    a.mention_sources.append(src)
                    changed = True
                elif gi != owner and has:
                    keep = [(m, src) for m, src in zip(a.mentions, a.mention_sources) if m.key != k]
                    a.mentions = [m for m, _ in keep]
                    a.mention_sources = [src for _, src in keep]
                    changed = True
            stats["shared_page_bylines_moved" if changed else "shared_page_bylines_confirmed"] += 1


def protect(a: Article, why: str) -> None:
    """Mark a children's piece (names shown: only those are protected); an
    adult's piece that names a child (TEXT_ONLY_REASONS) is only noted."""
    if why not in TEXT_ONLY_REASONS:
        a.protected = True
    if why not in a.protected_why:
        a.protected_why.append(why)


def collect_protected_text(
    arts: list[Article], resolver: AuthorResolver, skip_ids: set[str], stats: Counter
) -> dict[str, list[tuple[Article, AuthorMention]]]:
    """Author id -> bylines found in the text of protected pieces (see
    protected_text_bylines). Nobody is credited from them."""
    found: dict[str, list[tuple[Article, AuthorMention]]] = defaultdict(list)
    # Credited bylines of the other pieces, per edition: a page can hold the
    # end of one article and the start of the next (and the contents page
    # may end an article a page early), so a byline in the text of a
    # protected piece that a piece on the same or the next page credits to
    # the same person is that piece's own.
    credited: dict[str, list[tuple[Article, set]]] = defaultdict(list)
    for a in arts:
        if not a.protected and a.mentions:
            credited[a.edition.id].append((a, {resolver.resolve(m) for m in a.mentions}))

    def neighbours_own(a: Article, aid: str) -> bool:
        lo, hi = a.start_page, a.end_page or a.start_page
        if lo is None:
            return False
        return any(
            aid in ids and n.start_page is not None
            and n.start_page <= hi + 1 and lo <= (n.end_page or n.start_page) + 1
            for n, ids in credited[a.edition.id]
        )

    for a in (x for x in arts if x.protected):
        # the whole text, also on a page shared with other pieces: headings
        # do not split it reliably (columns run side by side)
        for s in protected_text_bylines(a.body.splitlines()):
            m = resolver.parse(s)
            if m.junk:
                continue
            aid = resolver.resolve(m)
            if aid in skip_ids or any(x is a for x, _ in found.get(aid, [])):
                continue
            # A piece protected only because its text names a child is an
            # adult's (or one of several on a merged page): only the bylines
            # with a child marker in it are kept, not its own byline printed
            # again or the other adults' on the page.
            if not a.child_piece and not m.child_markers:
                stats["protected_text_bylines_adult_piece"] += 1
                continue
            if neighbours_own(a, aid):
                stats["protected_text_bylines_of_neighbours"] += 1
                continue
            found[aid].append((a, m))
            stats["protected_text_bylines"] += 1
    return dict(found)


def mark_competition_entries(
    arts: list[Article], rxs: list[re.Pattern], head_lines: int, stats: Counter
) -> None:
    """Story-competition entries ("కథల పోటీ - 2లో ప్రథమ బహుమతి పొందిన కథ") are
    readers' pieces like the కథల పోటీ section itself, so they are protected.
    On a page shared by several articles the label belongs to a story, so
    articles already placed in a configured column (వాక్యవిభూతి, పద్యసూక్తి …)
    are skipped when there is another candidate. Among the candidates it goes
    to the one whose heading is just above it (or just below, for labels
    printed over the heading); if that cannot be told, all candidates are
    protected."""
    if not rxs:
        return
    why = "story-competition entry"
    near = 8
    for g in page_groups(arts):
        lines, _, pos = heading_positions(g)
        hits = [
            i
            for i, ln in enumerate(lines)
            if any(rx.search(ln + " " + (lines[i + 1] if i + 1 < len(lines) else "")) for rx in rxs)
        ]
        if not hits:
            continue
        owners: set[int] = set()
        if len(g) == 1:
            top = sorted(i for i, ln in enumerate(lines) if ln.strip())[:head_lines]
            if set(hits) & set(top):
                owners.add(0)
        else:
            cand = [gi for gi, a in enumerate(g) if a.series_id is None] or list(range(len(g)))
            if pos is not None:
                for h in hits:
                    above = [(pos[gi], gi) for gi in cand if pos[gi] <= h]
                    below = [(pos[gi], gi) for gi in cand if h < pos[gi] <= h + near]
                    if above:
                        owners.add(max(above)[1])
                    if below:
                        owners.add(min(below)[1])
            if not owners:
                owners = set(cand)
        for gi in sorted(owners):
            if why not in g[gi].protected_why:
                stats["competition_entries_protected"] += 1
            protect(g[gi], why)


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def load_author_config(config_dir: str, use_local: bool = True) -> dict:
    """authors.json plus, if present and wanted, the git-ignored
    authors.local.json: private merges and notes. Names are shown by
    default; a local entry marked "hidden" is kept out (its ids must also be
    in hidden_ids in authors.json, see build_all), and a "review" entry only
    merges spellings."""
    cfg = load_json(os.path.join(config_dir, "authors.json"))
    for gone in ("hold_ids", "cleared_ids"):
        if gone in cfg:
            raise SystemExit(
                f"authors.json: {gone} is gone: names are shown by default (see README 'Who is named'); "
                "list the people the editor hides in hidden_ids instead"
            )
    hidden = cfg.get("hidden_ids") or []
    if not isinstance(hidden, list) or not all(isinstance(x, str) and x for x in hidden):
        raise SystemExit("authors.json: hidden_ids must be a list of author ids")
    path = os.path.join(config_dir, LOCAL_AUTHORS)
    if not use_local or not os.path.exists(path):
        return cfg
    local = load_json(path)
    ids = {a["id"] for a in cfg.get("authors") or []}
    merged = list(cfg.get("authors") or [])
    for a in local.get("authors") or []:
        if a.get("id") in ids:
            raise SystemExit(f"{LOCAL_AUTHORS}: id {a.get('id')!r} is already in authors.json")
        vis = a.get("visibility") or "review"
        if vis not in ("review", "hidden"):
            raise SystemExit(
                f"{LOCAL_AUTHORS}: {a.get('id')!r} has visibility {vis!r}; local entries are "
                "never published (use review or hidden; to publish, move the entry to authors.json)"
            )
        merged.append({**a, "visibility": vis, "local": True})
        ids.add(a.get("id"))
    return {**cfg, "authors": merged}


PUBLIC_STATUSES = ("public", "public_named")


@dataclass
class Build:
    """One pass over the index with one author config."""

    files: dict[str, str]
    # (edition id, article id, name key) -> id of the named author it credits
    named_mentions: dict[tuple, str]
    resolver: AuthorResolver
    hidden_ids: frozenset
    warnings: list[str]
    # (article ref, title) of every public title, for the authors.local.json
    # check in build_all
    titles: set = field(default_factory=set)
    # in memory only, for tests and checks: never written anywhere
    authors: dict = field(default_factory=dict)
    arts: list = field(default_factory=list)
    withheld: list = field(default_factory=list)  # (article, reason)
    in_text: dict = field(default_factory=dict)  # see collect_protected_text


class HoldDrift(Exception):
    """authors.local.json and the committed config disagree (see build_all)."""

    def __init__(self, errors: list[str], files: dict[str, str]):
        super().__init__("\n".join(errors))
        self.errors = errors
        self.files = files


def build_once(args, use_local: bool) -> Build:
    cfg_series = load_json(os.path.join(args.config_dir, "series.json"))
    cfg_authors = load_author_config(args.config_dir, use_local)
    con = open_db(args.db)
    editions = load_editions(con)
    arts_all = load_articles(con, editions)
    aids = export_article_ids(con)
    for a in arts_all:
        a.aid = aids.get((a.edition.id, a.id))
    labels, cat_authors = load_catalog_entries(con)
    con.close()
    site = load_site_issues(args.site_issues)
    stats: Counter = Counter()

    # --- series: configured first; recurring unconfigured titles are only
    #     grouped here and decided after the privacy checks below ---
    matcher = SeriesMatcher(cfg_series)
    arts, skipped = [], Counter()
    for a in arts_all:
        if matcher.skip(a):
            pre = next((p for p in matcher.skip_prefixes if a.id.startswith(p)), "by title")
            skipped[pre] += 1
        else:
            arts.append(a)
    for a in arts:
        a.tp = matcher.title(a.title)
        matcher.match(a, labels.get((a.edition.id, a.id), []))
    groups = find_groups(matcher, [a for a in arts if a.series_id is None], list(editions.values()))

    # A configured series is published once it has instalments in at least
    # series_min_editions editions (a one-off match is not a series yet).
    series_min_eds = int(matcher.settings.get("series_min_editions", 2))

    def n_editions(ser: Series) -> int:
        return len({a.edition.id for a in ser.articles})

    waiting = sorted(
        sid for sid, ser in matcher.series.items()
        if ser.source == "config" and ser.articles and n_editions(ser) < series_min_eds
    )

    # --- protection (children's / readers' material) ---
    ctx_window = int(matcher.settings.get("child_context_window", 5))
    for a in arts:
        ser = matcher.series.get(a.series_id) if a.series_id else None
        if ser and ser.audience in matcher.protected_audiences:
            protect(a, f"section: {ser.name}")
        if any(rx.search(a.tp.text) for rx in matcher.protected_title_res):
            protect(a, "title looks like a children's/readers' piece")
        zone_hit, mid_hit, named_hit = body_child_signals(a.body)
        if zone_hit:
            protect(a, "class/age in a byline-like line")
        if parent_byline(a, [s for s, _ in cat_authors.get((a.edition.id, a.id), [])]):
            protect(a, WHY_PARENT)
        if mid_hit:
            protect(a, WHY_CHILD_BYLINE_IN_TEXT)
        if named_hit:
            protect(a, WHY_CHILD_NAMED)
    head_lines = int(matcher.settings.get("competition_label_head_lines", 14))
    mark_competition_entries(arts, matcher.competition_res, head_lines, stats)
    # How many articles each word occurs in (title or text): a word in few
    # articles may be a name, a common word is not.
    word_df: Counter = Counter()
    for a in arts:
        word_df.update(set(text_words(a.title)) | set(text_words(a.body)))
    ctx_max_df = int(matcher.settings.get("child_context_max_articles", 5))

    # --- authors ---
    known_titles = {a.tp.key for a in arts if a.tp.key}
    for ser in matcher.series.values():
        known_titles.update(ser.alias_keys)
        known_titles.add(norm_key(ser.name))
    resolver = AuthorResolver(cfg_authors, known_titles)
    rejected = collect_mentions(arts, resolver, cat_authors, stats)
    resolve_shared_pages(arts, stats)
    for a in arts:
        if any(m.child_markers for m in a.mentions):
            protect(a, "byline has a class/age/child marker")
    # A recurring title that is about to become a series: if one instalment is
    # protected, treat them all as protected (same section, other months).
    # (Only naming a child in the text is passed on as that.)
    for g in groups:
        if g.status == "eligible" and any(a.protected for a in g.arts):
            why = (
                "recurring title also used for a protected piece"
                if any(a.child_piece for a in g.arts) else WHY_RECURRING_NAMES_CHILD
            )
            for a in g.arts:
                if not a.protected:
                    protect(a, why)

    authors: dict[str, Author] = {}
    special = {
        aid: c for aid, c in resolver.configured.items() if c.get("entries") == "attributed_series_only"
    }
    baba_series = {sid for sid, s in matcher.series.items() if s.attribution == "baba"}
    # Protection is final now: bylines in the text of protected pieces
    # (winners lists, "- <name>, <town>" under a letter) keep people out.
    in_text = collect_protected_text(arts, resolver, set(special), stats)
    for a in arts:
        for m in a.mentions:
            aid = resolver.resolve(m)
            if aid in special and a.series_id not in baba_series:
                stats["baba_filler_mentions_ignored"] += 1
                continue
            au = authors.setdefault(aid, Author(id=aid, key=m.key, cfg=resolver.configured.get(aid)))
            au.mentions.append((a, m))
            if aid not in a.credits:
                a.credits.append(aid)
        if a.series_id in baba_series:
            for aid in sorted(special):
                if not any(resolver.resolve(m) == aid for m in a.mentions):
                    m = AuthorMention(raw="(series attribution)", name=special[aid]["name"], key=aid)
                    au = authors.setdefault(aid, Author(id=aid, key=aid, cfg=special[aid]))
                    au.mentions.append((a, m))
                if aid not in a.credits:
                    a.credits.append(aid)

    st_a = cfg_authors.get("settings", {})
    rules = PublishRules(
        hidden_ids=frozenset(cfg_authors.get("hidden_ids") or []),
        near_ratio=float(st_a.get("near_name_ratio", 0.8)),
        near_min_words=int(st_a.get("near_protected_min_words", 2)),
    )
    for aid, found in in_text.items():
        if aid in authors:
            authors[aid].in_protected_text = found
    merge_same_names(authors, arts, in_text, stats)
    for au in authors.values():
        classify(au, rules)
    hold_near_names(authors, resolver, rules, in_text)

    public_authors = [au for au in authors.values() if au.status in PUBLIC_STATUSES]
    public_ids = {au.id for au in public_authors}
    warnings = [
        f"authors.json names {au.id!r}, who is not named by this build "
        f"({'; '.join(au.reasons) or au.status}). authors.json is public: move the entry to "
        f"{LOCAL_AUTHORS} unless the editor clears them."
        for au in sorted(authors.values(), key=lambda x: x.id)
        if au.cfg and not au.cfg.get("local") and au.status not in PUBLIC_STATUSES
        and au.status != "hidden"
    ]
    # Name keys that must not show up in any public title or auto series
    # name (single bare words are too common to use): see running_text_names.
    policy = matcher.settings.get("running_text_names", DEFAULT_RUNNING_TEXT_POLICY)
    if policy not in RUNNING_TEXT_POLICIES:
        raise SystemExit(
            f"series.json: settings.running_text_names must be one of {', '.join(RUNNING_TEXT_POLICIES)}"
        )
    redact = {
        m.key
        for au in authors.values()
        if au.id not in public_ids and (policy == "unnamed" or keep_out_of_titles(au, policy))
        for _, m in au.mentions
        if len(m.key) >= 6 and not m.weak
    }
    # the bylines of crowded contents lines (nobody knows whose they are)
    # and every spelling pinned review / hidden in the config
    # (authors.local.json too). Bylines found in the text of protected
    # pieces are not used here: that search also picks up prose.
    redact.update(k for a in arts for k in a.crowded_keys if len(k) >= 6)
    redact.update(k for k in pinned_keys(resolver) if len(k) >= 6)
    redact_keys = sorted(redact)
    title_private = {
        au.id for au in authors.values()
        if au.id not in public_ids and (policy == "unnamed" or keep_out_of_titles(au, policy))
    }

    # --- now decide the recurring titles (privacy first) ---
    finalise_groups(groups, matcher, resolver.child_res, redact_keys)
    published_series = {
        sid for sid, ser in matcher.series.items()
        if ser.articles and not ser.hidden and sid not in waiting
    }

    # Names shown: a piece is credited by name to the authors this build names,
    # except where their byline there is a child's (a child marker without an
    # adult one) or stands in a children's piece without an adult marker;
    # every other bylined piece is an unnamed individual contribution.
    mention_of: dict[tuple[int, str], AuthorMention] = {}
    for au in authors.values():
        for a, m in au.mentions:
            mention_of.setdefault((id(a), au.id), m)

    def credit_ok(a: Article, aid: str) -> bool:
        m = mention_of.get((id(a), aid))
        if m is None:
            return False
        adult = bool(m.adult_markers or m.org)
        return adult or (not m.child_markers and not a.protected)

    named_by: dict[Article, list[str]] = {}
    for a in arts:
        ids = sorted({aid for aid in a.credits if aid in public_ids and credit_ok(a, aid)})
        if ids:
            named_by[a] = ids
    contrib = [a for a in arts if a.bylined and a not in named_by]

    # --- public JSON ---
    redactions = Counter()
    withheld: list[tuple[Article, str]] = []
    withhold_refs = set(matcher.settings.get("withhold_title_refs") or [])
    public_titles: set[tuple[str, str]] = set()

    def title_reason(a: Article, title: str) -> str:
        """Why a title must not be published ("" if it may)."""
        if looks_like_mojibake(title):
            return "undecoded_glyphs"
        if a.protected:
            return "protected"
        if article_ref(a.edition.id, a.id) in withhold_refs:
            return "withheld_by_ref"
        if role_word_only(title) or starts_with_role(title):
            return "byline_or_role_word"
        tk = norm_key(title)
        if any(k in tk for k in redact_keys):
            return "contains_unpublished_name"
        # the piece's own byline in its contents line ("<title> - <name>"),
        # including single-word names, when that author is kept out of titles
        # (a child, or hidden)
        own = [m.key for m in a.mentions if resolver.resolve(m) in title_private]
        if any(len(k) >= 4 and k in tk for k in own + a.crowded_keys):
            return "contains_byline"
        if child_markers_in_text(title, resolver.child_res):
            return "child_marker"
        # a rare word of the title close to a mention of a child: the
        # child's name ("<title> <surname> <name>" over "మా అబ్బాయి <surname>
        # <name> … 4వ గ్రూపులో")
        rare = [w for w in text_words(title) if len(w) >= 3 and word_df[w] <= ctx_max_df]
        if rare:
            if a.child_context is None:
                a.child_context = child_context_words(a.body, ctx_window, a.tp.text)
            if any(c == w or c.startswith(w) for w in rare for c in a.child_context):
                return "child_context"
        return ""

    def safe_title(a: Article, title: str | None) -> str | None:
        if not title:
            return None
        why = title_reason(a, title)
        if why:
            redactions[why] += 1
            withheld.append((a, why))
            return None
        t = unwrap_parens(title)
        public_titles.add((article_ref(a.edition.id, a.id), t))
        return t

    def ed_fields(a: Article) -> dict:
        d = {"edition": a.edition.id, "year": a.edition.year}
        if a.edition.month is not None:
            d["month"] = a.edition.month
        # Opaque reference: the index's article ids are built from the title,
        # so they would leak withheld titles. See README for how to compute it.
        d["ref"] = article_ref(a.edition.id, a.id)
        # The article's public id on the site (GET /api/article/<aid>): see
        # export_article_ids. Positional, not derived from the title.
        if a.aid:
            d["aid"] = a.aid
        if a.start_page is not None:
            d["page"] = a.start_page
        return d

    def credit_fields(a: Article, d: dict) -> None:
        if a in named_by:
            d["authors"] = named_by[a]
        elif a.bylined:
            d["author"] = None
            d["contribution"] = INDIVIDUAL

    def span(arts_: list[Article]) -> dict:
        eds = sorted({x.edition for x in arts_}, key=lambda e: e.order)
        return {"editions": len(eds), "first": eds[0].id, "last": eds[-1].id}

    series_out = []
    for ser in sorted(matcher.series.values(), key=lambda s: (s.source != "config", s.id)):
        if ser.id not in published_series:
            continue
        entries = []
        protected_series = ser.audience in matcher.protected_audiences
        for a in sorted(ser.articles, key=lambda x: x.order):
            e = ed_fields(a)
            if protected_series:
                if a.entry_title:
                    redactions["protected"] += 1
                t = None
            else:
                t = safe_title(a, a.entry_title)
            if t:
                e["title"] = t
            if a.part is not None:
                e["part"] = a.part
            credit_fields(a, e)
            entries.append(e)
        d = {"id": ser.id, "name": ser.name}
        if ser.gloss:
            d["gloss"] = ser.gloss
        d["kind"] = ser.kind
        if ser.audience != "general":
            d["audience"] = ser.audience
        if ser.source != "config":
            d["source"] = ser.source
        d["count"] = len(entries)
        d.update(span(ser.articles))
        d["entries"] = entries
        series_out.append(d)

    def piece_fields(a: Article) -> dict:
        """Entry for an author's or the individual contributions' list."""
        e = ed_fields(a)
        in_series = a.series_id in published_series
        t = safe_title(a, a.entry_title if in_series else a.tp.text)
        if t:
            e["title"] = t
        if in_series:
            e["series"] = a.series_id
        if a.part is not None:
            e["part"] = a.part
        return e

    authors_out = []
    for au in sorted(public_authors, key=lambda x: x.id):
        names = Counter(m.name for _, m in au.mentions if m.raw != "(series attribution)")
        places = Counter(m.place for _, m in au.mentions if m.place)
        cfg = au.cfg or {}
        display = cfg.get("name") or mostly(names)
        place = cfg.get("place") or mostly(places)
        aliases = sorted(n for n in names if n and n != display)
        if not any(a in named_by and au.id in named_by[a] for a, _ in au.mentions):
            continue  # named for no piece (only children's pieces, say)
        entries, roles = [], set()
        seen = set()
        for a, m in sorted(au.mentions, key=lambda am: am[0].order):
            if (a.edition.id, a.id) in seen or au.id not in named_by.get(a, ()):
                continue
            seen.add((a.edition.id, a.id))
            e = piece_fields(a)
            if m.role:
                e["role"] = m.role
                roles.add(m.role)
            entries.append(e)
        d = {"id": au.id, "name": display}
        if cfg.get("gloss"):
            d["gloss"] = cfg["gloss"]
        if place:
            d["place"] = place
        if aliases:
            d["aliases"] = aliases
        if roles:
            d["roles"] = sorted(roles)
        d["count"] = len(entries)
        d.update(span([a for a, _ in au.mentions if au.id in named_by.get(a, ())]))
        d["entries"] = entries
        authors_out.append(d)

    contributions_out = []
    if contrib:
        entries = []
        for a in sorted(contrib, key=lambda x: x.order):
            e = piece_fields(a)
            e["author"] = None
            e["contribution"] = INDIVIDUAL
            entries.append(e)
        d = {"id": INDIVIDUAL, "author": None, "contribution": INDIVIDUAL, "count": len(entries)}
        d.update(span(contrib))
        d["entries"] = entries
        contributions_out.append(d)

    ed_sorted = sorted(editions.values(), key=lambda e: e.order)
    catalogue = {
        "version": SCHEMA_VERSION,
        "source": {
            "editions": len(editions),
            "articles": len(arts),
            "first": ed_sorted[0].id if ed_sorted else None,
            "last": ed_sorted[-1].id if ed_sorted else None,
        },
        "series": series_out,
        "authors": authors_out,
        "contributions": contributions_out,
    }
    cat_text = dump_catalogue(catalogue)

    # --- stats (public: counts and ids only) ---
    status_counts = Counter(au.status for au in authors.values())
    holds = Counter(au.hold for au in authors.values() if au.hold)
    junk_counts = Counter(m.junk for _, m, _ in rejected)
    in_series = sum(1 for a in arts if a.series_id)
    unknown = sorted(e for e in editions if site and e not in site)
    stats_out = {
        "version": SCHEMA_VERSION,
        "editions": len(editions),
        "edition_range": [catalogue["source"]["first"], catalogue["source"]["last"]],
        "articles_considered": len(arts),
        "articles_skipped": dict(sorted(skipped.items())),
        "articles_in_series": in_series,
        "articles_in_series_pct": round(100 * in_series / len(arts), 1) if arts else 0,
        "series_match_types": dict(sorted(Counter(a.match for a in arts if a.series_id).items())),
        "series": {
            "configured_with_entries": sum(1 for s in matcher.series.values() if s.source == "config" and s.articles),
            "configured_without_entries": sorted(s.id for s in matcher.series.values() if s.source == "config" and not s.articles),
            "configured_waiting_for_instalments": waiting,
            "auto_included": sum(1 for s in matcher.series.values() if s.source == "auto"),
            "hidden": sorted(s.id for s in matcher.series.values() if s.hidden),
            "public": len(series_out),
        },
        "recurring_titles": dict(sorted(Counter(g.status for g in groups).items())),
        "articles_protected": sum(1 for a in arts if a.protected),
        "competition_entries_protected": stats["competition_entries_protected"],
        "parent_pieces_protected": sum(
            1 for a in arts if WHY_PARENT in a.protected_why
        ),
        "pieces_naming_a_child_in_text": sum(1 for a in arts if a.protected_why and not a.child_piece),
        "byline_shapes_in_protected_text": {
            "kept": stats["protected_text_bylines"],
            "neighbours_own": stats["protected_text_bylines_of_neighbours"],
            "without_child_marker_in_adult_pieces": stats["protected_text_bylines_adult_piece"],
        },
        "running_text_names": policy,
        "authors": {
            "public_allow_list": status_counts.get("public", 0),
            "public_named": status_counts.get("public_named", 0),
            "review": status_counts.get("review", 0),
            "hidden": status_counts.get("hidden", 0),
            "held_although_otherwise_qualified": dict(sorted(holds.items())),
        },
        "contributions": {
            "articles_with_byline": sum(1 for a in arts if a.bylined),
            "articles_credited_by_name": len(named_by),
            "individual_unnamed": len(contrib),
            "individual_in_protected_pieces": sum(1 for a in contrib if a.protected),
        },
        "author_mentions": {
            "raw": stats["mentions_raw"],
            "rejected_as_not_a_person": len(rejected),
            "rejected_by_reason": dict(sorted(junk_counts.items())),
            "kept": sum(len(a.mentions) for a in arts),
            "from_body_bylines_only": stats["mentions_from_body_bylines_only"],
            "baba_filler_quotes_ignored": stats["baba_filler_mentions_ignored"],
            "shared_page_bylines_moved": stats["shared_page_bylines_moved"],
            "shared_page_bylines_confirmed": stats["shared_page_bylines_confirmed"],
            "shared_page_bylines_unresolved": stats["shared_page_bylines_ambiguous"],
            "articles_with_too_many_bylines": stats["articles_with_too_many_bylines"],
            "bylines_not_credited_on_those": stats["bylines_on_those_articles"],
        },
        "articles_without_author": sum(1 for a in arts if not a.bylined),
        "articles_with_undecoded_titles": sum(1 for a in arts if looks_like_mojibake(a.tp.text)),
        "title_redactions": dict(sorted(redactions.items())),
        "public_json_bytes": len(cat_text.encode("utf-8")),
        "public_json_budget_bytes": PUBLIC_SIZE_BUDGET,
    }
    # Site checks go to the warnings, not to stats.json: the public files
    # must not depend on whether the site repo is checked out next door.
    if unknown:
        warnings.append(
            f"{len(unknown)} edition id(s) are not in the site's issues.json: {', '.join(unknown)}"
        )

    files = {
        "catalogue.json": cat_text,
        "stats.json": json.dumps(stats_out, ensure_ascii=False, indent=2) + "\n",
        "proposals.json": proposals_json(groups, matcher),
        "authors_review.csv": review_csv(authors, rejected, matcher, resolver, args.similar_threshold or st_a.get("similar_threshold", 0.84)),
        "preview.html": preview_html(catalogue, stats_out, site, args, matcher),
    }
    named_mentions = {
        (a.edition.id, a.id, m.key): au.id
        for au in public_authors
        for a, m in au.mentions
        if au.id in named_by.get(a, ())
    }
    return Build(files, named_mentions, resolver, rules.hidden_ids, warnings,
                 titles=public_titles, authors=authors, arts=arts, withheld=withheld,
                 in_text=in_text)


def local_pin_ids(resolver: AuthorResolver, config_dir: str) -> list[str]:
    """Ids that the committed config gives to the names and aliases pinned in
    authors.local.json."""
    path = os.path.join(config_dir, LOCAL_AUTHORS)
    if not os.path.exists(path):
        return []
    out = set()
    for a in load_json(path).get("authors") or []:
        names = [{"name": a.get("name"), "place": a.get("place", "")}] + [
            x if isinstance(x, dict) else {"name": x} for x in a.get("aliases") or []
        ]
        for n in names:
            if not n.get("name"):
                continue
            m = resolver.parse(n["name"], check_titles=False)
            if not m.key or m.junk:
                continue
            m.place = m.place or resolver._place(n.get("place") or "")
            out.add(resolver.resolve(m))
            if m.place:  # the same name seen without a place
                m.place = ""
                out.add(resolver.resolve(m))
    # ids configured in authors.json are decided there (the local file
    # cannot reuse them)
    return sorted(i for i in out if i not in resolver.configured)


def build_all(args) -> tuple[dict[str, str], list[str], list[str]]:
    """(files, warnings, errors). The public files always come from the
    committed config alone; the private ones use authors.local.json too."""
    a = build_once(args, use_local=False)
    local = os.path.join(args.config_dir, LOCAL_AUTHORS)
    if getattr(args, "no_local", False) or not os.path.exists(local):
        return a.files, a.warnings, []
    b = build_once(args, use_local=True)
    files = {k: a.files[k] for k in PUBLIC_FILES}
    files["preview.html"] = a.files["preview.html"]  # previews the public file
    files["proposals.json"] = b.files["proposals.json"]
    files["authors_review.csv"] = b.files["authors_review.csv"]
    warnings = list(a.warnings)
    errors = []
    drift = sorted({aid for k, aid in a.named_mentions.items() if k not in b.named_mentions})
    if drift:
        errors.append(
            f"{LOCAL_AUTHORS} keeps out {len(drift)} author(s) that the committed config names, so a "
            f"fresh clone would name them: {', '.join(drift)}. Add these ids to \"hidden_ids\" "
            f"in authors.json, or change the {LOCAL_AUTHORS} entry if it means someone else. The "
            "public files were not written."
        )
    # Names of adults who are not cleared must not be in any public title
    # either (running_text_names, both settings): the local pass withholds
    # titles that contain one, so the public files must withhold them too.
    title_refs = sorted({ref for ref, t in a.titles - b.titles})
    if title_refs:
        errors.append(
            f"{LOCAL_AUTHORS} withholds {len(title_refs)} title(s) that the committed config "
            f"publishes (they contain a name pinned there): {', '.join(title_refs)}. Add these "
            "article refs to settings.withhold_title_refs in series.json (refs, not titles). "
            "The public files were not written."
        )
    return files, warnings, errors


def build(args) -> dict[str, str]:
    """All output files; raises HoldDrift if authors.local.json would hide
    someone the committed config names, or withhold a title the committed
    config publishes (see build_all)."""
    files, _, errors = build_all(args)
    if errors:
        raise HoldDrift(errors, files)
    return files


def article_ref(edition_id: str, article_id: str) -> str:
    """short_hash of "<edition id>/<article id>", 10 letters."""
    return short_hash(f"{edition_id}/{article_id}", 10)


def proposals_json(groups: list[Group], matcher: SeriesMatcher) -> str:
    """Private editor file: recurring unconfigured titles with their status."""
    st = matcher.settings
    order = {"auto-included": 0, "blocked-privacy": 1, "proposed": 2, "scattered": 3, "seasonal": 4, "blocked": 5}
    items = []
    for g in sorted(groups, key=lambda g: (order.get(g.status, 9), -len(g.eds), g.key)):
        items.append(
            {
                "id": g.id,
                "name": g.name,
                "key": g.key,
                "status": g.status,
                "reason": g.reason,
                "editions": len(g.eds),
                "first": g.eds[0].id,
                "last": g.eds[-1].id,
                "edition_ids": [e.id for e in g.eds],
                "variants": dict(sorted(g.variants.items(), key=lambda kv: (-kv[1], kv[0]))),
            }
        )
    out = {
        "version": SCHEMA_VERSION,
        "private": "Editor file with raw titles (may include names). Git-ignored; do not publish.",
        "settings": {
            "proposal_min_editions": st.get("proposal_min_editions", 2),
            "auto_include_min_editions": st.get("auto_include_min_editions", 4),
            "auto_include_max_gap_editions": st.get("auto_include_max_gap_editions", 6),
        },
        "how_to_promote": (
            "Copy an entry into series.json (keep its id so links stay stable), add aliases, "
            "set kind/gloss/audience. Never promote a blocked-privacy entry without checking it."
        ),
        "proposals": items,
    }
    return json.dumps(out, ensure_ascii=False, indent=2) + "\n"


def safety_reasons(au: Author) -> list[str]:
    """Child-safety checks that apply to everyone, the allow-list included."""
    # An author credited only by series attribution (Baba) has a configured
    # name and is never read from a byline, and is credited only on their own
    # series, so a protected piece there cannot put a child's name under
    # theirs. (2008-04's సాయిమాట tripped the age pattern on "రాముడు 14సం॥ అరణ్య
    # వాసం", Rama's fourteen years in the forest.) The piece itself stays
    # protected.
    if (au.cfg or {}).get("entries") == "attributed_series_only":
        return []
    # Names shown: an adult marker in any byline (శ్రీ / శ్రీమతి / గారు, an
    # adult role, an organisation) wins over the child signals below. A
    # child's byline of theirs is still not credited (credit_ok in the build).
    if any(m.adult_markers or m.org for _, m in au.mentions):
        return []
    reasons = []
    child = sorted({c for _, m in au.mentions for c in m.child_markers})
    if child:
        reasons.append("child marker: " + "; ".join(child))
    # pieces protected only because their text names a child do not count:
    # they are an adult's (TEXT_ONLY_REASONS)
    prot = sorted(
        {f"{why} ({a.edition.id})" for a, _ in au.mentions if a.child_piece for why in a.protected_why[:1]}
    )
    if prot:
        reasons.append("appears in a protected section: " + "; ".join(prot[:6]) + (" …" if len(prot) > 6 else ""))
    text = sorted({f"{a.protected_why[0]} ({a.edition.id})" for a, _ in au.in_protected_text})
    if text:
        reasons.append(
            "byline in the text of a protected piece: " + "; ".join(text[:6]) + (" …" if len(text) > 6 else "")
        )
    return reasons


def keep_out_of_titles(au: Author, policy: str = DEFAULT_RUNNING_TEXT_POLICY) -> bool:
    """Is this person (not named) kept out of titles? children_and_hidden: a
    child or possible child (safety_reasons) or someone hidden in the config.
    children_and_uncleared (decision D) also kept out everyone pinned for
    review, held, or never shown to be an adult."""
    cfg = au.cfg or {}
    if au.status == "hidden" or cfg.get("visibility") == "hidden":
        return True
    if safety_reasons(au):
        return True
    if policy != "children_and_uncleared":
        return False
    if au.hold or cfg.get("visibility") == "review":
        return True
    return not any(m.adult_markers or m.org for _, m in au.mentions)


def pinned_keys(resolver: AuthorResolver) -> set[str]:
    """Name keys of every spelling pinned hidden in the config
    (authors.local.json included when it is loaded), and of the review pins
    in authors.json itself (a local "review" entry only merges spellings)."""
    out = set()
    for cfg in resolver.configured.values():
        if not _holds(cfg):
            continue
        for n in [cfg.get("name")] + [x["name"] if isinstance(x, dict) else x for x in cfg.get("aliases") or []]:
            if n:
                k = resolver.parse(n, check_titles=False).key
                if k:
                    out.add(k)
    return out


def _holds(cfg: dict) -> bool:
    """Does a config entry keep its person out: "hidden" anywhere, or
    "review" in authors.json (a local "review" entry only merges spellings)?"""
    vis = cfg.get("visibility")
    return vis == "hidden" or (vis == "review" and not cfg.get("local"))


def classify(au: Author, rules: PublishRules) -> None:
    """Names shown (20 Dec 2026; replaces decision D): contributors declared
    that their names would be printed, so every author is named (status
    public_named) unless:
      * hidden: "visibility": "hidden" in the config, or the id is in
        hidden_ids in authors.json (the editor's opt-out list);
      * they may be a child (safety_reasons): a child marker in a byline, or
        seen in a children's piece, with no adult marker in any byline (an
        adult marker wins: శ్రీ / శ్రీమతి / డా॥ / గారు, an adult role word
        such as గురువు or కన్వీనర్, or an organisation);
      * it cannot be told who it is: only seen in brackets, one bare word in
        every byline (no initials, no second name word), or several places
        (maybe different people);
      * pinned "review" in authors.json, or a near spelling of someone kept
        out (hold_near_names, for people without an adult marker).
    Allow-listed authors ("visibility": "public") are named when the child
    checks pass. A person not named is listed in authors_review.csv, and
    their pieces are unnamed individual contributions."""
    cfg = au.cfg or {}
    vis = cfg.get("visibility", "auto")
    where = LOCAL_AUTHORS if cfg.get("local") else "authors.json"
    au.hold = ""
    if vis == "hidden" or au.id in rules.hidden_ids:
        au.status = "hidden"
        au.reasons = [f"hidden in {where}" if vis == "hidden" else "in hidden_ids (authors.json)"]
        return
    safety = safety_reasons(au)
    if vis == "public":
        if safety:
            au.status = "review"
            au.reasons = ["allow-listed, but " + r for r in safety]
            au.hold = "allow_list_unsafe"
        else:
            au.status, au.reasons = "public", ["allow-list (authors.json)"]
        return
    reasons = list(safety)
    org = any(m.org for _, m in au.mentions)
    if all(m.parenthesised for _, m in au.mentions):
        reasons.append("only seen in parentheses (caption?)")
    if all(m.weak for _, m in au.mentions):
        reasons.append("weak name evidence (one word, no initial, place or honorific)")
    elif not org and all(one_bare_word(m.bare) for _, m in au.mentions):
        reasons.append("one bare word in every byline (no initials, no second name word)")
    places = {place_key(m.place) for _, m in au.mentions} - {""}
    if len(places) > 1:
        reasons.append("several places: may be different people")
    if _holds(cfg):
        if not reasons:
            au.hold = "pinned"
        reasons.insert(0, f"marked review in {where}")
    au.reasons = reasons
    au.status = "review" if au.reasons else "public_named"


def merge_same_names(
    authors: dict[str, Author],
    arts: list[Article],
    in_text: dict[str, list[tuple[Article, AuthorMention]]],
    stats: Counter,
) -> None:
    """One person under spellings that differ only in honorifics and word
    order ("<surname> <name>, <town>" in 2016 and "శ్రీమతి <name> <surname>"
    later): the same distinctive name words (at least two), the same
    initials (or none on one side) and at most one place between them.
    Configured authors keep their own merges."""
    groups: dict[tuple, list[Author]] = defaultdict(list)
    for au in authors.values():
        if au.cfg:
            continue
        sigs = {tuple(sorted(_name_words(m.bare))) for _, m in au.mentions}
        sigs.discard(())
        if len(sigs) == 1:
            sig = next(iter(sigs))
            if len(sig) >= 2:
                groups[sig].append(au)
    for sig, aus in sorted(groups.items()):
        if len(aus) < 2:
            continue
        places = {place_key(m.place) for au in aus for _, m in au.mentions} - {""}
        initials = {frozenset(i for _, m in au.mentions for i in _initials(m.bare, {})) for au in aus} - {frozenset()}
        if len(places) > 1 or len(initials) > 1:
            continue
        keep = max(aus, key=lambda x: (len(x.mentions), x.id))
        for au in aus:
            if au is keep:
                continue
            keep.mentions.extend(au.mentions)
            keep.in_protected_text.extend(au.in_protected_text)
            for a, _ in au.mentions:
                a.credits = [keep.id if c == au.id else c for c in a.credits]
                a.credits = list(dict.fromkeys(a.credits))
            if au.id in in_text:
                in_text.setdefault(keep.id, []).extend(in_text.pop(au.id))
            del authors[au.id]
            stats["authors_merged_by_name_words"] += 1
        keep.mentions.sort(key=lambda am: am[0].order)


# Byline segments after the name that are not places: a role ("బాలవికాస్
# గురువు") or a source note ("వాట్సాప్ సౌజన్యంతో").
_NOT_PLACE = re.compile(
    "|".join(re.escape(w) for w in sorted(ADULT_ROLE_WORDS + ["బాలవికాస్", "సౌజన్య", "వాట్సాప్"], key=len, reverse=True))
)


def place_key(place: str) -> str:
    """Comparison key for 'one place only': the first comma-separated part
    that is not a role or a note ("వీరఘట్టం, శ్రీకాకుళం జిల్లా" = "వీరఘట్టం",
    "బాలవికాస్ గురువు, గుడివాడ" = "గుడివాడ"). Spelling variants still count
    as different places (place_variants in authors.json merges them)."""
    for part in (place or "").split(","):
        if norm_key(part) and not _NOT_PLACE.search(part):
            return norm_key(part)
    return ""


def _name_tokens(bare: str) -> list[str]:
    """'కె.కల్పిత కుమారి' -> ['కె.', 'కల్పిత', 'కుమారి'] (initials split off)."""
    return [t for t in (t.strip() for t in re.split(r"(?<=\.)|\s+", bare)) if t]


def one_bare_word(bare: str) -> bool:
    """'<name>' (no initials, one name word): too little to tell who it is."""
    toks = _name_tokens(bare)
    words = [t for t in toks if not t.endswith(".") and len(norm_key(t)) >= 2]
    return not any(t.endswith(".") for t in toks) and len(words) <= 1


def _name_words(bare: str) -> list[str]:
    """Distinctive words of a bare name: no initials, no 1-2 letter scraps."""
    return [k for k in (norm_key(t) for t in _name_tokens(bare) if not t.endswith(".")) if len(k) >= 3]


def _initials(bare: str, variants: dict) -> set[str]:
    """Initials of a bare name, with variants merged (ఎమ్. = ఎం.)."""
    out = set()
    for t in _name_tokens(bare):
        if t.endswith("."):
            core = t.rstrip(".")
            out.add(norm_key(variants.get(core, core)))
    return out - {""}


def hold_near_names(
    authors: dict[str, Author],
    resolver: AuthorResolver,
    rules: PublishRules,
    in_text: dict[str, list[tuple[Article, AuthorMention]]] | None = None,
) -> None:
    """Hold a serial author whose name closely matches, under a spelling the
    resolver did not merge (a longer form with a husband's name, a different
    vowel length), someone who must not be named:

      * a person pinned review/hidden in the config (any name), or
      * a person seen in a protected piece (a byline in its text included,
        see ``in_text``) or with a child marker, when that spelling has at
        least rules.near_min_words distinctive words (a single first name
        is too common to tell who it is), unless both names carry initials
        and they differ ("బి. <name>" and "కె. <name>" are different people;
        "<name>" may be either). A shorter spelling counts too when it comes
        with a place: then the candidate needs a byline from the same place
        and, if the spelling has an honorific, the same honorific
        ("శ్రీమతి <name>, <town>" may be "శ్రీమతి <name> <surname>, <town>").

    The second rule needs only the index, so it holds the same people on a
    fresh clone without authors.local.json. A pin matches when every
    distinctive word of it is close (similarity >= rules.near_ratio) to one
    of the candidate's words."""
    variants = resolver.initial_variants
    # (id, words, kind, initials, (place key, honorifics) or None)
    pins: list[tuple[str, list[str], str, set, tuple | None]] = []
    for aid, cfg in sorted(resolver.configured.items()):
        if not _holds(cfg):
            continue
        for n in [cfg["name"]] + [x["name"] if isinstance(x, dict) else x for x in cfg.get("aliases") or []]:
            words = _name_words(resolver.parse(n, check_titles=False).bare)
            if words:
                pins.append((aid, words, "near_pinned_name", set(), None))

    def protected_pins(aid: str, mentions, protected) -> None:
        """Pins from every spelling of someone protected; shorter spellings
        only from their protected bylines themselves, with that byline's
        place and honorific."""
        seen = set()
        both = [(m, False) for m in mentions] + [(m, True) for m in protected]
        for m, prot in sorted(both, key=lambda mp: (mp[0].bare, mp[0].place, mp[0].adult_markers, mp[1])):
            words = _name_words(m.bare)
            if len(words) >= rules.near_min_words:
                pin = (aid, words, "near_protected_name", _initials(m.bare, variants), None)
            elif prot and words and place_key(m.place):
                need = (place_key(m.place), frozenset(m.adult_markers))
                pin = (aid, words, "near_protected_name", _initials(m.bare, variants), need)
            else:
                continue
            k = (pin[0], tuple(pin[1]), tuple(sorted(pin[3])), pin[4])
            if k not in seen:
                seen.add(k)
                pins.append(pin)

    for au in sorted(authors.values(), key=lambda x: x.id):
        if safety_reasons(au):
            protected_pins(
                au.id,
                [m for _, m in au.mentions] + [m for _, m in au.in_protected_text],
                [m for a, m in au.mentions if a.child_piece] + [m for _, m in au.in_protected_text],
            )
    for aid in sorted(set(in_text or {}) - set(authors)):
        protected_pins(aid, [m for _, m in in_text[aid]], [m for _, m in in_text[aid]])
    for au in sorted(authors.values(), key=lambda x: x.id):
        if au.status != "public_named":
            continue
        if any(m.adult_markers or m.org for _, m in au.mentions):
            continue  # an adult marker wins (names shown)
        own = {w for _, m in au.mentions for w in _name_words(m.bare)}
        own_initials = {i for _, m in au.mentions for i in _initials(m.bare, variants)}
        own_places = {
            (place_key(m.place), x)
            for _, m in au.mentions if place_key(m.place)
            for x in (m.adult_markers or [""])
        }

        def place_ok(need) -> bool:
            if need is None:
                return True
            pk, hon = need
            return any(p == pk and (not hon or x in hon) for p, x in own_places)

        hits = sorted(
            {
                (kind, aid)
                for aid, words, kind, initials, need in pins
                if aid != au.id
                and (not initials or not own_initials or initials <= own_initials)
                and place_ok(need)
                and all(any(w == o or similar(w, o) >= rules.near_ratio for o in own) for w in words)
            }
        )
        if hits:
            au.status = "review"
            au.hold = hits[0][0]  # near_pinned_name sorts first
            au.reasons = [
                "close to a name that is not named ("
                + ", ".join(sorted({aid for _, aid in hits}))
                + "): merge it there or clear both"
            ]


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def dump_catalogue(cat: dict) -> str:
    """Compact but diff-friendly: one series/author header per line block and
    one entry per line."""
    out = io.StringIO()
    out.write("{\n")
    out.write(f'"version":{_j(cat["version"])},\n')
    out.write(f'"source":{_j(cat["source"])},\n')
    groups = ("series", "authors", "contributions")
    for gi, group in enumerate(groups):
        out.write(f'"{group}":[')
        items = cat[group]
        for i, item in enumerate(items):
            head = {k: v for k, v in item.items() if k != "entries"}
            out.write("\n{" + _j(head)[1:-1] + ',"entries":[')
            ents = item["entries"]
            for j, e in enumerate(ents):
                out.write("\n " + _j(e) + ("," if j < len(ents) - 1 else ""))
            out.write("]}" + ("," if i < len(items) - 1 else ""))
        out.write("\n]" + (",\n" if gi < len(groups) - 1 else "\n"))
    out.write("}\n")
    text = out.getvalue()
    json.loads(text)  # self-check
    return text


def review_csv(authors, rejected, matcher, resolver, threshold) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(
        [
            "status",
            "author_id",
            "name",
            "place",
            "editions",
            "articles",
            "first",
            "last",
            "adult_markers",
            "child_markers",
            "roles",
            "why_not_published",
            "possibly_same_as",
            "name_variants",
            "sources",
            "examples",
        ]
    )
    rows = [au for au in authors.values() if au.status not in PUBLIC_STATUSES]
    # token index for "possibly the same person" hints
    tok_index: dict[str, set] = defaultdict(set)
    disp: dict[str, str] = {}
    for au in authors.values():
        names = Counter(m.name for _, m in au.mentions)
        disp[au.id] = (au.cfg or {}).get("name") or mostly(names)
        for _, m in au.mentions:
            for t in m.bare.split():
                if len(norm_key(t)) >= 3 and not t.endswith("."):
                    tok_index[norm_key(t)].add(au.id)
    by_id = {au.id: au for au in authors.values()}

    def same_as(au: Author) -> str:
        cands = set()
        for _, m in au.mentions:
            for t in m.bare.split():
                cands |= tok_index.get(norm_key(t), set())
        cands.discard(au.id)
        hits = []
        for cid in sorted(cands):
            r = similar(au.key, by_id[cid].key)
            if r >= threshold or len(cands) <= 4:
                hits.append(f"{disp[cid]} [{cid}]")
        return " | ".join(hits[:6])

    def sort_key(au):
        weak = all(m.weak for _, m in au.mentions)
        eds = len({a.edition.id for a, _ in au.mentions})
        return ({"review": 0, "hidden": 1}.get(au.status, 2), weak, -eds, disp[au.id])

    for au in sorted(rows, key=sort_key):
        ms = au.mentions
        eds = sorted({a.edition for a, _ in ms}, key=lambda e: e.order)
        places = Counter(m.place for _, m in ms if m.place)
        variants = Counter(m.name for _, m in ms)
        srcs = Counter()
        for a, m in ms:
            idx = a.mentions.index(m) if m in a.mentions else -1
            for s in (a.mention_sources[idx].split(",") if idx >= 0 else ["series_attribution"]):
                srcs[s] += 1
        examples = []
        for a, m in sorted(ms, key=lambda am: am[0].order)[:5]:
            sname = matcher.series[a.series_id].name if a.series_id else ""
            examples.append(
                f"{a.edition.id} p{a.start_page}: {a.tp.text}" + (f" [{sname}]" if sname else "")
            )
        w.writerow(
            [
                au.status,
                au.id,
                disp[au.id],
                " / ".join(p for p, _ in places.most_common()),
                len(eds),
                len({(a.edition.id, a.id) for a, _ in ms}),
                eds[0].id,
                eds[-1].id,
                " ".join(sorted({x for _, m in ms for x in m.adult_markers})),
                " ".join(sorted({x for _, m in ms for x in m.child_markers})),
                " ".join(sorted({m.role for _, m in ms if m.role})),
                "; ".join(au.reasons),
                same_as(au),
                " | ".join(f"{n} ×{c}" for n, c in sorted(variants.items(), key=lambda kv: (-kv[1], kv[0]))),
                " ".join(f"{s}×{c}" for s, c in sorted(srcs.items())),
                " || ".join(examples),
            ]
        )
    # junk captured as authors, grouped
    junk: dict[tuple, list] = defaultdict(list)
    for a, m, src in rejected:
        junk[(m.junk, strip_contacts(clean_text(m.raw)))].append((a, src))
    for (reason, raw), hits in sorted(junk.items(), key=lambda kv: (kv[0][0], -len(kv[1]), kv[0][1])):
        if reason in ("undecoded_glyphs", "repeated_chars", "empty"):
            raw = "(" + reason.replace("_", " ") + ")"
        eds = sorted({a.edition for a, _ in hits}, key=lambda e: e.order)
        w.writerow(
            [
                "rejected",
                "",
                raw,
                "",
                len(eds),
                len(hits),
                eds[0].id,
                eds[-1].id,
                "",
                "",
                "",
                "not a person: " + reason,
                "",
                "",
                " ".join(sorted({s for _, s in hits})),
                " || ".join(f"{a.edition.id} p{a.start_page}: {a.tp.text}" for a, _ in hits[:3]),
            ]
        )
    return buf.getvalue()


def preview_html(catalogue: dict, stats: dict, site: dict, args, matcher) -> str:
    pdf_base = args.pdf_base
    if pdf_base is None and args.site_issues and os.path.exists(args.site_issues):
        site_public = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(args.site_issues))), "public")
        pdf_base = os.path.relpath(site_public, args.out).replace(os.sep, "/") + "/"
    pdf_map = {}
    for eid, it in site.items():
        if it.get("pdf"):
            pdf_map[eid] = it["pdf"]
    titles = {eid: (it.get("title") or {}).get("en") or eid for eid, it in site.items()}
    data = {
        "catalogue": catalogue,
        "stats": {
            k: stats[k]
            for k in (
                "editions", "edition_range", "articles_considered", "articles_in_series",
                "authors", "contributions", "public_json_bytes",
            )
        },
        "pdf": pdf_map,
        "pdfBase": pdf_base or "",
        "editionTitles": titles,
    }
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return PREVIEW_TEMPLATE.replace("/*DATA*/null", payload)


PREVIEW_TEMPLATE = """<!DOCTYPE html>
<html lang="te">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SSBM catalogue preview: series and authors</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Telugu:wght@400;600&family=Ramabhadra&display=swap" rel="stylesheet">
<style>
  :root { --ink:#2b2118; --muted:#7a6a5a; --line:#e6dccf; --bg:#fbf7f1; --accent:#9b3d12; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:"Noto Sans Telugu","Kohinoor Telugu","Telugu Sangam MN",system-ui,sans-serif; color:var(--ink); background:var(--bg); }
  header { padding:18px 22px 8px; border-bottom:1px solid var(--line); background:#fff; position:sticky; top:0; z-index:2; }
  h1 { font-family:"Ramabhadra","Noto Sans Telugu",serif; font-weight:400; font-size:22px; margin:0 0 4px; }
  .note { color:var(--muted); font-size:13px; margin:0 0 10px; }
  .tabs { display:flex; gap:6px; align-items:center; flex-wrap:wrap; }
  .tabs button { font:inherit; border:1px solid var(--line); background:#fff; padding:6px 14px; border-radius:999px; cursor:pointer; }
  .tabs button[aria-selected=true] { background:var(--accent); border-color:var(--accent); color:#fff; }
  .tabs input { font:inherit; margin-left:auto; padding:6px 10px; border:1px solid var(--line); border-radius:8px; min-width:220px; }
  main { padding:14px 22px 40px; max-width:1100px; }
  details { background:#fff; border:1px solid var(--line); border-radius:10px; margin:8px 0; }
  summary { padding:10px 14px; cursor:pointer; display:flex; gap:10px; align-items:baseline; flex-wrap:wrap; }
  summary .name { font-weight:600; font-size:17px; }
  .meta { color:var(--muted); font-size:13px; }
  .pill { font-size:12px; border:1px solid var(--line); border-radius:999px; padding:1px 8px; color:var(--muted); }
  .pill.protected { border-color:#c9a227; color:#7a5d00; }
  .pill.auto { border-color:#6b8f71; color:#2f5d38; }
  .pill.individual { border-color:#8a8a8a; color:#555; }
  .by { color:var(--muted); }
  ol { margin:0; padding:0 14px 12px 44px; }
  li { padding:3px 0; font-size:14px; }
  li a { color:var(--accent); text-decoration:none; }
  li a:hover { text-decoration:underline; }
  .part { color:var(--muted); }
  .empty { color:var(--muted); padding:20px 0; }
</style>
</head>
<body>
<header>
  <h1>శ్రీ సత్యసాయి బాలవికాస్: శీర్షికలు, రచయితలు</h1>
  <p class="note" id="summary"></p>
  <div class="tabs" role="tablist">
    <button role="tab" data-tab="series" aria-selected="true">శీర్షికలు / Series</button>
    <button role="tab" data-tab="authors" aria-selected="false">రచయితలు / Authors</button>
    <input type="search" id="q" placeholder="వెతకండి / filter…" aria-label="Filter">
  </div>
</header>
<main id="list"></main>
<script id="data" type="application/json">/*DATA*/null</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const C = D.catalogue;
let tab = location.hash === '#authors' ? 'authors' : 'series';
const bySize = (a, b) => b.count - a.count || a.name.localeCompare(b.name, 'te');
const roleTe = {written:'రచన', presented:'సమర్పణ', collected:'సేకరణ', compiled:'సంకలనం', translated:'అనువాదం', illustrated:'చిత్రాలు'};
const seriesName = Object.fromEntries(C.series.map(s => [s.id, s.name]));
const authorName = Object.fromEntries(C.authors.map(a => [a.id, a.name]));
// Decision D: only serial authors are named; other bylined pieces are one
// unnamed group. The site chooses its own Telugu label for it.
const INDIVIDUAL_LABEL = 'వ్యక్తిగత రచనలు / Individual contributions (names not shown)';
const groups = (C.contributions || []).map(g => ({...g, name: INDIVIDUAL_LABEL}));
const s = D.stats;
document.getElementById('summary').textContent =
  `Preview of catalogue.json (public data only): ${C.series.length} series, ${C.authors.length} named serial authors, ` +
  `${s.contributions.individual_unnamed} individual contributions without names, ` +
  `${s.editions} editions ${s.edition_range[0]} to ${s.edition_range[1]}. ` +
  `Everyone not named is in authors_review.csv. File size ${(s.public_json_bytes/1024).toFixed(0)} KB. ` +
  `Links open the local master PDF at the page.`;
function byline(e) {
  if (e.authors) return e.authors.map(id => authorName[id] || id).join(', ');
  if (e.contribution === 'individual') return 'individual contribution';
  return '';
}
function link(e) {
  const pdf = D.pdf[e.edition];
  const label = (D.editionTitles[e.edition] || e.edition) + (e.page ? ` · p.${e.page}` : '');
  if (!pdf || !D.pdfBase) return document.createTextNode(label);
  const a = document.createElement('a');
  a.href = D.pdfBase + pdf + (e.page ? `#page=${e.page}` : '');
  a.target = '_blank'; a.rel = 'noopener'; a.textContent = label;
  return a;
}
function entryLi(e, extra) {
  const li = document.createElement('li');
  li.appendChild(link(e));
  const bits = [];
  if (e.part != null) bits.push(`భాగం ${e.part}`);
  if (e.title) bits.push(e.title);
  if (extra) bits.push(...extra(e));
  if (bits.length) li.appendChild(document.createTextNode(' — ' + bits.join(' · ')));
  return li;
}
function card(item, kind) {
  const d = document.createElement('details');
  const sm = document.createElement('summary');
  const n = document.createElement('span'); n.className = 'name'; n.textContent = item.name; sm.appendChild(n);
  const meta = document.createElement('span'); meta.className = 'meta';
  const bits = [];
  if (item.gloss) bits.push(item.gloss);
  if (kind === 'series') bits.push(item.kind);
  if (item.place) bits.push(item.place);
  bits.push(`${item.count} entries`, `${item.editions} editions`, `${item.first} to ${item.last}`);
  meta.textContent = bits.join(' · '); sm.appendChild(meta);
  if (item.audience) { const p = document.createElement('span'); p.className = 'pill protected'; p.textContent = item.audience + ' (titles withheld)'; sm.appendChild(p); }
  if (item.contribution === 'individual') { const p = document.createElement('span'); p.className = 'pill individual'; p.textContent = 'no names; protected pieces untitled'; sm.appendChild(p); }
  if (item.source === 'auto') { const p = document.createElement('span'); p.className = 'pill auto'; p.textContent = 'auto-discovered'; sm.appendChild(p); }
  if (item.roles) { const p = document.createElement('span'); p.className = 'pill'; p.textContent = item.roles.map(r => roleTe[r] || r).join(', '); sm.appendChild(p); }
  d.appendChild(sm);
  const ol = document.createElement('ol');
  const extra = kind === 'authors'
    ? (x => [x.series ? `[${seriesName[x.series] || x.series}]` : '', x.role ? roleTe[x.role] || x.role : ''].filter(Boolean))
    : (x => [byline(x)].filter(Boolean));
  for (const e of item.entries) ol.appendChild(entryLi(e, extra));
  d.appendChild(ol);
  return d;
}
function render() {
  const q = document.getElementById('q').value.trim().toLowerCase();
  const list = document.getElementById('list'); list.textContent = '';
  const all = tab === 'series' ? [...C.series].sort(bySize) : [...C.authors].sort(bySize).concat(groups);
  const items = all.filter(it => !q || JSON.stringify([it.name, it.gloss, it.aliases, it.place]).toLowerCase().includes(q));
  if (!items.length) { const p = document.createElement('p'); p.className = 'empty'; p.textContent = 'Nothing to show.'; list.appendChild(p); return; }
  for (const it of items) list.appendChild(card(it, tab));
}
function selectTab(name) {
  tab = name;
  document.querySelectorAll('[role=tab]').forEach(x => x.setAttribute('aria-selected', String(x.dataset.tab === name)));
  history.replaceState(null, '', name === 'authors' ? '#authors' : '#series');
  render();
}
document.querySelectorAll('[role=tab]').forEach(b => b.addEventListener('click', () => selectTab(b.dataset.tab)));
document.getElementById('q').addEventListener('input', render);
selectTab(tab);
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=DEFAULT_DB, help="SQLite index (read-only). Default: %(default)s")
    p.add_argument("--config-dir", default=HERE, help="folder with series.json and authors.json")
    p.add_argument("--out", default=os.path.join(HERE, "out"), help="output folder")
    p.add_argument(
        "--site-issues",
        default=DEFAULT_SITE_ISSUES,
        help="site issues.json, used to check edition ids and to link PDFs in the preview (optional)",
    )
    p.add_argument("--pdf-base", default=None, help="URL/path prefix for PDF links in preview.html")
    p.add_argument("--similar-threshold", type=float, default=None, help=argparse.SUPPRESS)
    p.add_argument(
        "--check",
        action="store_true",
        help="do not write; exit 1 if the committed public files in out/ (%s) are stale, or if "
        "%s keeps out someone the committed config names" % (", ".join(PUBLIC_FILES), LOCAL_AUTHORS),
    )
    p.add_argument(
        "--no-local",
        action="store_true",
        help="ignore %s for the private files too (what a fresh clone sees)" % LOCAL_AUTHORS,
    )
    p.add_argument("-q", "--quiet", action="store_true")
    return p.parse_args(argv)


def write_files(out: str, files: dict[str, str], names) -> None:
    os.makedirs(out, exist_ok=True)
    for name in names:
        path = os.path.join(out, name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(files[name])
        os.replace(tmp, path)


def main(argv=None) -> int:
    args = parse_args(argv)
    args.out = os.path.abspath(args.out)
    files, warnings, errors = build_all(args)
    for w in warnings:
        print("WARNING: " + w, file=sys.stderr)
    if args.check:
        stale = []
        for name in PUBLIC_FILES:
            path = os.path.join(args.out, name)
            try:
                with open(path, encoding="utf-8") as f:
                    if f.read() != files[name]:
                        stale.append(name)
            except OSError:
                stale.append(name)
        for e in errors:
            print("ERROR: " + e, file=sys.stderr)
        if stale:
            print("catalogue out of date: " + ", ".join(stale), file=sys.stderr)
        if stale or errors:
            return 1
        if not args.quiet:
            print("catalogue up to date")
        return 0
    if errors:
        # Keep the committed public files as they are; the private files help
        # the editor see who is concerned.
        write_files(args.out, files, [n for n in files if n not in PUBLIC_FILES])
        for e in errors:
            print("ERROR: " + e, file=sys.stderr)
        return 1
    write_files(args.out, files, sorted(files))
    if not args.quiet:
        st = json.loads(files["stats.json"])
        au, co = st["authors"], st["contributions"]
        print(
            f"catalogue: {st['series']['public']} series, "
            f"{au['public_allow_list'] + au['public_named']} named authors, "
            f"{co['individual_unnamed']} individual contributions (not named), "
            f"{au['review']} people in review; "
            f"{st['articles_in_series']}/{st['articles_considered']} articles in a series; "
            f"catalogue.json {st['public_json_bytes'] / 1024:.0f} KB -> {args.out}"
        )
        if st["public_json_bytes"] > PUBLIC_SIZE_BUDGET:
            print("WARNING: catalogue.json is over the size budget", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
