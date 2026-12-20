"""Parse విషయాలు / TOC pages from decoded edition extracts."""
from __future__ import annotations

import re
from typing import Any

TOC_MARKERS = ("విషయాలు", "పుట సంఖ్య", "క్రమసంఖ్య", "ఈ సంచికలో")
# Later eras (2022+) head the contents table with విషయం / పేజి / క్ర.సం.
TOC_MARKERS_MODERN = ("విషయం", "పేజి", "క్ర.సం", "రచయితల పేర్లు")
SERIES_MARKERS = ("సీరియల్", "సీరియలు", "serial")

# Entry like: title dots/spaces page_number  OR title\npage on next line (already flattened)
_ENTRY_INLINE = re.compile(
    r"^\s*(\d+)\s*[.،.]?\s*(.+?)\s*(?:\.{2,}|\s{2,}|\.+)\s*(\d+)\s*$"
)
_ENTRY_TITLE_ONLY = re.compile(r"^\s*(\d+)\s*[.،.]?\s*(.+?)\s*$")
_PAGE_ONLY = re.compile(r"^\s*(\d{1,3})\s*$")

_VOLUME = re.compile(r"సంపుటి\s*(\d+)")
_ISSUE = re.compile(r"సంచిక\s*(\d+)")


def _page_plain_text(page: dict) -> str:
    parts = []
    for b in page.get("blocks", []):
        t = (b.get("text") or "").strip()
        if t:
            parts.append(t)
    return "\n".join(parts)


