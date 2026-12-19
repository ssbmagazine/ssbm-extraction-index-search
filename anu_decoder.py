import os
import json
import re

# Layouts the decoder knows. Anu 6 covers 2002–2022 PageMaker exports; Anu 7
# appears from late 2023 (same font names, different glyph slots).
LAYOUTS = ("anu6", "anu7")

# How the PDF text layer names the font bytes:
#   macroman — glyph names resolve to MacRoman characters (Type 1 / TrueType
#              exports from the Mac PageMaker workflow; the historical default)
#   cp1252   — the ToUnicode map already yields Windows-1252 characters
#              (Type0 / Identity-H exports such as 2011-02 and 2011-05)
SOURCES = ("macroman", "cp1252")

# PyMuPDF sometimes reports a look-alike code point for a MacRoman glyph name.
# Map them back so the MacRoman → Windows-1252 transcode finds the byte.
_PDF_CHAR_FIXUPS = {
    "\u0394": "\u2206",  # GREEK CAPITAL DELTA → INCREMENT (mac 0xC6)
    "\u2126": "\u03a9",  # OHM SIGN → GREEK CAPITAL OMEGA (mac 0xBD)
    "\u03bc": "\u00b5",  # GREEK SMALL MU → MICRO SIGN (mac 0xB5; Anu 7 closing quote)
    "\u2219": "\u00b7",  # BULLET OPERATOR → MIDDLE DOT (mac 0xE1)
}

# Symbol-encoded TrueType subsets (e.g. 2023-08 "CIDFont+F4") put byte N at
# U+F000+N in the private use area.
_PUA_SYMBOL = re.compile("[\uf020-\uf0ff]")


def pua_to_cp1252(text):
    """Map symbol-font private-use code points (U+F0xx) to Windows-1252 chars."""
    if not text or not _PUA_SYMBOL.search(text):
        return text

    def _one(m):
        b = ord(m.group(0)) - 0xF000
        try:
            return bytes([b]).decode("cp1252")
        except UnicodeDecodeError:
            return chr(b)

    return _PUA_SYMBOL.sub(_one, text)


# Unaspirated → aspirated consonant (the stroke Anu 7 types as a separate ¤)
_ASPIRATE = {
    "క": "ఖ",
    "గ": "ఘ",
    "చ": "ఛ",
    "జ": "ఝ",
    "ట": "ఠ",
    "డ": "ఢ",
    "త": "థ",
    "ద": "ధ",
    "ప": "ఫ",
    "బ": "భ",
}
# (a virama may sit between: సెల్ప్¤ → సెల్ఫ్, స్కార్ప్¤ → స్కార్ఫ్)
_ANU7_ASPIRATE = re.compile("([" + "".join(_ASPIRATE) + "])([\u0c3e-\u0c4d\u0c55\u0c56]*)\u00a4")
# Anu 7 "T" is the ు tail; left over after a consonant cluster it is still
# ు (కొడుకుకు typed ¿£T, జీవరాశులలో typed XøT). After a virama it is a
# typo with no reading of its own (2024-08 contents: "బాలవికాస్T").
_ANU7_U_TAIL = re.compile("([\u0c15-\u0c39](?:\u0c4d[\u0c15-\u0c39])*)T")
_ANU7_DEAD_TAIL = re.compile("(?<=\u0c4d)T(?![A-Za-z])")
# Talakattu ("tick") glyphs typed twice: the consonant already carries one,
# so a stray tick between two letters is dropped (దÈగ్గర, చే¬స్తా, భ›క్తు).
# Î before a virama can be an aspiration stroke (అధ్యయన) and is kept.
_ANU6_STRAY_TICK = re.compile(
    "(?<=[\u0c00-\u0c7f])(?:[\u203a\u00a1\u00ac\u00c8\u00d7]|\u00ce(?!\u0c4d))(?=[\u0c00-\u0c7f])"
)
# Anu 6 types ళ-vattu and డ-vattu with the same glyph (¤; the two look alike
# in print). After ళ it is ళ్ళ (కళ్ళు, వెళ్ళు); after any other consonant it
# is డ-vattu: బాధపడ్డాడు (2002-03 p20), రోడ్డు, రెడ్డి, బోర్డు, షిర్డి,
# గార్డెన్స్, కోఆర్డినేటర్, వరల్డ్, బిల్డింగ్. Anu 7 never produces X్ళ.
ANU6_LLA_VATTU = re.compile("([\u0c15-\u0c32\u0c34-\u0c39][\u0c3e-\u0c4c\u0c55\u0c56]*)\u0c4d\u0c33")
_TELUGU_CHAR = re.compile("[\u0c00-\u0c7f]")


