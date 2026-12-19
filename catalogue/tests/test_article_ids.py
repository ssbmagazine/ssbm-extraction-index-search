"""The catalogue's "aid" (export_article_ids) must be the article id the
site's D1 export gives (ssbmagazine/worker/scripts/export_d1.py,
public_article_ids), or the site's catalogue page links to the wrong
article view.

Run from the repo root:

    python -m unittest discover -s catalogue/tests -v

The comparison on the real index needs the site repo next to this one
(../ssbmagazine, or SSBM_SITE_REPO) and the index (ssbm_archive.db at the
repo root, or SSBM_ARCHIVE_DB); it is skipped without them. No text from
the index is read or printed: only ids.
"""
from __future__ import annotations

import importlib.util
import os
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CAT = os.path.dirname(HERE)
REPO = os.path.dirname(CAT)
sys.path.insert(0, CAT)

import build_catalogue as bc  # noqa: E402

SITE_REPO = os.environ.get("SSBM_SITE_REPO") or os.path.join(os.path.dirname(REPO), "ssbmagazine")
EXPORTER = os.path.join(SITE_REPO, "worker", "scripts", "export_d1.py")
ARCHIVE_DB = os.environ.get("SSBM_ARCHIVE_DB") or os.path.join(REPO, "ssbm_archive.db")


def load_exporter():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("export_d1_for_test", EXPORTER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # its dataclasses look their module up
    spec.loader.exec_module(mod)
    return mod


def tiny_index(path: str) -> None:
    """Two editions; the FTS insert order differs from articles.rowid, and
    one article is missing from the FTS table (it comes last)."""
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE editions (id TEXT PRIMARY KEY, title TEXT, publish_year INT, publish_month INT);
        CREATE TABLE articles (id TEXT, edition_id TEXT, title TEXT, start_page INT, end_page INT, series TEXT,
                               authors_json TEXT, author_sources_json TEXT, body TEXT,
                               PRIMARY KEY (edition_id, id));
        CREATE TABLE articles_body_fts (edition_id TEXT, article_id TEXT, content TEXT);
        INSERT INTO editions VALUES ('2004-02', 'B', 2004, 2), ('2003-01', 'A', 2003, 1);
        """
    )
    arts = [("03_c", "2003-01"), ("01_a", "2003-01"), ("02_b", "2003-01"), ("99_x", "2003-01"), ("01_a", "2004-02")]
    for aid, eid in arts:
        con.execute("INSERT INTO articles VALUES (?, ?, 't', 1, 1, NULL, '[]', '[]', 'b')", (aid, eid))
    for aid, eid in [("01_a", "2004-02"), ("01_a", "2003-01"), ("02_b", "2003-01"), ("03_c", "2003-01")]:
        con.execute("INSERT INTO articles_body_fts VALUES (?, ?, 'b')", (eid, aid))
    con.commit()
    con.close()


class ExportArticleIds(unittest.TestCase):
    def test_rule_on_a_tiny_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "index.db")
            tiny_index(path)
            con = sqlite3.connect(path)
            self.assertEqual(
                bc.export_article_ids(con),
                {
                    ("2003-01", "01_a"): "2003-01-a01",
                    ("2003-01", "02_b"): "2003-01-a02",
                    ("2003-01", "03_c"): "2003-01-a03",
                    ("2003-01", "99_x"): "2003-01-a04",  # not in the FTS table: last
                    ("2004-02", "01_a"): "2004-02-a01",
                },
            )
            if os.path.isfile(EXPORTER):
                self.assertEqual(load_exporter().public_article_ids(con), bc.export_article_ids(con))
            con.close()

    def test_three_digit_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "index.db")
            tiny_index(path)
            con = sqlite3.connect(path)
            for i in range(100):
                con.execute("INSERT INTO articles VALUES (?, '2004-02', 't', 1, 1, NULL, '[]', '[]', 'b')", (f"x{i:03d}",))
            ids = bc.export_article_ids(con)
            self.assertEqual(ids[("2004-02", "x099")], "2004-02-a101")
            con.close()

    @unittest.skipUnless(os.path.isfile(EXPORTER) and os.path.isfile(ARCHIVE_DB),
                         "needs the site repo (SSBM_SITE_REPO) and the index (SSBM_ARCHIVE_DB)")
    def test_same_ids_as_the_export_on_the_real_index(self):
        con = sqlite3.connect(f"file:{ARCHIVE_DB}?mode=ro", uri=True)
        try:
            ours = bc.export_article_ids(con)
            theirs = load_exporter().public_article_ids(con)
        finally:
            con.close()
        self.assertGreater(len(ours), 0)
        self.assertEqual(ours, theirs)


if __name__ == "__main__":
    unittest.main()
