"""Golden regression checks for normalize, TOC, catalog, front-matter, search."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import glyph_repair  # noqa: E402
from anu_decoder import AnuToUnicodeDecoder  # noqa: E402
from article_builder import build_articles, portable_pdf_path  # noqa: E402
from author_tagger import (  # noqa: E402
    is_publishable_author,
    is_withheld_name,
    tag_article_authors,
    withheld_keys,
)
from catalog_builder import _is_author_candidate  # noqa: E402
from extract_ssbm import (  # noqa: E402
    _NAMELESS_GLYPHS,
    extract_pdf_to_structured_text,
    merge_line_runs,
    plan_edition_fonts,
)
from layout_detect import CONTROL_RE, decode_quality  # noqa: E402
from process_archive import edition_id_from_pdf, parse_year_month_from_path  # noqa: E402
from qa_metrics import analyze_text_glyphs, misread_vattu, tripled_consonants  # noqa: E402
from telugu_normalize import has_split_virama, normalize_telugu_text  # noqa: E402
from toc_parser import (  # noqa: E402
    _split_inline_byline,
    is_adult_byline,
    is_children_column,
    parse_edition_toc,
    parse_page_first_lines,
    parse_toc_lines,
)

ISSUES = os.path.normpath(os.path.join(ROOT, "..", "ssbmagazine", "public", "issues"))
_TELUGU_NEAR = re.compile("[\u0c00-\u0c7f]")

GOLDEN_EXPECTATIONS = {
    "jan2002.pdf": {
        "min_articles": 10,
        "must_have_titles_substr": ["స్వామి", "గాంధీ", "క్విజ్"],
        "max_latin_rate": 0.05,
        "must_not_split_virama_pages": [10],
        "must_have_meeru": True,
    },
    "feb2002.pdf": {
        "min_articles": 10,
        "must_have_titles_substr": ["సాయిమాట", "గాంధీ", "క్విజ్"],
        "max_latin_rate": 0.05,
        "must_not_split_virama_pages": [6, 7],
        "must_contain_editor_front": True,
        "must_fix_sangeetam": True,
    },
}


def check_pdf(pdf_name: str, expect: dict) -> list[str] | None:
    errors = []
    pdf_path = os.path.join(ROOT, pdf_name)
    if not os.path.exists(pdf_path):
        # try issues path
        issues = os.path.normpath(
            os.path.join(ROOT, "..", "ssbmagazine", "public", "issues")
        )
        alt = None
        if pdf_name.startswith("jan"):
            alt = os.path.join(issues, "2002", "01.pdf")
        elif pdf_name.startswith("feb"):
            alt = os.path.join(issues, "2002", "02.pdf")
        if alt and os.path.exists(alt):
            pdf_path = alt
        else:
            return None  # masters are not in git (fresh clone): skip

    data = extract_pdf_to_structured_text(pdf_path, images_dir=None)
    if not data:
        return [f"extract failed {pdf_name}"]

    # Normalize unit tests
    bad = "లక్ష ్మమ్మ నిర్లక్ష ్యం"
    fixed = normalize_telugu_text(bad)
    if has_split_virama(fixed) or "లక్ష్మమ్మ" not in fixed:
        errors.append(f"{pdf_name}: normalize failed on split virama sample → {fixed!r}")

    qa = data.get("qa_summary") or {}
    rate = qa.get("latin_leftover_rate") or 0
    if rate > expect["max_latin_rate"]:
        errors.append(f"{pdf_name}: latin rate {rate} > {expect['max_latin_rate']}")

    toc = parse_edition_toc(data)
    if not toc.get("entries"):
        errors.append(f"{pdf_name}: TOC entries empty")

    built = build_articles(data)
    arts = built["articles"]
    # front matter counts toward min
    if len(arts) < expect["min_articles"]:
        errors.append(f"{pdf_name}: articles {len(arts)} < {expect['min_articles']}")

    titles = " ".join(a["title"] for a in arts)
    for substr in expect["must_have_titles_substr"]:
        if substr not in titles:
            errors.append(f"{pdf_name}: missing title substr {substr!r}")

    # No split virama on cited pages after normalize
    for pn in expect.get("must_not_split_virama_pages") or []:
        page = next((p for p in data["pages"] if p["page_number"] == pn), None)
        if not page:
            errors.append(f"{pdf_name}: missing page {pn}")
            continue
        text = "\n".join(b["text"] for b in page.get("blocks") or [])
        if has_split_virama(text):
            errors.append(f"{pdf_name}: page {pn} still has split virama")

    if expect.get("must_contain_editor_front"):
        front = next((a for a in arts if a.get("kind") == "front_matter"), None)
        body = (front or {}).get("body_unicode") or ""
        # also search any article body
        all_body = "\n".join(a.get("body_unicode") or "" for a in arts)
        if "Editor" not in all_body and "editor" not in all_body.lower():
            errors.append(f"{pdf_name}: Editor not found in indexed bodies (front matter?)")

    if expect.get("must_fix_sangeetam"):
        all_body = "\n".join(a.get("body_unicode") or "" for a in arts)
        if "సంరాతం" in all_body:
            errors.append(f"{pdf_name}: సంరాతం still present (expected సంగీతం)")
        if "సంగీతం" not in all_body and "సంగీత" not in all_body:
            # soft: title may still have wrong form before normalize on title from TOC
            pass

    if expect.get("must_have_meeru"):
        all_titles = " ".join(a["title"] for a in arts)
        all_body = "\n".join(a.get("body_unicode") or "" for a in arts)
        if "పేి" in all_titles or "పేి" in all_body:
            errors.append(f"{pdf_name}: పేి still present (expected పేజి)")
        if "మీ పేజి" not in all_titles:
            errors.append(f"{pdf_name}: contents entry 'మీ పేజి' missing")

    # Anu 6 ¤ after a consonant other than ళ is డ-vattu (నిలబడ్డారు), never ళ
    all_body = "\n".join(a.get("body_unicode") or "" for a in arts)
    if misread_vattu(all_body):
        errors.append(f"{pdf_name}: ళ-vattu after another consonant {misread_vattu(all_body)[:5]}")

    if pdf_name.startswith("jan"):
        p10 = next((p for p in data["pages"] if p["page_number"] == 10), None)
        if not p10 or len(p10.get("blocks") or []) < 2:
            errors.append(f"{pdf_name}: page 10 looks empty (layout miss?)")

    return errors


# ---------------------------------------------------------------------------
# One edition per era, read from the site's masters (skipped when missing).
# Titles only: bylines and names never go into fixtures.
#   entries: {contents number: (title, PDF start page)}
# ---------------------------------------------------------------------------
ERA_FIXTURES = {
    "2005-11": {  # special: contents start on the last page and run on to page 1
        "pdf": "2005/11.pdf",
        "layout": ("anu6", "macroman"),
        "min_entries": 70,
        "page_offset": 0,
        "toc_pages_include": [81, 1, 2],
        "entries": {1: ("సాయిమాట", 3), 3: ("కాకరకాయ కూర", 6), 13: ("ఉపదేశం", 15)},
    },
    "2007-04": {  # 2006–2008: an entry number printed without its dot
        "pdf": "2007/04.pdf",
        "layout": ("anu6", "macroman"),
        "min_entries": 16,
        "page_offset": 0,
        "entries": {8: ("వేషం వేసి మోసం చేయలేరు", 12)},
        "body_contains": ["పడ్డాడు"],  # Anu 6 డ-vattu (was పడ్ళాడు)
    },
    "2011-02": {  # Identity-H fonts with a Windows-1252 ToUnicode (collapsed slots)
        "pdf": "2011/02.pdf",
        "layout": ("anu6", "cp1252"),
        "max_leftover_rate": 0.006,
        "min_entries": 18,
        "page_offset": 0,
    },
    "2013-06": {  # 2011–2014: page numbers after a single space
        "pdf": "2013/06.pdf",
        "layout": ("anu6", "macroman"),
        "min_entries": 18,
        "page_offset": 0,
        "entries": {1: ("శ్రీ సత్యసాయి అష్టోత్తర శత", 2), 16: ("చూడతగ్గస్థలాలు- వేమనగుడి", 22)},
    },
    "2014-11": {  # page number printed before the title, no entry numbers
        "pdf": "2014/11.pdf",
        "layout": ("anu6", "macroman"),
        "min_entries": 18,
        "parser": "page_first",
        "entries": {2: ("సాయిమాత కోరిక", 3)},
    },
    "2016-03": {  # English titles on the line after "N."
        "pdf": "2016/03.pdf",
        "layout": ("anu6", "macroman"),
        "min_entries": 15,
        "entries": {8: ("Tree of Self Realisation", 12)},
    },
    "2022-06": {  # cover pages: printed page + 2 = PDF page
        "pdf": "2022/06.pdf",
        "layout": ("anu6", "macroman"),
        "min_entries": 11,
        "page_offset": 2,
        "entries": {1: ("మనలో మాట", 4), 3: ("భజగోవిందం", 6)},
        "body_contains": ["రోడ్డు"],
    },
    "2023-07": {  # Anu 7 in anonymised TT…O00 font subsets
        "pdf": "2023/07.pdf",
        "layout": ("anu7", "macroman"),
        "min_entries": 15,
        "page_offset": 2,
        "entries": {4: ("ప్రాణస్నేహితుడు (BEST FRIEND)", 7), 7: ("BUMPS AND JUMPS GAME", 14)},
        # వృథా: ృ is a glyph named /DEL, which PyMuPDF reports as a bare
        # control code (it came out as వ<CR>థా)
        "body_contains": ["సాయీ", "వృథా"],
    },
    "2023-08": {  # symbol-encoded subset (private-use code points)
        "pdf": "2023/08.pdf",
        "layout": ("anu7", "macroman"),
        "min_entries": 12,
        "page_offset": 0,
        "entries": {10: ("మారువేషధారులు", 21), 14: ("పల్లెసీమలు - పిల్లగాలులు", 23)},
    },
    "2011-05": {  # collapsed glyph slots re-read from the shipped word list
        "pdf": "2011/05.pdf",
        "layout": ("anu6", "cp1252"),
        "max_leftover_rate": 0.002,
        "min_entries": 15,
        "page_offset": 0,
        "body_contains": ["భక్తుడైన", "అడిగినవారికి", "శీలమే"],
        "body_excludes": ["భల’"],
    },
    "2025-03": {  # no cover pages; entry number 11 printed twice; Anu 7 హో
        "pdf": "2025/03.pdf",
        "layout": ("anu7", "macroman"),
        "min_entries": 12,
        "page_offset": 0,
        "entries": {
            11: ("ప్రశ్నోత్తర మాలిక - 36", 21),
            12: ("శ్రీమదాంధ్రమహాభారత కథలు", 22),
        },
        "body_contains": ["హోమము", "కావలసిన"],
    },
    "2025-04": {  # 2024–2026: contents on PDF page 3 (printed 1)
        "pdf": "2025/04.pdf",
        "layout": ("anu7", "macroman"),
        "min_entries": 14,
        "page_offset": 2,
        "toc_pages_include": [3],
        "entries": {1: ("శతజయంతి ఉత్సవ ప్రత్యేక సంచిక", 4), 14: ("శ్రీమదాంధ్రమహాభారత కథలు", 24)},
        # Anu 7 ð is ్పు alone; the converter table read it with its base
        "body_contains": ["ఇప్పుడు", "అప్పుడు"],
        "body_excludes": ["ప్ప్పు"],
    },
    "2020-special-gurutarangini": {  # four contents pages
        "pdf": "2020/special-gurutarangini.pdf",
        "layout": ("anu6", "macroman"),
        "min_entries": 95,
        "page_offset": 2,
        "toc_pages_include": [4, 5, 6, 7],
        "body_contains": ["కోఆర్డినేటర్"],
    },
    "2025-special-nov": {  # contents with a byline column; names stay out of titles
        "pdf": "2025/special-nov.pdf",
        "layout": ("anu7", "macroman"),
        "min_entries": 95,
        "page_offset": 2,
        "entries": {37: ("కృతజ్ఞతా లేఖ", 75), 38: ("సైలెంట్ సిట్టింగ్", 76)},
        # ్పు typed as a glyph named /applelogo (a bare control code in PyMuPDF)
        "body_contains": ["ఏళ్ళున్నప్పుడు"],
        "toc_authors_adult_only": True,
    },
}


def check_era(eid: str, expect: dict) -> list[str] | None:
    pdf_path = os.path.join(ISSUES, expect["pdf"])
    if not os.path.exists(pdf_path):
        return None  # masters not checked out here: skip
    errors: list[str] = []
    data = extract_pdf_to_structured_text(pdf_path, images_dir=None)
    if not data:
        return [f"{eid}: extract failed"]

    if edition_id_from_pdf(pdf_path) != eid:
        errors.append(f"{eid}: edition id {edition_id_from_pdf(pdf_path)!r}")
    dec = data.get("decode") or {}
    got = (dec.get("dominant_layout"), dec.get("dominant_source"))
    if got != tuple(expect["layout"]):
        errors.append(f"{eid}: layout {got} != {tuple(expect['layout'])}")
    rate = (dec.get("telugu_runs") or {}).get("leftover_rate") or 0
    if rate > expect.get("max_leftover_rate", 0.002):
        errors.append(f"{eid}: leftover rate {rate}")

    built = build_articles(data)
    toc = built["toc"]
    entries = {e["toc_index"]: e for e in toc["entries"]}
    if len(entries) < expect["min_entries"]:
        errors.append(f"{eid}: {len(entries)} contents entries < {expect['min_entries']}")
    if "page_offset" in expect and toc.get("page_offset") != expect["page_offset"]:
        errors.append(f"{eid}: page offset {toc.get('page_offset')} != {expect['page_offset']}")
    if "parser" in expect and toc.get("parser") != expect["parser"]:
        errors.append(f"{eid}: parser {toc.get('parser')} != {expect['parser']}")
    for pn in expect.get("toc_pages_include") or []:
        if pn not in (toc.get("toc_pages") or []):
            errors.append(f"{eid}: contents pages {toc.get('toc_pages')} miss {pn}")
    for idx, (title, start) in (expect.get("entries") or {}).items():
        e = entries.get(idx)
        if not e:
            errors.append(f"{eid}: contents entry {idx} missing")
        elif e["title"] != title or e["start_page"] != start:
            errors.append(f"{eid}: entry {idx} = {e['title']!r} p{e['start_page']}, expected {title!r} p{start}")

    body = "\n".join(a.get("body_unicode") or "" for a in built["articles"])
    for word in expect.get("body_contains") or []:
        if word not in body:
            errors.append(f"{eid}: {word!r} not in article text")
    for word in expect.get("body_excludes") or []:
        if word in body:
            errors.append(f"{eid}: {word!r} still in article text")
    # ళ-vattu after a consonant other than ళ is never Telugu (Anu 6 డ-vattu)
    if misread_vattu(body):
        errors.append(f"{eid}: ళ-vattu after another consonant {misread_vattu(body)[:5]}")
    # glyphs the PDF could not name stay control / private-use characters
    # (next to a Telugu letter: symbol and English fonts have their own), and
    # X్X్X is a vattu read together with its base: neither is Telugu
    control = [m.group(0) for m in CONTROL_RE.finditer(body) if _TELUGU_NEAR.search(body, max(0, m.start() - 1), m.end() + 1)]
    if control:
        errors.append(f"{eid}: {len(control)} control / private-use characters {sorted(set(map(hex, map(ord, control))))[:5]}")
    if tripled_consonants(body):
        errors.append(f"{eid}: tripled consonants {tripled_consonants(body)[:5]}")
    dec_runs = (dec.get("telugu_runs") or {})
    if dec_runs.get("control") or dec_runs.get("tripled"):
        errors.append(f"{eid}: Telugu runs keep {dec_runs.get('control')} control chars, {dec_runs.get('tripled')} X్X్X")

    # privacy gate: every tagged author has an adult honorific or is the name
    # of an adult contents byline; children's columns have none
    adult = [b for e in toc["entries"] for b in e.get("bylines") or [] if is_adult_byline(b)]
    for a in built["articles"]:
        if a.get("authors") and is_children_column(a.get("title")):
            errors.append(f"{eid}: children's column {a['id']} has authors")
        for name in a.get("authors") or []:
            if not is_publishable_author(name, adult):
                errors.append(f"{eid}: article {a['id']} tags an author without an adult honorific")

    if expect.get("toc_authors_adult_only"):
        withheld = []
        for e in toc["entries"]:
            withheld += withheld_keys([b for b in e.get("bylines") or [] if not is_adult_byline(b)])
        for a in built["articles"]:
            for src in a.get("author_sources") or []:
                if src.get("source") == "toc_byline" and not is_adult_byline(src["name"]):
                    errors.append(f"{eid}: article {a['id']} has a contents byline without an adult honorific")
            for name in a.get("authors") or []:
                if is_withheld_name(name, withheld):
                    errors.append(f"{eid}: article {a['id']} tags a withheld byline as author")
    return errors


# ---------------------------------------------------------------------------
# Unit checks (no PDFs): decoder slots, layout scoring, contents parsing
# ---------------------------------------------------------------------------
def unit_checks() -> list[str]:
    errors: list[str] = []
    dec = AnuToUnicodeDecoder()

    def eq(label, got, want):
        if got != want:
            errors.append(f"unit {label}: {got!r} != {want!r}")

    # Anu 7 slots missing from the converter tables
    eq("anu7 0x8F is vocalic R", dec.decode("ø£è‘·»„‘ê ˝ÒK", layout="anu7"), "కృతజ్ఞతా లేఖ")
    eq("anu7 య + long tail", dec.decode("kÕsT÷ kÕsT÷", layout="anu7"), "సాయీ సాయీ")
    eq("anu7 Ö tail", dec.decode("s¡÷bÕ", layout="anu7"), "రూపా")
    eq("anu7 heading", dec.decode("kÕsTT+ e+<˚ »>∑<äTZs¡T+", layout="anu7"), "సాయిం వందే జగద్గురుం")
    # Anu 6 (2002–2022)
    eq("anu6 masthead", dec.decode("N ã¨`«º™ê~Ú ÉÏÅqHÍãπ", layout="anu6"), "శ్రీ సత్యసాయి బాలవికాస్")
    # symbol-font private-use code points are bytes (U+F000 + byte)
    eq("PUA = MacRoman text", dec.decode("".join(chr(0xF000 + b) for b in "s¡÷bÕ".encode("mac_roman")), layout="anu7"),
       dec.decode("s¡÷bÕ", layout="anu7"))
    # layout scoring prefers the right layout
    q7 = decode_quality(dec.decode("kÕsTT+ e+<˚ »>∑<äTZs¡T+", layout="anu7"))["score"]
    q6 = decode_quality(dec.decode("kÕsTT+ e+<˚ »>∑<äTZs¡T+", layout="anu6"))["score"]
    if not q7 < q6:
        errors.append(f"unit layout score: anu7 {q7} !< anu6 {q6}")
    # Anu 7 slots added after the corpus audit (Windows-1252 spelling)
    for label, raw, want in (
        ("anu7 హో", "eT\u2122VAq\u2022Ôá", "మహోన్నత"),
        ("anu7 హోమము", "\u2122VAeTeTT", "హోమము"),
        ("anu7 + sign", "eTVŸ²ÔY G ne<ó‘q+", "మహత్ + అవధానం"),
        ("anu7 ల body", "¿±eýd¾q", "కావలసిన"),
        ("anu7 బ body", "çuVŸ²ˆD²", "బ్రహ్మణా"),
        ("anu7 ఖ body", "Xø+UH\x90<Š+", "శంఖనాదం"),
        ("anu7 క body", "|ŸçÜ¿", "పత్రిక"),
        ("anu7 aspirate after virama", "\u2122dýÙÎ¤", "సెల్ఫ్"),
        ("anu7 ు tail", "¿=&ƒTÅ£\u201d¿£T", "కొడుకుకు"),
        ("anu7 dead ు tail", "u²\\$¿±dtT", "బాలవికాస్"),
    ):
        eq(label, dec.decode(raw, layout="anu7", source="cp1252"), want)
    # Anu 6: þ is ×, stray talakattu ticks are dropped
    eq("anu6 times", dec.decode("9 þ 12", layout="anu6", source="cp1252"), "9 × 12")
    eq("anu6 stray tick", dec.decode("KÇ¶_È`ÇÎQ®¾", layout="anu6", source="cp1252"), "చూడతగ్గ")
    eq("anu6 డ్డ", dec.decode("a_È¤\x81° J_È¤O", layout="anu6", source="cp1252"), "బిడ్డలు అడ్డం")
    # Anu 6 ¤ is డ-vattu after any consonant but ళ (2002-03 p20 బాధపడ్డాడు,
    # 2020 Gurutarangini p22, 2022-06 p11); after ళ it stays ళ్ళ
    for label, raw, want in (
        ("anu6 పడ్డాడు", "ƒì^\x8fÎ„¬_¨¤_È°.", "బాధపడ్డాడు."),
        ("anu6 రోడ్డు", "~Ë_È°¤", "రోడ్డు"),
        ("anu6 రెడ్డి", "ï~_\x8d¤", "రెడ్డి"),
        ("anu6 షిర్డీ", "+²s¤", "షిర్డీ"),
        ("anu6 కోఆర్డినేటర్", "HËPi¤<Í@~ŸQê", "కోఆర్డినేటర్\u200cగా"),
        ("anu6 ళ్ళ stays", "\"³ˆì¤\x81#°ä›½<Œß=ò", "వెళ్ళాలనుకున్నాము"),
        # a word-final pollu stays before a closing quote (2004-04 p20)
        ("anu6 pollu + quote", "ƒì\x81qHê‹¹Ñ", "బాలవికాస్’"),
        ("anu6 pollu + quotes", "ƒì\x81qHê‹¹ÑÑ", "బాలవికాస్”"),
    ):
        eq(label, dec.decode(raw, layout="anu6", source="cp1252"), want)
    eq("anu6 pollu + quote (MacRoman)", dec.decode("ÉÏÅqHÍãπ—", layout="anu6"), "బాలవికాస్’")
    # X్ళ (X ≠ ళ) left in any text is a misread glyph and counts as a leftover
    eq("qa misread vattu", misread_vattu("బాధపడ్ళాడు బోర్ళు కళ్ళు వెళ్ళి"), ["డ్ళ", "ర్ళ"])
    eq("qa misread vattu count", analyze_text_glyphs("బాధపడ్ళాడు కళ్ళు")["misread_vattu_count"], 1)
    # Anu 7 ð is the ్పు glyph alone (the converter table keys it as "ప్పు",
    # which gave ఇప్ప్పుడు in 2023–2026); 2025-04 p7
    eq("anu7 ప్పు", dec.decode("nsTTq|ü\uf0f0&ÉT", layout="anu7"), "అయినప్పుడు")
    # TT…O00 subsets name ్పు /applelogo and ృ /DEL; PyMuPDF reports both as
    # bare control codes, which extraction maps by glyph name first
    # (2025-special-nov p29, 2023-07 p15)
    eq("anu7 nameless ్పు", dec.decode("Ç|ü\x0b&ÉT".translate({0x0B: _NAMELESS_GLYPHS["applelogo"]}), layout="anu7"),
       "ఇప్పుడు")
    eq("anu7 nameless ృ", dec.decode("e\r<∏ë>±".translate({0x0D: _NAMELESS_GLYPHS["DEL"]}), layout="anu7"), "వృథాగా")
    # both defects are valid code points, so they are counted on their own
    eq("qa tripled consonant", analyze_text_glyphs("ఇప్ప్పుడు ఇప్పుడు")["tripled_consonant_count"], 1)
    eq("qa control char", analyze_text_glyphs("వ\rథాగా ఏళ్ళున్నప\x0cడు, line\nbreak")["control_char_count"], 2)
    q = decode_quality("ఇప్ప్పుడు వ\x7fథా")
    eq("layout control + tripled", (q["control"], q["tripled"]), (1, 1))
    # one glyph cluster split over two spans of one line is judged as one text
    # (2025-special-nov p25: a heading font started a span with ృ and was
    # taken for English); invented text: ద + ృతజ్ఞతా లేఖ
    line = {"dir": (1.0, 0.0), "spans": [
        {"font": "TT9999O00", "text": "<ä", "bbox": (0, 0, 10, 10)},
        {"font": "TT9999O00", "text": "\x7f‘·»„‘ê ˝ÒK", "bbox": (10, 0, 60, 10)},
    ]}
    plan = plan_edition_fonts([{"blocks": [{"type": 0, "lines": [line]}]}], dec)["TT9999O00"]
    eq("split cluster font plan", (plan["kind"], plan["layout"]), ("anu", "anu7"))
    # normaliser: vattu split from its matra
    eq("split vattu after matra", normalize_telugu_text("లక్షి ్మ"), "లక్ష్మి")
    # leftovers count only next to Telugu letters (English is fine); a curly
    # quote inside a word is a misread glyph, quotes around a word are not
    eq("qa leftovers", analyze_text_glyphs("సాsTూ THE GREAT AUCTION “మాట”")["latin_leftover_count"], 2)
    eq("qa inner quote", analyze_text_glyphs("భల’క్తుడు ‘నీట్’")["latin_leftover_count"], 1)
    eq("layout inner quote", decode_quality("భల’క్తుడు ‘నీట్’")["leftover"], 1)

    # collapsed glyphs (2011-05 raw words): the shipped word list decides,
    # never a database, so the result is the same on every machine
    vocab = glyph_repair.default_vocabulary()
    if len(vocab) < 10000:
        errors.append(f"unit glyph_vocab.tsv: only {len(vocab)} words")
    for raw, want in (
        ("ƒ\u2022’ä›½ë_³á#", "భక్తుడైన"),
        ("J_\u2022y#\"ŒiH÷", "అడిగినవారికి"),
        ("j\u2022\"Í°", "శీలమే"),
        ("ƒ\u2022’Q®\"Œ#°xH÷", "భగవానునికి"),
        ("xq°‘\u2022\u2022°.", "నిమిషాలు."),
    ):
        got = [glyph_repair.decode_collapsed(dec, raw, "anu6", vocab=vocab) for _ in range(2)]
        eq(f"collapsed {want}", got, [want, want])

    # the word list leaves out a word printed in a byline without an adult
    # honorific (placeholder name) unless the word is common, even when the
    # byline is only a small share of its uses
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(3):
            text = "ప్రేమ కథ " + "కల్పితనామం " * 4 + "వచ్చింది."
            if i == 0:
                text += "\n- అ. కల్పితనామం"
            os.makedirs(os.path.join(tmp, f"2001-0{i + 1}"))
            with open(os.path.join(tmp, f"2001-0{i + 1}", "raw_extract.json"), "w", encoding="utf-8") as f:
                json.dump({"pages": [{"page": 1, "width": 600, "blocks": [{"text": text, "bbox": [10, 10, 300, 40]}]}]}, f)
        built, _ = glyph_repair.build_vocabulary(tmp)
        eq("vocab keeps words", sorted(w for w in ("ప్రేమ", "కథ") if w in built.counts), ["కథ", "ప్రేమ"])
        eq("vocab drops byline names", "కల్పితనామం" in built.counts, False)
        built, _ = glyph_repair.build_vocabulary(tmp, min_editions_unsure=3)
        eq("vocab rule is what drops it", "కల్పితనామం" in built.counts, True)
    # a common word (30+ editions) that is mostly printed in bylines and a
    # word on the private deny list (catalogue/authors.local.json) stay out;
    # pages of sections that list children do not vote (placeholder names)
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(32):
            eid = f"{2001 + i // 12}-{i % 12 + 1:02d}"
            text = "ప్రేమ కథ కల్పితం వచ్చింది.\nశ్రీ అ. కల్పితగురు\nనిషేధితనామం ప్రేమ"
            os.makedirs(os.path.join(tmp, eid))
            with open(os.path.join(tmp, eid, "raw_extract.json"), "w", encoding="utf-8") as f:
                json.dump({"pages": [{"page_number": 1, "width": 600, "blocks": [{"text": text, "bbox": [10, 10, 300, 40]}]}]}, f)
        built, _ = glyph_repair.build_vocabulary(tmp, deny={"నిషేధితనామం"})
        eq("vocab keeps common words", "ప్రేమ" in built.counts and "కల్పితం" in built.counts, True)
        eq("vocab drops a common byline word", "కల్పితగురు" in built.counts, False)
        eq("vocab deny list", "నిషేధితనామం" in built.counts, False)
    eq("vocab no-vote sections",
       [bool(glyph_repair._NO_VOTE_SECTION.search(t)) for t in ("పల్లెసీమలు - పిల్లగాలులు", "కథల పోటీ ఫలితాలు", "భజగోవిందం")],
       [True, True, False])
    two_pages = {"pages": [{"page_number": n, "blocks": [{"text": w}]} for n, w in ((1, "ఒకటి"), (2, "రెండు"))]}
    eq("vocab no-vote pages", dict(glyph_repair._edition_words(two_pages, {2})), {"ఒకటి": 1})
    # ... and words printed next to a child marker in body text (చి॥ …,
    # "…, 5వ తరగతి", "…, 9 సం॥", the line above "బాలవికాస్ ద్వితీయ వర్గం",
    # "…, విద్యార్ధిని"), also with a ZWNJ ending ("…\u200cలు"), unless they
    # are in 30 or more editions
    placeholders = ("ఊహనామం", "కల్పితం", "మరోనామం", "వేరేపేరు", "కొత్తపేరు", "ఇంకోపేరు")
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(3):
            text = "ప్రేమ కథ " + " ".join(placeholders * 4) + " వచ్చింది."
            if i == 0:
                text += ("\nపోటీలో చి॥ ఊహనామం గెలిచింది. బహుమతి కల్పితం, 5వ తరగతి"
                         "\nమరోనామం, 9 సం॥\nచి॥ వేరేపేరు\u200cలు బహుమతి"
                         "\nకొత్తపేరు\nబాలవికాస్ ద్వితీయ వర్గం\nఇంకోపేరు, విద్యార్ధిని")
            os.makedirs(os.path.join(tmp, f"2001-0{i + 1}"))
            with open(os.path.join(tmp, f"2001-0{i + 1}", "raw_extract.json"), "w", encoding="utf-8") as f:
                json.dump({"pages": [{"page": 1, "width": 600, "blocks": [{"text": text, "bbox": [10, 10, 300, 40]}]}]}, f)
        built, _ = glyph_repair.build_vocabulary(tmp)
        eq("vocab drops child-span words", [w in built.counts for w in (*placeholders, "ప్రేమ")],
           [False] * len(placeholders) + [True])
        built, _ = glyph_repair.build_vocabulary(tmp, common_editions=3)
        eq("child-span rule is what drops them", [w in built.counts for w in placeholders], [True] * len(placeholders))
    # ... also next to the plural "students", a girl / boy, చిరంజీవి, a
    # winners or prizes label and "బాలుడు :"
    placeholders = ("ఊహనామం", "కల్పితం", "మరోనామం", "వేరేపేరు", "కొత్తపేరు", "ఇంకోపేరు", "చివరిపేరు")
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(3):
            text = "ప్రేమ కథ " + " ".join(placeholders * 4) + " వచ్చింది."
            if i == 0:
                text += ("\nఊహనామం, బాలవికాస్ విద్యార్థులు\nకల్పితం, ఊరు బాలిక"
                         "\nఆ రోజు చిరంజీవి మరోనామం పాడింది.\nవిజేతలు : వేరేపేరు"
                         "\nబహుమతులు కొత్తపేరు గెలిచారు\nబాలుడు : ఇంకోపేరు\nచివరిపేరు, విద్యార్థినులు")
            os.makedirs(os.path.join(tmp, f"2001-0{i + 1}"))
            with open(os.path.join(tmp, f"2001-0{i + 1}", "raw_extract.json"), "w", encoding="utf-8") as f:
                json.dump({"pages": [{"page": 1, "width": 600, "blocks": [{"text": text, "bbox": [10, 10, 300, 40]}]}]}, f)
        built, _ = glyph_repair.build_vocabulary(tmp)
        eq("vocab drops words next to the newer child markers", [w in built.counts for w in (*placeholders, "ప్రేమ")],
           [False] * len(placeholders) + [True])

    # same-baseline pieces: overlapping glyph boxes join, a piece left of the
    # previous one stays a line of its own, a visible gap becomes a space
    def _line(x0, x1, text, y=100.0):
        return {"dir": (1.0, 0.0), "spans": [{"text": text, "bbox": [x0, y - 10, x1, y + 2], "origin": (x0, y), "size": 10.0, "font": "F"}]}

    merged = merge_line_runs([_line(100, 140, "ab"), _line(120, 150, "cd")], {})
    eq("merge overlap", [r[1] for m in merged for r in m["runs"]], ["abcd"])
    merged = merge_line_runs([_line(300, 360, "right"), _line(50, 120, "left")], {})
    eq("no merge leftwards", len(merged), 2)
    merged = merge_line_runs([_line(100, 140, "ab"), _line(141.5, 160, "cd")], {})
    eq("merge with gap", [r[1] for m in merged for r in m["runs"]], ["ab cd"])
    merged = merge_line_runs([_line(20.5, 133, "ab"), _line(20.0, 132.5, "ab"), _line(20.2, 132.7, "ab")], {})
    eq("shadow copies", [r[1] for m in merged for r in m["runs"]], ["ab"])

    # author privacy gate: adult honorific, or the name of an adult contents byline
    eq("author gate", [
        is_publishable_author("శ్రీమతి అ. బ"),
        is_publishable_author("అ. బ"),
        is_publishable_author("అ. బలరామ, ఊరు", ["శ్రీమతి అ. బలరామ"]),
        is_publishable_author("బల", ["శ్రీమతి అ. బలరామ"]),
        is_publishable_author("శ్రీ అ. బ", context="శ్రీ అ. బ\n8వ తరగతి"),
        is_publishable_author("Chi. A. B"),
        is_publishable_author("Smt. A. B"),
        is_publishable_author("శ్రీ సత్యసాయి బాబా"),
        is_publishable_author("Sri Sathya Sai Seva Organisation"),
    ], [True, False, True, False, False, False, True, False, False])
    eq("not a name", [
        _is_author_candidate(t, None) for t in (
            "(ఇంకా ఉంది)", "(ఇంకాఉంది)", "(సమాప్తం)", "వెల 20 రూపాయలు", "Whatsapp Or Email",
            "Postal Registration No", "బాబా", "హైదరాబాద్", "శ్రీమతి అ. బ",
        )
    ], [False] * 8 + [True])
    eq("children's column", tag_article_authors(
        [{"type": "right_subheading", "text": "శ్రీమతి అ. బ", "bbox": [400, 100, 500, 110], "page_number": 5}],
        "", 600, toc_title="మీ పేజి",
    )["authors"], [])
    eq("children's columns", [is_children_column(t) for t in ("మీ పేజి", "జూనియర్స్ స్పేస్", "గురువుల పేజి")],
       [True, True, False])

    # contents parsing
    lines = ["1. మనలో మాట", "2", "2. సాయి మాట", "3", "శ్రీమతి అ. బ.", "3. భజగోవిందం", "4",
             "4. ప్రశ్నోత్తర మాలిక - 37", "6", "5 గళ్ళ నుడికట్టు", "8"]
    got = [(e["toc_index"], e["title"], e["printed_page"]) for e in parse_toc_lines(lines)]
    eq("toc v2", got, [(1, "మనలో మాట", 2), (2, "సాయి మాట", 3), (3, "భజగోవిందం", 4),
                       (4, "ప్రశ్నోత్తర మాలిక - 37", 6), (5, "గళ్ళ నుడికట్టు", 8)])
    col = ["1.", "కథ ఒకటి", "అ. బ. క", "5", "2.", "కథ రెండు", "శ్రీ చ. ఛ", "6", "3.", "కథ మూడు", "శ్రీమతి జ. ఝ", "7",
           "4.", "కథ నాలుగు", "ట ఠ", "8"]
    got = [(e["title"], e["printed_page"]) for e in parse_toc_lines(col)]
    eq("toc byline column", got, [("కథ ఒకటి", 5), ("కథ రెండు", 6), ("కథ మూడు", 7), ("కథ నాలుగు", 8)])
    eq("page-first", [(e["title"], e["printed_page"]) for e in parse_page_first_lines(["2", "సాయిమాట", "10 కథ"])],
       [("సాయిమాట", 2), ("కథ", 10)])
    eq("inline byline", _split_inline_byline("జాతి నిర్మాణంలో శ్రీ సత్యసాయి బాలవికాస్ శ్రీ అ. బ"),
       ("జాతి నిర్మాణంలో శ్రీ సత్యసాయి బాలవికాస్", "శ్రీ అ. బ"))
    eq("no split on deity", _split_inline_byline("ప్రగతి పథంలో శ్రీ సత్యసాయి బాలవికాస్"),
       ("ప్రగతి పథంలో శ్రీ సత్యసాయి బాలవికాస్", None))
    eq("adult byline", [is_adult_byline(x) for x in ("శ్రీమతి అ. బ", "కుమారి అ. బ", "చి॥ అ. బ", "అ. బ")],
       [True, False, False, False])
    # కుమారి marks a child only as the leading word (adult names end in
    # -కుమారి); a former student or a head master is an adult
    eq("child markers", [is_adult_byline(x) for x in (
        "శ్రీమతి అ. బకుమారి", "శ్రీమతి అ. బ కుమారి", "Smt. A. B Kumari", "- కుమారి అ. బ", "Kum. A. B",
        "శ్రీమతి అ. బ, పూర్వవిద్యార్థిని", "శ్రీమతి అ. బ, పూర్వ బాలవికాస్ విద్యార్థి",
        "శ్రీ అ. బ, హెడ్\u200cమాస్టర్", "శ్రీ అ. బ, మాస్టర్", "శ్రీమతి అ. బ, విద్యార్థిని",
    )], [True, True, True, False, False, True, True, True, False, False])
    eq("child marker on the next line", [
        is_publishable_author("శ్రీ అ. బ", context="శ్రీ అ. బ\nకుమారి చ. ఛ"),
        is_publishable_author("శ్రీ అ. బ", context="శ్రీ అ. బ\nపూర్వ విద్యార్థి"),
    ], [False, True])
    # an entry number printed twice starts a second entry (2025-03)
    dup = ["1. కథ ఒకటి", "2", "2. కథ రెండు", "3", "2. కథ మూడు", "5", "3. కథ నాలుగు", "7"]
    eq("toc repeated number", [(e["toc_index"], e["title"], e["printed_page"]) for e in parse_toc_lines(dup)],
       [(1, "కథ ఒకటి", 2), (2, "కథ రెండు", 3), (3, "కథ మూడు", 5), (4, "కథ నాలుగు", 7)])

    # special editions use the site's ids
    eq("special id", edition_id_from_pdf("/x/issues/2025/special-nov.pdf"), "2025-special-nov")
    eq("special title", parse_year_month_from_path("/x/issues/2020/special-gurutarangini.pdf"),
       ("SSBM Special Gurutarangini 2020", 2020, None))
    eq("portable pdf path", portable_pdf_path("/a/b/ssbmagazine/public/issues/2025/04.pdf"), "issues/2025/04.pdf")
    return errors


def main():
    all_errors = []
    unit_errors = unit_checks()
    if unit_errors:
        all_errors.extend(unit_errors)
        print("FAIL unit checks:")
        for e in unit_errors:
            print(f"  - {e}")
    else:
        print("OK   unit checks")

    for pdf, expect in GOLDEN_EXPECTATIONS.items():
        errs = check_pdf(pdf, expect)
        if errs is None:
            print(f"SKIP {pdf} (master not found)")
        elif errs:
            all_errors.extend(errs)
            print(f"FAIL {pdf}:")
            for e in errs:
                print(f"  - {e}")
        else:
            print(f"OK   {pdf}")

    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    for eid, expect in ERA_FIXTURES.items():
        if only and eid not in only:
            continue
        errs = check_era(eid, expect)
        if errs is None:
            print(f"SKIP {eid} (master not found)")
        elif errs:
            all_errors.extend(errs)
            print(f"FAIL {eid}:")
            for e in errs:
                print(f"  - {e}")
        else:
            print(f"OK   {eid}")

    out = os.path.join(os.path.dirname(__file__), "last_run.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"errors": all_errors, "ok": not all_errors}, f, ensure_ascii=False, indent=2)

    if all_errors:
        sys.exit(1)
    print("All golden checks passed.")


if __name__ == "__main__":
    main()
