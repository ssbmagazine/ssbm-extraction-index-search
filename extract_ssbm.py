"""Column-aware PDF extract with image export and per-page QA hooks."""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from typing import Any

import pymupdf as fitz  # PyMuPDF (the old "fitz" alias is deprecated)

from anu_decoder import AnuToUnicodeDecoder
from glyph_repair import COLLAPSED_CHAR, decode_collapsed, default_vocabulary
from layout_detect import (
    CONTROL_RE,
    INNER_QUOTE_RE,
    LEFTOVER_RE,
    classify_fonts,
    decode_quality,
    dominant_plan,
    font_kind_hint,
    is_filler_text,
    iter_spans,
    summarize_plans,
)
from qa_metrics import (
    analyze_text_glyphs,
    merge_edition_qa,
    misread_vattu,
    page_layout_coverage,
    tripled_consonants,
)
from telugu_normalize import normalize_telugu_text

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


TELUGU_FONT_KEYWORDS = (
    "priyaanka",
    "ajantha",
    "brahma",
    "manupama",
    "royankee",
    "anu",
    "kranthi",
    "ramana",
    "ramanabrush",
)


def is_telugu_font(font_name: str | None) -> bool:
    """Name-only check, kept for callers; extraction uses layout_detect plans."""
    if not font_name:
        return False
    lower = font_name.lower()
    return any(kw in lower for kw in TELUGU_FONT_KEYWORDS) or font_kind_hint(font_name) == "anu"


def page_font_keys(page) -> dict[str, str]:
    """Map a span font name to a per-subset key for one page.

    Span dicts carry only the base font name, but one PDF can embed two
    different "Priyaanka" subsets with different encodings (2013-05: cover
    pages from another machine). The subset tag (``ABCDEF+``) tells them
    apart; it is used whenever it is unique for that name on the page.
    """
    tags: dict[str, set[str]] = {}
    for f in page.get_fonts(full=True):
        full = f[3] or ""
        tag, _, base = full.partition("+") if "+" in full else ("", "", full)
        tags.setdefault(base, set()).add(tag)
    return {base: f"{base}#{next(iter(t))}" for base, t in tags.items() if len(t) == 1 and next(iter(t))}


def span_font_key(span: dict, keys: dict[str, str]) -> str:
    name = span.get("font", "") or ""
    return keys.get(name, name)


# The anonymised TT…O00 subsets (Anu 7, 2023–2026) put their glyphs in low
# codes and name each one in the font's /Encoding /Differences. PyMuPDF gives
# the Unicode value of the name, and the decoder folds that back to the
# MacRoman byte. Two names have no Unicode value, so PyMuPDF reports the bare
# code instead (a control character, or even a tab or line break that splits
# the word): /applelogo (MacRoman 0xF0, the Anu 7 ్పు glyph of ఇప్పుడు) and
# /DEL (0x7F, ృ of వృథా). They become what PyMuPDF reports for the same glyphs
# in a font with the plain MacRoman encoding. Only codes below 0x20 are
# remapped: there the bare code cannot be another glyph's Unicode value.
_NAMELESS_GLYPHS = {"applelogo": "\uf8ff", "DEL": "\x7f"}


def font_differences(doc, xref: int) -> dict[int, str]:
    """code -> glyph name from a simple font's /Encoding /Differences."""
    try:
        kind, val = doc.xref_get_key(xref, "Encoding")
        if kind == "xref":
            kind, val = doc.xref_get_key(int(val.split()[0]), "Differences")
        elif kind == "dict":
            m = re.search(r"/Differences\s*(\[.*?\])", val, re.S)
            kind, val = ("array", m.group(1)) if m else ("null", "")
        else:
            return {}
    except (RuntimeError, ValueError, IndexError):
        return {}
    if kind != "array":
        return {}
    out: dict[int, str] = {}
    code = None
    for tok in re.findall(r"\d+|/[^\s/\[\]]+", val):
        if tok[0] == "/":
            if code is not None:
                out[code] = tok[1:]
                code += 1
        else:
            code = int(tok)
    return out


