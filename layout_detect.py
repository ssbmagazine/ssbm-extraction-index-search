"""Choose how to decode every font of an edition from its text statistics.

SSBM PDFs mix three kinds of text runs:

* Anu-encoded Telugu in named fonts (Priyaanka, Brahma, Jyothi, ...) or in
  fonts whose names were anonymised by the PDF writer (``TT3B01O00``,
  ``CIDFont+F4``);
* plain English (Times, Arial, ... and some anonymised fonts too);
* fillers that should never reach the index (``1234567890…`` rulers,
  ``dfdfdf`` / ``bbbbbbbb`` place holders, dingbats).

Font names alone are not enough: the same "Priyaanka" name is Anu 6 in 2005
and Anu 7 in 2024, and 2023/2025 editions hide Telugu behind anonymous names.
So each font of an edition is decoded with every (layout, source) candidate
and the candidate that leaves the fewest non-Telugu leftovers wins.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

from anu_decoder import LAYOUTS, SOURCES, pua_to_cp1252

# Fonts that are always English / symbols, whatever their content looks like.
LATIN_FONT_HINTS = (
    "times",
    "arial",
    "helvetica",
    "courier",
    "algerian",
    "calibri",
    "cambria",
    "verdana",
    "georgia",
    "tahoma",
    "garamond",
    "bookman",
    "century",
    "segoe",
    "myriad",
    "minion",
    "symbol",
)
# Decorative fonts: their "text" is ornaments, never content.
DROP_FONT_HINTS = ("dingbit", "zapfdingbats", "wingdings", "webdings")
# Known Anu-family Telugu font names (display + body). Used as a prior only.
ANU_FONT_HINTS = (
    "priyaanka",
    "ajantha",
    "brahma",
    "manupama",
    "royankee",
    "anu",
    "kranthi",
    "ramana",
    "jyothi",
    "deepika",
    "prabhava",
    "pragathi",
    "pridhvi",
    "dharani",
    "pallavi",
    "vasantha",
    "avanthi",
    "bapu",
    "godavari",
    "krishna",
    "sindhu",
    "srilipi",
)

# Characters that should not survive a correct decode of Anu text (× is a
# real sign: Anu 6 þ, "9 × 12").
LEFTOVER_RE = re.compile(
    r"[A-Za-z\u0080-\u00d6\u00d8-\u00ff\u0100-\u024f\u02b0-\u02ff\u0370-\u03ff"
    r"\u2020-\u2022\u2030-\u203a\u2044\u20ac\u2122\u2200-\u22ff\u25ca\uf8ff\ufb01\ufb02]"
)
# A curly quote with Telugu letters on both sides is a glyph byte read wrong
# (2011-05 "భల’క్తుడు" for భక్తుడు), not punctuation.
INNER_QUOTE_RE = re.compile(r"(?<=[\u0c00-\u0c7f])[\u2018\u2019](?=[\u0c00-\u0c7f])")
_TELUGU = re.compile(r"[\u0c00-\u0c7f]")
# Control and private-use characters: glyphs the PDF could not name (Anu 7
# TT…O00 subsets, see extract_ssbm.fix_nameless_glyphs). Tabs and line feeds
# are left out (they cannot be told from layout); C1 controls and U+F8FF are
# already in LEFTOVER_RE.
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ue000-\uf8fe]")
# One consonant three times (X్X్X) is never Telugu: a vattu glyph decoded
# together with its base consonant (ఇప్ప్పుడు).
_TRIPLED = re.compile(r"([\u0c15-\u0c39])\u0c4d\1\u0c4d\1")
# Linguistically impossible sequences a wrong layout tends to produce.
_INVALID = re.compile(
    r"[\u0c3e-\u0c4c\u0c55\u0c56][\u0c3e-\u0c4c\u0c55\u0c56]"  # two vowel signs
    r"|\u0c4d[\u0c3e-\u0c4c\u0c02\u0c03]"  # virama + vowel sign / anusvara
    r"|(?:^|[\s\"'(\[{.,;:!?\-–—])[\u0c3e-\u0c4d\u0c02\u0c03\u0c55\u0c56]"  # orphan mark
)

# Best candidate score above which a font is not decodable by any layout.
UNDECODABLE_SCORE = 0.15
# Fonts with fewer characters are too short to judge (one stray glyph in a
# 9-character display line would already pass the threshold).
MIN_JUDGED_CHARS = 12
_PUA_RE = re.compile("[\uf020-\uf0ff]")

# 1234567890… rulers (hidden PageMaker grids), repeated place holders.
_DIGIT_RULER = re.compile(r"^\s*(?:\d{10,}\s*)+$")
_REPEAT_FILLER = re.compile(r"^\s*(\S{1,3}?)\1{4,}\S{0,2}\s*$")


def font_kind_hint(font_name: str | None) -> str:
    """Return "drop", "latin", "anu" or "unknown" from the font name."""
    lower = (font_name or "").lower()
    if any(h in lower for h in DROP_FONT_HINTS):
        return "drop"
    if any(h in lower for h in LATIN_FONT_HINTS):
        return "latin"
    if any(h in lower for h in ANU_FONT_HINTS):
        return "anu"
    return "unknown"


def is_filler_text(text: str) -> bool:
    """True for ruler digits and repeated place-holder runs (never content)."""
    t = (text or "").strip()
    if not t:
        return False
    if _DIGIT_RULER.match(t) and "1234567890" in t.replace(" ", ""):
        return True
    if len(t) >= 8 and _REPEAT_FILLER.match(t):
        return True
    return False


def decode_quality(decoded: str) -> dict[str, Any]:
    """Leftover / invalid-sequence statistics for one decoded string.

    ``control`` (control or private-use characters, which a decoded Anu run
    never holds) and ``tripled`` (X్X్X) are reported on their own and do not
    change ``score``, so layout choices stay as they were."""
    body = re.sub(r"\s+", "", decoded or "")
    n = len(body)
    left = len(LEFTOVER_RE.findall(body)) + len(INNER_QUOTE_RE.findall(decoded or ""))
    tel = len(_TELUGU.findall(body))
    invalid = len(_INVALID.findall(decoded or ""))
    return {
        "chars": n,
        "telugu": tel,
        "leftover": left,
        "invalid": invalid,
        "control": len(CONTROL_RE.findall(decoded or "")),
        "tripled": len(_TRIPLED.findall(decoded or "")),
        "leftover_rate": (left / n) if n else 0.0,
        "score": ((left + 2 * invalid) / n) if n else 1.0,
    }


def _non_ascii_letter_share(raw: str) -> float:
    """Share of non-ASCII characters among the letters/symbols of a raw run.

    English runs are ~0; Anu runs (any layout) are well above 0.1 because
    most aksharas live in the upper half of the code page.
    """
    t = pua_to_cp1252(raw or "")
    sig = [c for c in t if not c.isspace() and not c.isdigit() and c not in ".,;:!?()-'\"/"]
    if not sig:
        return 0.0
    return sum(1 for c in sig if ord(c) > 0x7E) / len(sig)


def classify_fonts(
    font_texts: dict[str, list[str]],
    decoder,
    sample_chars: int = 6000,
) -> dict[str, dict[str, Any]]:
    """Decide, per font, whether to decode and with which (layout, source).

    ``font_texts`` maps font name → list of raw span texts in that font.
    Returns font name → {"kind": "anu"|"latin"|"drop", "layout", "source",
    "score", "candidates", "chars", "reason"}.
    """
    plans: dict[str, dict[str, Any]] = {}
    for font, texts in font_texts.items():
        hint = font_kind_hint(font)
        real = [t for t in texts if t.strip() and not is_filler_text(t)]
        chars = sum(len(t) for t in real)
        plan: dict[str, Any] = {
            "kind": "latin",
            "layout": None,
            "source": None,
            "score": None,
            "chars": chars,
            "hint": hint,
            "reason": "",
        }
        if hint == "drop":
            plan.update(kind="drop", reason="decorative font")
            plans[font] = plan
            continue
        if hint == "latin" or not real:
            plan["reason"] = "latin font name" if hint == "latin" else "no content"
            plans[font] = plan
            continue

        # Sample evenly so huge fonts stay cheap to score
        sample: list[str] = []
        budget = 0
        step = max(1, len(real) // 400)
        for t in real[::step]:
            sample.append(t)
            budget += len(t)
            if budget >= sample_chars:
                break
        joined_raw = "\n".join(sample)
        non_ascii = _non_ascii_letter_share(joined_raw)

        cands = []
        for layout in LAYOUTS:
            for source in SOURCES:
                dec = "\n".join(decoder.decode(t, layout=layout, source=source) for t in sample)
                q = decode_quality(dec)
                cands.append(
                    {
                        "layout": layout,
                        "source": source,
                        "score": round(q["score"], 4),
                        "leftover_rate": round(q["leftover_rate"], 4),
                        "telugu": q["telugu"],
                        "chars": q["chars"],
                    }
                )
        cands.sort(key=lambda c: (c["score"], c["source"] != "macroman", c["layout"] != "anu6"))
        best = cands[0]
        plan["candidates"] = cands
        plan["non_ascii_share"] = round(non_ascii, 3)

        looks_anu = best["telugu"] > 0 and best["score"] < UNDECODABLE_SCORE
        if hint == "anu":
            looks_anu = best["telugu"] > 0
        elif non_ascii < 0.08:
            # Anonymous font with (almost) pure ASCII text: English.
            looks_anu = False

        if looks_anu and best["score"] >= UNDECODABLE_SCORE and chars >= MIN_JUDGED_CHARS:
            # Named Anu font, but no candidate decodes it: indexing the output
            # would only add garbage. The text is left out and reported per
            # page (``undecodable_chars``); there is no OCR fallback yet.
            plan.update(kind="undecodable", score=best["score"], reason="no layout decodes cleanly")
        elif looks_anu:
            plan.update(
                kind="anu",
                layout=best["layout"],
                source=best["source"],
                score=best["score"],
                reason="best decode by leftover score",
            )
        else:
            plan["reason"] = "ascii-like content" if non_ascii < 0.08 else "no layout decodes cleanly"
        if any(_PUA_RE.search(t) for t in sample[:50]):
            plan["source_note"] = "symbol font (U+F0xx) folded to Windows-1252"
        plans[font] = plan

    _apply_edition_prior(plans)
    for p in plans.values():
        # still unreadable after the edition prior (2013-05 cover subset of Kranthi)
        if p["kind"] == "anu" and (p["score"] or 0) >= UNDECODABLE_SCORE and p["chars"] >= MIN_JUDGED_CHARS:
            p.update(kind="undecodable", layout=None, source=None, reason="no layout decodes cleanly")
    return plans


def _apply_edition_prior(plans: dict[str, dict[str, Any]], min_chars: int = 400) -> None:
    """Small fonts get the edition's dominant layout unless clearly better off.

    A 20-character display run cannot pick a layout reliably on its own; the
    body font (thousands of characters) can.
    """
    weight: Counter = Counter()
    for p in plans.values():
        if p["kind"] == "anu":
            weight[(p["layout"], p["source"])] += p["chars"]
    if not weight:
        return
    dominant = weight.most_common(1)[0][0]
    for p in plans.values():
        if p["kind"] != "anu" or p["chars"] >= min_chars:
            continue
        if (p["layout"], p["source"]) == dominant:
            continue
        dom = next(
            (c for c in p.get("candidates") or [] if (c["layout"], c["source"]) == dominant),
            None,
        )
        # Keep the font's own pick only when it is clearly better.
        if dom is not None and dom["score"] <= p["score"] + 0.03:
            p.update(layout=dominant[0], source=dominant[1], score=dom["score"], reason="edition prior")


def dominant_plan(plans: dict[str, dict[str, Any]]) -> tuple[str | None, str | None]:
    weight: Counter = Counter()
    for p in plans.values():
        if p["kind"] == "anu":
            weight[(p["layout"], p["source"])] += p["chars"]
    if not weight:
        return None, None
    return weight.most_common(1)[0][0]


def summarize_plans(plans: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Compact, JSON-friendly view for raw_extract.json / quality reports."""
    out = []
    for font, p in sorted(plans.items(), key=lambda kv: -kv[1]["chars"]):
        out.append(
            {
                "font": font,
                "kind": p["kind"],
                "layout": p["layout"],
                "source": p["source"],
                "score": p["score"],
                "chars": p["chars"],
                "reason": p["reason"],
            }
        )
    return out


def iter_spans(page_dict: dict) -> Iterable[dict]:
    for b in page_dict.get("blocks", []):
        if b.get("type") != 0:
            continue
        for line in b.get("lines", []):
            for span in line.get("spans", []):
                yield span
