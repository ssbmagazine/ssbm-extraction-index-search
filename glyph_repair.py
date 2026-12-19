"""Recover Anu bytes that a PDF writer collapsed into one character.

Some Windows-built PDFs (2011-02, 2011-05) embed Priyaanka as a TrueType
subset whose ToUnicode map sends every Anu slot that is undefined in
Windows-1252 (0x81, 0x8D, 0x8F, 0x90, 0x9D, plus €, ž, Ž …) to one bullet
"•". The fonts draw one glyph for all of them (glyph 135), so the printed
page is wrong too and neither the text layer nor OCR has the original byte.
The surrounding letters usually do: each word is decoded with every
candidate byte in place of "•" and the reading that is valid Telugu (no
leftovers, no impossible sequences), likely under a character model of the
magazine's Telugu, attested as a word elsewhere and likely a priori wins.

The word list (``glyph_vocab.tsv``) is frozen and shipped with the code, so
the result does not depend on which database happens to be present. Rebuild
it from cleanly decoded editions with ``python glyph_repair.py --build-vocab``
(it never includes the editions that need this repair). In a simulation that
collapses the same bytes in clean 2008-12, 2011-03 and 2012-02 text, about
97 % of the affected words come back exactly (73 % without the word list).
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import re
from collections import Counter
from typing import Iterable

from layout_detect import decode_quality

COLLAPSED_CHAR = "\u2022"  # •

HERE = os.path.dirname(os.path.abspath(__file__))
VOCAB_PATH = os.path.join(HERE, "glyph_vocab.tsv")

# Candidate bytes (as Windows-1252 characters) with how often each occurs in
# clean Anu 6 text of the same era (2008-12, 2011-03, 2011-04 masters).
_CANDIDATE_COUNTS = {
    "\x81": 1824,  # ల
    "\x8f": 679,  # aspiration stroke (భ, ధ, ఛ, ఢ)
    "\x90": 660,  # ా tail after స / ష / ప / ఫ
    "\x8d": 441,  # ి
    "\u017e": 126,  # ž  స
    "\u20ac": 87,  # €  ూ tail (కూ)
    "\x9d": 30,  # హ
    "\xad": 15,  # ఝ part
    "\u017d": 11,  # Ž  ఱ
    "\u2022": 6,  # the real 0x95 (ు) — rare in this era
}
_TOTAL = sum(_CANDIDATE_COUNTS.values())
_PRIOR_COST = {c: -math.log(n / _TOTAL) for c, n in _CANDIDATE_COUNTS.items()}
_MAX_COMBOS = 400

# Scoring weights (tuned on the simulation described above)
_W_FOREIGN = 10.0  # per non-Telugu character inside the word (’, Latin, …)
_W_INVALID = 6.0  # per impossible sign sequence
_W_PRIOR = 1.0
_W_WORD = 2.0  # × log(1 + corpus count) of the whole word
_W_CHARS = 0.5  # × character-model cost of the word

_TELUGU_CHAR = re.compile(r"[\u0c00-\u0c7f\u200c\u200d]")
_PURE_TELUGU = re.compile(r"[\u0c00-\u0c7f\u200c]+")
_EDGE_PUNCT = ".,;:!?()[]{}\"'“”‘’-–—…|/*"


def word_core(token: str) -> str:
    """The word without the punctuation around it."""
    return (token or "").strip(_EDGE_PUNCT + " \t\n")


def _foreign_chars(core: str) -> int:
    return sum(1 for ch in core if not _TELUGU_CHAR.match(ch) and not ch.isdigit() and ch != "-")


class CharModel:
    """Interpolated character n-gram model over words (with edge markers)."""

    def __init__(self, counts: Counter, order: int = 5, lam: float = 0.3):
        self.order = order
        self.lam = lam
        self.ngrams: Counter = Counter()
        self.contexts: Counter = Counter()
        alphabet = set()
        for word, n in counts.items():
            s = "^" * (order - 1) + word + "$"
            alphabet.update(word + "$")
            for i in range(order - 1, len(s)):
                for k in range(1, order + 1):
                    g = s[i - k + 1 : i + 1]
                    self.ngrams[g] += n
                    self.contexts[g[:-1]] += n
        self.alphabet = len(alphabet) + 1
        self.unigrams = sum(n for g, n in self.ngrams.items() if len(g) == 1)
        self._cache: dict[str, float] = {}

    def _logp(self, history: str, ch: str) -> float:
        p = 1.0 / self.alphabet
        for k in range(1, self.order + 1):
            h = history[len(history) - (k - 1) :] if k > 1 else ""
            total = self.contexts[h] if k > 1 else self.unigrams
            if total:
                p = (1 - self.lam) * (self.ngrams[h + ch] / total) + self.lam * p
        return math.log(p)

    def cost(self, word: str) -> float:
        """Negative log probability of a whole word."""
        if word in self._cache:
            return self._cache[word]
        s = "^" * (self.order - 1) + word + "$"
        c = -sum(self._logp(s[i - self.order + 1 : i], s[i]) for i in range(self.order - 1, len(s)))
        self._cache[word] = c
        return c


class Vocabulary:
    """Telugu word counts from cleanly decoded editions (a frozen file)."""

    def __init__(self, counts: Counter | None = None):
        self.counts = counts or Counter()
        self._model: CharModel | None = None

    def __bool__(self) -> bool:
        return bool(self.counts)

    def __len__(self) -> int:
        return len(self.counts)

    @property
    def model(self) -> CharModel:
        if self._model is None:
            self._model = CharModel(self.counts)
        return self._model

    def word_count(self, core: str) -> int:
        return self.counts.get(core, 0)

    @classmethod
    def load(cls, path: str = VOCAB_PATH) -> "Vocabulary":
        counts: Counter = Counter()
        if not os.path.exists(path):
            return cls(counts)
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip() or line.startswith("#"):
                    continue
                word, _, n = line.rstrip("\n").partition("\t")
                counts[word] = int(n or 1)
        return cls(counts)

    def save(self, path: str = VOCAB_PATH, header: str = "") -> None:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            for line in header.splitlines():
                f.write(f"# {line}\n")
            for word in sorted(self.counts):
                f.write(f"{word}\t{self.counts[word]}\n")


_DEFAULT_VOCAB: Vocabulary | None = None


def default_vocabulary() -> Vocabulary:
    """The shipped word list (cached per process). Never reads a database."""
    global _DEFAULT_VOCAB
    if _DEFAULT_VOCAB is None:
        _DEFAULT_VOCAB = Vocabulary.load(VOCAB_PATH)
    return _DEFAULT_VOCAB


def _token_cost(decoded: str, combo: tuple[str, ...], vocab: Vocabulary | None) -> float:
    core = word_core(decoded)
    foreign = _foreign_chars(core)
    q = decode_quality(decoded)
    cost = _W_FOREIGN * foreign + _W_INVALID * q["invalid"]
    cost += _W_PRIOR * sum(_PRIOR_COST[c] for c in combo)
    if vocab:
        cost -= _W_WORD * math.log1p(vocab.word_count(core))
        if foreign:
            cost += _W_CHARS * 40.0
        else:
            cost += _W_CHARS * vocab.model.cost("".join(ch for ch in core if _TELUGU_CHAR.match(ch)))
    return cost


def _note(stats: dict | None, decoded: str, vocab: Vocabulary | None) -> None:
    if stats is None:
        return
    core = word_core(decoded)
    stats["tokens"] = stats.get("tokens", 0) + 1
    if vocab and vocab.word_count(core):
        stats["attested"] = stats.get("attested", 0) + 1
    if _foreign_chars(core) or decode_quality(decoded)["invalid"]:
        stats["unresolved"] = stats.get("unresolved", 0) + 1


def decode_collapsed(
    decoder,
    text: str,
    layout: str = "anu6",
    vocab: Vocabulary | None = None,
    stats: dict | None = None,
) -> str:
    """Decode Windows-1252 Anu text whose undefined slots collapsed into "•".

    ``stats`` (optional) collects counts: words re-read (``tokens``), found
    in the word list (``attested``), still not clean Telugu (``unresolved``).
    """
    if COLLAPSED_CHAR not in (text or ""):
        return decoder.decode(text, layout=layout, source="cp1252")
    parts = re.split(r"(\s+)", text)
    out = []
    cands = list(_CANDIDATE_COUNTS)
    for token in parts:
        if not token or token.isspace() or COLLAPSED_CHAR not in token:
            out.append(decoder.decode(token, layout=layout, source="cp1252") if token and not token.isspace() else token)
            continue
        positions = [i for i, ch in enumerate(token) if ch == COLLAPSED_CHAR]
        if len(cands) ** len(positions) > _MAX_COMBOS:
            # very long runs: decide position by position, left to right
            chars = list(token)
            for p in positions:
                best = None
                for c in cands:
                    chars[p] = c
                    dec = decoder.decode("".join(chars), layout=layout, source="cp1252")
                    cost = _token_cost(dec, (c,), vocab)
                    if best is None or cost < best[0]:
                        best = (cost, c)
                chars[p] = best[1]
            dec = decoder.decode("".join(chars), layout=layout, source="cp1252")
            _note(stats, dec, vocab)
            out.append(dec)
            continue
        best = None
        for combo in itertools.product(cands, repeat=len(positions)):
            chars = list(token)
            for p, c in zip(positions, combo):
                chars[p] = c
            dec = decoder.decode("".join(chars), layout=layout, source="cp1252")
            cost = _token_cost(dec, combo, vocab)
            if best is None or cost < best[0]:
                best = (cost, dec)
        _note(stats, best[1], vocab)
        out.append(best[1])
    return "".join(out)


# ---------------------------------------------------------------------------
# Building the frozen word list
# ---------------------------------------------------------------------------
# Sections that list children by name: children's columns (toc_parser's
# is_children_column), village and event reports with the children taking
# part (పల్లెసీమలు - పిల్లగాలులు) and competition results. Their words do not
# vote for the word list, so a child's name there cannot reach the 3 editions
# on its own (2022-03: a given name otherwise seen in 2 editions). Readers'
# sections are left voting: dropping them too cost about 1,700 more words.
_NO_VOTE_SECTION = re.compile(r"పల్లె\s*సీమలు|పోటీ|విజేతలు|ఫలితాలు|బహుమతి\s*పొందిన")
# Uncleared adults (catalogue/authors.local.json, private and git-ignored):
# none of their name words goes into the word list, however common.
LOCAL_AUTHORS_PATH = os.path.join(HERE, "catalogue", "authors.local.json")


def _no_vote_pages(raw: dict) -> set[int]:
    """PDF pages of children's columns and the sections above (from the
    contents page: an entry's start page up to the next entry's, or to the
    last page for the last entry)."""
    from toc_parser import is_children_column, parse_edition_toc

    try:
        entries = parse_edition_toc(raw).get("entries") or []
    except Exception:  # a parser problem must not stop the vocabulary build
        return set()
    starts = sorted({e["start_page"] for e in entries if e.get("start_page")})
    pages: set[int] = set()
    for e in entries:
        title = e.get("title") or ""
        start = e.get("start_page")
        if not start or not (is_children_column(title) or _NO_VOTE_SECTION.search(title)):
            continue
        later = [p for p in starts if p > start]
        pages.update(range(start, later[0] if later else max(start, len(raw.get("pages") or [])) + 1))
    return pages


def local_author_words(path: str = LOCAL_AUTHORS_PATH) -> set[str]:
    """Words of the names (and aliases) in catalogue/authors.local.json, if present."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return set()
    words: set[str] = set()
    for a in data.get("authors") or []:
        if not isinstance(a, dict):
            continue
        names = [a.get("name")] + [x.get("name") if isinstance(x, dict) else x for x in a.get("aliases") or []]
        for name in names:
            for tok in str(name or "").split():
                core = word_core(tok)
                if core and _PURE_TELUGU.fullmatch(core):
                    words.update(_name_stems(core))
    return words


