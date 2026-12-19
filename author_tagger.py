"""Author auto-tagging from right-aligned subheadings and dash attributions.

Privacy rule (until the editors decide otherwise): a name is tagged as an
author only when it carries an adult honorific (శ్రీ, శ్రీమతి, డా., Smt., Dr.
...) or matches an adult contents-page byline of the same edition. Names
without one, names with a child marker (a leading కుమారి, చి॥, Chi., a
class, group, age or "student"; not పూర్వ విద్యార్థి or హెడ్‌మాస్టర్) on the
line or right next to it, and every name in a children's column (మీ పేజి,
జూనియర్స్ ...) are never tagged.
"""
from __future__ import annotations

import re
from typing import Any

from toc_parser import is_adult_byline, is_child_byline, is_children_column, strip_honorific

_DASH_AUTHOR = re.compile(
    r"(?m)^\s*[-–—]{1,2}\s*([^\n\-–—]{2,60}?)\s*\.?\s*$"
)
_INLINE_DASH = re.compile(
    r"[-–—]{1,2}\s*((?:శ్రీమతి|శ్రీ|సా\.?|డా\.?|కుమారి)?\s*[ఁ-౿A-Za-z. ]{2,40})\s*\.?\s*$"
)

# Reject obvious non-authors
_REJECT = re.compile(
    r"(ఇంకావుంది|నీతి|భావం|Printed|Published|సంపాదక|జవాబు|క్విజ్)",
    re.I,
)


def looks_like_child_byline(text: str) -> bool:
    return is_child_byline(text)


def _clean_author_name(name: str) -> str:
    name = name.strip()
    name = re.sub(r"^[-–—\s]+", "", name)
    name = name.strip(" .,-–—")
    return name


def _is_plausible_author(name: str) -> bool:
    name = _clean_author_name(name)
    if len(name) < 2 or len(name) > 50:
        return False
    if _REJECT.search(name):
        return False
    if name.isdigit():
        return False
    if name in {"వినోదం", "విజ్ఞానం", "భావం"}:
        return False
    return True


