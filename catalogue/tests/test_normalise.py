"""Unit tests for catalogue/normalise.py and the catalogue build.

Run from the repo root:

    python -m unittest discover -s catalogue/tests -v

Every person name in this file is invented (built on కల్పిత, "fictional"),
initials are arbitrary, and places are made up (ఉదాహరణపురం, "example town") or
a big city where the place-spelling repair is tested (హైదరాబాదు). Never copy a
real byline from the index into a test: this file is published with the repo.
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CAT = os.path.dirname(HERE)
sys.path.insert(0, CAT)

import build_catalogue as bc  # noqa: E402
from normalise import (  # noqa: E402
    child_markers_in_text,
    clean_subtitle,
    compile_fixes,
    norm_key,
    parse_author,
    prefix_remainder,
    role_word_only,
    split_title,
    starts_with_role,
    unwrap_parens,
)

NAME_FIXES = compile_fixes(
    [
        {"pattern": "(?<![\u0c15-\u0c39\u0c58-\u0c5a\u0c3c])\u0c3f", "replace": "జి"},
        {"pattern": "([\u0c15-\u0c39])([\u0c3e-\u0c4c])\\s+(\u0c4d[\u0c15-\u0c39])", "replace": "\\1\\3\\2"},
    ]
)
INITIALS = {"ఎమ్": "ఎం", "యస్": "ఎస్"}
PLACES = {"హైదరాబాదు": "హైదరాబాద్", "సికింద్రాబాదు": "సికింద్రాబాద్"}


def author(raw, **kw):
    kw.setdefault("name_fixes", NAME_FIXES)
    kw.setdefault("initial_variants", INITIALS)
    kw.setdefault("place_variants", PLACES)
    return parse_author(raw, **kw)


class KeyTests(unittest.TestCase):
    def test_spacing_variants_merge(self):
        self.assertEqual(norm_key("బొమ్మలకథ"), norm_key("బొమ్మల కథ"))
        self.assertEqual(norm_key("చుక్కలతో చక్కని బొమ్మ"), norm_key("చుక్కలతో చక్కనిబొమ్మ"))
        self.assertEqual(norm_key("పల్లెసీమలు-పిల్లగాలులు"), norm_key("పల్లెసీమలు - పిల్లగాలులు"))

    def test_zwnj_zwj_and_punctuation_ignored(self):
        self.assertEqual(norm_key("కల్పితేందర్\u200cరావు"), norm_key("కల్పితేందర్ రావు"))
        self.assertEqual(norm_key("కల్పితేందర్\u200dరావు"), norm_key("కల్పితేందర్రావు"))
        self.assertEqual(norm_key("“మీ విలువ ఎంత”?"), norm_key("మీ విలువ ఎంత"))
        self.assertEqual(norm_key("డా॥ ఎం."), norm_key("డా ఎం"))

    def test_vowel_signs_are_kept(self):
        # different words must not collapse
        self.assertNotEqual(norm_key("కథ"), norm_key("కాథ"))
        self.assertNotEqual(norm_key("బైబిల్"), norm_key("బైబిలు"))

    def test_telugu_digits(self):
        self.assertEqual(norm_key("భాగం ౫"), norm_key("భాగం 5"))


class TitleTests(unittest.TestCase):
    def test_serial_tag_and_part(self):
        t = split_title("స్వామి కథ - 5 (సీరియల్)")
        self.assertEqual((t.base, t.part, t.tags), ("స్వామి కథ", 5, ["సీరియల్"]))

    def test_tag_after_dots(self):
        self.assertEqual(split_title("స్వామికథ.. సీరియల్").base, "స్వామికథ")
        self.assertEqual(split_title("తెలుసుకుందామా ..... (క్విజ్)").base, "తెలుసుకుందామా")
        self.assertEqual(split_title("విలువైన క్షణం... కథ").base, "విలువైన క్షణం")

    def test_plain_space_tag_word_is_part_of_name(self):
        t = split_title("బొమ్మల కథ")
        self.assertEqual((t.base, t.tags), ("బొమ్మల కథ", []))

    def test_part_number_patterns(self):
        self.assertEqual(split_title("చుక్కలతో చక్కని బొమ్మ-2").part, 2)
        self.assertEqual(split_title("కథలపోటీ – 4").part, 4)
        self.assertEqual(split_title("రామాయణం (3)").part, 3)
        self.assertEqual(split_title("మహాభారతం 12వ భాగం").part, 12)
        self.assertEqual(split_title("మహాభారతం భాగం - 7").part, 7)
        self.assertEqual(split_title("అమృత గుళికలు-121").part, 121)
        self.assertEqual(split_title("భగవద్గీత ౮").part, None)  # bare number, no separator
        t = split_title("12. ఓం శ్రీ సాయి సత్యస్వరూపాయ నమః")
        self.assertEqual((t.part, t.base), (12, "ఓం శ్రీ సాయి సత్యస్వరూపాయ నమః"))
        # what is left after a series name: "ప్రశ్నోత్తర మాలిక-3 (రామాయణ రహస్యాలు)"
        t = split_title("3 (రామాయణ రహస్యాలు)")
        self.assertEqual((t.part, t.base), (3, "రామాయణ రహస్యాలు"))

    def test_not_part_numbers(self):
        self.assertIsNone(split_title("గోఖలే (1866 - 1915)").part)
        self.assertIsNone(split_title("2").part)
        self.assertEqual(split_title("2").base, "2")

    def test_trailing_punctuation(self):
        self.assertEqual(split_title("వాక్య విభూతి -").base, "వాక్య విభూతి")
        self.assertEqual(split_title("గురువుల పేరు...").base, "గురువుల పేరు")

    def test_prefix_remainder(self):
        self.assertEqual(
            prefix_remainder("బొమ్మల కథ .. పరాధికారము పైనవేసుకొనరాదు", norm_key("బొమ్మలకథ")),
            "పరాధికారము పైనవేసుకొనరాదు",
        )
        self.assertEqual(prefix_remainder("ఎడ్యుకేర్ - పంచభూతాలు", norm_key("ఎడ్యుకేర్")), "పంచభూతాలు")
        self.assertEqual(prefix_remainder("బొమ్మలకథ", norm_key("బొమ్మల కథ")), "")
        self.assertIsNone(prefix_remainder("బొమ్మలకథలు", norm_key("బొమ్మలకథ")))
        # never cut inside an akshara (ా is a combining mark)
        self.assertIsNone(prefix_remainder("బొమ్మల కథా", norm_key("బొమ్మల కథ")))
        # a plain space is not a separator
        self.assertIsNone(prefix_remainder("బైబిల్ కథలు", norm_key("బైబిల్")))

    def test_clean_subtitle(self):
        self.assertEqual(clean_subtitle("..... (సీరియల్) ... చిత్రరావ్రుని కథ").base, "చిత్రరావ్రుని కథ")
        self.assertEqual(clean_subtitle(" - గాంధీ").base, "గాంధీ")

    def test_unwrap_parens(self):
        self.assertEqual(unwrap_parens("(చిక్కే లెక్క)"), "చిక్కే లెక్క")
        self.assertEqual(unwrap_parens("((చిక్కే లెక్క))"), "చిక్కే లెక్క")
        self.assertEqual(unwrap_parens("(ఒకటి) రెండు (మూడు)"), "(ఒకటి) రెండు (మూడు)")
        self.assertEqual(unwrap_parens("(సగం"), "(సగం")

    def test_child_markers_in_titles(self):
        self.assertTrue(child_markers_in_text("చి. కల్పితుడు కవితలు"))
        self.assertTrue(child_markers_in_text("చి॥కల్పితుడు"))
        self.assertTrue(child_markers_in_text("కుమారి కల్పిత"))
        self.assertTrue(child_markers_in_text("కల్పిత, 5వ తరగతి"))
        # a name that ends in కుమారి is not a child marker
        self.assertFalse(child_markers_in_text("శ్రీమతి కల్పితకుమారి"))
        self.assertFalse(child_markers_in_text("మీ పేజీ"))


class AuthorTests(unittest.TestCase):
    def test_prefix_and_place(self):
        m = author("సమర్పణ : పి. కల్పిత, హైదరాబాదు.")
        self.assertEqual((m.role, m.name, m.place, m.junk), ("presented", "పి. కల్పిత", "హైదరాబాద్", ""))
        m = author("సమర్పణః డా॥ కల్పితకుమారి,")
        self.assertEqual((m.role, m.key), ("presented", norm_key("కల్పితకుమారి")))
        self.assertIn("డా॥", m.adult_markers)
        self.assertEqual(m.child_markers, [])  # "…కుమారి" inside a name
        self.assertEqual(author("రచనః కీ॥శే॥ డా॥ కల్పిత ఎ. రావు.").role, "written")
        self.assertEqual(author("సేకరణ : శ్రీమతి కల్పితనామం, ఉదాహరణపురం").role, "collected")
        self.assertEqual(author("Art by Example Artist,").role, "illustrated")

    def test_empty_after_prefix(self):
        self.assertEqual(author("సమర్పణః").junk, "empty")

    def test_role_words(self):
        # a bare role word is a label, not a person
        for raw in ("సమర్పణ", "రచన", "సేకరణ", "చిత్రాలు"):
            self.assertEqual(author(raw).junk, "role_word", raw)
        # a repeated prefix ("రచన : రచన : …") and a lost colon
        m = author("రచన : రచన : టి. కల్పిత, ఉదాహరణపురం")
        self.assertEqual((m.role, m.name, m.place, m.junk), ("written", "టి. కల్పిత", "ఉదాహరణపురం", ""))
        m = author("బొమ్మలు కల్పితచిత్రకారుడు")
        self.assertEqual((m.role, m.key), ("illustrated", norm_key("కల్పితచిత్రకారుడు")))
        # రచన is also a given name: no role, and the class marker is kept
        m = author("రచన, 5వ తరగతి")
        self.assertEqual((m.role, m.key, m.junk), ("", norm_key("రచన"), ""))
        self.assertTrue(m.child_markers)
        self.assertTrue(role_word_only("సమర్పణ"))
        self.assertFalse(role_word_only("సాయిమాట"))
        self.assertTrue(starts_with_role("సమర్పణ : టి. కల్పిత"))
        self.assertFalse(starts_with_role("మా బొమ్మకు మీ రచన"))

    def test_trailing_commas_and_dashes(self):
        m = author("- పి. కల్పితరాయుడు,")
        self.assertEqual((m.name, m.junk), ("పి. కల్పితరాయుడు", ""))

    def test_multi_comma_place(self):
        m = author("టి. కల్పిత, ఉదాహరణపేట, ఉదాహరణపురం")
        self.assertEqual((m.name, m.place), ("టి. కల్పిత", "ఉదాహరణపేట, ఉదాహరణపురం"))

    def test_place_with_cut_off_note(self):
        m = author("శ్రీమతి ఎల్. కల్పిత, ఉదాహరణనగర్. (స్వామి పూర్వ")
        self.assertEqual(m.place, "ఉదాహరణనగర్")

    def test_honorifics_stripped_from_key_only(self):
        a = author("శ్రీమతి. జె. కల్పితకుమారి,")
        b = author("జె. కల్పితకుమారి, ఉదాహరణపురం")
        self.assertEqual(a.key, b.key)
        self.assertIn("శ్రీమతి", a.adult_markers)
        self.assertTrue(a.name.startswith("శ్రీమతి"))

    def test_sri_is_not_stripped_from_names(self):
        self.assertEqual(author("శ్రీకల్పిత, ఉదాహరణపురం").key, norm_key("శ్రీకల్పిత"))
        self.assertEqual(author("శ్రీకల్పిత").adult_markers, [])

    def test_initial_variants(self):
        self.assertEqual(author("యస్. కల్పితరేఖ, ఉదాహరణపురం").key, author("ఎస్. కల్పితరేఖ").key)
        self.assertEqual(author("ఎమ్.ఆర్. కల్పితమూర్తి").key, author("ఎం.ఆర్. కల్పితమూర్తి").key)
        self.assertEqual(author("పి.పి. యస్. కల్పితశర్మ").key, author("పి.పి.ఎస్. కల్పితశర్మ").key)

    def test_decoder_repairs(self):
        self.assertEqual(author("ి. కల్పిత, ఉదాహరణపురం").name, "జి. కల్పిత")
        self.assertEqual(author("కల్పిత లక్షి ్మ").key, author("కల్పిత లక్ష్మి").key)

    def test_child_markers(self):
        m = author("ఎ. కల్పిత 7వ తరగతి")
        self.assertEqual(m.key, norm_key("ఎ. కల్పిత"))
        self.assertTrue(m.child_markers)
        self.assertTrue(author("కల్పిత కృష్ణ, 9వ తరగతి").child_markers)
        self.assertTrue(author("కల్పితుడు, బాలవికాస్ ద్వితీయవర్గం").child_markers)
        self.assertTrue(author("కుమారి కల్పిత").child_markers)
        self.assertTrue(author("చి॥ కల్పిత కిరణ్ (10 సం॥)").child_markers)

    def test_junk(self):
        cases = {
            "(జవాబులు చివరి పేజీలో)": "note_or_label",
            "వినోదం": "note_or_label",
            "(ఇంకా ఉంది.)": "note_or_label",
            "తరువాయి 20వ పేరులో": "note_or_label",
            "Ñ¨^Œ‡áê^Œ∞_»∞": "undecoded_glyphs",
            "kkkkkkkkkkkk": "repeated_chars",
            "i i i i i": "repeated_chars",
            "10.04.1755": "no_letters",
            "లు": "too_short",
            "బాసరలోని జ్ఞాన సరస్వతి": "phrase",
            "మార్గాలు వేరు గమ్యం ఒక్కటే": "phrase",
            "వెధవ గాడిద.. నా నిద్రంతా": "sentence",
            "బదరీనాధ్‌లో - బాబా": "caption_with_quote",
            "ఒక సాయిసోదరి": "anonymous",
            "హైదరాబాదు": "place_only",
        }
        for raw, reason in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(author(raw).junk, reason)

    def test_known_titles_are_not_authors(self):
        titles = {norm_key("చుక్కలతో చక్కని బొమ్మ"), norm_key("గాంధీ")}
        self.assertEqual(author("గాంధీ", known_titles=titles).junk, "title_or_series_name")
        self.assertEqual(author("చుక్కలతో చక్కని బొమ్మ - 4", known_titles=titles).junk != "", True)

    def test_parenthesised_and_garu(self):
        m = author("(కల్పిత సుబ్బమ్మగారు)")
        self.assertTrue(m.parenthesised)
        self.assertIn("గారు", m.adult_markers)
        self.assertEqual(m.key, norm_key("కల్పిత సుబ్బమ్మ"))

    def test_organisation(self):
        self.assertTrue(author("సమర్పణః శ్రీసత్యసాయి సేవాసమితి, ఉదాహరణపురం").org)

    def test_contact_details_are_dropped(self):
        m = author("ఎ. కల్పిత, హైదరాబాద్ 00000 00000")
        self.assertNotRegex(m.place + m.name, r"\d{4}")
        m = author("ఎ. కల్పిత, కల్పిత@ఉదాహరణ")  # address-shaped, not an address
        self.assertNotIn("@", m.place + m.name)


class BuildHelperTests(unittest.TestCase):
    def test_loose_key(self):
        self.assertEqual(bc.loose_key(norm_key("మాటల గారడి")), bc.loose_key(norm_key("మాటలగారడీ")))
        self.assertEqual(bc.loose_key(norm_key("దశావతారగాథలు")), bc.loose_key(norm_key("దశావతారగాధలు")))

    def test_circular_spread(self):
        self.assertEqual(bc._circular_spread([9, 10, 10]), 1)
        self.assertEqual(bc._circular_spread([12, 1]), 1)
        self.assertGreater(bc._circular_spread([1, 4, 7, 10]), 1)

    def test_longest_run(self):
        # positions are indexes in the archive's edition list
        self.assertEqual(bc.longest_run([0, 1, 2, 3], 6), 4)
        self.assertEqual(bc.longest_run([0, 3, 6, 40], 6), 3)  # a title reused years later
        self.assertEqual(bc.longest_run([0, 20, 40, 60], 6), 1)
        self.assertEqual(bc.longest_run([], 6), 0)

    def test_edition_bounds(self):
        self.assertEqual(bc.edition_bound("2003-07", False), (2003, 7))
        self.assertEqual(bc.edition_bound("2003", False), (2003, 0))
        self.assertEqual(bc.edition_bound("2003", True), (2003, 99))
        self.assertIsNone(bc.edition_bound(None, True))
        with self.assertRaises(SystemExit):
            bc.edition_bound("July 2003", False)

    def test_place_key(self):
        self.assertEqual(bc.place_key("ఉదాహరణపురం, ఉదాహరణ జిల్లా"), bc.place_key("ఉదాహరణపురం"))
        self.assertEqual(bc.place_key("బాలవికాస్ గురువు, ఉదాహరణపురం"), bc.place_key("ఉదాహరణపురం"))
        self.assertEqual(bc.place_key("గ్రూపు3 బాలవికాస్ గురువు"), "")
        self.assertNotEqual(bc.place_key("ఉదాహరణపురం"), bc.place_key("ఉదాహరణనగర్"))

    def test_near_name_holds(self):
        from types import SimpleNamespace as NS

        def person(aid, bares, protected=False, status="public_serial", place="", hon=()):
            art = NS(protected=protected, protected_why=["readers' page"] if protected else [],
                     child_piece=protected, edition=NS(id="2030-01"))
            return bc.Author(id=aid, key=aid, status=status, mentions=[
                (art, NS(bare=b, child_markers=[], place=place, adult_markers=list(hon))) for b in bares])

        people = [
            person("a-pin", ["ఎస్. కల్పిత పాఠకురాలు"], protected=True, status="review"),
            person("a-pin1", ["కల్పితఅతిథి"], protected=True, status="review"),
            person("a-longer", ["కల్పిత పాఠకురాలు రావు"]),  # no initials: may be her
            person("a-variant", ["యస్. కల్పిత పాఠకురాలు"]),  # the same initial, spelt another way
            person("a-other", ["కె. కల్పిత పాఠకురాలు"]),  # a different initial: someone else
            person("a-oneword", ["కల్పితఅతిథి రావు"]),  # a one-word pin is too common
            # a one-word spelling with an honorific and a place, seen in a
            # protected piece: it holds the same name from the same place
            person("a-pin2", ["కల్పితసాధకి"], protected=True, status="review",
                   place="ఉదాహరణనగర్", hon=["శ్రీమతి"]),
            person("a-same-town", ["కె. కల్పితసాధకి రావు"], place="ఉదాహరణనగర్", hon=["శ్రీమతి"]),
            person("a-other-town", ["కె. కల్పితసాధకి రావు"], place="ఉదాహరణపురం", hon=["శ్రీమతి"]),
        ]
        authors = {p.id: p for p in people}
        resolver = NS(initial_variants=INITIALS, configured={}, parse=None)
        bc.hold_near_names(authors, resolver, bc.PublishRules())
        held = {p.id for p in people if p.hold == "near_protected_name"}
        self.assertEqual(held, {"a-longer", "a-variant", "a-same-town"})
        self.assertEqual(authors["a-other"].status, "public_serial")
        self.assertEqual(authors["a-other-town"].status, "public_serial")
        self.assertIn("a-pin", authors["a-longer"].reasons[0])
        self.assertIn("a-pin2", authors["a-same-town"].reasons[0])

    def test_one_bare_word(self):
        self.assertTrue(bc.one_bare_word("కల్పిత"))
        self.assertFalse(bc.one_bare_word("కె. కల్పిత"))
        self.assertFalse(bc.one_bare_word("కల్పిత ఉష"))  # a two-letter word is a name word too
        self.assertEqual(bc._name_tokens("కె.కల్పిత కుమారి"), ["కె.", "కల్పిత", "కుమారి"])

    def test_bylines_in_protected_text(self):
        lines = [
            "జోక్ :                 - కల్పిత పాఠకుడు, ఉదాహరణపురం.",
            "మొదటి బహుమతి “మంచి కథ” కల్పిత విజేత, ఉదాహరణపురం.( మూడు సంవత్సరాల చందా)",
            "1. కల్పితఒకటి, 2. కల్పితరెండు, 3. కల్పితమూడు",
            "     కె.వి. కల్పిత లేఖకుడు, ఉదాహరణనగర్.",
            "కె. కల్పితనామం. ఉదాహరణపురం.",
            "సమర్పణః కల్పిత గురువు. ఉదాహరణపురం.",
        ]
        got = bc.protected_text_bylines(lines)
        for want in ("కల్పిత పాఠకుడు, ఉదాహరణపురం", "కల్పిత విజేత, ఉదాహరణపురం", "కల్పితఒకటి",
                     "కల్పితమూడు", "కె.వి. కల్పిత లేఖకుడు, ఉదాహరణనగర్", "కె. కల్పితనామం, ఉదాహరణపురం",
                     "సమర్పణః కల్పిత గురువు. ఉదాహరణపురం"):
            self.assertIn(want, got)

    def test_child_byline_lines(self):
        yes = [
            "- కె. కల్పితకవయిత్రి, 8వ తరగతి",
            "కల్పితకథకుడు, ఏడవ తరగతి, ఉదాహరణపురం.",
            "కల్పిత బాలిక, VII తరగతి",
            "కల్పిత బాలిక. (10 ఏళ్ళు),",
            "కల్పిత బాలిక, 9th Class",
            "8th Class, ఉదాహరణపురం పాఠశాల",
            "కల్పిత బాలిక, బాలవికాస్ విద్యార్థిని, ఉదాహరణపురం.",
            "కల్పిత బాలిక విద్యార్థిని, ఉదాహరణపురం.",
            "కె. కల్పిత బాలిక, కె.వి. గ్రూప్-3 విద్యార్థిని, ఉదాహరణపురం.",
        ]
        no = [
            "<name> మూడవ తరగతి చదువుతున్నాడు.",  # a story
            "పదవ తరగతిలో ఉన్నప్పుడు, స్వామి వచ్చారు",
            "1 సం॥ చందా రూ.240, 2 సం॥లకు రూ.140",  # subscription
            "కల్పిత పెద్దాయన, 60 సం॥లు, ఉదాహరణపురం",  # an adult's age
            "శ్రీ కల్పిత పెద్దాయన, పూర్వ బాలవికాస్ విద్యార్థి, ఉదాహరణపురం.",  # a former pupil
            "తనతో చదువుకుంటున్న ఒక బీద విద్యార్థిని, ఎటువంటి",  # accusative, prose
            "ఒక బీద విద్యార్థిని, బడి నుంచి",
            "మా బాలవికాస్ విద్యార్థి, ఇప్పుడు డాక్టర్",
            "విద్యార్థి, గురువు, తల్లిదండ్రులు అందరూ కలిసి",
            "(గ్రూప్ 1, 2, 3 పిల్లలకు) ప్రత్యేక తరగతులు.",  # a group alone
            "ప్రతి బాలవికాస్ విద్యార్థి, ‘స్వామి మాట’ పాటిస్తే అందరూ ఆనందంగా ఉంటారనడంలో సందేహం లేదు.",
        ]
        for ln in yes:
            self.assertTrue(bc.child_byline_line(ln), ln)
        for ln in no:
            self.assertFalse(bc.child_byline_line(ln), ln)
        # a pupil part first on its line: only right under a short "<name>," line
        self.assertTrue(bc.child_byline_line("బాలవికాస్ విద్యార్థి, ఉదాహరణపురం", "కె. కల్పిత బాలుడు,"))
        self.assertFalse(bc.child_byline_line("బాలవికాస్ విద్యార్థి, ప్రస్తుతం న్యాయమూర్తి", "అందరికీ తెలిసిన ఒకప్పటి"))

    def test_body_child_signals(self):
        filler = ["వారోత్సవాలు భక్తి శ్రద్ధలతో జరిగాయి, అందరూ పాల్గొన్నారు."] * 12

        def sig(*middle, head=()):
            return bc.body_child_signals("\n".join(["శీర్షిక", *head] + filler + list(middle) + filler))

        # a child's byline at the top: a child's piece
        self.assertEqual(sig(head=["కల్పితకథకుడు, ఏడవ తరగతి, ఉదాహరణపురం."]), (True, False, False))
        self.assertEqual(sig(head=["కల్పిత బాలుడు 7వ తరగతి"]), (True, False, False))
        # a child's byline further down (a merged page of poems)
        self.assertEqual(sig("- కె. కల్పితకవయిత్రి, 8వ తరగతి"), (False, True, False))
        # a child named in running text (an event report)
        self.assertEqual(sig("2. చి॥ కల్పితచిన్నారి హనుమాన్ చాలీసా స్పష్టంగా పారాయణం చేశాడు,"), (False, False, True))
        self.assertEqual(sig("ఆ రోజు చి. కల్పితచిన్నారి పాట పాడింది."), (False, False, True))
        # prose, and a cuckoo's "కు. కు." is not an honorific
        self.assertEqual(sig(head=["<name> మూడవ తరగతి చదువుతున్నాడు."]), (False, False, False))
        self.assertEqual(sig("తోపుల్లోంచి కు. కు. అంటూ కోయిల కూతలు వినవస్తున్నాయి"), (False, False, False))

    def test_child_context_words(self):
        body = ("అభివృద్ధి పథంలో కల్పితపుత్ర\n"
                "శ్రీమతి కల్పితతల్లి, పేరెంట్, ఉదాహరణపురం.\n"
                "స్వామికి నమస్కరిస్తూ, మా అబ్బాయి కల్పితఇంటిపేరు కల్పితపుత్ర సాయి బాలవికాస్ 4వ గ్రూపులో\n"
                "చదువుతున్నాడు. పెద్ద పెద్ద బహుమతులు ఎన్నో గెలుచుకున్నాడు ఇంకా ఎన్నో మాటలు.")
        words = bc.child_context_words(body, 5, "అభివృద్ధి పథంలో కల్పితపుత్ర")
        self.assertIn("కల్పితపుత్ర", words)
        self.assertIn("కల్పితఇంటిపేరు", words)
        self.assertNotIn("అభివృద్ధి", words)  # the heading line does not count
        self.assertNotIn("మాటలు", words)  # too far from the mention of the child

    def test_article_ref_is_opaque(self):
        ref = bc.article_ref("2010-01", "05_మీ_పేజీ_-_కల్పిత")
        self.assertRegex(ref, r"^[bcdfghjklmnpqrst]{10}$")
        self.assertEqual(ref, bc.article_ref("2010-01", "05_మీ_పేజీ_-_కల్పిత"))


def _article(title, edition="2030-01", page=1):
    y, m = (int(x) for x in edition.split("-"))
    ed = bc.Edition(id=edition, year=y, month=m, title=edition, order=bc.edition_order(edition, y, m))
    return bc.Article(edition=ed, id="01_x", title=title, start_page=page, db_series="",
                      authors=[], author_sources=[], body="")


class SeriesConfigTests(unittest.TestCase):
    """The shipped series.json against real title forms (2002-2026 TOCs)."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(CAT, "series.json"), encoding="utf-8") as f:
            cls.matcher = bc.SeriesMatcher(json.load(f))

    def match(self, title, edition="2030-01", page=1):
        art = _article(title, edition, page)
        art.tp = self.matcher.title(title)
        self.matcher.match(art, [])
        return art

    def series_of(self, title, edition="2030-01", page=1):
        return self.match(title, edition, page).series_id

    def test_readers_page_spellings(self):
        # పేజీ as printed, as the current decoder writes it (పేజి), with the
        # dropped జ (పేి) and as older decoder output (పేరు)
        for t in ("మీ పేజీ", "మీపేజీ", "మీ పేజి", "మీ పేి", "మీ పేరు"):
            self.assertEqual(self.series_of(t), "mee-page", t)
        for t in ("గురువుల పేజీ", "గురువుల పేజి", "గురువుల పేరు"):
            self.assertEqual(self.series_of(t), "gurus-page", t)

    def test_loose_alias_fallback(self):
        self.assertEqual(self.series_of("బొమ్మలకథ"), "bommala-katha")
        self.assertEqual(self.series_of("స్వామి సూక్తులూ"), "swami-sukthulu")
        self.assertIsNone(self.series_of("కొత్త శీర్షిక"))

    def test_children_page_pattern(self):
        rx = self.matcher.protected_title_res
        for t in ("పిల్లల పేజీ", "పిల్లల పేజి", "బాలల రచనలు", "మా బొమ్మకు మీ రచన", "బొమ్మ మాది .... కథ మీది"):
            self.assertTrue(any(r.search(t) for r in rx), t)

    def test_later_mahabharata_forms(self):
        for t in (
            "శ్రీ ...మహా భారత కథలు ..(సీరియల్)",
            "శ్రీ ... మహా భారత కథలు .. (సీరియల్)",
            "శ్రీమదాంధ్రమహాభారత కథలు",
            "మహాభారతం 12వ భాగం",
        ):
            self.assertEqual(self.series_of(t), "mahabharatam", t)
        self.assertNotEqual(self.series_of("మహాభారతం క్విజ్"), "mahabharatam")

    def test_later_ashtottaram_forms(self):
        for t in ("శ్రీ సత్యసాయి అష్టోత్తర శత..", "శ్రీసత్యసాయి అష్టోత్తర శత", "శ్రీ సత్యసాయి అష్టోత్తర"):
            art = self.match(t)
            self.assertEqual(art.series_id, "sai-ashtottaram", t)
            self.assertIsNone(art.entry_title, t)  # the series name, not a per-month title
        art = self.match("12. ఓం శ్రీ సాయి సత్యస్వరూపాయ నమః")
        self.assertEqual((art.series_id, art.part), ("sai-ashtottaram", 12))

    def test_numbered_columns(self):
        art = self.match("అమృత గుళికలు-121")
        self.assertEqual((art.series_id, art.part), ("amrita-gulikalu", 121))
        art = self.match("శ్రీ మహా భాగవతం 10")
        self.assertEqual((art.series_id, art.part, art.entry_title), ("maha-bhagavatam", 10, None))
        art = self.match("ప్రశ్నోత్తర మాలిక-3 (రామాయణ రహస్యాలు)")
        self.assertEqual((art.series_id, art.part, art.entry_title), ("prashnottara-malika", 3, "రామాయణ రహస్యాలు"))

    def test_ramayana_is_not_every_mention(self):
        self.assertEqual(self.series_of("సంక్షిప్త రామాయణం"), "ramayanam")
        for t in ("రామాయణం క్విజ్", "రామాయణం పేర్లు చెప్పుకోండి", "రామాయణం-ఆధ్యాత్మికహౌసీ"):
            self.assertNotEqual(self.series_of(t), "ramayanam", t)

    def test_member_titles_only_in_their_years(self):
        self.assertEqual(self.series_of("గాంధీ", "2002-09", 16), "mana-charitraka-purushulu")
        self.assertIsNone(self.series_of("గాంధీ", "2030-01", 16))
        art = self.match("మనచారిత్రక పురుషులు గాంధీ", "2002-05", 16)
        self.assertEqual((art.series_id, art.entry_title), ("mana-charitraka-purushulu", "గాంధీ"))

    def test_prayer_of_the_month_page_limit(self):
        self.assertEqual(self.series_of("శాంతి ప్రార్థన", "2003-07", 4), "prarthana")
        self.assertIsNone(self.series_of("మంచిప్రార్థన", "2003-04", 11))

    def test_childrens_drawings_are_protected(self):
        art = self.match("నా బొమ్మ-కల్పిత,ఉదాహరణపురం", "2030-01", 22)
        self.assertEqual(art.series_id, "na-bomma")
        self.assertIn(self.matcher.series["na-bomma"].audience, self.matcher.protected_audiences)

    def test_entry_titles_that_only_repeat_the_series(self):
        # spelling / dots / filler variants of the series name are not titles
        for t in ("భగవాన్ ... దివ్య ...సోపానాలు", "శ్రీ...దివ్య వైభవ సోపానములు"):
            art = self.match(t)
            self.assertEqual((art.series_id, art.entry_title), ("divya-vaibhava-sopanalu", None), t)
        # a role word left after the series name is not a title
        art = self.match("సాయిమాట - సమర్పణ")
        self.assertEqual((art.series_id, art.entry_title), ("sai-mata", None))
        # a real title that contains the series name stays
        art = self.match("గౌరీ ప్రార్థన", "2002-04", 4)
        self.assertEqual((art.series_id, art.entry_title), ("prarthana", "గౌరీ ప్రార్థన"))

    def test_balvikas_group_is_not_a_part_number(self):
        for t in ("బాలవికాస్ క్లాస్ (గ్రూప్ - 2)", "బాలవికాస్ క్లాస్ గ్రూప్ - 2", "బాలవికాస్ క్లాసు"):
            art = self.match(t)
            self.assertEqual((art.series_id, art.part), ("balvikas-class", None), t)