def page_glyph_fixes(doc, page, cache: dict[int, dict[int, str]]) -> dict[str, dict[int, str]]:
    """Span font name -> str.translate table for the nameless glyphs above.

    Spans only carry the font's base name; when two subsets on a page share
    it and disagree about a code, that code is left alone."""
    tables: dict[str, dict[int, str]] = {}
    clash: dict[str, set[int]] = {}
    for f in page.get_fonts(full=True):
        xref, full = f[0], f[3] or ""
        base = full.partition("+")[2] if "+" in full else full
        if xref not in cache:
            cache[xref] = {
                code: _NAMELESS_GLYPHS[name]
                for code, name in font_differences(doc, xref).items()
                if code < 0x20 and name in _NAMELESS_GLYPHS
            }
        table = tables.setdefault(base, {})
        for code, ch in cache[xref].items():
            if table.get(code, ch) != ch:
                clash.setdefault(base, set()).add(code)
            table[code] = ch
    for base, codes in clash.items():
        for code in codes:
            tables[base].pop(code, None)
    return {base: t for base, t in tables.items() if t}


def fix_nameless_glyphs(doc, page_dicts: list[dict]) -> int:
    """Apply page_glyph_fixes to the span texts in place; returns the count."""
    cache: dict[int, dict[int, str]] = {}
    fixed = 0
    for i, pd in enumerate(page_dicts):
        fixes = page_glyph_fixes(doc, doc[i], cache)
        if not fixes:
            continue
        for span in iter_spans(pd):
            table = fixes.get(span.get("font", "") or "")
            if table:
                text = span.get("text", "")
                new = text.translate(table)
                if new != text:
                    fixed += sum(1 for a, b in zip(text, new) if a != b)
                    span["text"] = new
    return fixed


def merge_line_runs(lines: list[dict], keys: dict[str, str]) -> list[dict]:
    """Rejoin text that PyMuPDF split apart before decoding it.

    * Lines that share a baseline (and direction) inside one block and run
      on to the right are one typeset line — wide Anu glyph boxes overlap,
      so PyMuPDF often starts a new "line" for every glyph (2013-05 cover
      pages). A piece that starts left of the previous one is separate text
      on the same baseline (masthead halves, side-by-side poem lines) and
      stays its own line; a piece after a visible gap gets a space. The
      same text drawn again a fraction of a point away (outline / shadow
      effect on 2002 mastheads and headings) is kept once.
    * Adjacent spans in the same font are joined so multi-byte Anu glyph
      sequences are not cut at a span boundary.
    Content-stream order is kept: it is the typed order.
    """
    merged: list[dict] = []
    for line in lines:
        spans = [sp for sp in line.get("spans", []) if sp.get("text")]
        if not spans:
            continue
        y = float(spans[0].get("origin", (0.0, spans[0]["bbox"][3]))[1])
        size = float(spans[0].get("size") or 10.0)
        direction = tuple(round(v, 2) for v in (line.get("dir") or (1.0, 0.0)))
        x0 = float(spans[0]["bbox"][0])
        piece = "".join(sp["text"] for sp in spans)
        cur = None
        if merged:
            prev = merged[-1]
            if (
                piece == prev.get("last_piece")
                and abs(prev["y"] - y) <= max(0.6, 0.05 * size)
                and abs(x0 - prev["x_last"]) <= 0.25 * size
            ):
                continue  # the same text drawn twice for a bold / shadow effect
            if (
                prev["dir"] == direction
                and abs(prev["y"] - y) <= max(0.6, 0.05 * size)
                # only glyph-overlap splits; real gaps (TOC title … page) stay lines
                and x0 <= prev["x1"] + 0.25 * size
                # runs on to the right of the previous piece
                and x0 >= prev["x_last"] - 0.25 * size
            ):
                cur = prev
                if x0 > prev["x1"] + 0.1 * size and cur["runs"]:
                    cur["runs"][-1][1] += " "
        if cur is None:
            cur = {"y": y, "dir": direction, "runs": [], "x1": x0}
            merged.append(cur)
        cur["x_last"] = x0
        cur["last_piece"] = piece
        cur["x1"] = max(cur["x1"], max(float(sp["bbox"][2]) for sp in spans))
        for sp in spans:
            key = span_font_key(sp, keys)
            if cur["runs"] and cur["runs"][-1][0] == key:
                cur["runs"][-1][1] += sp["text"]
            else:
                cur["runs"].append([key, sp["text"]])
    return merged


def plan_edition_fonts(
    page_dicts: list[dict],
    decoder: AnuToUnicodeDecoder,
    page_keys: list[dict[str, str]] | None = None,
) -> dict:
    """Group text by font (subset) and pick a decode plan for each.

    Neighbouring spans of one font inside one PyMuPDF line are judged as one
    text, as extraction decodes them: PyMuPDF can split a glyph cluster over
    two spans (దృ in a 2025-special-nov heading: ద, then a span that starts
    with ృ), and a text that starts with a vowel sign scores as an impossible
    sequence. Separate lines are not joined here: joined, the 2013-05 cover
    subsets (one line per glyph) scored as Anu 6 but still read as garbage."""
    font_texts: dict[str, list[str]] = {}
    for i, pd in enumerate(page_dicts):
        keys = page_keys[i] if page_keys else {}
        for block in pd.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                runs: list[list[str]] = []
                for span in line.get("spans", []):
                    key = span_font_key(span, keys)
                    if runs and runs[-1][0] == key:
                        runs[-1][1] += span.get("text", "")
                    else:
                        runs.append([key, span.get("text", "")])
                for key, text in runs:
                    font_texts.setdefault(key, []).append(text)
    return classify_fonts(font_texts, decoder)


