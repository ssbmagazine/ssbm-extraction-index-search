"""Text normalisation for the series / authors catalogue.

Pure functions only (no DB, no file I/O) so they can be unit-tested.

Two kinds of strings are handled:

* article titles  -> ``split_title`` / ``clean_subtitle``: strip genre tags such as
  "(సీరియల్)", detect part numbers ("స్వామి కథ - 5"), and build a comparison
  key that ignores spacing, ZWNJ/ZWJ and punctuation
  (బొమ్మలకథ == బొమ్మల కథ, చుక్కలతో చక్కని బొమ్మ == చుక్కలతో చక్కనిబొమ్మ).
* author strings  -> ``parse_author``: strip role prefixes ("సమర్పణ :"),
  honorifics (శ్రీమతి, డా॥ …), split "name, place", record adult / child
  markers, and reject junk captured as an author (puzzle lines, page notes,
  undecoded glyph soup).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Basic text helpers
# ---------------------------------------------------------------------------

_INVISIBLE = dict.fromkeys(
    map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad\u200e\u200f"), None
)
_TELUGU_DIGITS = {ord("౦") + i: str(i) for i in range(10)}
_WS = re.compile(r"\s+")

_TELUGU_LETTER = re.compile(r"[\u0c00-\u0c7f]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")


def clean_text(s: str | None) -> str:
    """NFC, drop zero-width characters, Telugu digits -> ASCII, collapse spaces."""
    if not s:
        return ""
    s = unicodedata.normalize("NFC", s)
    s = s.translate(_INVISIBLE).translate(_TELUGU_DIGITS)
    s = s.replace("\u2026", "...").replace("\u00a0", " ")
    return _WS.sub(" ", s).strip()


def clean_lines(s: str | None) -> list[str]:
    """``clean_text`` of every line of ``s`` (empty lines dropped), faster than
    calling it per line."""
    if not s:
        return []
    s = unicodedata.normalize("NFC", s).translate(_INVISIBLE).translate(_TELUGU_DIGITS)
    s = s.replace("\u2026", "...").replace("\u00a0", " ")
    out = []
    for ln in s.splitlines():
        ln = _WS.sub(" ", ln).strip()
        if ln:
            out.append(ln)
    return out


def norm_key(s: str | None) -> str:
    """Comparison key: letters, marks and digits only (spacing/punctuation-free).

    Telugu vowel signs, virama and anusvara are Unicode marks, so they survive;
    spaces, dots, dashes, quotes, ॥ etc. are dropped.
    """
    s = clean_text(s).lower()
    return "".join(ch for ch in s if unicodedata.category(ch)[0] in "LMN")


# Characters that only show up when a legacy-font glyph run was not decoded
# (Latin-1 supplement / Latin Extended / spacing modifiers / combining marks /
# math symbols / private use area). Curly quotes and dashes are fine.
_MOJIBAKE = re.compile(
    r"[\u0080-\u03ff\u2122\u2200-\u23ff\ue000-\uf8ff\ufb00-\ufb4f]"
)


def looks_like_mojibake(s: str) -> bool:
    return bool(_MOJIBAKE.search(s or ""))


_EMAIL = re.compile(r"\S+@\S+")
_PHONE = re.compile(r"\+?\d[\d\s()-]{7,}\d")
_UPI = re.compile(r"\S+@[A-Za-z]{2,}\b")


def strip_contacts(s: str) -> str:
    """Remove e-mail addresses, UPI ids and phone-number-like digit runs."""
    s = _UPI.sub(" ", s or "")
    s = _EMAIL.sub(" ", s)
    s = _PHONE.sub(" ", s)
    return _WS.sub(" ", s).strip()


def apply_fixes(s: str, fixes: list[tuple[re.Pattern, str]]) -> str:
    for pat, repl in fixes:
        s = pat.sub(repl, s)
    return s


def compile_fixes(items: list[dict] | None) -> list[tuple[re.Pattern, str]]:
    out = []
    for it in items or []:
        out.append((re.compile(it["pattern"]), it.get("replace", "")))
    return out


# ---------------------------------------------------------------------------
# Titles
# ---------------------------------------------------------------------------

# Genre tags appended to TOC titles: "స్వామి కథ ..... (సీరియల్)", "విలువైన క్షణం... కథ".
# A bare tag word is only stripped after a separator (dots, dash, colon, ?/!,
# closing quote) or inside parentheses — "బొమ్మల కథ" keeps its "కథ".
DEFAULT_TAG_WORDS = ["సీరియల్", "కథ", "క్విజ్", "నాటిక", "కవిత", "గేయం", "పాట"]

DEFAULT_PART_PATTERNS = [
    # స్వామి కథ - 5 / చుక్కలతో చక్కని బొమ్మ-2 / కథలపోటీ – 4
    r"^(?P<base>.*\S)\s*[-–—:]\s*(?P<part>\d{1,3})$",
    # ... (5)
    r"^(?P<base>.*\S)\s*\(\s*(?P<part>\d{1,3})\s*\)$",
    # ... 5వ భాగం / ... - 5 వ భాగము
    r"^(?P<base>.*[^\d\s])\s*[-–—:]?\s*(?P<part>\d{1,3})\s*వ?\s*(?:భాగం|భాగము|అధ్యాయం)$",
    # ... భాగం 5 / ... భాగం - 5
    r"^(?P<base>.*\S)\s*[-–—:]?\s*(?:భాగం|భాగము|అధ్యాయం)\s*[-–—:]?\s*(?P<part>\d{1,3})$",
    # 12. ఓం శ్రీ ... / (12) ఓం శ్రీ ... (numbered Ashtottaram names)
    r"^\(?\s*(?P<part>\d{1,3})\s*[.)\]:]\s*(?P<base>\S.*)$",
    # 3 (రామాయణ రహస్యాలు): what is left of "ప్రశ్నోత్తర మాలిక-3 (రామాయణ రహస్యాలు)"
    r"^(?P<part>\d{1,3})\s*[-–—:.]?\s*\(\s*(?P<base>[^()]*[^\d\s()][^()]*?)\s*\)$",
]

# Separators between a series label and a subtitle:
# "బొమ్మల కథ .. పరాధికారము…", "మన చారిత్రక పురుషులు... గాంధీ",
# "ఎడ్యుకేర్ - పంచభూతాలు", "అక్షరమాల : …"
_SUBTITLE_SEP = re.compile(r"^\s*(?:\.{2,}|[-–—:,;|]|\?|!)+\s*")


@dataclass
class TitleParts:
    raw: str
    text: str  # cleaned full title (tags kept)
    base: str  # without genre tags and part number
    part: int | None = None
    tags: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return norm_key(self.base)


def _tag_regexes(tag_words: list[str]) -> list[re.Pattern]:
    alt = "|".join(re.escape(t) for t in tag_words)
    return [
        # "(సీరియల్)" / "( కథ )" anywhere at the end
        re.compile(r"\s*\(\s*(?P<tag>" + alt + r")\s*\)\s*$"),
        # "..... సీరియల్", "- క్విజ్", "? క్విజ్", "” క్విజ్"
        re.compile(
            r"(?:\s*(?:\.{2,}|[-–—:]|[?!”\"’'])\s*)(?P<tag>" + alt + r")\s*$"
        ),
    ]


def split_title(
    raw: str,
    part_patterns: list[re.Pattern] | None = None,
    tag_words: list[str] | None = None,
) -> TitleParts:
    text = clean_text(raw).strip(" ,;")
    text = text.rstrip(" .-–—:,;")
    base = text
    tags: list[str] = []
    tag_res = _tag_regexes(tag_words or DEFAULT_TAG_WORDS)
    changed = True
    while changed:
        changed = False
        for rx in tag_res:
            m = rx.search(base)
            if m and m.start() > 0:
                prefix = base[: m.start()]
                # keep closing quotes that belong to the base
                if m.group(0).lstrip()[:1] in "”\"’'":
                    prefix += m.group(0).lstrip()[0]
                if norm_key(prefix):
                    tags.insert(0, m.group("tag"))
                    base = prefix.rstrip(" .-–—:")
                    changed = True
                    break
    part = None
    pats = part_patterns if part_patterns is not None else compile_part_patterns(None)
    for rx in pats:
        m = rx.match(base)
        if not m:
            continue
        cand = m.group("base").strip(" .-–—:")
        if not norm_key(cand) or not re.search(r"[^\d\W]", cand):
            continue
        try:
            part = int(m.group("part"))
        except (TypeError, ValueError):
            continue
        base = cand
        break
    return TitleParts(raw=raw or "", text=text, base=base, part=part, tags=tags)


def clean_subtitle(
    s: str,
    part_patterns: list[re.Pattern] | None = None,
    tag_words: list[str] | None = None,
) -> TitleParts:
    """Clean the text left after a series label: drop leading separators and
    leading "(సీరియల్)"-style tags, then trailing tags / part numbers."""
    alt = "|".join(re.escape(t) for t in (tag_words or DEFAULT_TAG_WORDS))
    lead = re.compile(r"^\s*(?:(?:\.{2,}|[-–—:,;|])\s*|\(\s*(?:" + alt + r")\s*\)\s*)+")
    s = clean_text(s)
    prev = None
    while prev != s:
        prev = s
        s = lead.sub("", s)
    return split_title(s, part_patterns, tag_words)


def compile_part_patterns(patterns: list[str] | None) -> list[re.Pattern]:
    return [re.compile(p) for p in (patterns or DEFAULT_PART_PATTERNS)]


def unwrap_parens(s: str) -> str:
    """'(చిక్కే లెక్క)' -> 'చిక్కే లెక్క' when one pair of brackets wraps the whole text."""
    s = (s or "").strip()
    while len(s) >= 2 and s[0] == "(" and s[-1] == ")":
        depth = 0
        for ch in s[1:-1]:
            depth += (ch == "(") - (ch == ")")
            if depth < 0:
                return s  # "(a) b (c)": the outer brackets are not a pair
        if depth:
            return s
        s = s[1:-1].strip()
    return s


def key_index_map(s: str) -> tuple[str, list[int]]:
    """Return (norm_key(s), idx) where idx[i] is the position in ``s`` of key char i.

    ``s`` must already be ``clean_text``-ed (so NFC / no ZW chars).
    """
    key_chars: list[str] = []
    idx: list[int] = []
    for i, ch in enumerate(s):
        if unicodedata.category(ch)[0] in "LMN":
            key_chars.append(ch.lower())
            idx.append(i)
    return "".join(key_chars), idx


def prefix_remainder(text: str, alias_key: str) -> str | None:
    """If ``text`` starts with ``alias_key`` (spacing-insensitive) followed by a
    separator, return the remainder (the subtitle, possibly ""). Else None.

    "బొమ్మల కథ .. పరాధికారము" + key("బొమ్మలకథ") -> "పరాధికారము"
    "బొమ్మలకథ"                 + key("బొమ్మలకథ") -> ""
    "బొమ్మలకథలు"               + key("బొమ్మలకథ") -> None (no boundary)
    """
    key, idx = key_index_map(text)
    if not alias_key or not key.startswith(alias_key):
        return None
    if len(key) == len(alias_key):
        return ""
    rest = text[idx[len(alias_key) - 1] + 1 :]
    # A following combining mark means we cut inside an akshara.
    if rest[:1] and unicodedata.category(rest[0])[0] == "M":
        return None
    m = _SUBTITLE_SEP.match(rest)
    if m and m.end() > 0:
        return rest[m.end() :].strip(" .-–—:")
    stripped = rest.lstrip()
    if stripped.startswith("(") or stripped.startswith("“") or stripped.startswith('"'):
        return stripped.strip()
    return None


# ---------------------------------------------------------------------------
# Authors
# ---------------------------------------------------------------------------

ROLE_PREFIXES = {
    # Telugu prefix (key) -> role code used in the JSON
    "రచన": "written",
    "రచయిత": "written",
    "రచయిత్రి": "written",
    "సమర్పణ": "presented",
    "సేకరణ": "collected",
    "సంకలనం": "compiled",
    "కూర్పు": "compiled",
    "అనువాదం": "translated",
    "అనువాదము": "translated",
    "చిత్రం": "illustrated",
    "చిత్రాలు": "illustrated",
    "బొమ్మలు": "illustrated",
}
_ROLE_ALT = "|".join(sorted(map(re.escape, ROLE_PREFIXES), key=len, reverse=True))
_ROLE_RE = re.compile(r"^\s*(?P<role>" + _ROLE_ALT + r")\s*(?:[:ఃః]+|\s-\s)\s*")
# Role words that are never given names may also be followed by a plain space
# when the extractor lost the colon ("బొమ్మలు <name>"). రచన is also a name.
_ROLE_SPACE_RE = re.compile(
    r"^\s*(?P<role>సమర్పణ|సేకరణ|సంకలనం|కూర్పు|అనువాదము|అనువాదం|చిత్రాలు|బొమ్మలు)\s+(?=\S)"
)
_ROLE_KEYS = {norm_key(w) for w in ROLE_PREFIXES}
_ART_BY = re.compile(r"^\s*(?:art|drawing|illustration)s?\s+by\s+", re.I)


def role_word_only(s: str | None) -> bool:
    """'సమర్పణ', 'రచన :' … : a role word with nothing after it."""
    return norm_key(s) in _ROLE_KEYS


def starts_with_role(s: str | None) -> bool:
    """'సమర్పణ : <name>' … : a byline line rather than a title."""
    return bool(_ROLE_RE.match(clean_text(s)))

# Honorifics that mark an adult. Order matters (longer first). They are only
# stripped as whole tokens: "శ్రీను" or "శ్రీదేవి" are names, not "శ్రీ" + name.
ADULT_HONORIFICS = [
    "కీ॥శే॥",
    "కీ.శే.",
    "శ్రీమతి",
    "శ్రీమాన్",
    "శ్రీ",
    "డా॥",
    "డా.",
    "డాక్టర్",
    "ఆచార్య",
    "ప్రొఫెసర్",
    "ప్రొ.",
    "Dr.",
    "Smt.",
    "Sri",
    "Prof.",
]
# Markers that the byline is (or may be) a child's. Never auto-publish these.
CHILD_HONORIFICS = ["కుమారి", "కుమారుడు", "చి॥", "చి.", "మాస్టర్", "బేబి", "బేబీ", "Master", "Baby", "Kum."]
# The same words anywhere in a title, as whole words ("చి. <name> కవితలు");
# "కల్పితకుమారి" (a name ending in కుమారి) does not count.
_CHILD_HONORIFIC_IN_TEXT = re.compile(
    "|".join(
        r"(?:^|(?<=[\s(\[,:;\-–—]))"
        + re.escape(w)
        + ("" if w[-1] in ".॥" else r"(?=$|[\s.,;:)\]\-–—])")
        for w in sorted(CHILD_HONORIFICS, key=len, reverse=True)
    ),
    re.I,
)

ADULT_ROLE_WORDS = [
    "గురువు",
    "గురువులు",
    "బాలవికాస్ గురువు",
    "కన్వీనర్",
    "కో-ఆర్డినేటర్",
    "సంపాదకులు",
    "సంపాదకుడు",
    "సంపాదకవర్గం",
    "ఉపాధ్యాయుడు",
    "ఉపాధ్యాయిని",
    "టీచర్",
    "విశ్రాంత",
    "రిటైర్డ్",
    "అధ్యక్షులు",
    "కార్యదర్శి",
]
ORG_WORDS = ["సేవాసమితి", "సేవా సమితి", "సేవాసంస్థ", "సేవా సంస్థ", "సమితి", "ట్రస్ట్", "సంస్థ", "మండలి"]

# Class / grade / age / Balvikas-group mentions.
CHILD_PATTERNS = [
    r"\d+\s*(?:వ|వ\.)?\s*తరగతి",
    r"తరగతి",
    r"విద్యార్థి(?:ని)?",
    r"(?:ప్రథమ|ద్వితీయ|తృతీయ|మొదటి|రెండవ|మూడవ)\s*(?:వర్గం|వర్గము|గ్రూప్)",
    r"బాలవికాస్\s*(?:గ్రూప్|వర్గం|వర్గము|విద్యార్థి)",
    r"గ్రూప్\s*[-–]?\s*\d|\d\s*వ?\s*గ్రూప్",
    r"\d+\s*(?:సం॥|సంll|సం\.|సంవత్సరాలు|ఏళ్ళు|ఏళ్లు)",
    r"(?:వయస్సు|వయసు)\s*[:-]?\s*\d+",
    r"\b(?:class|std|grade)\s*\d+",
    r"\b\d+\s*(?:st|nd|rd|th)\s*(?:class|std)",
    r"\bage\s*\d+",
]



def child_markers_in_text(text: str, child_patterns: list[re.Pattern] | None = None) -> list[str]:
    """Class / age / group mentions and child honorifics anywhere in a title."""
    cp = child_patterns or [re.compile(p, re.I) for p in CHILD_PATTERNS]
    text = clean_text(text)
    hits = [m.group(0).strip() for rx in cp for m in [rx.search(text)] if m]
    hits += [m.group(0) for m in _CHILD_HONORIFIC_IN_TEXT.finditer(text)]
    return hits


# CHILD_PATTERNS and the child honorifics in one regex, for scanning long texts.
CHILD_TEXT_RE = re.compile(
    "|".join([f"(?:{p})" for p in CHILD_PATTERNS] + [f"(?:{_CHILD_HONORIFIC_IN_TEXT.pattern})"]), re.I
)


def child_marker_spans(text: str, rx: re.Pattern | None = None) -> list[tuple[int, int]]:
    """(start, end) of the class / age / group mentions and child honorifics
    in an already clean_text-ed ``text`` (non-overlapping, left to right)."""
    return [m.span() for m in (rx or CHILD_TEXT_RE).finditer(text)]


# Things captured as "authors" that are not people.
# Substrings: page notes, answers, "to be continued", based-on notes …
JUNK_SUBSTRINGS = [
    "జవాబు",
    "సమాధాన",
    "పేజీ",
    "పేజి",  # the decoder renders పేజీ with a short vowel
    "పేరులో",  # older decoder output for "పేజీలో" (it mapped పేజీ -> పేరు)
    "ఇంకా ఉంది",
    "ఇంకాఉంది",
    "ఇంకావుంది",
    "ఇంకా వుంది",
    "తరువాయి",
    "ఆధారంగా",
    "స్వేచ్ఛానువాద",
    "సంతకం",
    "క్విజ్",
    "పూరించండి",
    "Printed",
    "Published",
]
# Whole words that are section labels, not names.
JUNK_TOKENS = ["వినోదం", "విజ్ఞానం", "భావం", "నీతి", "చివరి", "ఆఖరి", "కథ", "సీరియల్"]
# Locative / dative endings typical of phrases, not names ("బాసరలోని …").
_PHRASE_TOKEN = re.compile(r"(?:లో|లోని|లోనున్న|నుండి|నుంచి|కోసం|తో)$")
_ANON = re.compile(r"^(?:ఒక|ఒకరు|అజ్ఞాత|పేరు\s*లేని)(?:\s|$)")
_INITIAL_TOKEN = re.compile(r"^(?:[^\s.]{1,4}\.)+$")
# Single-word "names" that are really places ("హైదరాబాదు", "గణేశ్‌నగర్").
_PLACE_SUFFIX = re.compile(
    r"(?:నగర్|నగరం|పేట|పురం|పురి|పల్లి|గూడ|గూడెం|బాద్|బాదు|వాడ|వరం|పట్నం|పట్టణం|జిల్లా|మండలం|కోట)$"
)
_REPEAT = re.compile(r"(.)\1{4,}")


@dataclass
class AuthorMention:
    raw: str
    name: str = ""  # cleaned display name, honorifics kept
    bare: str = ""  # name without honorifics (used for the key)
    key: str = ""
    place: str = ""
    role: str = ""  # written / presented / collected / illustrated / ...
    adult_markers: list[str] = field(default_factory=list)
    child_markers: list[str] = field(default_factory=list)
    org: bool = False
    parenthesised: bool = False
    junk: str = ""  # reason code if this is not a person
    weak: bool = False  # single token, no initial/place/honorific: low evidence


def _strip_honorifics(s: str, words: list[str]) -> tuple[str, list[str]]:
    found: list[str] = []
    changed = True
    while changed and s:
        changed = False
        for w in sorted(words, key=len, reverse=True):
            if s.startswith(w):
                rest = s[len(w) :]
                # whole token only: followed by space, dot, ॥, or end
                if w[-1] in ".॥" or not rest or rest[0] in " .॥":
                    found.append(w)
                    s = rest.lstrip(" .")
                    changed = True
                    break
    return s, found


def parse_author(
    raw: str,
    *,
    name_fixes: list[tuple[re.Pattern, str]] | None = None,
    initial_variants: dict[str, str] | None = None,
    place_variants: dict[str, str] | None = None,
    known_titles: set[str] | None = None,
    child_patterns: list[re.Pattern] | None = None,
) -> AuthorMention:
    """Clean one raw author string. Never raises."""
    m = AuthorMention(raw=raw or "")
    s = clean_text(raw)
    if name_fixes:
        s = apply_fixes(s, name_fixes)
    s = strip_contacts(s)
    s = s.strip(" -–—.,;:'\"‘’“”*")

    if not s:
        m.junk = "empty"
        return m
    if looks_like_mojibake(s):
        m.junk = "undecoded_glyphs"
        return m
    if _REPEAT.search(norm_key(s)) or (
        len(set(s.split())) == 1 and len(s.split()) > 2
    ):
        m.junk = "repeated_chars"
        return m

    # "( … )" wrapper: probably a caption / note rather than a byline
    if s.startswith("(") and s.endswith(")"):
        m.parenthesised = True
        s = s[1:-1].strip(" .,")

    # "… - బాబా" quote attribution glued to a caption
    mb = re.search(r"\s[-–—]\s*(బాబా|స్వామి)$", s)
    if mb and mb.start() > 0:
        m.junk = "caption_with_quote"
        return m

    # a role word on its own ("సమర్పణ") is a label, not a person
    if role_word_only(s):
        m.junk = "role_word"
        return m
    # role prefix, possibly repeated by the extractor ("రచన : రచన : …")
    while True:
        mr = _ROLE_RE.match(s) or _ROLE_SPACE_RE.match(s)
        if not mr:
            break
        m.role = m.role or ROLE_PREFIXES[mr.group("role")]
        s = s[mr.end() :]
    if not m.role and _ART_BY.match(s):
        m.role = "illustrated"
        s = _ART_BY.sub("", s)
    s = s.strip(" -–—.,;:'\"‘’“”")
    if not s:
        m.junk = "empty"
        return m
    if role_word_only(s):
        m.junk = "role_word"
        return m

    cp = child_patterns or [re.compile(p, re.I) for p in CHILD_PATTERNS]
    for rx in cp:
        for hit in rx.finditer(s):
            hit_text = hit.group(0).strip()
            if not any(hit_text in c for c in m.child_markers):
                m.child_markers.append(hit_text)

    # name, place  (first comma splits; extra commas belong to the place)
    name, _, place = s.partition(",")
    name = name.strip(" .-–—")
    place = place.strip(" .,-–—")
    # drop class/age mentions from name and place
    for rx in cp:
        name = rx.sub(" ", name)
        place = rx.sub(" ", place)
    # an unclosed bracket is the start of a note cut off by the extractor:
    # "మహబూబ్‌నగర్. (స్వామి పూర్వ" -> "మహబూబ్‌నగర్"
    place = re.sub(r"\s*\([^)]*$", "", place)
    name = _WS.sub(" ", name).strip(" .,-–—()")
    place = _WS.sub(" ", place).strip(" .,-–—()")
    if place_variants:
        for a, b in place_variants.items():
            if norm_key(place) == norm_key(a):
                place = b
                break

    for w in ORG_WORDS:
        if w in name or w in name.replace(" ", ""):
            m.org = True
            break

    # "గారు" suffix (respectful) -> adult marker
    if name.endswith("గారు") and len(name) > 6:
        name = name[: -len("గారు")].strip()
        m.adult_markers.append("గారు")

    bare, adult = _strip_honorifics(name, ADULT_HONORIFICS)
    bare, child = _strip_honorifics(bare, CHILD_HONORIFICS)
    # honorifics may also come after an initial run in odd extractions
    m.adult_markers.extend(adult)
    m.child_markers.extend(child)
    for w in ADULT_ROLE_WORDS:
        if re.search(r"(?:^|\s)" + re.escape(w) + r"(?:\s|$|,)", s):
            m.adult_markers.append(w)

    # normalise initials ("ఎమ్." == "ఎం.", "యస్." == "ఎస్.")
    tokens = re.split(r"(?<=\.)|\s+", bare)
    tokens = [t for t in (t.strip() for t in tokens) if t]
    norm_tokens = []
    for t in tokens:
        if initial_variants:
            core = t.rstrip(".")
            if t.endswith(".") and core in initial_variants:
                t = initial_variants[core] + "."
        norm_tokens.append(t)
    m.name = (" ".join(adult + child) + " " + bare).strip() if (adult or child) else bare
    m.bare = bare
    m.key = norm_key("".join(norm_tokens))
    m.place = place

    # --- junk checks on the cleaned name ---
    if not m.key or len(m.key) < 3:
        m.junk = "too_short"
        return m
    if not _TELUGU_LETTER.search(bare) and not _LATIN_LETTER.search(bare):
        m.junk = "no_letters"
        return m
    for w in JUNK_SUBSTRINGS:
        if w in s:
            m.junk = "note_or_label"
            return m
    toks = {t.strip(".,:;-–—()") for t in s.split()}
    if toks & set(JUNK_TOKENS):
        m.junk = "note_or_label"
        return m
    if known_titles and (
        m.key in known_titles or norm_key(split_title(bare).base) in known_titles
    ):
        m.junk = "title_or_series_name"
        return m
    if _ANON.match(bare):
        m.junk = "anonymous"
        return m
    words = [t for t in bare.split() if not _INITIAL_TOKEN.match(t)]
    if ".." in s or "!" in s or "?" in s:
        m.junk = "sentence"
        return m
    if len(words) > 3 and not m.org:
        m.junk = "phrase"
        return m
    if any(_PHRASE_TOKEN.search(w.rstrip(".,")) for w in words) and not m.org:
        m.junk = "phrase"
        return m
    if re.fullmatch(r"[\d\s./-]+", bare):
        m.junk = "number_or_date"
        return m
    if len(place.split()) > 3:
        m.junk = "phrase"
        return m
    if len(words) == 1 and _PLACE_SUFFIX.search(words[0]) and not adult:
        m.junk = "place_only"
        return m
    if re.search(r"(?:జిల్లా|మండలం)$", bare) and len(words) <= 2 and not place:
        m.junk = "place_only"
        return m

    has_initial = any(_INITIAL_TOKEN.match(t) for t in bare.split()) or bool(
        re.match(r"^(?:[^\s.]{1,4}\.){1,4}", bare)
    )
    if len(words) <= 1 and not has_initial and not place and not adult and not m.role:
        m.weak = True
    return m


def similar(a: str, b: str) -> float:
    """Cheap similarity on keys (0..1) for 'possibly the same person' hints."""
    import difflib

    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