def _edition_words(raw: dict, skip_pages: set[int] = frozenset()) -> Counter:
    c: Counter = Counter()
    for page in raw.get("pages") or []:
        if page.get("page_number") in skip_pages:
            continue
        for block in page.get("blocks") or []:
            for tok in (block.get("text") or "").split():
                core = word_core(tok)
                if core and _PURE_TELUGU.fullmatch(core):
                    c[core] += 1
    return c


_DASH_NAME_LINE = re.compile(r"^\s*[-–—]+\s*[\u0c00-\u0c7fA-Za-z]")
_NOT_A_NAME = re.compile(
    r"\d|తరువాయి|ఇంకా\s*ఉంది|సశేషం|వచ్చే\s*సంచిక|గత\s*సంచిక|సమాప్తం|సంపాదకులు|సంపాదకవర్గం"
)


def _short_name_line(line: str) -> bool:
    """A short line that starts with a person's honorific (శ్రీమతి, డా॥, a
    శ్రీ not followed by a deity or the organisation, కుమారి, చి॥) or with
    a dash, unless it is a date, a page number or a "continued" note."""
    from toc_parser import _BYLINE_START, is_child_byline

    t = line.strip(" .-–—")
    if len(t.split()) > 7:
        return False
    if _BYLINE_START.match(t) or (is_child_byline(t) and len(t.split()) <= 5):
        return True
    # "- <name>" closing a piece; not "- తరువాయి" / "- జూన్ 2005" / "- 3 -"
    return bool(_DASH_NAME_LINE.match(line)) and not _NOT_A_NAME.search(t)