def decode_span(
    span_text: str,
    plan: dict | None,
    decoder: AnuToUnicodeDecoder,
    repair_stats: dict | None = None,
) -> str | None:
    """Decode one span per its font plan; None means drop the span."""
    if is_filler_text(span_text):
        return None
    if plan is None:
        return span_text
    kind = plan.get("kind")
    if kind in ("drop", "undecodable"):
        return None
    if kind == "anu":
        if plan["source"] == "cp1252" and COLLAPSED_CHAR in span_text:
            # 2011-02 / 2011-05: undefined Windows-1252 slots collapsed into "•"
            return decode_collapsed(
                decoder, span_text, plan["layout"], vocab=default_vocabulary(), stats=repair_stats
            )
        return decoder.decode(span_text, layout=plan["layout"], source=plan["source"])
    return span_text


def _cluster_columns(blocks: list[dict], page_width: float) -> list[dict]:
    """Sort blocks in reading order: left column then right when clearly multi-column."""
    if len(blocks) < 4:
        return sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0]))

    centers = [((b["bbox"][0] + b["bbox"][2]) / 2.0) for b in blocks]
    mid = page_width / 2.0
    left = [b for b, c in zip(blocks, centers) if c < mid - 25]
    right = [b for b, c in zip(blocks, centers) if c >= mid - 25]

    # Only treat as two columns if both sides have meaningful content and little vertical overlap chaos
    if len(left) >= 2 and len(right) >= 2:
        left_sorted = sorted(left, key=lambda b: (b["bbox"][1], b["bbox"][0]))
        right_sorted = sorted(right, key=lambda b: (b["bbox"][1], b["bbox"][0]))
        return left_sorted + right_sorted

    return sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0]))


def _classify_block(
    bbox: list[float],
    text: str,
    page_width: float,
    line_count: int,
) -> str:
    x0, y0, x1, y1 = bbox
    center_x = page_width / 2.0
    block_center = (x0 + x1) / 2.0
    cleaned = text.strip()
    is_centered = abs(block_center - center_x) < 40.0
    is_right = x0 > page_width * 0.55 and (x1 > page_width * 0.75)
    is_short = line_count <= 2 and len(cleaned) < 80

    if is_centered and is_short and len(cleaned) < 60:
        return "heading"
    if is_right and is_short and len(cleaned) < 60:
        return "right_subheading"
    return "paragraph"


