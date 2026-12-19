"""Per-edition extraction / indexing quality report.

Reads the search database and the archive edition folders and writes
``quality_report.json`` and ``quality_report.md`` (counts and rates only:
no bylines or names).

    python quality_report.py -d ssbm_archive.db --archive archive \
        --pdf-dir ../ssbmagazine/public/issues

Status per edition:
  indexed-good      decoded cleanly and segmented from its contents page
  indexed-degraded  searchable, but see ``reasons`` (decode or segmentation)
  not-indexed       master present but not in the database (see ``reasons``)
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from typing import Any

from process_archive import discover_pdfs, edition_id_from_pdf

SPECIAL_IDS = ("00_front_matter", "99_back_matter", "00_full_edition")

# thresholds for "degraded"
MAX_LEFTOVER_RATE = 0.005  # undecoded glyph bytes per Telugu-run character
MAX_INVALID_RATE = 0.005  # impossible sign sequences per character
MAX_UNDECODABLE_SHARE = 0.02  # text in fonts no layout decodes
MIN_ARTICLES = 4
MIN_BODY_SHARE = 0.6  # body text that landed inside contents-page articles
MIN_TITLE_MATCH = 0.5  # contents titles found on their start pages
# Words re-read by glyph_repair (PDF collapsed several glyph slots into one):
# heuristic by nature, so such editions are never reported as good.
MAX_REPAIRED_WORDS = 20
# Decoder gaps that are valid code points and so stay small inside the
# leftover rate: glyphs the PDF could not name (control / private-use
# characters, Anu 7 TT…O00 subsets) and one consonant three times (X్X్X, a
# vattu glyph read together with its base: ఇప్ప్పుడు). Either one, more than
# once per 10,000 Telugu-run characters, marks a systematic gap, not a typo.
MAX_CONTROL_RATE = 0.0001
MAX_TRIPLED_RATE = 0.0001


def _load_json(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def edition_quality(con: sqlite3.Connection, eid: str, archive: str) -> dict[str, Any]:
    ed_row = con.execute(
        "SELECT title, publish_year, publish_month, total_pages, qa_json, flags_json "
        "FROM editions WHERE id = ?",
        (eid,),
    ).fetchone()
    edition_dir = os.path.join(archive, eid)
    ed_doc = _load_json(os.path.join(edition_dir, "edition.json")) or {}
    raw = _load_json(os.path.join(edition_dir, "raw_extract.json")) or {}

    rec: dict[str, Any] = {"edition_id": eid}
    if not ed_row:
        rec["status"] = "not-indexed"
        rec["reasons"] = ["not in database" + ("" if ed_doc else "; no archive output (extraction failed)")]
        return rec

    title, year, month, total_pages, qa_json, flags_json = ed_row
    qa = json.loads(qa_json or "{}")
    flags = json.loads(flags_json or "[]")
    decode = raw.get("decode") or ed_doc.get("decode") or {}
    runs = decode.get("telugu_runs") or {}
    fonts = decode.get("fonts") or []

    page_chars = con.execute(
        "SELECT COALESCE(SUM(LENGTH(full_text)), 0) FROM pages WHERE edition_id = ?", (eid,)
    ).fetchone()[0]
    undecodable = sum(int(p.get("undecodable_chars") or 0) for p in raw.get("page_qa") or [])
    und_fonts = [f for f in fonts if f.get("kind") == "undecodable"]

    arts = con.execute(
        "SELECT id, LENGTH(body), review_flags_json, body FROM articles WHERE edition_id = ?", (eid,)
    ).fetchall()
    body_total = sum(n or 0 for _, n, _, _ in arts)
    in_articles = sum(n or 0 for aid, n, _, _ in arts if aid not in SPECIAL_IDS)
    n_articles = sum(1 for aid, _, _, _ in arts if aid not in SPECIAL_IDS)
    needing_review = sum(1 for _, _, f, _ in arts if json.loads(f or "[]"))
    # articles whose body is the same text as another one's (entries that
    # share their pages): body share alone does not show this
    seen: dict[str, int] = {}
    for aid, _, _, body in arts:
        if aid not in SPECIAL_IDS and (body or "").strip():
            seen[body] = seen.get(body, 0) + 1
    duplicate_bodies = sum(n for n in seen.values() if n > 1)
    repair = decode.get("collapsed_repair") or {}

    cat = dict(
        con.execute(
            "SELECT kind, COUNT(*) FROM catalog_entries WHERE edition_id = ? GROUP BY kind", (eid,)
        ).fetchall()
    )
    toc = ed_doc.get("toc_parse") or {}
    share = round(in_articles / body_total, 3) if body_total else 0.0

    rec.update(
        {
            "title": title,
            "year": year,
            "month": month,
            "pages": total_pages,
            "decoded_chars": page_chars,
            "telugu_run_chars": runs.get("chars"),
            "latin_leftover_rate": runs.get("leftover_rate"),
            "invalid_sequence_rate": runs.get("invalid_rate"),
            "top_leftovers": [c for c, _ in (runs.get("top_leftovers") or [])[:8]],
            "misread_vattu": runs.get("misread_vattu"),
            "control_chars": runs.get("control"),
            "tripled_consonants": runs.get("tripled"),
            "split_matra_count": qa.get("split_matra_count"),
            "dominant_layout": decode.get("dominant_layout"),
            "dominant_source": decode.get("dominant_source"),
            "undecodable_fonts": len(und_fonts),
            "undecodable_chars": undecodable,
            "articles": n_articles,
            "articles_sharing_body": duplicate_bodies,
            "body_share_in_articles": share,
            "repaired_words": repair.get("tokens"),
            "repaired_words_attested": repair.get("attested"),
            "catalogue_entries": sum(cat.values()),
            "catalogue_by_kind": cat,
            "toc_pages": ed_doc.get("toc_pages"),
            "toc_parser": toc.get("parser"),
            "toc_entries": toc.get("entries"),
            "page_offset": toc.get("page_offset"),
            "toc_title_match_rate": toc.get("title_match_rate"),
            "review_flags": flags,
            "articles_needing_review": needing_review,
        }
    )

    reasons = []
    if runs.get("leftover_rate") and runs["leftover_rate"] > MAX_LEFTOVER_RATE:
        reasons.append(f"leftover glyphs {runs['leftover_rate']:.2%}")
    if runs.get("invalid_rate") and runs["invalid_rate"] > MAX_INVALID_RATE:
        reasons.append(f"invalid sign sequences {runs['invalid_rate']:.2%}")
    run_chars = runs.get("chars") or 0
    control = runs.get("control") or 0
    if run_chars and control / run_chars > MAX_CONTROL_RATE:
        reasons.append(f"{control} undecoded control / private-use characters")
    tripled = runs.get("tripled") or 0
    if run_chars and tripled / run_chars > MAX_TRIPLED_RATE:
        reasons.append(f"{tripled} tripled consonants (X్X్X)")
    if page_chars and undecodable / (page_chars + undecodable) > MAX_UNDECODABLE_SHARE:
        reasons.append(f"{undecodable} chars in undecodable fonts")
    if n_articles < MIN_ARTICLES:
        reasons.append(f"only {n_articles} articles")
    if share < MIN_BODY_SHARE:
        reasons.append(f"only {share:.0%} of text inside articles")
    tm = toc.get("title_match_rate")
    if tm is not None and tm < MIN_TITLE_MATCH:
        reasons.append(f"contents titles found on {tm:.0%} of start pages")
    if "toc_parse_failed" in flags or "toc_missing" in flags:
        reasons.append("contents page not parsed")
    if (repair.get("tokens") or 0) > MAX_REPAIRED_WORDS:
        reasons.append(
            f"{repair['tokens']} words with collapsed glyphs re-read heuristically "
            f"({repair.get('attested', 0)} found in the word list)"
        )
    rec["status"] = "indexed-degraded" if reasons else "indexed-good"
    rec["reasons"] = reasons
    return rec


def build_report(db_path: str, archive: str, pdf_dir: str) -> dict[str, Any]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    ids = [edition_id_from_pdf(p) for p in discover_pdfs(pdf_dir)] if os.path.isdir(pdf_dir) else []
    in_db = [r[0] for r in con.execute("SELECT id FROM editions ORDER BY id")]
    for eid in in_db:
        if eid not in ids:
            ids.append(eid)
    editions = [edition_quality(con, eid, archive) for eid in sorted(ids)]
    con.close()
    counts: dict[str, int] = {}
    for e in editions:
        counts[e["status"]] = counts.get(e["status"], 0) + 1
    return {
        "database": os.path.basename(db_path),
        "masters": len(ids),
        "status_counts": counts,
        "totals": {
            "pages": sum(e.get("pages") or 0 for e in editions),
            "articles": sum(e.get("articles") or 0 for e in editions),
            "catalogue_entries": sum(e.get("catalogue_entries") or 0 for e in editions),
            "articles_sharing_body": sum(e.get("articles_sharing_body") or 0 for e in editions),
            "misread_vattu": sum(e.get("misread_vattu") or 0 for e in editions),
            "control_chars": sum(e.get("control_chars") or 0 for e in editions),
            "tripled_consonants": sum(e.get("tripled_consonants") or 0 for e in editions),
        },
        "thresholds": {
            "max_leftover_rate": MAX_LEFTOVER_RATE,
            "max_invalid_rate": MAX_INVALID_RATE,
            "max_undecodable_share": MAX_UNDECODABLE_SHARE,
            "min_articles": MIN_ARTICLES,
            "min_body_share": MIN_BODY_SHARE,
            "min_title_match": MIN_TITLE_MATCH,
            "max_repaired_words": MAX_REPAIRED_WORDS,
            "max_control_rate": MAX_CONTROL_RATE,
            "max_tripled_rate": MAX_TRIPLED_RATE,
        },
        "editions": editions,
    }


def _pct(v: Any, digits: int = 2) -> str:
    return "—" if v is None else f"{v * 100:.{digits}f}%"


def render_markdown(report: dict[str, Any]) -> str:
    c = report["status_counts"]
    t = report["totals"]
    lines = [
        "# Search index quality report",
        "",
        f"Masters: {report['masters']} · indexed-good: {c.get('indexed-good', 0)} · "
        f"indexed-degraded: {c.get('indexed-degraded', 0)} · not-indexed: {c.get('not-indexed', 0)}",
        "",
        f"Pages: {t['pages']} · articles: {t['articles']} · catalogue entries: {t['catalogue_entries']} · "
        f"articles sharing a body: {t['articles_sharing_body']}",
        "",
        "Leftover = undecoded glyph bytes per character of Telugu-font text (English text is not counted; "
        "a curly quote inside a Telugu word is, and so is an Anu 6 ళ-vattu after a consonant other than ళ: "
        f"{t.get('misread_vattu', 0)} in all; a control or private-use character, a glyph the PDF could not "
        f"name: {t.get('control_chars', 0)} in all; and one consonant written three times, X్X్X: "
        f"{t.get('tripled_consonants', 0)} in all). "
        "More than one control character or X్X్X per 10,000 characters marks an edition as degraded. "
        "Body share = text that falls inside an article from the contents page. "
        "Title match = contents titles found on the page they point to (after the cover-page offset). "
        "Shared = articles whose body is the same text as another article's (contents entries that start "
        "on the same page share it), so body share overstates segmentation there.",
        "",
        "| Edition | Status | Pages | Layout | Leftover | Split matras | Articles | Shared | Body share | "
        "Catalogue | Contents p. (offset) | Title match | Notes |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|---:|---|---:|---|",
    ]
    for e in report["editions"]:
        if e["status"] == "not-indexed":
            lines.append(f"| {e['edition_id']} | not-indexed | | | | | | | | | | | {'; '.join(e['reasons'])} |")
            continue
        layout = f"{e.get('dominant_layout') or '—'}/{e.get('dominant_source') or '—'}"
        toc = ",".join(str(p) for p in e.get("toc_pages") or []) or "—"
        notes = "; ".join(e["reasons"])
        if e.get("undecodable_fonts"):
            extra = f"{e['undecodable_fonts']} undecodable font(s), {e['undecodable_chars']} chars dropped"
            notes = f"{notes}; {extra}" if notes else extra
        lines.append(
            f"| {e['edition_id']} | {e['status']} | {e.get('pages')} | {layout} | "
            f"{_pct(e.get('latin_leftover_rate'), 3)} | {e.get('split_matra_count')} | {e.get('articles')} | "
            f"{e.get('articles_sharing_body')} | "
            f"{_pct(e.get('body_share_in_articles'), 0)} | {e.get('catalogue_entries')} | "
            f"{toc} ({e.get('page_offset')}) | {_pct(e.get('toc_title_match_rate'), 0)} | {notes} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-d", "--database", default=os.path.join(here, "ssbm_archive.db"))
    ap.add_argument("--archive", default=os.path.join(here, "archive"))
    ap.add_argument(
        "--pdf-dir",
        default=os.path.normpath(os.path.join(here, "..", "ssbmagazine", "public", "issues")),
    )
    ap.add_argument("--out", default=None, help="Output folder (default: the archive folder)")
    args = ap.parse_args()

    report = build_report(args.database, args.archive, args.pdf_dir)
    out = args.out or args.archive
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "quality_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
        f.write("\n")
    with open(os.path.join(out, "quality_report.md"), "w", encoding="utf-8") as f:
        f.write(render_markdown(report))
    print(json.dumps({"status_counts": report["status_counts"], "totals": report["totals"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