def score_toc_page(text: str) -> int:
    score = 0
    for m in TOC_MARKERS:
        if m in text:
            score += 3
    if not any(m in text for m in TOC_MARKERS):
        for m in TOC_MARKERS_MODERN:
            if m in text:
                score += 2
    # Numbered lines suggest TOC
    numbered = len(re.findall(r"^\s*\d+\s*[.]", text, re.M))
    if numbered < 3:
        # page-number-first tables (2014-11: "10 స్వామితో ...")
        page_first = len(re.findall(r"^\s*\d{1,3}(?:\s+\D|\s*$)", text, re.M))
        numbered = max(numbered, page_first // 2)
    score += min(numbered, 10)
    return score


def _index_numbers(text: str) -> list[int]:
    return [int(m.group(1)) for m in re.finditer(r"^\s*(\d{1,2})\s*[.)](?!\d)", text, re.M)]


def find_toc_pages(pages: list[dict]) -> list[int]:
    """Locate the contents page(s).

    The contents table sits near the front (page 1 up to 2016; page 3 or 4
    once cover pages were added) and, in 2002-01, on the back pages. Numbered
    quiz lists elsewhere can look similar, so front/back pages are preferred
    and extra pages are only added when their entry numbers continue the
    sequence (four-page table of the 2020 Gurutarangini special).
    """
    n = len(pages)
    scored = []
    for i, p in enumerate(pages):
        text = _page_plain_text(p)
        s = score_toc_page(text)
        if s < 6:
            continue
        near_front = i < 8
        near_back = i >= n - 4
        has_marker = any(m in text for m in TOC_MARKERS + TOC_MARKERS_MODERN)
        prio = 0 if (near_front and has_marker) else (1 if (near_back and has_marker) else 2)
        scored.append((prio, -s, i, text))
    if not scored:
        return []
    scored.sort()
    best_prio, best_neg, best_i, best_text = scored[0]
    chosen = [best_i]
    by_index = {i: t for _, _, i, t in scored}
    # extend forward / backward over pages continuing the entry numbering
    last = max(_index_numbers(best_text) or [0])
    j = best_i + 1
    while j in by_index:
        nums = _index_numbers(by_index[j])
        if nums and last < min(nums) <= last + 3:
            chosen.append(j)
            last = max(nums)
            j += 1
        else:
            break
    if j == n and best_i >= n - 4:
        # contents started on a back page and continues on page 1 (2005-11)
        j = 0
        while j in by_index and j < best_i:
            nums = _index_numbers(by_index[j])
            if nums and last < min(nums) <= last + 3:
                chosen.append(j)
                last = max(nums)
                j += 1
            else:
                break
    first = min(_index_numbers(best_text) or [1])
    j = best_i - 1
    while j in by_index and first > 1:
        nums = _index_numbers(by_index[j])
        if nums and max(nums) < first and max(nums) >= first - 3:
            chosen.insert(0, j)
            first = min(nums)
            j -= 1
        else:
            break
    return [pages[i]["page_number"] for i in chosen]


def _clean_title(title: str) -> str:
    title = title.strip()
    title = re.sub(r"\s*\.{2,}\s*$", "", title)
    title = re.sub(r"\s+", " ", title)
    return title.strip(" .…")


def _detect_series(title: str) -> str | None:
    lower = title
    for m in SERIES_MARKERS:
        if m in lower:
            # Prefer text before series marker as series name when patterned
            base = re.split(r"\.{2,}|\(", title)[0].strip(" .")
            return base or title
    # Known recurring columns (seed list; extended via series_aliases)
    seeds = (
        "తెలుసుకుందాం",
        "తెలుసుకుందామా",
        "విద్యార్థులారా",
        "స్వామి సందేశం",
        "స్వామి సూక్తులు",
        "సాయిమాట",
        "పద్య సూక్తి",
        "మన చారిత్రక",
        "బొమ్మల కథ",
        "స్వామి కథ",
        "నీతి కథలు",
        "విజ్ఞానం",
        "స్వామితో నా అనుభవం",
    )
    for s in seeds:
        if s in title:
            return s
    return None


def parse_toc_entries(text: str) -> list[dict[str, Any]]:
    """Parse TOC body into ordered entries with start pages.

    Supports:
    - inline: ``1. Title ..... 3``
    - title+page: ``1. Title`` / ``3``
    - split three lines: ``1.`` / ``Title`` / ``3`` (common in PageMaker extracts)
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    skip_exact = {
        "క్రమసంఖ్య",
        "విషయాలు",
        "పుట సంఖ్య",
        "ఈ సంచికలో . . . . .",
        "ఈ సంచికలో",
    }
    monthish = (
        "జనవరి",
        "ఫిబ్రవరి",
        "మార్చి",
        "ఏప్రిల్",
        "మే",
        "జూన్",
        "జూలై",
        "ఆగస్టు",
        "సెప్టెంబర్",
        "అక్టోబర్",
        "నవంబర్",
        "డిసెంబర్",
    )
    entries: list[dict[str, Any]] = []
    i = 0
    index_only = re.compile(r"^\s*(\d{1,2})\s*[.،.]?\s*$")

    while i < len(lines):
        line = lines[i]
        if line in skip_exact or line.startswith("సంపుటి") or line.startswith("సంచిక"):
            i += 1
            continue
        if any(m in line for m in monthish) and len(line) < 40:
            i += 1
            continue
        if "మాసపత్రిక" in line or line.startswith("శ్రీ సత్యసాయి"):
            i += 1
            continue

        m = _ENTRY_INLINE.match(line)
        if m:
            idx, title, page = m.group(1), _clean_title(m.group(2)), int(m.group(3))
            entries.append(
                {
                    "toc_index": int(idx),
                    "title": title,
                    "start_page": page,
                    "series": _detect_series(title),
                }
            )
            i += 1
            continue

        m2 = _ENTRY_TITLE_ONLY.match(line)
        if m2 and i + 1 < len(lines) and _PAGE_ONLY.match(lines[i + 1]):
            title_part = _clean_title(m2.group(2))
            if title_part:
                idx = int(m2.group(1))
                page = int(_PAGE_ONLY.match(lines[i + 1]).group(1))
                entries.append(
                    {
                        "toc_index": idx,
                        "title": title_part,
                        "start_page": page,
                        "series": _detect_series(title_part),
                    }
                )
                i += 2
                continue

        # Three-line: "1." / "Title" / "3"
        m3 = index_only.match(line)
        if m3 and i + 2 < len(lines):
            maybe_title = lines[i + 1]
            maybe_page = lines[i + 2]
            if (
                not index_only.match(maybe_title)
                and not _PAGE_ONLY.match(maybe_title)
                and _PAGE_ONLY.match(maybe_page)
                and len(maybe_title) >= 2
            ):
                idx = int(m3.group(1))
                title = _clean_title(maybe_title)
                page = int(_PAGE_ONLY.match(maybe_page).group(1))
                # Ignore trailing footer page numbers that look like TOC after real entries
                if page <= 200:
                    entries.append(
                        {
                            "toc_index": idx,
                            "title": title,
                            "start_page": page,
                            "series": _detect_series(title),
                        }
                    )
                    i += 3
                    continue

        i += 1

    for j, e in enumerate(entries):
        if j + 1 < len(entries):
            e["end_page"] = max(e["start_page"], entries[j + 1]["start_page"] - 1)
        else:
            e["end_page"] = None
    return entries


def extract_volume_issue(text: str) -> tuple[int | None, int | None]:
    vol = _VOLUME.search(text)
    iss = _ISSUE.search(text)
    return (
        int(vol.group(1)) if vol else None,
        int(iss.group(1)) if iss else None,
    )


# ---------------------------------------------------------------------------
# Entry parsing that works across eras (2002–2026)
# ---------------------------------------------------------------------------

_MONTHS = (
    "జనవరి",
    "ఫిబ్రవరి",
    "మార్చి",
    "ఏప్రిల్",
    "ఏప్రియల్",
    "మే",
    "జూన్",
    "జూలై",
    "జులై",
    "ఆగస్టు",
    "ఆగష్టు",
    "సెప్టెంబర్",
    "సెప్టెంబరు",
    "అక్టోబర్",
    "అక్టోబరు",
    "నవంబర్",
    "నవంబరు",
    "డిసెంబర్",
    "డిసెంబరు",
    "డిశంబర్",
    "డిశంబరు",
)
_MONTH_YEAR = re.compile(r"(?:" + "|".join(_MONTHS) + r")\s*[-–]?\s*\d{4}")
_HEADER_LINE = re.compile(
    r"సంపుటి\s*\d|సంచిక\s*\d|క్ర\.?\s*సం|క్రమసంఖ్య|విషయాలు|విషయ\s*సూచిక"
    r"|పుట\s*సంఖ్య|ఈ\s*సంచికలో|రచయితల\s*పేర్లు|చందా|చిరునామా|రూ॥|రూ\.\s*\d"
)
_LONG_NUMBER = re.compile(r"\d{5,}|\d{3,}[\s-]\d{3,}[\s-]?\d{2,}")
_ADDRESS_LINE = re.compile(r"హైదరాబాద్\s*-\s*\d|Email|@|ఫోన్|Phone|Tel\b")
_HEADER_WORDS = re.compile(
    r"^(?:విషయం|పేజి|పేజీ|పుట|(?:శ్రీ\s*)?సత్యసాయి\s*బాలవికాస్(?:\s*మాసపత్రిక)?|మాసపత్రిక)$"
)
_INDEX = re.compile(r"^\s*(\d{1,2})\s*[.)](?!\d)\s*(.*)$")
_BARE_INDEX = re.compile(r"^\s*\d{1,2}\s*[.)]\s*$")
_PAGE_LINE = re.compile(r"^\s*(\d{1,3})\s*$")
# title text, then the page number; the char before the number must not be
# a digit (years) or a dash (series numbers such as మాలిక - 37)
_TRAILING_PAGE = re.compile(r"^(.*?[^\d\s\-–])\s*(?:\.{2,}|…+)?\s*(\d{1,3})\s*$")
# Words that follow "శ్రీ" in titles (deities, the magazine) rather than in a byline
_SACRED = (
    r"(?:సత్య\s*సాయి|సాయి|రామ|కృష్ణ|గణేశ|గణపతి|మహా|మద్|మత్|భగవ|గురు|షిరిడి|వేంకటేశ్వర"
    r"|వెంకటేశ్వర|సరస్వతి|శ్రీ|హనుమ|శివ|విష్ణు|దత్త|రాఘవేంద్ర|దుర్గ|లక్ష్మీ|అయ్యప్ప|సీతా"
    r"|రాధా|పుట్టపర్తి|బాలవికాస్|భాగవత|ఆది|త్యాగరాజ|అన్నమయ్య|పోతన|వినాయక)"
)
_SACRED_EN = r"(?:Sathya|Satya|Sai|Rama|Krishna|Shirdi|Puttaparthi)"
_HONORIFIC = (
    r"(?:శ్రీమతి|డా\.|డా॥|డాక్టర్|కుమారి|ప్రొ\.|ప్రొఫెసర్|Smt\.?|Dr\.?|Prof\.?"
    r"|Sri\b(?![\s.]*" + _SACRED_EN + r")"
    r"|శ్రీ(?=[\s.])(?![\s.]*" + _SACRED + r"))"
)
_BYLINE_START = re.compile(r"^" + _HONORIFIC)
_INITIALS = re.compile(r"(?:^|\s)(?:[\u0c00-\u0c7f]{1,3}\.\s*){1,4}[\u0c00-\u0c7f]{2,}")
# an honorific after a separator inside a title line: "... మార్గం శ్రీ ఎస్. ..."
_HONORIFIC_AT = re.compile(r"(?<=[\s.…\-–])" + _HONORIFIC)


def _latin_heavy(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    latin = sum(1 for c in letters if c.isascii())
    return latin / len(letters) > 0.5


def _toc_block_lines(page: dict) -> list[tuple[int, list[str]]]:
    """Content lines of a contents page, grouped per block, masthead removed."""
    out = []
    h = page.get("height") or 842.0
    for b in page.get("blocks", []):
        text = (b.get("text") or "").strip()
        if not text:
            continue
        y0, y1 = b["bbox"][1], b["bbox"][3]
        if (y0 > h * 0.85 or y1 < h * 0.1) and _FOLIO_STRIP.sub("", text).isdigit():
            continue  # printed page number of the contents page itself
        lines = []
        for ln in text.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            if _LONG_NUMBER.search(ln):
                continue  # contact and account numbers
            if lines and _BARE_INDEX.match(lines[-1]) and not _PAGE_LINE.match(ln):
                lines.append(ln)  # the title of "N." on its own line, whatever it says
                continue
            if _latin_heavy(ln) and not _INDEX.match(ln):
                continue  # English masthead
            if (_HEADER_LINE.search(ln) or _ADDRESS_LINE.search(ln)) and not _INDEX.match(ln):
                continue
            if _HEADER_WORDS.match(ln) or _MONTH_YEAR.fullmatch(ln.strip(" .")):
                continue
            if _MONTH_YEAR.search(ln) and len(ln) < 30:
                continue
            if set(ln) <= set(". …"):
                continue
            lines.append(ln)
        if lines:
            out.append((b.get("reading_order", 0), lines))
    return out


def _order_blocks(blocks: list[tuple[int, list[str]]]) -> list[str]:
    """Order blocks by the first entry number they hold (columns can come in
    any reading order); blocks without a number follow their predecessor."""
    keyed = []
    key = -1.0
    for pos, (_, lines) in enumerate(blocks):
        first = next((int(m.group(1)) for m in (_INDEX.match(l) for l in lines) if m), None)
        if first is not None:
            key = float(first)
        keyed.append((key, pos, lines))
    keyed.sort(key=lambda t: (t[0], t[1]))
    return [ln for _, _, lines in keyed for ln in lines]


def _tokenize(lines: list[str]) -> list[tuple[str, Any, bool]]:
    """Lines → (kind, value, flag) items: INDEX n / PAGE n / TEXT str.

    The flag marks an INDEX with its title on the same line, and a PAGE
    taken from the end of a text line (inline) rather than a line of its own.
    """
    items: list[tuple[str, Any, bool]] = []
    for ln in lines:
        m = _INDEX.match(ln)
        rest = ln
        if m:
            rest = m.group(2).strip()
            items.append(("INDEX", int(m.group(1)), bool(rest)))
            if not rest:
                continue
        pm = _PAGE_LINE.match(rest)
        if pm:
            items.append(("PAGE", int(pm.group(1)), False))
            continue
        tm = _TRAILING_PAGE.match(rest)
        if tm:
            items.append(("TEXT", tm.group(1), False))
            items.append(("PAGE", int(tm.group(2)), True))
            continue
        items.append(("TEXT", rest, False))
    return items


def _is_byline(text: str) -> bool:
    t = text.strip(" .-–")
    if not t or len(t) > 50:
        return False
    if _BYLINE_START.match(t):
        return True
    return bool(_INITIALS.search(t)) and len(t.split()) <= 5


def _split_inline_byline(title: str) -> tuple[str, str | None]:
    """Split a byline glued to the end of a title (the last honorific wins)."""
    starts = [m.start() for m in _HONORIFIC_AT.finditer(title)]
    if not starts:
        return title, None
    head = title[: starts[-1]].rstrip(" .…-–")
    by = title[starts[-1] :].strip(" .…")
    if len(head) < 2 or len(by) > 45 or len(by.split()) > 6:
        return title, None
    return head, by


# Signs that a name belongs to a child: child honorifics (చి॥, Chi., Master;
# కుమారి / Kum. only as the leading word of a line or after a separator,
# because adult given names end in -కుమారి), a class, group, age or
# "student". Each line of a multi-line context is checked on its own.
CHILD_MARKERS = re.compile(
    r"తరగతి|విద్యార్థి|చి\s*॥|చిll|^\W*చి\s*\.|^\W*కు\s*॥|మాస్టర్"
    r"|(?:^|[:,;(|॥\-–—])[^\S\n]*(?:కుమారి|Kum(?:ari)?\b)"
    r"|బాలవికాస్\s*(?:విద్యార్థి|గ్రూప్|క్లాస్)|గ్రూప్\s*[-–]?\s*\d|గ్రూపు|\d\s*వ?\s*గ్రూప్"
    r"|\d+\s*(?:సం॥|సం\.|సంవత్సరాల|ఏళ్ళ|ఏళ్ల)|వయస్సు|వయసు"
    r"|\b(?:class|std|grade|group)\s*[-–:]?\s*\d|\b\d+\s*(?:st|nd|rd|th)\s*(?:class|std)|\bage\s*\d"
    r"|\bMaster\b|^\W*Chi\b|\bstudent\b",
    re.I | re.M,
)
# Adults that look like children to CHILD_MARKERS, blanked out before it is
# applied: a former student (పూర్వ విద్యార్థి / విద్యార్థిని, పూర్వ బాలవికాస్
# విద్యార్థి, also spelled with ధ) and a head master (హెడ్‌మాస్టర్, Head Master).
_ADULT_LOOKALIKES = re.compile(
    r"పూర్వ[\s\-\u200c]*(?:బాలవికాస్[\s\-\u200c]*)?విద్యార్[థధ]ి"
    r"|హెడ్[\s\-\u200c]*మాస్టర్|\bhead[\s\-]*master\b",
    re.I,
)

# Contents titles of children's columns (their pages carry children's names)
CHILDREN_COLUMN = re.compile(
    r"మీ\s*పేజ[ిీ]|జూనియర్|మీ\s*రచన|బాలవికాస్\s*విద్యార్థ|విద్యార్థిని\s*అనుభవ"
    r"|బాలవికాస్[\s\u200c]*(?:తో|లో)\s*(?:నా|మా)\s*అనుభవ|పిల్లల\s*(?:పేజ|రచన)|బాలల\s*(?:పేజ|రచన)"
    r"|గీసిన\s*చిత్రాలు|children'?s\s*(?:page|corner)|students?'?\s*(?:page|corner)",
    re.I,
)


def is_child_byline(text: str) -> bool:
    return bool(CHILD_MARKERS.search(_ADULT_LOOKALIKES.sub(" ", text or "")))


def is_children_column(title: str) -> bool:
    return bool(CHILDREN_COLUMN.search(title or ""))


def strip_honorific(text: str) -> str:
    """The name without a leading honorific ("శ్రీమతి అ. బ" → "అ. బ")."""
    return re.sub(r"^" + _HONORIFIC + r"[\s.॥]*", "", (text or "").strip(" .-–"))


def is_adult_byline(text: str) -> bool:
    """Bylines with an adult honorific (శ్రీ, శ్రీమతి, డా., ...). Names without
    one, or with a child's honorific (కుమారి, చి॥) or class/group, are often
    children's and are never passed on as authors."""
    t = (text or "").strip(" .-–")
    return bool(_BYLINE_START.match(t)) and not is_child_byline(t)


def parse_toc_lines(lines: list[str], max_page: int | None = None) -> list[dict[str, Any]]:
    """Group tokenized contents lines into entries (index, title, page, bylines)."""
    items = _tokenize(lines)
    groups: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for pos, (kind, val, inline) in enumerate(items):
        if kind == "TEXT" and cur is not None:
            # index printed without its dot ("4 భగవద్గీత", or "8" then the
            # title), once the current entry already has its page
            m = re.match(r"^(\d{1,2})\s+(\D.*)$", str(val))
            has_page = any(k == "PAGE" for k, _, _ in cur["items"])
            if m and int(m.group(1)) == cur["n"] + 1 and has_page:
                cur = {"n": int(m.group(1)), "items": [("TEXT", m.group(2), False)]}
                groups.append(cur)
                continue
        if kind == "PAGE" and cur is not None and not inline and val == cur["n"] + 1:
            nxt = items[pos + 1] if pos + 1 < len(items) else None
            has_page = any(k == "PAGE" for k, _, _ in cur["items"])
            if has_page and nxt and nxt[0] == "TEXT" and not _is_byline(str(nxt[1])):
                cur = {"n": val, "items": []}
                groups.append(cur)
                continue
        if kind == "INDEX":
            # numbers run on by one; tolerate a few skipped (missing lines) and,
            # when the number carries its title, a misprinted jump (10. → 19.)
            step = 12 if inline else 3
            ok = (cur is None and 1 <= val <= 3) or (cur is not None and cur["n"] < val <= cur["n"] + step)
            # the same number printed twice ("11. A … 21", "11. B … 22",
            # 2025-03): a second entry once the first has its page
            repeat = (
                cur is not None
                and val == cur["n"]
                and inline
                and any(k == "PAGE" for k, _, _ in cur["items"])
            )
            if ok or repeat:
                cur = {"n": val, "items": []}
                groups.append(cur)
                continue
            kind, val, inline = "TEXT", f"{val}.", False
        if cur is not None:
            cur["items"].append((kind, val, inline))

    limit = (max_page or 999) + 6

    def _choose(its: list) -> tuple[int | None, list[int]]:
        pos = [i for i, (k, v, _) in enumerate(its) if k == "PAGE" and 1 <= v <= limit]
        if not pos:
            return None, pos
        first = pos[0]
        # "title 2 / 14": an inline number directly followed by a standalone
        # page is part of the title (series numbers)
        if its[first][2] and first + 1 < len(its) and its[first + 1][0] == "PAGE" and first + 1 in pos:
            return first + 1, pos
        return first, pos

    # Contents tables with a byline column ("N." / title / author / page):
    # decide once per edition, so names without an honorific are not glued
    # to titles
    multi = with_by = 0
    for g in groups:
        chosen, _ = _choose(g["items"])
        if chosen is None:
            continue
        pre = [str(v) for k, v, _ in g["items"][:chosen] if k == "TEXT" and str(v).strip()]
        if len(pre) >= 2:
            multi += 1
            with_by += _is_byline(pre[-1])
    byline_column = multi >= 3 and with_by >= 0.5 * multi

    entries: list[dict[str, Any]] = []
    for g in groups:
        its = g["items"]
        chosen, cands = _choose(its)
        if chosen is None:
            continue
        title_parts: list[str] = []
        bylines: list[str] = []
        for i, (k, v, inl) in enumerate(its):
            if i == chosen:
                continue
            if k == "PAGE":
                # an inline number before the real page belongs to the title
                if i < chosen and inl and title_parts:
                    title_parts[-1] = f"{title_parts[-1]} {v}"
                continue
            text = str(v).strip()
            if not text:
                continue
            if title_parts and (byline_column or _is_byline(text)):
                bylines.append(text.strip(" .-–"))
            elif i < chosen:
                title_parts.append(text)
            elif _is_byline(text) or len(text) <= 40:
                bylines.append(text.strip(" .-–"))
        title = _clean_title(" ".join(title_parts))
        title, inline_by = _split_inline_byline(title)
        if inline_by:
            bylines.insert(0, inline_by)
        title = _clean_title(title)
        if not title:
            continue
        entries.append(
            {
                "toc_index": g["n"],
                "title": title,
                "printed_page": its[chosen][1],
                "start_page": its[chosen][1],
                "series": _detect_series(title),
                "bylines": bylines,
                "_page_candidates": [its[i][1] for i in cands],
            }
        )

    # Page numbers run upwards; fix an entry that picked a stray number when
    # another candidate fits between its neighbours
    for i, e in enumerate(entries):
        prev_p = entries[i - 1]["printed_page"] if i else 0
        next_p = entries[i + 1]["printed_page"] if i + 1 < len(entries) else 10**6
        if prev_p <= e["printed_page"] <= next_p:
            continue
        fits = [c for c in e["_page_candidates"] if prev_p <= c <= next_p]
        if fits:
            e["printed_page"] = e["start_page"] = fits[0]
    for e in entries:
        e.pop("_page_candidates", None)
    # numbering typos: keep entry numbers unique and increasing. "1, 3, 3, 4"
    # (2016-03) is a misprinted 2; "10, 11, 11" (2025-03) a misprinted 12.
    for i in range(1, len(entries)):
        prev, e = entries[i - 1], entries[i]
        if e["toc_index"] > prev["toc_index"]:
            continue
        before = entries[i - 2]["toc_index"] if i >= 2 else 0
        if e["toc_index"] == prev["toc_index"] and before < prev["toc_index"] - 1:
            prev["toc_index"] = before + 1
        else:
            e["toc_index"] = prev["toc_index"] + 1
    return entries


_PAGE_FIRST = re.compile(r"^\s*(\d{1,3})\s+(\D.*)$")


def parse_page_first_lines(lines: list[str], max_page: int | None = None) -> list[dict[str, Any]]:
    """Tables that print the page number before the title, without entry
    numbers ("10 స్వామితో ...", or "8" on its own line, then the title)."""
    limit = (max_page or 999) + 6
    entries: list[dict[str, Any]] = []
    pending: int | None = None
    last = 0
    for ln in lines:
        m = _PAGE_FIRST.match(ln)
        pm = _PAGE_LINE.match(ln)
        if pm:
            pending = int(pm.group(1))
            continue
        if m:
            page, title = int(m.group(1)), m.group(2)
        elif pending is not None:
            page, title = pending, ln
        else:
            continue
        pending = None
        title = _clean_title(title)
        if not title or not (last <= page <= limit):
            continue
        last = page
        entries.append(
            {
                "toc_index": len(entries) + 1,
                "title": title,
                "printed_page": page,
                "start_page": page,
                "series": _detect_series(title),
                "bylines": [],
            }
        )
    return entries


# ---------------------------------------------------------------------------
# Printed page numbers vs PDF pages
# ---------------------------------------------------------------------------

_FOLIO_STRIP = re.compile(r"(?:" + "|".join(_MONTHS) + r")|\d{4}|[-–`'’.\s]")


def _page_folio(page: dict) -> int | None:
    """Printed page number of one PDF page (bottom/top band), if visible."""
    h = page.get("height") or 842.0
    cands = list(page.get("folio_candidates") or [])
    for b in page.get("blocks", []):
        y0, y1 = b["bbox"][1], b["bbox"][3]
        if not (y0 > h * 0.82 or y1 < h * 0.12):
            continue
        rest = _FOLIO_STRIP.sub("", b.get("text") or "")
        if rest.isdigit() and len(rest) <= 3:
            cands.append(int(rest))
    cands = [c for c in cands if 0 < c < 400]
    return cands[0] if len(set(cands)) == 1 else None


def detect_page_offset(pages: list[dict]) -> tuple[int, dict[str, Any]]:
    """Most common (PDF page − printed page) over pages showing a folio."""
    votes: dict[int, int] = {}
    seen = 0
    for p in pages:
        f = _page_folio(p)
        if f is None:
            continue
        seen += 1
        off = p["page_number"] - f
        if -2 <= off <= 8:
            votes[off] = votes.get(off, 0) + 1
    if not votes:
        return 0, {"folio_pages": 0, "votes": {}}
    off, n = max(votes.items(), key=lambda kv: (kv[1], -abs(kv[0])))
    info = {"folio_pages": seen, "votes": {str(k): v for k, v in sorted(votes.items())}}
    if n >= 3 and n >= 0.4 * seen:
        return off, info
    return 0, info


_NORM_DROP = re.compile(r"[\s.,;:!?\-–—'\"“”‘’()\[\]…`]+")


def _norm(text: str) -> str:
    return _NORM_DROP.sub("", text or "")


def _title_on_page(title: str, page: dict | None) -> bool:
    if not page:
        return False
    # longest piece between dots/dashes, brackets removed ("శ్రీ ...మహా భారత కథలు")
    parts = re.split(r"\.{2,}|…|\s[-–]\s", re.sub(r"\(.*?\)", "", title))
    key = max((_norm(p) for p in parts), key=len, default="")
    if len(key) < 3:
        return False
    body = _norm(_page_plain_text(page))
    return key[:8] in body


def title_match_rate(entries: list[dict], pages: list[dict], offset: int) -> float:
    by_num = {p["page_number"]: p for p in pages}
    if not entries:
        return 0.0
    hits = sum(1 for e in entries if _title_on_page(e["title"], by_num.get(e["printed_page"] + offset)))
    return hits / len(entries)


def _assign_end_pages(entries: list[dict], total_pages: int) -> None:
    starts = sorted({e["start_page"] for e in entries})
    for e in entries:
        later = [s for s in starts if s > e["start_page"]]
        e["end_page"] = (later[0] - 1) if later else total_pages
        e["end_page"] = max(e["start_page"], min(e["end_page"], total_pages))


def parse_edition_toc(extracted: dict[str, Any]) -> dict[str, Any]:
    pages = extracted.get("pages", [])
    total_pages = extracted.get("total_pages") or len(pages)
    toc_page_nums = find_toc_pages(pages)
    if not toc_page_nums:
        return {
            "toc_pages": [],
            "entries": [],
            "volume": None,
            "issue": None,
            "page_offset": 0,
            "flags": ["toc_missing"],
        }

    by_num = {p["page_number"]: p for p in pages}
    texts = [_page_plain_text(by_num[n]) for n in toc_page_nums]
    combined = "\n".join(texts)
    volume, issue = extract_volume_issue(combined)

    lines: list[str] = []
    for n in toc_page_nums:
        lines.extend(_order_blocks(_toc_block_lines(by_num[n])))
    v2 = parse_toc_lines(lines, max_page=total_pages)
    v2_parser = "v2"
    if len(v2) < 4:
        page_first = parse_page_first_lines(lines, max_page=total_pages)
        if len(page_first) > len(v2):
            v2, v2_parser = page_first, "page_first"
    # Earlier parser as a fallback (kept for the 2002–2005 layouts it was tuned on)
    legacy = parse_toc_entries(combined)
    for e in legacy:
        e.setdefault("printed_page", e["start_page"])
        e.setdefault("bylines", [])

    # Printed page numbers → PDF pages (cover pages shift them in later eras).
    # Each parse is scored by how many titles appear on their pages; the
    # folio offset wins unless another offset matches clearly more titles.
    folio_offset, folio_info = detect_page_offset(pages)
    candidates = sorted({0, folio_offset, 1, 2, 3, 4})

    def _score(entries: list[dict]) -> tuple[int, dict[int, float]]:
        rates = {o: title_match_rate(entries, pages, o) for o in candidates}
        best = max(rates.values()) if rates else 0.0
        off = folio_offset if rates.get(folio_offset, 0) >= best - 0.1 else max(
            rates, key=lambda o: (rates[o], o == 0)
        )
        return off, rates

    off_v2, rates_v2 = _score(v2)
    off_lg, rates_lg = _score(legacy)
    matched_v2 = rates_v2.get(off_v2, 0) * len(v2)
    matched_lg = rates_lg.get(off_lg, 0) * len(legacy)
    if legacy and (not v2 or matched_lg > matched_v2 + 1.5):
        entries, offset, rates, parser = legacy, off_lg, rates_lg, "legacy"
    else:
        entries, offset, rates, parser = v2, off_v2, rates_v2, v2_parser

    for e in entries:
        e["start_page"] = max(1, min(total_pages, e["printed_page"] + offset))
    _assign_end_pages(entries, total_pages)

    flags = []
    if not entries:
        flags.append("toc_parse_failed")
    if entries and rates.get(offset, 0) < 0.3:
        flags.append("toc_titles_not_found")
    return {
        "toc_pages": toc_page_nums,
        "entries": entries,
        "volume": volume,
        "issue": issue,
        "page_offset": offset,
        "page_offset_info": {
            **folio_info,
            "folio_offset": folio_offset,
            "title_match": {str(k): round(v, 3) for k, v in rates.items()},
        },
        "title_match_rate": round(rates.get(offset, 0.0), 3),
        "parser": parser,
        "flags": flags,
    }