def extract_pdf_to_structured_text(
    pdf_path: str,
    header_ratio: float = 0.12,
    footer_ratio: float = 0.92,
    images_dir: str | None = None,
) -> dict[str, Any] | None:
    if not os.path.exists(pdf_path):
        print(f"Error: File not found at {pdf_path}")
        return None

    doc = fitz.open(pdf_path)
    decoder = AnuToUnicodeDecoder()
    abs_pdf = os.path.abspath(pdf_path)

    extracted: dict[str, Any] = {
        "metadata": dict(doc.metadata or {}),
        "pdf_path": abs_pdf,
        "total_pages": len(doc),
        "pages": [],
        "images": [],
        "page_qa": [],
    }
    extracted["metadata"]["path"] = abs_pdf

    unique_fonts: set[str] = set()
    image_counter = 0

    if images_dir:
        os.makedirs(images_dir, exist_ok=True)

    # Pass 1: read every page once, then decide per font how to decode it.
    page_dicts = [doc[i].get_text("dict") for i in range(len(doc))]
    nameless_glyphs = fix_nameless_glyphs(doc, page_dicts)
    page_keys = [page_font_keys(doc[i]) for i in range(len(doc))]
    font_plans = plan_edition_fonts(page_dicts, decoder, page_keys)
    layout, source = dominant_plan(font_plans)
    extracted["decode"] = {
        "dominant_layout": layout,
        "dominant_source": source,
        "fonts": summarize_plans(font_plans),
        "nameless_glyphs_mapped": nameless_glyphs,
    }
    dropped_filler_spans = 0
    # Decode quality over Telugu (Anu) runs only — English runs are not "leftovers".
    anu_stats = {
        "chars": 0,
        "telugu": 0,
        "leftover": 0,
        "invalid": 0,
        "misread_vattu": 0,
        "control": 0,
        "tripled": 0,
    }
    leftover_chars: dict[str, int] = {}
    repair_stats: dict[str, int] = {}

    for page_idx in range(len(doc)):
        page = doc[page_idx]
        page_width = page.rect.width
        page_height = page.rect.height
        header_y = page_height * header_ratio
        footer_y = page_height * footer_ratio

        for f in page.get_fonts():
            unique_fonts.add(f[3])

        page_dict = page_dicts[page_idx]
        raw_text_blocks = 0
        raw_spans = 0
        kept_spans = 0
        page_undecodable = 0
        dropped_hf_spans = 0
        page_text_parts: list[str] = []
        provisional_blocks: list[dict] = []

        for block_no, b in enumerate(page_dict.get("blocks", [])):
            if b.get("type") != 0:
                continue

            raw_text_blocks += 1
            x0, y0, x1, y1 = b.get("bbox")
            lines = b.get("lines", [])
            block_span_count = sum(len(line.get("spans", [])) for line in lines)
            raw_spans += block_span_count

            # Soft header/footer: skip only if entire block is outside body band
            if y1 < header_y:
                dropped_hf_spans += block_span_count
                continue
            if y0 > footer_y:
                dropped_hf_spans += block_span_count
                continue

            block_text_parts: list[str] = []
            merged_lines = merge_line_runs(lines, page_keys[page_idx])
            kept_spans += block_span_count
            for mline in merged_lines:
                line_parts: list[str] = []
                for key, run_text in mline["runs"]:
                    plan = font_plans.get(key)
                    decoded = decode_span(run_text, plan, decoder, repair_stats)
                    if decoded is None:
                        if plan and plan.get("kind") == "undecodable":
                            page_undecodable += len(run_text.strip())
                        else:
                            dropped_filler_spans += 1
                        continue
                    if plan and plan.get("kind") == "anu":
                        q = decode_quality(decoded)
                        # Anu 6 ళ-vattu read after a consonant other than ళ
                        # (should be డ-vattu): valid Unicode, still a leftover
                        misread = misread_vattu(decoded) if plan.get("layout") == "anu6" else []
                        q["misread_vattu"] = len(misread)
                        # glyphs the PDF could not name (control / private-use
                        # characters) and X్X్X (a vattu read with its base,
                        # ఇప్ప్పుడు) are valid code points: leftovers too
                        tripled = tripled_consonants(decoded)
                        q["leftover"] += len(misread) + q["control"] + q["tripled"]
                        for stat in anu_stats:
                            anu_stats[stat] += q[stat]
                        if q["leftover"]:
                            for ch in (
                                LEFTOVER_RE.findall(decoded)
                                + INNER_QUOTE_RE.findall(decoded)
                                + CONTROL_RE.findall(decoded)
                                + misread
                                + tripled
                            ):
                                leftover_chars[ch] = leftover_chars.get(ch, 0) + 1
                    line_parts.append(decoded)
                block_text_parts.append("".join(line_parts))

            decoded_text = "\n".join(block_text_parts)
            cleaned = normalize_telugu_text(decoded_text.strip())
            if not cleaned:
                continue

            bbox = [x0, y0, x1, y1]
            btype = _classify_block(bbox, cleaned, page_width, len(merged_lines))
            provisional_blocks.append(
                {
                    "block_no": block_no,
                    "bbox": bbox,
                    "type": btype,
                    "text": cleaned,
                    "alignment": (
                        "right"
                        if btype == "right_subheading"
                        else ("center" if btype == "heading" else "left")
                    ),
                }
            )
            page_text_parts.append(cleaned)

        ordered = _cluster_columns(provisional_blocks, page_width)
        # Re-number after sort for stable reading order
        for i, blk in enumerate(ordered):
            blk["reading_order"] = i

        # Extract embedded images once per page (dedupe by xref within page)
        page_images: list[dict] = []
        if images_dir is not None:
            seen_xref: set[int] = set()
            for img_info in page.get_images(full=True):
                xref = img_info[0]
                if xref in seen_xref:
                    continue
                seen_xref.add(xref)
                try:
                    pix = fitz.Pixmap(doc, xref)
                    if pix.n > 4:
                        pix = fitz.Pixmap(fitz.csRGB, pix)
                    image_counter += 1
                    fname = f"p{page_idx + 1:03d}_img{image_counter:03d}.png"
                    fpath = os.path.join(images_dir, fname)
                    pix.save(fpath)
                    meta = {
                        "page_number": page_idx + 1,
                        "path": os.path.abspath(fpath),
                        "xref": xref,
                        "width": pix.width,
                        "height": pix.height,
                    }
                    page_images.append(meta)
                    extracted["images"].append(meta)
                except Exception:
                    continue

        page_body = "\n\n".join(page_text_parts)
        glyph_qa = analyze_text_glyphs(page_body)
        layout_qa = page_layout_coverage(
            raw_spans, kept_spans, raw_text_blocks, len(ordered), dropped_hf_spans
        )

        extracted["pages"].append(
            {
                "page_number": page_idx + 1,
                "width": page_width,
                "height": page_height,
                "blocks": ordered,
                "images": page_images,
            }
        )
        extracted["page_qa"].append(
            {
                "page_number": page_idx + 1,
                "glyphs": glyph_qa,
                "layout": layout_qa,
                "undecodable_chars": page_undecodable,
            }
        )

    extracted["detected_fonts"] = sorted(unique_fonts)
    extracted["decode"]["dropped_filler_spans"] = dropped_filler_spans
    n = anu_stats["chars"]
    extracted["decode"]["telugu_runs"] = {
        **anu_stats,
        "leftover_rate": round(anu_stats["leftover"] / n, 5) if n else None,
        "invalid_rate": round(anu_stats["invalid"] / n, 5) if n else None,
        "top_leftovers": sorted(leftover_chars.items(), key=lambda kv: -kv[1])[:20],
    }
    if repair_stats:
        # words re-read by glyph_repair (2011-02/05); heuristic, see quality report
        vocab = default_vocabulary()
        extracted["decode"]["collapsed_repair"] = {
            "tokens": repair_stats.get("tokens", 0),
            "attested": repair_stats.get("attested", 0),
            "unresolved": repair_stats.get("unresolved", 0),
            "vocabulary_words": len(vocab),
        }
    extracted["qa_summary"] = merge_edition_qa(extracted["page_qa"])
    doc.close()
    return extracted


