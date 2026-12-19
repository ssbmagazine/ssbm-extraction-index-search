"""Layout coverage and Telugu glyph-composition quality metrics."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from anu_decoder import ANU6_LLA_VATTU

# Telugu consonants (including archaic)
_TELUGU_CONSONANT = r"[క-హౘ-ౚ]"
# Combining vowel signs / anusvara etc.
_TELUGU_MATRA = r"[ా-ౄె-ౌౕౖఁ-ః]"
# Independent vowels that often appear when a gunintam map was missed
_TELUGU_INDEPENDENT_VOWEL = r"[అ-ఌఎ-ఐఒ-ఔ]"

# Latin / leftover Anu bytes that survived decode (excluding whitespace/punct commonly kept)
_LATIN_LEFTOVER = re.compile(r"[A-Za-z\u0080-\u024F\u0370-\u03FF\u2000-\u206F\u20A0-\u20CF]")
# Leftover glyph bytes sit inside Telugu words. English passages, smart
# quotes and dashes are legitimate, so only Latin / Latin-1 / Greek / math
# characters touching a Telugu letter count as undecoded.
_LEFTOVER_CLASS = r"[A-Za-z\u0080-\u00BF\u00C0-\u024F\u0370-\u03FF\u2200-\u22FF\uF000-\uF0FF]"
_TELUGU_LETTER = r"[\u0C00-\u0C7F]"
# A curly quote between two Telugu letters is a misread glyph byte as well
# (2011-05 "భల’క్తుడు"); quotes around a word are not.
_LEFTOVER_IN_TELUGU = re.compile(
    rf"(?<={_TELUGU_LETTER}){_LEFTOVER_CLASS}|{_LEFTOVER_CLASS}(?={_TELUGU_LETTER})"
    rf"|(?<={_TELUGU_LETTER})[\u2018\u2019](?={_TELUGU_LETTER})"
)

# Control characters and private-use code points next to a Telugu letter are
# glyphs the PDF could not name (Anu 7 TT…O00 subsets: ్పు, ృ). The leftover
# class above does not see C0 controls, DEL or most of the private-use area
# (it already has C1 controls and the U+F0xx symbol range, which are left out
# here so nothing counts twice); tabs and line feeds are layout.
_CONTROL_OR_PUA = r"[\x00-\x08\x0B-\x1F\x7F\uE000-\uEFFF\uF100-\uF8FF]"
_CONTROL_IN_TELUGU = re.compile(
    rf"(?<={_TELUGU_LETTER}){_CONTROL_OR_PUA}|{_CONTROL_OR_PUA}(?={_TELUGU_LETTER})"
)
# Telugu never writes one consonant three times (X్X్X): a vattu glyph read
# together with its base consonant (ఇప్ప్పుడు for ఇప్పుడు). Valid Unicode,
# so it is counted on its own.
_TRIPLED_CONSONANT = re.compile(r"([\u0C15-\u0C39])\u0C4D\1\u0C4D\1")

# Consonant immediately followed by independent vowel (split look) — rare in correct Telugu
_SPLIT_INDEPENDENT = re.compile(rf"({_TELUGU_CONSONANT})({_TELUGU_INDEPENDENT_VOWEL})")

# Orphan combining mark at start of token / after space / after punctuation
_ORPHAN_MATRA = re.compile(rf"(^|[\s\u200c\u200d.,;:!?\-—–\"'()])({_TELUGU_MATRA})")

# Consonant + space + matra (decoder left them apart)
_SPLIT_SPACE_MATRA = re.compile(rf"({_TELUGU_CONSONANT})\s+({_TELUGU_MATRA})")
# Consonant + space + virama+consonant (లక్ష ్మ)
_SPLIT_VIRAMA = re.compile(rf"({_TELUGU_CONSONANT})\s+(్{_TELUGU_CONSONANT})")


def misread_vattu(text: str) -> list[str]:
    """ళ-vattu after a consonant other than ళ (డ్ళ, ర్ళ, ల్ళ …).

    Anu 6 types ళ-vattu and డ-vattu with one glyph; the decoder reads it as
    డ-vattu unless it follows ళ. Telugu has no other X్ళ, and Anu 7 output
    never has one, so any X్ళ left in decoded text is a misread glyph and
    counts as a leftover (it used to hide as valid Unicode: బాధపడ్ళాడు).
    """
    return [m.group(0) for m in ANU6_LLA_VATTU.finditer(text or "")]


def control_chars(text: str) -> list[str]:
    """Control / private-use characters next to a Telugu letter (undecoded glyphs)."""
    return _CONTROL_IN_TELUGU.findall(text or "")


def tripled_consonants(text: str) -> list[str]:
    """X్X్X sequences (a vattu glyph decoded with its base consonant)."""
    return [m.group(0) for m in _TRIPLED_CONSONANT.finditer(text or "")]


def analyze_text_glyphs(text: str) -> dict[str, Any]:
    if not text:
        return {
            "char_count": 0,
            "latin_leftover_count": 0,
            "latin_char_count": 0,
            "latin_samples": [],
            "misread_vattu_count": 0,
            "control_char_count": 0,
            "tripled_consonant_count": 0,
            "split_matra_count": 0,
            "split_samples": [],
            "orphan_matra_count": 0,
        }

    control = control_chars(text)
    tripled = tripled_consonants(text)
    latin_matches = _LEFTOVER_IN_TELUGU.findall(text) + misread_vattu(text) + control + tripled
    split_indep = _SPLIT_INDEPENDENT.findall(text)
    split_space = _SPLIT_SPACE_MATRA.findall(text)
    split_virama = _SPLIT_VIRAMA.findall(text)
    orphan = _ORPHAN_MATRA.findall(text)

    split_samples = []
    for a, b in (split_indep + split_space + split_virama)[:20]:
        split_samples.append(f"{a}{b}")

    latin_counter = Counter(latin_matches)
    return {
        "char_count": len(text),
        "latin_leftover_count": len(latin_matches),
        "latin_char_count": len(_LATIN_LEFTOVER.findall(text)),
        "latin_samples": [c for c, _ in latin_counter.most_common(15)],
        "misread_vattu_count": len(misread_vattu(text)),
        "control_char_count": len(control),
        "tripled_consonant_count": len(tripled),
        "split_matra_count": len(split_indep) + len(split_space) + len(split_virama),
        "split_virama_count": len(split_virama),
        "split_samples": split_samples[:15],
        "orphan_matra_count": len(orphan),
    }


def page_layout_coverage(
    raw_text_span_count: int,
    kept_span_count: int,
    raw_text_block_count: int,
    kept_block_count: int,
    dropped_by_header_footer: int,
) -> dict[str, Any]:
    span_drop = 0.0
    if raw_text_span_count > 0:
        span_drop = 1.0 - (kept_span_count / raw_text_span_count)

    flags = []
    # High drop after filters (excluding expected header/footer) is suspicious
    body_raw = max(raw_text_span_count - dropped_by_header_footer, 1)
    body_kept_ratio = kept_span_count / body_raw if body_raw else 1.0
    if body_kept_ratio < 0.75 and raw_text_span_count > 10:
        flags.append("layout_gap")

    return {
        "raw_text_spans": raw_text_span_count,
        "kept_spans": kept_span_count,
        "raw_text_blocks": raw_text_block_count,
        "kept_blocks": kept_block_count,
        "dropped_header_footer_spans": dropped_by_header_footer,
        "span_drop_rate": round(span_drop, 4),
        "body_kept_ratio": round(body_kept_ratio, 4),
        "flags": flags,
    }


def merge_edition_qa(page_reports: list[dict[str, Any]]) -> dict[str, Any]:
    latin = 0
    misread = 0
    control = 0
    tripled = 0
    split = 0
    orphan = 0
    chars = 0
    layout_flags = 0
    latin_counter: Counter = Counter()
    split_counter: Counter = Counter()
    flagged_pages: list[int] = []

    for pr in page_reports:
        g = pr.get("glyphs", {})
        latin += g.get("latin_leftover_count", 0)
        misread += g.get("misread_vattu_count", 0)
        control += g.get("control_char_count", 0)
        tripled += g.get("tripled_consonant_count", 0)
        split += g.get("split_matra_count", 0)
        orphan += g.get("orphan_matra_count", 0)
        chars += g.get("char_count", 0)
        for s in g.get("latin_samples", []):
            latin_counter[s] += 1
        for s in g.get("split_samples", []):
            split_counter[s] += 1
        layout = pr.get("layout", {})
        if layout.get("flags"):
            layout_flags += 1
            flagged_pages.append(pr.get("page_number"))

    flags = []
    if chars > 0 and (latin / chars) > 0.02:
        flags.append("unmapped_glyph")
    if chars > 0 and (split / max(chars, 1)) > 0.005:
        flags.append("glyph_split_matra")
    if layout_flags:
        flags.append("layout_gap")
    if flags:
        flags.append("needs_review")

    return {
        "total_chars": chars,
        "latin_leftover_count": latin,
        "latin_leftover_rate": round(latin / chars, 6) if chars else 0.0,
        "misread_vattu_count": misread,
        "control_char_count": control,
        "tripled_consonant_count": tripled,
        "split_matra_count": split,
        "orphan_matra_count": orphan,
        "pages_with_layout_flags": layout_flags,
        "flagged_pages": flagged_pages,
        "top_latin_samples": [c for c, _ in latin_counter.most_common(20)],
        "top_split_samples": [c for c, _ in split_counter.most_common(20)],
        "flags": flags,
    }


def article_review_flags(
    body: str,
    layout_flagged_pages: list[int] | None = None,
    article_pages: list[int] | None = None,
    toc_title: str | None = None,
    found_title: str | None = None,
    author_confidence: float = 1.0,
) -> list[str]:
    flags: list[str] = []
    g = analyze_text_glyphs(body or "")
    if g["latin_leftover_count"] > 5:
        flags.append("unmapped_glyph")
    if g["split_matra_count"] > 2:
        flags.append("glyph_split_matra")
    if layout_flagged_pages and article_pages:
        if any(p in layout_flagged_pages for p in article_pages):
            flags.append("layout_gap")
    if toc_title and found_title:
        # rough mismatch: very short overlap
        if toc_title.strip() and found_title.strip():
            if toc_title.strip()[:8] not in found_title and found_title.strip()[:8] not in toc_title:
                flags.append("toc_mismatch")
    if author_confidence < 0.5:
        flags.append("author_uncertain")
    if not (body or "").strip():
        flags.append("empty_body")
    if flags:
        flags.append("needs_review")
    return list(dict.fromkeys(flags))