def _squash(text: str) -> str:
    return re.sub(r"[\s.\-–—,:;॥]+", "", text or "")


def _name_like_words(raw: dict) -> tuple[Counter, Counter]:
    """Words of contents-page bylines, of short right-aligned / dash lines and
    of other short lines that start with a person's honorific, where names
    are printed (with counts), and the subset from lines with no adult
    honorific (possibly a child's byline). Used to keep names out of the word
    list."""
    from author_tagger import authors_from_right_subheadings, authors_from_trailing_dashes
    from toc_parser import is_adult_byline, parse_edition_toc

    lines: list[str] = []
    try:
        for e in parse_edition_toc(raw).get("entries") or []:
            lines.extend(e.get("bylines") or [])
    except Exception:  # a parser problem must not stop the vocabulary build
        pass
    for page in raw.get("pages") or []:
        blocks = page.get("blocks") or []
        text = "\n".join(b.get("text") or "" for b in blocks)
        found = [a["name"] for a in authors_from_right_subheadings(blocks, page.get("width"))]
        found += [a["name"] for a in authors_from_trailing_dashes(text)]
        lines.extend(found)
        # any other short line that starts with an honorific (bylines the
        # two finders above miss: left-aligned, inside a block)
        keys = [_squash(n) for n in found if _squash(n)]
        for ln in text.splitlines():
            if _short_name_line(ln) and not any(k in _squash(ln) for k in keys):
                lines.append(ln)
    words: Counter = Counter()
    unsure: Counter = Counter()
    for ln in lines:
        adult = is_adult_byline(ln)
        for tok in ln.split():
            core = word_core(tok)
            if core:
                words[core] += 1
                if not adult:
                    unsure[core] += 1
    return words, unsure