def save_to_text(data: dict, output_path: str) -> None:
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("SSBM Magazine Archival Export\n")
        f.write(f"Title: {data['metadata'].get('title', 'Unknown')}\n")
        f.write(f"PDF: {data.get('pdf_path', '')}\n")
        f.write(f"Total Pages: {data['total_pages']}\n")
        f.write(f"Detected Fonts: {', '.join(data.get('detected_fonts', []))}\n")
        f.write("=" * 60 + "\n\n")
        for page in data["pages"]:
            f.write(f"--- Page {page['page_number']} ---\n\n")
            for block in page["blocks"]:
                prefix = ""
                if block["type"] == "heading":
                    prefix = "[HEADING] "
                elif block["type"] == "right_subheading":
                    prefix = "[RIGHT] "
                f.write(f"{prefix}{block['text']}\n\n")
            f.write("\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="SSBM Telugu PDF Text Extractor")
    parser.add_argument("pdf_path", help="Path to the Telugu PDF file")
    parser.add_argument("-o", "--output", help="Path to save the output file")
    parser.add_argument(
        "-f", "--format", choices=["json", "txt"], default="json", help="Output format"
    )
    parser.add_argument(
        "--images-dir", help="Directory to save extracted images (optional)"
    )
    args = parser.parse_args()

    output_path = args.output
    if not output_path:
        # Never write next to the master PDF: default to the gitignored
        # extracted_jsons/ or extracted_txts/ folder of this repo, named
        # after the PDF's folder and file (issues/2016/03.pdf -> 2016-03).
        pdf = os.path.abspath(args.pdf_path)
        stem = os.path.splitext(os.path.basename(pdf))[0]
        parent = os.path.basename(os.path.dirname(pdf))
        name = f"{parent}-{stem}" if parent.isdigit() else stem
        out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"extracted_{args.format}s")
        os.makedirs(out_dir, exist_ok=True)
        output_path = os.path.join(out_dir, f"{name}_extracted.{args.format}")

    print(f"Extracting {args.pdf_path}...")
    data = extract_pdf_to_structured_text(args.pdf_path, images_dir=args.images_dir)
    if not data:
        sys.exit(1)

    if args.format == "json":
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    else:
        save_to_text(data, output_path)
    print(f"Successfully extracted and saved to: {output_path}")
    qa = data.get("qa_summary", {})
    print(
        f"QA: latin={qa.get('latin_leftover_count')} "
        f"split_matra={qa.get('split_matra_count')} flags={qa.get('flags')}"
    )


if __name__ == "__main__":
    main()