# ---------------------------------------------------------------------------
# End-to-end on a tiny synthetic index (fictional names only)
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE editions (id TEXT PRIMARY KEY, title TEXT NOT NULL, pdf_path TEXT,
  publish_year INTEGER, publish_month INTEGER, volume INTEGER, issue INTEGER,
  total_pages INTEGER, qa_json TEXT, flags_json TEXT, created_at TIMESTAMP);
CREATE TABLE articles (id TEXT NOT NULL, edition_id TEXT NOT NULL, title TEXT NOT NULL,
  start_page INTEGER, end_page INTEGER, series TEXT, authors_json TEXT,
  author_sources_json TEXT, body TEXT NOT NULL, continuation_of TEXT, toc_index INTEGER,
  images_json TEXT, confidence REAL, review_flags_json TEXT, PRIMARY KEY (edition_id, id));
CREATE TABLE catalog_entries (id TEXT PRIMARY KEY, edition_id TEXT NOT NULL, article_id TEXT,
  kind TEXT NOT NULL, text TEXT NOT NULL, page INTEGER, alignment TEXT, source TEXT,
  series_number INTEGER);
"""

CHILD = "కల్పిత బాలుడు"  # a child's byline on ordinary and readers' pages
CHILD2 = "కల్పితబాలిక"  # a child named inside TOC titles
CHILD3 = "కల్పితచిన్నారి"  # recurring "చి. <name> కవితలు"
CHILD4 = "కల్పితవిద్యార్థి"  # recurring "<name>, 5వ తరగతి"
REVIEW_ADULT = "కల్పితవ్యక్తి"  # adult without an honorific: not named
ADULT = "డా॥ కల్పిత రచయిత"  # adult in 3+ editions: named (serial author)
SERIAL2 = "కె. కల్పితగురువు"  # adult presenting a configured column in 2 editions: named
ONE_WORD = "కల్పితఏకపద"  # the same, but one bare word: not named
WINNER = "కల్పిత విజేత"  # adult in 3 editions, also a prize winner in a readers' page
LETTER = "కె. కల్పిత లేఖకుడు"  # adult in 3 editions, also a letter "- <name>, <town>" in మీ పేజీ
KID = "కల్పితపుత్ర"  # a child named in the title of a parent's piece
KID_SURNAME = "కల్పితఇంటిపేరు"
PARENT = "కల్పితతల్లి"
GRANDCHILD = "కల్పితమనుమరాలు"  # a child named in a title, next to "మా మనవరాలు" in the text
TRIBUTE = "కల్పిత పెద్దాయన"  # adult with one byline, named in another piece's title
ONE_OFF = "కల్పితఅతిథి"  # adult with one piece: not named, an individual contribution
COMPETITOR = "కల్పితపోటీదారు"  # adult who also won a story competition
READER = "కల్పిత పాఠకురాలు"  # full name seen on a readers' page
READER_LONG = "కల్పిత పాఠకురాలు రావు"  # longer spelling of READER in 3 ordinary editions
CROWD = ("కల్పితఒకటి", "కల్పితరెండు", "కల్పితమూడు", "కల్పితనాలుగు", "కల్పితఐదు")
ORGANISER = "కె. కల్పిత నిర్వాహకురాలు"  # adult in 2 editions + an event report naming children
EVENT_CHILD = "కల్పితచిన్నారి"  # a child named in the text of event reports
POET_CHILD = "కల్పితకవయిత్రి"  # a child's poem byline in the middle of a merged page
EVENT_TITLE = "ఉదాహరణపురం బాలవికాస్ వారోత్సవం"
POEMS_TITLE = "మంచి కవితల మాల"
FULL_EDITION_TEXT = "సంపూర్ణకల్పితసంచిక"  # only in a whole-edition fallback
PRIVATE = (
    CHILD, CHILD2, CHILD3, CHILD4, REVIEW_ADULT, ONE_OFF, COMPETITOR, READER, FULL_EDITION_TEXT,
    ONE_WORD, WINNER, LETTER, KID, KID_SURNAME, PARENT, GRANDCHILD,
    ORGANISER, EVENT_CHILD, POET_CHILD, EVENT_TITLE, POEMS_TITLE,
    "5వ తరగతి", "6వ తరగతి",
) + CROWD
# Fixture authors the editor has cleared (cleared_ids). Not cleared: everyone
# else, ORGANISER included; being cleared does not get WINNER, LETTER,
# COMPETITOR or READER_LONG named (protected pieces, a near spelling).
CLEARED = (ADULT, f"శ్రీమతి {SERIAL2}", f"శ్రీమతి {READER_LONG}", f"శ్రీమతి {WINNER}", f"శ్రీ {LETTER}",
           f"శ్రీమతి {COMPETITOR}")


def fixture_id(raw: str) -> str:
    """The id the build gives an unconfigured fixture byline."""
    with open(os.path.join(CAT, "authors.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    r = bc.AuthorResolver({**cfg, "authors": []}, set())
    return r.resolve(r.parse(raw))


def make_db(path: str) -> None:
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    rows = []
    for i, (y, m) in enumerate([(2010, 1), (2010, 2), (2010, 3), (2010, 4), (2011, 5)]):
        eid = f"{y}-{m:02d}"
        con.execute(
            "INSERT INTO editions (id, title, publish_year, publish_month) VALUES (?,?,?,?)",
            (eid, eid, y, m),
        )
        rows += [
            (eid, "00_front_matter", "Edition front matter", 1, [], ""),
            (eid, "01_సాయిమాట", "సాయిమాట", 3, ["బాబా"], "సాయిమాట\n...\n- బాబా"),
            (eid, "02_బొమ్మలకథ", "బొమ్మలకథ" if i % 2 else "బొమ్మల కథ", 12, ["బాబా"], "కథ\n- బాబా."),
            (eid, "03_కొత్త_శీర్షిక", "కొత్త శీర్షిక", 14, [], "కొత్త శీర్షిక"),
            (eid, "04_మీ_పేజీ", ("మీ పేజీ", "మీ పేజి", "మీ పేి")[i % 3], 20, [f"{CHILD}, 6వ తరగతి"], "మీ పేజీ"),
            (eid, "05_వ్యాసం", f"వ్యాసం {i}", 8, [], f"వ్యాసం {i}\nరచన : {ADULT}, హైదరాబాద్.\nపాఠం"),
            (eid, "06_స్వామి_కథ", f"స్వామి కథ - {i + 1} (సీరియల్)", 16, [], "కథ"),
            # recurring titles that must never become public series names
            (eid, f"07_చి._{CHILD3}_కవితలు", f"చి. {CHILD3} కవితలు", 23, [], "కవిత"),
            (eid, f"08_{CHILD4},_5వ_తరగతి", f"{CHILD4}, 5వ తరగతి", 24, [], "బొమ్మ"),
            (eid, f"09_{REVIEW_ADULT}_కథలు", f"{REVIEW_ADULT} కథలు", 25,
             [f"{REVIEW_ADULT}, ఉదాహరణపురం"], "కథ"),
        ]
        if i != 2:  # the competitor's ordinary articles (3 editions, with శ్రీమతి)
            rows.append((eid, "10_వ్యాసం", f"ఉపన్యాసం {i}", 27, [f"శ్రీమతి {COMPETITOR}, ఉదాహరణపురం"], "ఉపన్యాసం"))
        if i in (0, 2):  # a configured column presented in two editions
            rows.append((eid, "16_పద్య_సూక్తి", "పద్య సూక్తి", 2,
                         [f"సమర్పణ : శ్రీమతి {SERIAL2}, ఉదాహరణపురం"], "పద్యం"))
        if i < 3:  # the longer spelling of READER in three ordinary editions
            rows.append((eid, "18_సాధన", f"సాధన {i}", 32, [f"శ్రీమతి {READER_LONG}"], "సాధన"))
        if i in (1, 3):  # a configured column presented in two editions, one bare word
            rows.append((eid, "25_అమృత_గుళికలు", f"అమృత గుళికలు-{i}", 44,
                         [f"సమర్పణ : శ్రీమతి {ONE_WORD}, ఉదాహరణపురం"], "గుళిక"))
        if i < 3:  # WINNER's ordinary articles (3 editions)
            rows.append((eid, "21_విజేత", f"మంచి మాట {i}", 35, [f"శ్రీమతి {WINNER}, ఉదాహరణపురం"], "మాట"))
        if i in (1, 2, 3):  # LETTER's ordinary articles (3 editions)
            rows.append((eid, "22_లేఖకుడు", f"చిన్న కథ {i}", 37, [f"శ్రీ {LETTER}, ఉదాహరణపురం"], "కథ"))
    # a child's byline on an ordinary article too
    rows.append(("2010-01", "11_కవిత", "చిన్నారి కవిత", 22, [f"{CHILD} 6వ తరగతి"], "కవిత"))
    # a readers' page whose TOC title carries a child's byline (later TOCs do this)
    rows.append(("2010-01", f"12_మీ_పేజీ_-_{CHILD2},_5వ_తరగతి", f"మీ పేజీ - {CHILD2}, 5వ తరగతి", 21, [], "మీ పేజీ"))
    # a picture story drawn by a child: protected by the byline, subtitle has the name
    rows.append(("2010-02", f"13_బొమ్మల_కథ_-_{CHILD2}_బొమ్మ", f"బొమ్మల కథ - {CHILD2} బొమ్మ", 13,
                 [f"{CHILD2}, 6వ తరగతి"], "బొమ్మ"))
    # a story-competition entry by the competitor
    rows.append(("2010-03", "14_కల్పిత_కథ", "మంచి మనసు", 26, [f"శ్రీమతి {COMPETITOR}, ఉదాహరణపురం"],
                 f"మంచి మనసు\nకథల పోటీ - 1లో ప్రథమ\nబహుమతి పొందిన కథ.\n- శ్రీమతి {COMPETITOR}, ఉదాహరణపురం\nకథ"))
    # one piece by an adult who never writes again: shown, but not named
    rows.append(("2010-02", "15_అతిథి_వ్యాసం", "అతిథి వ్యాసం", 30, [f"శ్రీమతి {ONE_OFF}, ఉదాహరణపురం"], "వ్యాసం"))
    # READER's letter on a readers' page
    rows.append(("2010-04", "17_మీ_పేజీ_లేఖ", "మీ పేజీ", 31, [f"శ్రీమతి {READER}, ఉదాహరణపురం"], "లేఖ"))
    # one contents line with five bylines: several pieces, nobody credited
    rows.append(("2010-04", "19_పెద్దల_మాటలు", "పెద్దల మాటలు", 33, [f"శ్రీ {n}" for n in CROWD], "మాటలు"))
    # a configured series with a single, one-off match is not published
    rows.append(("2010-02", "20_రామాయణం", "సంక్షిప్త రామాయణం", 34, [], "కథ"))
    # a readers' page with competition results: a prize line names WINNER
    rows.append(("2010-02", "26_మీ_పేజీ", "మీ పేజీ", 40, [],
                 f"మీ పేజీ\nవ్యాసరచన పోటీ ఫలితాలు\nమొదటి బహుమతి “మంచి కథ” శ్రీమతి {WINNER}, ఉదాహరణపురం.(చందా)\n"
                 f"రెండవ బహుమతి “మరో కథ” {CHILD}, 7వ తరగతి."))
    # a readers' letter signed "- <name>, <town>." at the end
    rows.append(("2011-05", "27_మీ_పేజీ", "మీ పేజీ", 42, [],
                 f"మీ పేజీ\nసాయిరాం,\nపత్రిక చాలా బాగుంది.\n\n- {LETTER}, ఉదాహరణపురం.\n"))
    # a readers' page that starts with the end of ADULT's article on the page
    # before: that byline is the article's, not the readers' page's
    rows.append(("2010-03", "28_మీ_పేజీ", "మీ పేజీ", 9, [],
                 f"ముగింపు వాక్యం.\n- డా॥ కల్పిత రచయిత, హైదరాబాద్.\nమీ పేజీ\nలేఖ"))
    # a parent's piece about their son: protected, the title names the child
    rows.append(("2010-04", "23_అభివృద్ధి", f"అభివృద్ధి పథంలో {KID}", 38, [f"శ్రీమతి {PARENT}"],
                 f"అభివృద్ధి పథంలో {KID}\n\nశ్రీమతి {PARENT}, పేరెంట్, ఉదాహరణపురం.\n"
                 f"స్వామికి నమస్కరిస్తూ, మా అబ్బాయి {KID_SURNAME} {KID} బాలవికాస్ 4వ గ్రూపులో\n"
                 "చదువుతున్నాడు."))
    # a grandparent's piece: not protected, but the title names the grandchild
    rows.append(("2010-02", "24_ప్రగతి", f"ప్రగతి బాటలో {GRANDCHILD}", 39, ["శ్రీ కల్పితతాతయ్య, ఉదాహరణపురం"],
                 f"ప్రగతి బాటలో {GRANDCHILD}\nశ్రీ కల్పితతాతయ్య, ఉదాహరణపురం.\n"
                 f"స్వామి ఆశీస్సులతో మా మనవరాలు {GRANDCHILD} ఎన్నో బహుమతులు గెలుచుకుంది, అది మాకు ఎంతో ఆనందం."))
    # an adult with one byline, and a tribute to them in a title (running text)
    rows.append(("2010-01", "29_జ్ఞాపకాలు", "జ్ఞాపకాలు", 41, [f"శ్రీ {TRIBUTE}, ఉదాహరణపురం"], "జ్ఞాపకాలు"))
    rows.append(("2010-03", "30_నివాళి", f"{TRIBUTE} గారికి నివాళి", 43, [f"రచన : {ADULT}, హైదరాబాద్"], "నివాళి"))
    # event reports that name children in their text ("చి॥ <name>"): one by
    # ADULT (still named for the other pieces), one that would be ORGANISER's
    # third edition (so ORGANISER is not a serial author)
    filler = "\n".join(["వారోత్సవాలు భక్తి శ్రద్ధలతో జరిగాయి, అందరూ పాల్గొన్నారు."] * 12)
    for eid, aid, page, who in (("2011-05", "31_వారోత్సవం", 45, f"రచన : {ADULT}, హైదరాబాద్"),
                                ("2010-04", "34_వారోత్సవం", 47, f"రచన : శ్రీమతి {ORGANISER}, ఉదాహరణపురం")):
        rows.append((eid, aid, EVENT_TITLE, page, [who],
                     f"{EVENT_TITLE}\n{filler}\n2. చి॥ {EVENT_CHILD} హనుమాన్ చాలీసా స్పష్టంగా పారాయణం చేశాడు,\n"
                     f"{filler}\n{who}."))
    for i in (0, 1):
        rows.append((f"2010-{i + 1:02d}", "35_వ్యాసం", f"సేవ {i}", 48, [f"శ్రీమతి {ORGANISER}, ఉదాహరణపురం"], "సేవ"))
    # a page of several poems: an adult's, then a child's with its byline in the middle
    rows.append(("2010-03", "36_కవితలు", POEMS_TITLE, 49, [f"సేకరణ : శ్రీమతి {ONE_OFF}, ఉదాహరణపురం"],
                 f"{POEMS_TITLE}\n{filler}\n- కె. {POET_CHILD}, 8వ తరగతి\n{filler}\nకవిత"))
    # an edition without a table of contents: one whole-edition article, skipped
    rows.append(("2011-05", "00_full_edition", FULL_EDITION_TEXT, 1, [f"శ్రీమతి {FULL_EDITION_TEXT}"], "అంతా"))
    for eid, aid, title, page, authors, body in rows:
        con.execute(
            "INSERT INTO articles (id, edition_id, title, start_page, end_page, authors_json, "
            "author_sources_json, body) VALUES (?,?,?,?,?,?,?,?)",
            (aid, eid, title, page, page, json.dumps(authors, ensure_ascii=False), "[]", body),
        )
    con.commit()
    con.close()


def write_json(path: str, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = os.path.join(cls.tmp.name, "t.db")
        make_db(cls.db)
        # the committed config, without any authors.local.json
        cls.cfg = cls.config_dir("committed")
        cls.files = cls.run_build("out")
        cls.cat = json.loads(cls.files["catalogue.json"])
        cls.stats = json.loads(cls.files["stats.json"])
        cls.adult_id = next(a["id"] for a in cls.cat["authors"] if a["name"] == ADULT)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def config_dir(cls, name, authors_extra=None, cleared=None, local=None):
        """A copy of the shipped series.json / authors.json, with changes
        (cleared_ids: the fixture's CLEARED unless given)."""
        cfg = os.path.join(cls.tmp.name, "cfg-" + name)
        os.makedirs(cfg, exist_ok=True)
        shutil.copy(os.path.join(CAT, "series.json"), cfg)
        with open(os.path.join(CAT, "authors.json"), encoding="utf-8") as f:
            authors = json.load(f)
        authors["authors"] += authors_extra or []
        authors["cleared_ids"] = [fixture_id(n) for n in CLEARED] if cleared is None else cleared
        write_json(os.path.join(cfg, "authors.json"), authors)
        if local is not None:
            write_json(os.path.join(cfg, bc.LOCAL_AUTHORS), {"authors": local})
        return cfg

    @classmethod
    def run_build(cls, out, config_dir=None, everything=False):
        argv = ["--db", cls.db, "--out", os.path.join(cls.tmp.name, out), "--site-issues", "",
                "--config-dir", config_dir or cls.cfg]
        args = bc.parse_args(argv)
        args.out = os.path.abspath(args.out)
        return bc.build_all(args) if everything else bc.build(args)

    def named(self, cat=None):
        return {a["name"] for a in (cat or self.cat)["authors"]}

    def test_every_entry_carries_the_export_article_id(self):
        # "aid": the public article id of the site's D1 export (see
        # export_article_ids and tests/test_article_ids.py).
        con = sqlite3.connect(self.db)
        aids = bc.export_article_ids(con)
        con.close()
        by_ref = {bc.article_ref(e, a): aid for (e, a), aid in aids.items()}
        entries = [e for s in self.cat["series"] for e in s["entries"]]
        entries += [e for a in self.cat["authors"] for e in a["entries"]]
        entries += [e for c in self.cat.get("contributions", []) for e in c["entries"]]
        self.assertTrue(entries)
        for e in entries:
            self.assertEqual(e["aid"], by_ref[e["ref"]], e["ref"])
            self.assertRegex(e["aid"], r"^%s-a\d{2,3}$" % e["edition"])

    def test_build(self):
        series = {s["id"]: s for s in self.cat["series"]}
        # spacing variants merged into one configured series (+1 protected instalment)
        self.assertEqual(series["bommala-katha"]["count"], 6)
        # part numbers from "స్వామి కథ - N (సీరియల్)"
        self.assertEqual([e["part"] for e in series["swami-katha"]["entries"]], [1, 2, 3, 4, 5])
        # chronological order
        eds = [e["edition"] for e in series["swami-katha"]["entries"]]
        self.assertEqual(eds, sorted(eds))
        # recurring unconfigured title auto-included (5 editions >= 4, close together)
        auto = [s for s in self.cat["series"] if s.get("source") == "auto"]
        self.assertEqual([s["name"] for s in auto], ["కొత్త శీర్షిక"])
        # protected section keeps no titles, whatever the decoder spelling
        self.assertEqual(series["mee-page"]["count"], 10)
        self.assertTrue(all("title" not in e for e in series["mee-page"]["entries"]))
        # a configured series with one match waits for a second instalment
        self.assertNotIn("ramayanam", series)
        self.assertEqual(self.stats["series"]["configured_waiting_for_instalments"], ["ramayanam"])

    def test_only_serial_authors_are_named(self):
        # Baba (allow-list), an adult in 3+ editions, an adult presenting a
        # configured column in 2 editions. Nobody else: not the one with one
        # bare word, nor the two with a byline in the text of a readers' page.
        self.assertEqual(self.named(), {"భగవాన్ శ్రీ సత్యసాయి బాబా", ADULT, f"శ్రీమతి {SERIAL2}"})
        why = {r["name"]: r["why_not_published"]
               for r in csv.DictReader(io.StringIO(self.files["authors_review.csv"]))}
        self.assertIn("one bare word in every byline", why[f"శ్రీమతి {ONE_WORD}"])
        # a prize line and a "- <name>, <town>." letter in మీ పేజీ hold them
        self.assertEqual(why[f"శ్రీమతి {WINNER}"],
                         "byline in the text of a protected piece: section: మీ పేజీ (2010-02)")
        self.assertEqual(why[f"శ్రీ {LETTER}"],
                         "byline in the text of a protected piece: section: మీ పేజీ (2011-05)")
        authors = {a["name"]: a for a in self.cat["authors"]}
        self.assertEqual(authors[ADULT]["roles"], ["written"])
        self.assertEqual(authors[ADULT]["place"], "హైదరాబాద్")
        # Baba credited on సాయిమాట only, not for the filler quote under బొమ్మల కథ
        baba = authors["భగవాన్ శ్రీ సత్యసాయి బాబా"]
        self.assertEqual({e.get("series") for e in baba["entries"]}, {"sai-mata"})
        self.assertEqual(self.stats["authors"]["public_allow_list"], 1)
        self.assertEqual(self.stats["authors"]["public_serial"], 2)

    def test_pieces_that_name_a_child(self):
        # an event report naming children, and a merged page with a child's
        # poem: no titles, nobody named for them, the children nowhere
        self.assertEqual(self.stats["pieces_naming_a_child_in_text"], 3)
        entries = self.cat["contributions"][0]["entries"]
        for ed, page in (("2011-05", 45), ("2010-04", 47), ("2010-03", 49)):
            e = [x for x in entries if (x["edition"], x["page"]) == (ed, page)]
            self.assertEqual(len(e), 1, (ed, page))
            self.assertNotIn("title", e[0])
        # ADULT is not taken for a child: still named, but not for the report
        # (their byline printed again in its text does not count against them)
        adult = next(a for a in self.cat["authors"] if a["name"] == ADULT)
        self.assertNotIn(45, [e["page"] for e in adult["entries"] if e["edition"] == "2011-05"])
        # ORGANISER reaches 3 editions only through the report: not a serial author
        why = {r["name"]: r["why_not_published"]
               for r in csv.DictReader(io.StringIO(self.files["authors_review.csv"]))}
        self.assertIn("not a serial author: 2 edition(s) outside protected pieces", why[f"శ్రీమతి {ORGANISER}"])
        # the child's poem byline keeps that child out (child marker, in the
        # text); the adult bylines in the text of such a piece do not count
        args = bc.parse_args(["--db", self.db, "--site-issues", "", "--config-dir", self.cfg])
        build = bc.build_once(args, use_local=False)
        self.assertIn(fixture_id(f"కె. {POET_CHILD}, 8వ తరగతి"), build.in_text)
        self.assertNotIn(self.adult_id, build.in_text)

    def test_individual_contributions_carry_no_names(self):
        groups = self.cat["contributions"]
        self.assertEqual(len(groups), 1)
        g = groups[0]
        self.assertEqual((g["id"], g["author"], g["contribution"]), ("individual", None, "individual"))
        self.assertEqual(g["count"], len(g["entries"]))
        for e in g["entries"]:
            self.assertIsNone(e["author"])
            self.assertEqual(e["contribution"], "individual")
            self.assertNotIn("authors", e)
        titles = [e.get("title") for e in g["entries"]]
        self.assertIn("అతిథి వ్యాసం", titles)  # one-off adult: listed, not named
        self.assertIn("పెద్దల మాటలు", titles)  # five bylines on one line: nobody named
        self.assertIn("సాధన 0", titles)  # held lookalike: listed, not named
        # a child's piece outside a protected section: listed, title withheld
        child_piece = [e for e in g["entries"] if e["edition"] == "2010-01" and e["page"] == 22]
        self.assertEqual(len(child_piece), 1)
        self.assertNotIn("title", child_piece[0])
        # protected pieces with a byline are counted, never titled
        prot = [e for e in g["entries"] if e.get("series") == "mee-page"]
        self.assertTrue(prot)
        self.assertTrue(all("title" not in e for e in prot))
        self.assertEqual(self.stats["contributions"]["individual_unnamed"], g["count"])
        self.assertEqual(self.stats["author_mentions"]["articles_with_too_many_bylines"], 1)

    def test_series_entries_say_who_is_named(self):
        series = {s["id"]: s for s in self.cat["series"]}
        ids = {a["name"]: a["id"] for a in self.cat["authors"]}
        self.assertTrue(all(e["authors"] == ["baba"] for e in series["sai-mata"]["entries"]))
        self.assertTrue(all(e["authors"] == [ids[f"శ్రీమతి {SERIAL2}"]] for e in series["padya-sukti"]["entries"]))
        # a filler "- బాబా" quote is not a byline
        plain = [e for e in series["bommala-katha"]["entries"] if e["page"] == 12]
        self.assertTrue(plain and all("contribution" not in e and "authors" not in e for e in plain))
        # the child's picture story: an individual contribution, no title
        kid = [e for e in series["bommala-katha"]["entries"] if e["page"] == 13]
        self.assertEqual([(e.get("contribution"), e.get("author", "missing"), e.get("title")) for e in kid],
                         [("individual", None, None)])

    def test_no_raw_article_ids(self):
        entries = [e for grp in ("series", "authors", "contributions") for s in self.cat[grp] for e in s["entries"]]
        self.assertTrue(entries)
        for e in entries:
            self.assertNotIn("article", e)
            self.assertRegex(e["ref"], r"^[bcdfghjklmnpqrst]{10}$")
        # hash ids carry no digits (nothing that could pass for a phone number)
        ids = [x["id"] for x in self.cat["series"] + self.cat["authors"]]
        self.assertTrue([i for i in ids if i.startswith(("a-", "auto-"))])
        for i in ids:
            if i.startswith(("a-", "auto-")):
                self.assertRegex(i, r"^(?:a|auto)-[bcdfghjklmnpqrst]{8}$")
        self.assertNotRegex(self.files["catalogue.json"], r"\d{7,}")

    def test_private_text_never_reaches_public_files(self):
        # names, class mentions and withheld titles: nowhere in public output,
        # ids and series names included
        for name in ("catalogue.json", "stats.json", "preview.html"):
            for s in PRIVATE:
                self.assertNotIn(s, self.files[name], f"{s!r} in {name}")
        # ...but the editor sees them in the private review file
        for s in (CHILD, ONE_OFF, READER):
            self.assertIn(s, self.files["authors_review.csv"])

    def test_auto_discovery_respects_privacy(self):
        props = {p["name"]: p for p in json.loads(self.files["proposals.json"])["proposals"]}
        for t in (f"చి. {CHILD3} కవితలు", f"{CHILD4}, 5వ తరగతి", f"{REVIEW_ADULT} కథలు"):
            self.assertEqual(props[t]["status"], "blocked-privacy", t)
        self.assertEqual(props["కొత్త శీర్షిక"]["status"], "auto-included")
        self.assertEqual([s["id"] for s in self.cat["series"] if s.get("source") == "auto"],
                         [props["కొత్త శీర్షిక"]["id"]])

    def test_competition_entry_is_protected(self):
        self.assertFalse([a for a in self.cat["authors"] if COMPETITOR in a["name"]])
        self.assertEqual(self.stats["competition_entries_protected"], 1)
        self.assertIn("story-competition entry", self.files["authors_review.csv"])

    def test_near_spelling_of_a_protected_name_is_held(self):
        # READER_LONG qualifies on its own (శ్రీమతి, 3 editions), but READER
        # wrote on a readers' page: held, from the index alone (no local file)
        self.assertNotIn(f"శ్రీమతి {READER_LONG}", self.named())
        self.assertEqual(self.stats["authors"]["held_although_otherwise_qualified"], {"near_protected_name": 1})
        self.assertIn("close to a name that is not named", self.files["authors_review.csv"])

    def test_children_named_in_titles(self):
        # a parent's piece about their son is protected; a grandparent's
        # piece keeps its byline but the title naming the grandchild goes
        self.assertEqual(self.stats["parent_pieces_protected"], 1)
        self.assertEqual(self.stats["title_redactions"].get("child_context"), 1)
        entries = [e for e in self.cat["contributions"][0]["entries"] if e["edition"] in ("2010-02", "2010-04")]
        for page in (38, 39):
            e = [x for x in entries if x["page"] == page]
            self.assertEqual(len(e), 1, page)
            self.assertNotIn("title", e[0])
        self.assertIn("parent", self.files["authors_review.csv"])

    def test_spilled_byline_of_the_article_before(self):
        # ADULT's byline at the top of the next page (a readers' page) does
        # not count as an appearance in a protected piece
        self.assertIn(ADULT, self.named())

    def test_running_text_switch(self):
        # default (children_and_uncleared): an adult with a byline who is not
        # named may still be named in another piece's title; "unnamed" withholds it
        title = f"{TRIBUTE} గారికి నివాళి"
        self.assertEqual(self.stats["running_text_names"], "children_and_uncleared")
        self.assertIn(title, self.files["catalogue.json"])
        cfg = self.config_dir("strict")
        with open(os.path.join(cfg, "series.json"), encoding="utf-8") as f:
            series = json.load(f)
        series["settings"]["running_text_names"] = "unnamed"
        write_json(os.path.join(cfg, "series.json"), series)
        files = self.run_build("strict", cfg)
        self.assertNotIn(title, files["catalogue.json"])
        self.assertNotIn(TRIBUTE, files["catalogue.json"])
        series["settings"]["running_text_names"] = "everyone"
        write_json(os.path.join(cfg, "series.json"), series)
        with self.assertRaises(SystemExit):
            self.run_build("bad-policy", cfg)

    def test_local_names_in_titles_need_withheld_refs(self):
        # a name pinned in authors.local.json must not stay in a public title:
        # the build stops and lists the article ref to withhold
        local = [{"id": "kalpita-peddayana", "name": f"శ్రీ {TRIBUTE}"}]
        files, _, errors = self.run_build("loc-title", self.config_dir("loc-title", local=local), everything=True)
        self.assertEqual(len(errors), 1)
        self.assertIn("withhold_title_refs", errors[0])
        self.assertNotIn(TRIBUTE, errors[0])
        ref = next(e["ref"] for a in self.cat["authors"] for e in a["entries"] if e.get("title") == f"{TRIBUTE} గారికి నివాళి")
        self.assertIn(ref, errors[0])
        # with the ref committed, a fresh clone and the local build agree
        def withheld(name, local=None):
            cfg = self.config_dir(name, local=local)
            with open(os.path.join(cfg, "series.json"), encoding="utf-8") as f:
                series = json.load(f)
            series["settings"]["withhold_title_refs"] = [ref]
            write_json(os.path.join(cfg, "series.json"), series)
            return cfg
        files, _, errors = self.run_build("loc-ok", withheld("loc-ok", local), everything=True)
        self.assertEqual(errors, [])
        fresh = self.run_build("loc-fresh", withheld("loc-fresh"))
        for k in bc.PUBLIC_FILES:
            self.assertEqual(files[k], fresh[k], k)
        self.assertNotIn(TRIBUTE, fresh["catalogue.json"])

    def test_site_list_does_not_change_public_files(self):
        # a fresh clone without the site repo next door writes the same files
        site = os.path.join(self.tmp.name, "issues.json")
        write_json(site, {"issues": [{"id": "2010-01"}, {"id": "2010-02"}]})
        args = bc.parse_args(["--db", self.db, "--out", os.path.join(self.tmp.name, "site"),
                              "--site-issues", site, "--config-dir", self.cfg])
        args.out = os.path.abspath(args.out)
        files, warnings, _ = bc.build_all(args)
        for k in bc.PUBLIC_FILES:
            self.assertEqual(files[k], self.files[k], k)
        self.assertTrue(any("not in the site's issues.json" in w for w in warnings))
        self.assertNotIn("site_list", self.files["stats.json"])

    def test_whole_edition_fallback_is_skipped(self):
        self.assertEqual(self.stats["articles_skipped"].get("00_full_edition"), 1)
        self.assertNotIn(FULL_EDITION_TEXT, self.files["authors_review.csv"])

    def test_withheld_titles_are_counted(self):
        self.assertGreaterEqual(self.stats["title_redactions"].get("protected", 0), 2)

    def test_deterministic(self):
        a = self.run_build("a")
        b = self.run_build("b")
        for k in ("catalogue.json", "stats.json", "proposals.json", "authors_review.csv"):
            self.assertEqual(a[k], b[k], k)

    def test_allow_list_must_pass_child_safety(self):
        cfg = self.config_dir("allow", authors_extra=[
            {"id": "kalpita-poti", "name": f"శ్రీమతి {COMPETITOR}", "visibility": "public"}])
        files = self.run_build("allow", cfg)
        self.assertNotIn(f"శ్రీమతి {COMPETITOR}", self.named(json.loads(files["catalogue.json"])))
        self.assertIn("allow-listed, but appears in a protected section", files["authors_review.csv"])

    def test_only_cleared_serial_authors_are_named(self):
        cleared = [fixture_id(n) for n in CLEARED if n != ADULT]
        files, warnings, errors = self.run_build("hold", self.config_dir("hold", cleared=cleared), everything=True)
        self.assertEqual(errors, [])
        self.assertNotIn(ADULT, self.named(json.loads(files["catalogue.json"])))
        self.assertEqual(json.loads(files["stats.json"])["authors"]["held_although_otherwise_qualified"],
                         {"near_protected_name": 1, "not_cleared": 1})
        # the build lists the id (never the name) for the editor
        w = [x for x in warnings if "qualify as serial authors" in x]
        self.assertEqual(len(w), 1)
        self.assertIn(self.adult_id, w[0])
        self.assertNotIn(ADULT, w[0])
        # ...and the cleared ids it does not name (here: held by the child-safety checks)
        stale = [x for x in warnings if "cleared_ids lists" in x]
        self.assertEqual(len(stale), 1)
        self.assertIn(fixture_id(f"శ్రీమతి {WINNER}"), stale[0])
        self.assertNotIn(WINNER, stale[0])
        # the old list of held ids is refused
        cfg = self.config_dir("old-holds")
        with open(os.path.join(cfg, "authors.json"), encoding="utf-8") as f:
            authors = json.load(f)
        authors["hold_ids"] = []
        write_json(os.path.join(cfg, "authors.json"), authors)
        with self.assertRaises(SystemExit):
            self.run_build("old-holds", cfg)

    def test_committed_pins(self):
        # a different spelling of someone pinned in review is held too
        cfg = self.config_dir("pin", authors_extra=[
            {"id": "kalpita-rachayata", "name": "కల్పిత రచయత", "visibility": "review"}])
        files = self.run_build("pin", cfg)
        self.assertNotIn(ADULT, self.named(json.loads(files["catalogue.json"])))
        self.assertIn("close to a name that is not named (kalpita-rachayata)", files["authors_review.csv"])

    def test_local_file_never_changes_public_files(self):
        # local merges and pins of people who are not named anyway: the
        # public files are byte-identical to a fresh clone's
        cfg = self.config_dir("local", local=[
            {"id": "kalpita-vyakti", "name": REVIEW_ADULT, "aliases": [ONE_OFF], "note": "same person?"}])
        files, warnings, errors = self.run_build("local", cfg, everything=True)
        self.assertEqual(errors, [])
        for k in bc.PUBLIC_FILES:
            self.assertEqual(files[k], self.files[k], k)
        self.assertIn("kalpita-vyakti", files["authors_review.csv"])  # private files use it
        self.assertEqual([w for w in warnings if "qualify as serial authors" in w], [])  # nothing to commit

    def test_local_pin_must_not_be_cleared(self):
        local = [{"id": "kalpita-rachayita", "name": ADULT}]
        with self.assertRaises(bc.HoldDrift) as cm:
            self.run_build("drift", self.config_dir("drift", local=local))
        self.assertIn(self.adult_id, cm.exception.errors[0])
        self.assertIn("cleared_ids", cm.exception.errors[0])
        self.assertNotIn(ADULT, cm.exception.errors[0])
        # with the id taken out of cleared_ids, a fresh clone holds the same
        # people, and nothing in the committed files says who is held
        uncleared = [fixture_id(n) for n in CLEARED if n != ADULT]
        with_local = self.run_build("held", self.config_dir("held", cleared=uncleared, local=local))
        fresh = self.run_build("fresh", self.config_dir("fresh", cleared=uncleared))
        for k in bc.PUBLIC_FILES:
            self.assertEqual(with_local[k], fresh[k], k)
        self.assertNotIn(ADULT, self.named(json.loads(fresh["catalogue.json"])))
        # a pinned name whose id is cleared stops the build, even if the
        # rules do not name that person today
        tatayya = fixture_id("శ్రీ కల్పితతాతయ్య")
        _, _, errors = self.run_build(
            "pin-cleared",
            self.config_dir("pin-cleared", cleared=[fixture_id(n) for n in CLEARED] + [tatayya],
                            local=[{"id": "kalpita-tatayya", "name": "శ్రీ కల్పితతాతయ్య"}]),
            everything=True)
        self.assertEqual(len(errors), 1)
        self.assertIn(tatayya, errors[0])
        # and a local entry cannot ask to be published
        with self.assertRaises(SystemExit):
            self.run_build("bad", self.config_dir("bad", local=[{"id": "x", "name": ADULT, "visibility": "public"}]))

    def test_check_mode(self):
        out = os.path.join(self.tmp.name, "check")
        argv = ["--db", self.db, "--out", out, "--site-issues", "", "--config-dir", self.cfg, "-q"]
        self.assertEqual(bc.main(argv), 0)
        self.assertEqual(bc.main(argv + ["--check"]), 0)
        with open(os.path.join(out, "stats.json"), "a", encoding="utf-8") as f:
            f.write(" ")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(bc.main(argv + ["--check"]), 1)
        self.assertIn("out of date: stats.json", err.getvalue())


@unittest.skipUnless(
    os.path.exists(bc.DEFAULT_DB) and os.path.exists(os.path.join(CAT, bc.LOCAL_AUTHORS)),
    "needs the repo's ssbm_archive.db and the private authors.local.json",
)
class RepoConfigTests(unittest.TestCase):
    """On the editor's machine: the private file holds nobody that the
    committed config would name, so a fresh clone names the same people."""

    def test_fresh_clone_names_the_same_people(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = bc.parse_args(["--db", bc.DEFAULT_DB, "--out", tmp, "--site-issues", ""])
            files, warnings, errors = bc.build_all(args)
            self.assertEqual(errors, [])
            args = bc.parse_args(["--db", bc.DEFAULT_DB, "--out", tmp, "--site-issues", "", "--no-local"])
            fresh, _, _ = bc.build_all(args)
            for k in bc.PUBLIC_FILES:
                self.assertEqual(files[k], fresh[k], k)

    def test_no_private_name_in_committed_files(self):
        """No spelling (7 letters or more, spaces, dots and ZWNJ ignored) of a
        person who is not named is in a .py, .md or .json file that git would
        commit: code examples, docstrings, notes and fixtures must use invented
        names. The generated public outputs follow running_text_names: no
        child, possible child or uncleared adult (authors.local.json, holds)
        in them. Prints ids and line numbers only."""
        repo = os.path.dirname(CAT)
        try:
            out = subprocess.run(
                ["git", "-C", repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                capture_output=True, check=True,
            ).stdout.decode("utf-8")
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git is not available")
        paths = sorted(p for p in out.split("\0") if p.endswith((".py", ".md", ".json")))
        with tempfile.TemporaryDirectory() as tmp:
            args = bc.parse_args(["--db", bc.DEFAULT_DB, "--out", tmp, "--site-issues", ""])
            args.out = os.path.abspath(args.out)
            build = bc.build_once(args, use_local=True)
        public = set()
        everyone: dict[str, str] = {}  # compact spelling -> author id
        never: dict[str, str] = {}  # the same, for children and uncleared adults only
        for au in build.authors.values():
            if au.status in bc.PUBLIC_STATUSES:
                public |= {norm_key(m.bare) for _, m in au.mentions} | {norm_key((au.cfg or {}).get("name"))}
                continue
            # people only: "శ్రీ సత్యసాయి సేవా సమితి" is not a name
            found = {norm_key(m.bare): au.id for _, m in au.mentions if m.bare and not m.org}
            everyone.update(found)
            if bc.keep_out_of_titles(au):
                never.update(found)
        with open(os.path.join(CAT, bc.LOCAL_AUTHORS), encoding="utf-8") as f:
            for a in json.load(f).get("authors") or []:
                for n in [a.get("name")] + [x["name"] if isinstance(x, dict) else x for x in a.get("aliases") or []]:
                    if n:
                        k = norm_key(build.resolver.parse(n, check_titles=False).bare)
                        everyone[k] = never[k] = a.get("id", "?")

        def usable(keys):
            # a spelling inside a public author's own name is that name, not a leak
            return {k: i for k, i in keys.items() if len(k) >= 7 and not any(k in p for p in public)}

        everyone, never = usable(everyone), usable(never)
        self.assertTrue(never)
        hits = []
        for path in paths:
            keys = never if path.startswith("catalogue/out/") else everyone
            try:
                with open(os.path.join(repo, path), encoding="utf-8") as f:
                    lines = f.read().splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for no, line in enumerate(lines, 1):
                lk = norm_key(line)
                hits += [f"{path}:{no} ({keys[k]})" for k in keys if k in lk]
        self.assertEqual(hits, [], "private names in committed files (author ids shown)")

if __name__ == "__main__":
    unittest.main()