# Where children's names are printed in body text: before a class / grade /
# group / "student" mention, a girl / boy or an age (అ. బ, 5వ తరగతి; అ. బ,
# 9 సం॥; అ. బ, ద్వితీయ వర్గం; విద్యార్థి also as spelled with ధ, and the
# plurals విద్యార్థులు / విద్యార్థినులు; అ. బ, <town> బాలిక), after a child's
# honorific (చి॥ అ. బ, చిరంజీవి, a standalone కుమారి, Kum., Chi., Master), a
# winners or prizes label (విజేతలు, బహుమతులు, ... విభాగంలో) or a girl / boy
# label (బాలుడు : అ. బ).
_CHILD_AFTER = re.compile(
    r"\d+\s*(?:వ|వ\.|వది)?\s*తరగతి|తరగతి|\d+\s*(?:st|nd|rd|th)\s*(?:class|std)"
    r"|\b(?:class|std|grade|group)\s*[-–:.]?\s*\d+"
    r"|బాలవికాస్[\s\u200c]*(?:విద్యార్[థధ]ి|గ్రూప్|క్లాస్)|గ్రూప్\s*[-–]?\s*\d|\d\s*వ?\s*గ్రూప్|గ్రూపు"
    r"|(?:ప్రథమ|ద్వితీయ|తృతీయ)\s*వర్గ"
    r"|విద్యార్[థధ]ి|విద్యార్[థధ](?:ులు|ినులు)|\bstudent\b"
    r"|(?<![\u0c00-\u0c7f])(?:బాలిక|బాలుడు)(?![\u0c00-\u0c7f])"
    r"|\d+\s*(?:సం\s*॥|సంll|సం\.|సంవత్సరాలు|ఏళ్ళు|ఏళ్లు)|(?:వయస్సు|వయసు)\s*[:\-]?\s*\d+",
    re.I,
)
_CHILD_BEFORE = re.compile(
    r"చి\s*॥|చిll|(?<![\u0c00-\u0c7f])చి\s*\.|(?<![\u0c00-\u0c7f])కుమారి|(?<![\u0c00-\u0c7f])కు\s*॥"
    r"|(?<![\u0c00-\u0c7f])(?:చిరంజీవి|చిరంజీవులు|విజేతలు|బహుమతులు|విభాగంలో)(?![\u0c00-\u0c7f])"
    r"|(?<![\u0c00-\u0c7f])(?:బాలుడు|బాలిక)\s*[:ః]"
    r"|\b(?:Chi|Kum|Kumari|Master)\b",
    re.I,
)
_CHILD_WINDOW = 4  # tokens taken on the name side of a marker
# A name next to a marker may carry a plural, case ending or "గారు", often
# after a ZWNJ ("<name>\u200cలు", "<name>కు"): the bare name counts too.
_NAME_ENDINGS = ("గారు", "లు", "కు", "ని", "తో")