def authors_from_trailing_dashes(text: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    tail_lines = lines[-12:]

    def _context(i: int) -> str:
        # the dash line and the two lines after it (class / town lines)
        return "\n".join(tail_lines[i : i + 3])

    for i, ln in enumerate(tail_lines):
        m = _DASH_AUTHOR.match(ln)
        if not m:
            continue
        name = _clean_author_name(m.group(1))
        if _is_plausible_author(name):
            found.append(
                {
                    "name": name,
                    "source": "trailing_dash",
                    "confidence": 0.85,
                    "context": _context(i),
                }
            )
    start = max(0, len(tail_lines) - 4)
    for i, ln in enumerate(tail_lines[start:], start):
        m = _INLINE_DASH.search(ln)
        if m and re.match(r"^[-–—]", ln.strip()):
            name = _clean_author_name(m.group(1))
            if _is_plausible_author(name) and not any(a["name"] == name for a in found):
                found.append(
                    {"name": name, "source": "trailing_dash", "confidence": 0.8, "context": _context(i)}
                )
    return found


def _block_context(blocks: list[dict], b: dict) -> str:
    """A block's own text plus the block printed right below it (a class or
    "student" line often sits under the name as a block of its own)."""
    text = b.get("text") or ""
    bb = b.get("bbox") or [0, 0, 0, 0]
    for o in blocks:
        if o is b or o.get("page_number") != b.get("page_number"):
            continue
        ob = o.get("bbox") or [0, 0, 0, 0]
        below = 0 <= ob[1] - bb[3] <= 30
        overlaps = ob[0] < bb[2] and ob[2] > bb[0]
        if below and overlaps:
            text += "\n" + (o.get("text") or "")
    return text


def authors_from_right_subheadings(
    blocks: list[dict],
    page_width: float | None = None,
) -> list[dict[str, Any]]:
    """Short right-aligned blocks near the top of an article (byline)."""
    found: list[dict[str, Any]] = []
    # Prefer blocks already classified
    candidates = [b for b in blocks if b.get("type") == "right_subheading"]
    if not candidates and page_width:
        for b in blocks:
            bbox = b.get("bbox") or [0, 0, 0, 0]
            x0, y0, x1, y1 = bbox
            text = (b.get("text") or "").strip()
            if not text or text.count("\n") > 1:
                continue
            if len(text) > 50:
                continue
            if x0 > page_width * 0.55:
                candidates.append(b)

    for b in candidates[:3]:
        text = (b.get("text") or "").strip()
        name = _clean_author_name(text.split("\n")[0])
        if _is_plausible_author(name):
            found.append(
                {
                    "name": name,
                    "source": "right_subheading",
                    "confidence": 0.75,
                    "bbox": b.get("bbox"),
                    "context": _block_context(blocks, b),
                }
            )
    return found


def merge_authors(*groups: list[dict[str, Any]]) -> tuple[list[str], list[dict], float]:
    """Return unique author names, source records, and max confidence."""
    by_name: dict[str, dict] = {}
    for group in groups:
        for a in group:
            name = _clean_author_name(a["name"])
            if not _is_plausible_author(name):
                continue
            rec = dict(a)
            rec["name"] = name
            prev = by_name.get(name)
            if not prev or rec.get("confidence", 0) > prev.get("confidence", 0):
                by_name[name] = rec
    records = list(by_name.values())
    names = [r["name"] for r in records]
    conf = max((r.get("confidence", 0) for r in records), default=1.0)
    return names, records, conf


def authors_from_toc_title(title: str) -> list[dict[str, Any]]:
    """Occasionally TOC embeds an author after dots (e.g. …శ్రీమతి కల్పిత)."""
    if not title:
        return []
    m = re.search(
        r"(?:\.{2,}|…)\s*((?:శ్రీమతి|శ్రీ|డా\.?|సా\.?)[^.]{2,40})$",
        title.strip(),
    )
    if not m:
        return []
    name = _clean_author_name(m.group(1))
    if _is_plausible_author(name):
        return [{"name": name, "source": "toc_title", "confidence": 0.7}]
    return []


def _name_key(name: str) -> str:
    return re.sub(r"[\s.,]+", "", name or "")


def _overlaps(name: str, others: list[str]) -> bool:
    key = _name_key(name)
    if len(key) < 3:
        return False
    return any(len(o) >= 3 and (key in o or o in key) for o in others)


def is_withheld_name(name: str, withheld_keys: list[str] | None = None) -> bool:
    """Child bylines: child markers in the text, or a match with a contents-page
    byline that carries no adult honorific."""
    return looks_like_child_byline(name) or _overlaps(name, withheld_keys or [])


def withheld_keys(bylines: list[str]) -> list[str]:
    return [_name_key(b) for b in bylines]


def _matches_adult(name: str, adult_bylines: list[str]) -> bool:
    """Same name as an adult contents-page byline, honorifics aside (the page
    often prints "అ. బ, ఊరు" where the contents page has "శ్రీమతి అ. బ")."""
    key = _name_key(strip_honorific(name))
    if len(key) < 4:
        return False
    for b in adult_bylines:
        a = _name_key(strip_honorific(b))
        if len(a) >= 4 and (key == a or key.startswith(a)):
            return True
    return False


def is_publishable_author(
    name: str,
    adult_bylines: list[str] | None = None,
    withheld: list[str] | None = None,
    context: str | None = None,
) -> bool:
    """The privacy gate for every author name that leaves this module.

    Kept only with an adult honorific or when it is the name of an adult
    contents-page byline (``adult_bylines``, raw strings); never when it
    matches a withheld byline (``withheld``, keys), or the name or the lines
    around it (``context``) show a child marker.
    """
    if is_withheld_name(name, withheld) or looks_like_child_byline(context or ""):
        return False
    return is_adult_byline(name) or _matches_adult(name, adult_bylines or [])


def tag_article_authors(
    article_blocks: list[dict],
    body_text: str,
    page_width: float | None = None,
    toc_title: str | None = None,
    toc_bylines: list[str] | None = None,
    withheld_bylines: list[str] | None = None,
    adult_bylines: list[str] | None = None,
) -> dict[str, Any]:
    """Authors from the article page plus the contents-page bylines.

    ``toc_bylines`` are this entry's contents-page names with an adult
    honorific (శ్రీ, శ్రీమతి, డా., ...); ``adult_bylines`` the same for the
    whole edition. ``withheld_bylines`` are the edition's contents-page names
    without one, often children's. Every candidate passes
    ``is_publishable_author``; a children's column gets no authors at all.
    """
    if is_children_column(toc_title or ""):
        return {"authors": [], "author_sources": [], "author_confidence": 1.0}
    right = authors_from_right_subheadings(article_blocks, page_width)
    dashes = authors_from_trailing_dashes(body_text)
    from_toc = authors_from_toc_title(toc_title or "")
    from_toc_bylines = [
        {"name": _clean_author_name(b), "source": "toc_byline", "confidence": 0.9}
        for b in (toc_bylines or [])
    ]
    withheld = [_name_key(b) for b in (withheld_bylines or [])]
    adult = list(adult_bylines or toc_bylines or [])

    def _keep(group: list[dict]) -> list[dict]:
        kept = []
        for a in group:
            if is_publishable_author(a["name"], adult, withheld, a.get("context")):
                a = {k: v for k, v in a.items() if k != "context"}
                kept.append(a)
        return kept

    names, sources, conf = merge_authors(
        _keep(from_toc_bylines), _keep(right), _keep(dashes), _keep(from_toc)
    )
    return {
        "authors": names,
        "author_sources": sources,
        "author_confidence": conf,
    }