def fix_anu6_da_vattu(text):
    """X్ళ (X ≠ ళ) → X్డ in Anu 6 output; ళ్ళ is left alone."""
    return ANU6_LLA_VATTU.sub("\\1\u0c4d\u0c21", text) if text else text


class AnuToUnicodeDecoder:
    def __init__(self, mappings_path=None):
        self.POLLU = "్"
        self.ZWNJ = "‌"
        
        if not mappings_path:
            # Default to the path in the telugu-encoder workspace directory
            mappings_path = os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                "telugu-encoder",
                "u2a7mappings.json"
            )
            
        with open(mappings_path, "r", encoding="utf-8") as f:
            self.mappings_data = json.load(f)
            
        # Build reversed mapping engines for both layouts
        self.engines = {
            "anu6": self._build_engine("unicode2Anu6", "unicode2Anu6_vattu", "unicode2Anu6_gunintam"),
            "anu7": self._build_engine("unicode2Anu7", "unicode2Anu7_vattu", "unicode2Anu7_gunintam")
        }
        self._inject_overrides()

    def _build_engine(self, base_key, vattu_key, gunintam_key):
        mapping = {}
        
        base_map = self.mappings_data.get(base_key, {})
        vattu_map = self.mappings_data.get(vattu_key, {})
        gunintam_map = self.mappings_data.get(gunintam_key, {})
        
        # Reverse and merge mappings: Anu-string -> { text: UnicodeText, type: type_str }
        def add_entries(source_map, type_str):
            for uni_char, raw_val in source_map.items():
                if not raw_val:
                    continue
                raw_str = str(raw_val)
                
                # Check for vowelsign type override in base
                current_type = type_str
                if type_str == "base" and len(uni_char) > 0:
                    cp = ord(uni_char[0])
                    if 3134 <= cp <= 3148: # ా to ౌ
                        current_type = "vowelsign"
                        
                # Exclude digits range
                if len(uni_char) > 0:
                    cp = ord(uni_char[0])
                    if 3174 <= cp <= 3183: # Telugu digits
                        continue
                        
                # Resolve duplicate mapping collisions (prefer standard characters)
                if raw_str in mapping:
                    existing = mapping[raw_str]["text"]
                    if "ౘ" in existing and "చ" in uni_char:
                        pass
                    elif "ౘ" in uni_char:
                        continue
                    if "ౙ" in existing and "జ" in uni_char:
                        pass
                    elif "ౙ" in uni_char:
                        continue
                    if raw_str == "^Î:" and uni_char == "ధః":
                        continue

                mapping[raw_str] = {
                    "text": uni_char,
                    "type": current_type
                }
                
        add_entries(base_map, "base")
        add_entries(vattu_map, "vattu")
        add_entries(gunintam_map, "gunintam")
        
        # Sort keys by length descending to match longest glyphs first
        sorted_keys = sorted(mapping.keys(), key=len, reverse=True)
        max_len = len(sorted_keys[0]) if sorted_keys else 0
        
        return {
            "mapping": mapping,
            "keys": sorted_keys,
            "max_len": max_len
        }

    def _inject_overrides(self):
        # The converter table already maps w -> గీ, l -> జి, b -> లీ; earlier
        # overrides here (w -> రా, l -> ి, b -> ్లీ) turned సుగ్రీవుడు into
        # సురావ్రుడు and పేజి into పేరు across the corpus, so they are gone.
        overrides = {
            "\x71\xb6": {"text": "మీ", "type": "gunintam"},       # q¶ -> మీ
            "\xf9": {"text": "ొ", "type": "vowelsign"},          # ù -> ొ
            "\u0192\x8f\u2019": {"text": "భ", "type": "base"},  # ƒ\x8f’ -> భ
            "\u0192\x8f": {"text": "భ", "type": "base"},         # ƒ\x8f -> భ
            "\u0192": {"text": "భ", "type": "base"},             # ƒ -> భ
            "\xc7": {"text": "హ", "type": "base"},               # Ç -> హ
            "\xab": {"text": "త", "type": "base"},               # « -> త
            
            # Vowelsign and layout fixes
            "\xb0": {"text": "ు", "type": "vowelsign"},           # ° -> ు
            "\u03bc": {"text": "ు", "type": "vowelsign"},        # μ -> ు
            "\u00b5": {"text": "ు", "type": "vowelsign"},        # µ -> ు
            
            # Sha-family overrides for Priyaanka font
            "\x77\x9f": {"text": "ష", "type": "base"},            # w\x9f -> ష
            "\x77\xbe": {"text": "షి", "type": "gunintam"},        # w¾ -> షి
            "\x77\xee": {"text": "షీ", "type": "gunintam"},        # wî -> షీ
            
            # డ + డ-vattu: బిడ్డ, చెడ్డ, అడ్డం, గుడ్డ, పడ్డ (2008-11 contents
            # "ఆదర్శ రైతు బిడ్డ"). An earlier override read it as డిన.
            "_È¤": {"text": "డ్డ", "type": "gunintam"},          # _È¤ -> డ్డ

            # Corpus audit (2002–2022 masters): slots the converter tables miss
            "ä›": {"text": "క", "type": "gunintam"},           # ä› -> క (ఒకరు, కనుక)
            "Ý": {"text": "హ", "type": "vattu"},               # Ý -> ్హ (అర్హత, కొల్హాపూర్)
            "å": {"text": "ౖ", "type": "vowelsign"},           # ెå -> ై (ఎత్తైన)
            "þ": {"text": "×", "type": "base"},                # þ -> × (2006-05 "9 × 12 = 108")
        }

        # Anu 7 slots missing from the converter tables (seen in 2023–2026 masters)
        anu7_overrides = {
            "\xd6": {"text": "ూ", "type": "vowelsign"},  # Ö -> ూ tail (మూడు, మయూర, సమూహం)
            "`": {"text": "-", "type": "base"},  # ` -> dash (భగవద్గీత - ప్రాశస్త్యం)
            "sT\xd6": {"text": "యీ", "type": "base"},  # య + long tail = యీ (సాయీ, 2023-07)
            # ె prefix + హ body + long tail; the table only knows the one-glyph
            # form "¬" (హోమము, మహోన్నత, అహోబిలం: 2023–2026)
            "\u2122VA": {"text": "హో", "type": "gunintam"},
            "G": {"text": "+", "type": "base"},  # తత్ + త్వమ్ + అసి (2024-08 p2), 0+0 = 0
            # consonant bodies typed without their usual second glyph
            "\xfd": {"text": "ల", "type": "gunintam"},  # ý: కావలసిన, విదేశాల, బాలవికాస్
            "u": {"text": "బ", "type": "gunintam"},  # u: బ్రహ్మార్పణం (çu = బ్ర)
            "U": {"text": "ఖ", "type": "gunintam"},  # U: శంఖనాదం
            "\xbf": {"text": "క", "type": "gunintam"},  # ¿: పత్రిక, నివేదిక
            "d": {"text": "స", "type": "gunintam"},  # d: అహింస
            # vattu glyphs the table keys with their base consonant ("ప్పు" ->
            # ð, "క్ష్మ" -> ë), so the base came out twice (ఇప్ప్పుడు,
            # లక్క్ష్మి); the glyph is only the part under the consonant
            "\xf0": {"text": "పు", "type": "vattu"},  # ð: ఇప్పుడు, అప్పుడు
            "\xeb": {"text": "ష్మ", "type": "vattu"},  # ë: లక్ష్మి
        }

        for layout, table in (("anu6", overrides), ("anu7", anu7_overrides)):
            engine = self.engines[layout]
            for raw_str, val in table.items():
                engine["mapping"][raw_str] = val
                if raw_str not in engine["keys"]:
                    engine["keys"].append(raw_str)

            # Re-sort keys by length descending
            engine["keys"] = sorted(engine["keys"], key=len, reverse=True)
            engine["max_len"] = len(engine["keys"][0]) if engine["keys"] else 0

    def _macroman_to_cp1252_char(self, b):
        try:
            return bytes([b]).decode('cp1252')
        except UnicodeDecodeError:
            # Map undefined control bytes directly to their Latin-1 control character codepoints
            return chr(b)

    def transcode_from_macroman(self, text):
        # Normalize characters that PyMuPDF decodes differently from python's mac_roman (e.g. U+0394 Delta -> U+2206 Increment)
        normalization = _PDF_CHAR_FIXUPS
        transcoded = []
        for char in text:
            if "\uf020" <= char <= "\uf0ff":
                # symbol-font glyph without a MacRoman name: the code is the byte
                transcoded.append(self._macroman_to_cp1252_char(ord(char) - 0xF000))
                continue
            char = normalization.get(char, char)
            try:
                # Encode character to byte using mac_roman
                b = char.encode('mac_roman')
                # Decode byte using cp1252 / latin1 hybrid mapping
                transcoded.append(self._macroman_to_cp1252_char(b[0]))
            except Exception:
                # Fallback to original character
                transcoded.append(char)
        return "".join(transcoded)

    def decode(self, text, layout="anu6", source="macroman"):
        """Decode one run of Anu-encoded text to Unicode Telugu.

        ``layout`` is "anu6" or "anu7"; ``source`` says how the PDF text layer
        spells the font bytes (see SOURCES). Symbol-font private-use code
        points are always folded to Windows-1252 first.
        """
        if not text:
            return ""

        if source == "cp1252":
            processed_text = pua_to_cp1252(text)
        else:
            # Transcode text from PDF MacRoman representation to ANSI (Windows-1252) representation
            processed_text = self.transcode_from_macroman(text)
        
        # Get active engine
        engine = self.engines.get(layout, self.engines["anu6"])
        mapping = engine["mapping"]
        keys = engine["keys"]
        max_len = engine["max_len"]
        
        # Standardize ligatures. In the magazine's Anu 7 fonts 0x8F is the
        # vocalic-R sign (కృతజ్ఞత, దృష్టి, హృదయం), not a space: fold it onto the
        # table's own ృ slot (0x7F).
        if layout == "anu7":
            processed_text = processed_text.replace("\u008f", "\u007f").replace("\u00ad", "TT").replace("\u00c5\u00a3", "Å£")
        
        e = "" # consonant accumulator
        n = "" # vowelsign accumulator
        s = "" # ra-vattu accumulator
        v = "" # vattu accumulator
        o = False # ZWNJ / trailing halant flag
        
        u = 0
        a = len(processed_text)
        
        while u < a:
            matched = False
            # Greedy matching for mapped strings
            for c in range(min(max_len, a - u), 0, -1):
                chunk = processed_text[u:u+c]
                l = mapping.get(chunk)
                
                if l:
                    text_val = l["text"]
                    type_val = l["type"]
                    
                    if type_val == "vattu" and text_val != "ర":
                        e += self.POLLU + text_val
                    else:
                        # Side-effect buffer flushing matching Suresh's JS logic
                        # i.e., whenever we match anything other than vattu (not ర), we flush v and n
                        if v:
                            e += self.POLLU + v
                            v = ""
                            s = ""
                        if n:
                            e += n
                            n = ""
                            
                        if type_val == "vowelsign":
                            n += text_val
                        elif type_val == "gunintam":
                            if o:
                                e += self.POLLU + self.ZWNJ
                                o = False
                                
                            chars = list(text_val)
                            if len(chars) > 1:
                                if chars[-1] == self.POLLU:
                                    chars.pop()
                                    o = True
                                for char in chars:
                                    cp = ord(char)
                                    if (3134 <= cp <= 3148) or (3073 <= cp <= 3075) or (3170 <= cp <= 3171) or cp == 3157 or cp == 3158:
                                        n += char
                                    else:
                                        e += char
                            else:
                                e += text_val
                                n = ""
                                
                            if s:
                                v += s
                                s = ""
                        elif type_val == "vattu" and text_val == "ర":
                            s += text_val
                        else:
                            if o and not _TELUGU_CHAR.search(text_val):
                                # a visible pollu before a quote, digit or
                                # sign stays: ‘బాలవికాస్’ (2004-04 p20)
                                e += self.POLLU
                            o = False
                            e += text_val
                            
                    u += c
                    matched = True
                    break
                    
            if not matched:
                if v:
                    e += self.POLLU + v
                    v = ""
                    s = ""
                if n:
                    e += n
                    n = ""
                if o:
                    e += self.POLLU
                    o = False
                e += processed_text[u]
                u += 1
                
        # Flush remaining buffers
        if v:
            e += self.POLLU + v
        if n:
            e += n
        if o:
            e += self.POLLU
            
        # Post-replacements matching web app's postprocessing
        final_output = e
        if layout == "anu7":
            final_output = final_output.replace("\u00c5\u00a3", "క").replace("{", "ట")
            # ¤ left over after a consonant (usually a vattu) is the aspiration
            # stroke: ర్బ¤ → ర్భ, చ్చ¤ → చ్ఛ, ల్పే¤ → ల్ఫే
            final_output = _ANU7_ASPIRATE.sub(
                lambda m: _ASPIRATE[m.group(1)] + m.group(2), final_output
            )
            final_output = _ANU7_U_TAIL.sub("\\1\u0c41", final_output)
            final_output = _ANU7_DEAD_TAIL.sub("", final_output)
            # ë typed after the క్ష glyph instead of క (2025-10 మహాలక్ష్మి)
            final_output = final_output.replace("క్ష్ష్మ", "క్ష్మ")
        else:
            final_output = _ANU6_STRAY_TICK.sub("", final_output)
        
        # Legacy reordering helpers for lingering combinations if any
        # ee-matra, ai-matra, and ra-vattu reordering across consonant clusters
        final_output = re.sub(r"¿([క-హౘ-ౚౠ-ౡ](?:్[క-హౘ-ౚౠ-ౡ])*[ా-ౄె-ౌౕౖఁ-ః]*)", r"\1ే", final_output)
        final_output = re.sub(r"Ã([క-హౘ-ౚౠ-ౡ](?:్[క-హౘ-ౚౠ-ౡ])*[ా-ౄె-ౌౕౖఁ-ః]*)", r"\1ె", final_output)
        final_output = re.sub(r"„([క-హౘ-ౚౠ-ౡ](?:్[క-హౘ-ౚౠ-ౡ])*[ా-ౄె-ౌౕౖఁ-ః]*)", r"\1్ర", final_output)
        if layout == "anu6":
            # ¢ is a ra-vattu typed before its cluster (రాష్ట్రాల, స్త్రీ, ట్రైనింగ్)
            final_output = re.sub(r"¢([క-హౘ-ౚౠ-ౡ](?:్[క-హౘ-ౚౠ-ౡ])*[ా-ౄె-ౌౕౖఁ-ః]*)", r"\1్ర", final_output)
        
        # Linguistic normalization reordering: consonant + vowel + halant + vattu -> consonant + halant + vattu + vowel
        final_output = re.sub(r"([క-హౘ-ౚ])([ా-ౄె-ౌౕౖ])్([క-హౘ-ౚ])", r"\1్\3\2", final_output)
        
        final_output = final_output.replace("Ð", "-")
        from telugu_normalize import normalize_telugu_text

        final_output = normalize_telugu_text(final_output)
        if layout == "anu6":
            final_output = fix_anu6_da_vattu(final_output)
        return final_output
if __name__ == "__main__":
    d = AnuToUnicodeDecoder()
    sample = "„¿Ñ=∞"
    print("Sample Anu6:", sample)
    print("Decoded Anu6:", d.decode(sample, "anu6"))