def _name_stems(core: str) -> set[str]:
    """The word and the forms a name inside it may have: the part before a
    ZWNJ, and the word without one common ending (at least 2 letters left)."""
    out = {core}
    if "\u200c" in core:
        out.add(core.split("\u200c", 1)[0])
    for form in list(out):
        for ending in _NAME_ENDINGS:
            stem = form[: -len(ending)].rstrip("\u200c") if form.endswith(ending) else ""
            if len(stem) >= 2:
                out.add(stem)
    return {w for w in out if w}


def _child_span_words(raw: dict) -> Counter:
    """Words printed next to a child marker in body text (possibly a child's
    name): up to four words before a class / group / student mention, a
    girl / boy or an age (and the short line above it when the mention
    starts its line), up to four after చి॥ / చిరంజీవి / a standalone కుమారి /
    Chi. / Kum. / Master, a winners or prizes label or "బాలుడు :". Each word
    also counts without a ZWNJ tail or common ending (``_name_stems``).
    Former students and head masters (toc_parser's adult look-alikes) are
    not markers."""
    from toc_parser import _ADULT_LOOKALIKES

    words: Counter = Counter()

    def add(tokens: list[str]) -> None:
        for tok in tokens:
            core = word_core(tok)
            if core and _PURE_TELUGU.fullmatch(core):
                for form in _name_stems(core):
                    words[form] += 1

    for page in raw.get("pages") or []:
        for block in page.get("blocks") or []:
            lines = [_ADULT_LOOKALIKES.sub(" ", ln) for ln in (block.get("text") or "").splitlines()]
            for i, ln in enumerate(lines):
                for m in _CHILD_AFTER.finditer(ln):
                    before = ln[: m.start()].split()
                    add(before[-_CHILD_WINDOW:])
                    if len(before) <= 1 and i > 0 and len(lines[i - 1].split()) <= 6:
                        add(lines[i - 1].split())
                for m in _CHILD_BEFORE.finditer(ln):
                    add(ln[m.end() :].split()[:_CHILD_WINDOW])
    return words


def build_vocabulary(
    archive_dir: str,
    exclude: Iterable[str] = (),
    min_editions: int = 3,
    max_name_share: float = 0.1,
    min_editions_unsure: int = 10,
    common_editions: int = 30,
    max_name_share_common: float = 0.2,
    deny: Iterable[str] = (),
) -> tuple[Vocabulary, dict]:
    """Word counts from every archived edition that needed no glyph repair.

    Kept: pure Telugu words seen in at least ``min_editions`` editions,
    not counting pages of children's columns and the other sections in
    ``_NO_VOTE_SECTION``. Dropped: words printed in name-like lines
    (bylines, right-aligned, dash and honorific lines) for more than
    ``max_name_share`` of their occurrences — names, towns, addresses — so
    no one's name ends up in the file (common words that only now and then
    sit in such a line stay). Words in ``common_editions`` editions or more
    are held to ``max_name_share_common`` instead: the surname of a prolific
    contributor is common too, while deity and organisation words that
    open many bylines (సత్యసాయి, బాబా) stay. The words in ``deny`` (the
    names in catalogue/authors.local.json) are always dropped. A word that
    was ever printed in a name line without an adult honorific (it may be a
    child's name) also needs ``min_editions_unsure`` editions. A word ever
    printed next to a child marker in body text (``_child_span_words``:
    class, group (ద్వితీయ వర్గం), age, student, చి॥, a leading కుమారి) needs
    ``common_editions``.
    """
    exclude = set(exclude)
    total: Counter = Counter()
    editions: Counter = Counter()
    names: Counter = Counter()
    unsure: Counter = Counter()
    child: Counter = Counter()
    deny = set(deny)
    skipped_pages = 0
    used = []
    for eid in sorted(os.listdir(archive_dir)):
        path = os.path.join(archive_dir, eid, "raw_extract.json")
        # site edition ids only (old jan2002-style folders hold stale decodes)
        if not re.match(r"\d{4}-", eid) or not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        # every edition's name lines count against a word, repaired ones too
        named, unsure_named = _name_like_words(raw)
        names.update(named)
        unsure.update(unsure_named)
        child.update(_child_span_words(raw))
        repair = (raw.get("decode") or {}).get("collapsed_repair") or {}
        if eid in exclude or repair.get("tokens"):
            continue  # its own repaired words must not vote for themselves
        skip = _no_vote_pages(raw)
        skipped_pages += len(skip)
        words = _edition_words(raw, skip)
        total.update(words)
        editions.update(words.keys())
        used.append(eid)
    frequent = {w for w in total if editions[w] >= min_editions}
    keep = Counter(
        {
            w: total[w]
            for w in frequent
            if w not in deny
            and (
                names[w] <= max_name_share_common * total[w]
                if editions[w] >= common_editions
                else (
                    names[w] <= max_name_share * total[w]
                    and not child[w]
                    and (not unsure[w] or editions[w] >= min_editions_unsure)
                )
            )
        }
    )
    info = {
        "editions": len(used),
        "words": len(keep),
        "name_like_dropped": len(frequent) - len(keep),
        "child_span_dropped": sum(1 for w in frequent if child[w] and editions[w] < common_editions),
        "frequent_name_dropped": sum(
            1 for w in frequent if editions[w] >= common_editions and names[w] > max_name_share_common * total[w]
        ),
        "denied": len(frequent & deny),
        "no_vote_pages": skipped_pages,
        "min_editions": min_editions,
    }
    return Vocabulary(keep), info


def main() -> None:
    ap = argparse.ArgumentParser(description="Collapsed-glyph repair: build the frozen word list")
    ap.add_argument("--build-vocab", action="store_true", help="rebuild glyph_vocab.tsv from archive/")
    ap.add_argument("--archive", default=os.path.join(HERE, "archive"))
    ap.add_argument("--out", default=VOCAB_PATH)
    ap.add_argument("--exclude", action="append", default=["2011-02", "2011-05"])
    ap.add_argument("--min-editions", type=int, default=3)
    args = ap.parse_args()
    if not args.build_vocab:
        ap.print_help()
        return
    deny = local_author_words()
    if not deny:
        print("note: catalogue/authors.local.json not found; uncleared adults are only kept out by the name-line rule")
    vocab, info = build_vocabulary(args.archive, exclude=args.exclude, min_editions=args.min_editions, deny=deny)
    header = (
        "Telugu word counts for glyph_repair.py (collapsed-glyph repair).\n"
        f"Built by `python glyph_repair.py --build-vocab` from {info['editions']} cleanly decoded editions;\n"
        f"words seen in >= {info['min_editions']} editions, name-like words left out. word<TAB>count"
    )
    vocab.save(args.out, header=header)
    print(json.dumps(info))


if __name__ == "__main__":
    main()
