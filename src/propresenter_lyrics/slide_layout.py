"""
slide_layout.py  --  decide what goes on each slide, independent of any output.

Turns lyrics text + a config into a plain description of the song's slides:
sections, and per slide the stacked text rows (text, font, size), the text box,
vertical alignment and the title. Nothing here knows about ProPresenter; the
.pro writer (make_pro.py) and the HTML preview (preview.py) both draw from
layout_song(), so they always agree.

    song = layout_song(text, load_config())    # a plain dict, see layout_song

THE LYRICS FORMAT

SECTIONS: start each part with a tag on its own line. Each becomes a named,
coloured group in ProPresenter:

    [Verse 1]
    Amazing grace how sweet the sound

    [Chorus]
    My chains are gone

    [Bridge | #8800cc]      <- optional explicit colour (#hex or r,g,b)
    You alone

Colours come from the name (Verse=blue, Chorus=red, Bridge=purple, Intro=olive,
...) unless given after a '|'. Only standard ProPresenter group tags (Verse,
Chorus, Bridge, Pre-Chorus, Intro, Outro, Tag, ...) become slides; typos such as
[Chrous] are corrected first, and any other tag ([youtube], [ccli], ...) is
skipped. With no tags at all, the whole text becomes one group.

SONG ORDER: an [Order] section lists the sections in play order, repeats
included:  [Order] V1 PC C V2 C B C   (V1 = Verse 1, C = Chorus, PC = Pre-Chorus,
B = Bridge; full names separated by commas also work). Without it, sections
play in the order they are written. See parse_order / resolve_order.

SONG TITLE: a [Title] section ([标题] and [歌名] work too; @title / Title: /
标题： lines are also accepted). It is shown small on every slide, bottom-right
(for "中文 | Dutch": the Chinese title on Chinese slides, the Dutch one on
Dutch/English slides; smaller if it would not fit on one line) by default (config: title size / align / margins), and names the document.
It also becomes a TITLE PAGE, the song's first slide (see title_page_slide):
    [Title] 使我们合一 | Breng ons samen   -> Chinese on top, Dutch below
    [Title] Breng ons samen | 使我们合一   -> Dutch/English on top, Chinese below

TRANSLATIONS + PINYIN: put the translation after a bar on the lyric line
(| or full-width ｜ and similar).
    Chinese line  -> PINYIN (automatic, ALL CAPS) on top, the Chinese, then
                     the translation below.          求你使我们合一 | Breng ons samen
    Dutch/English -> the line, then its Chinese translation below.
                                                     Wij brengen U lof | 我们向你献上赞美
Pinyin needs `pip install pypinyin` (skipped if not installed).

PAGING / LINE BREAKS:
  - Default: one lyric line per slide.
  - A line that is just `//` starts a new slide; lines between them share one.
  - `//` inside a line breaks it there (for long lines).

FONTS / SIZES / OUTLINE / MARGINS / TITLE live in config.yaml (see
config.template.yaml, or `pp-make --init-config`): one font for Chinese and one
for Latin text, sizes per kind of line, white text with a black outline.
"""

import os, sys, re, unicodedata

# shared deterministic tag handling (works as a script and when installed)
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import _tags

# Optional: pinyin generation for Chinese lyrics (pip install pypinyin)
try:
    from pypinyin import pinyin as _pinyin, Style as _PyStyle
    _HAS_PYPINYIN = True
except Exception:
    _HAS_PYPINYIN = False


# ---------------------------------------------------------------------------
# Configuration, fonts, parsing, paging, rows
# ---------------------------------------------------------------------------
# Fonts that come with every Mac, by the name used in config.yaml.
# Value: (PostScript name ProPresenter's RTF needs, family name).
# A name not in this list is used as-is (for a font you installed yourself).
FONT_CATALOG = {
    "chinese": {
        "PingFang SC":          ("PingFangSC-Regular",  "PingFang SC"),
        "PingFang SC Medium":   ("PingFangSC-Medium",   "PingFang SC"),
        "PingFang SC Semibold": ("PingFangSC-Semibold", "PingFang SC"),
        "PingFang TC":          ("PingFangTC-Regular",  "PingFang TC"),
        "PingFang TC Medium":   ("PingFangTC-Medium",   "PingFang TC"),
        "PingFang TC Semibold": ("PingFangTC-Semibold", "PingFang TC"),
        "Heiti SC":             ("STHeitiSC-Medium",    "Heiti SC"),
        "Heiti TC":             ("STHeitiTC-Medium",    "Heiti TC"),
        "Songti SC":            ("STSongti-SC-Regular", "Songti SC"),
        "Songti SC Bold":       ("STSongti-SC-Bold",    "Songti SC"),
        "Songti TC":            ("STSongti-TC-Regular", "Songti TC"),
        "Songti TC Bold":       ("STSongti-TC-Bold",    "Songti TC"),
        "Hiragino Sans GB":     ("HiraginoSansGB-W3",   "Hiragino Sans GB"),
        "Hiragino Sans GB W6":  ("HiraginoSansGB-W6",   "Hiragino Sans GB"),
        # free from Google Fonts; NOT on a Mac by default: install the files
        # from its "static" folder on every computer that runs ProPresenter
        "Noto Sans SC":          ("NotoSansSC-Regular",  "Noto Sans SC"),
        "Noto Sans SC Medium":   ("NotoSansSC-Medium",   "Noto Sans SC"),
        "Noto Sans SC SemiBold": ("NotoSansSC-SemiBold", "Noto Sans SC"),
        "Noto Sans SC Bold":     ("NotoSansSC-Bold",     "Noto Sans SC"),
    },
    "latin": {
        "Helvetica Neue":        ("HelveticaNeue",        "Helvetica Neue"),
        "Helvetica Neue Medium": ("HelveticaNeue-Medium", "Helvetica Neue"),
        "Helvetica Neue Bold":   ("HelveticaNeue-Bold",   "Helvetica Neue"),
        "Helvetica":             ("Helvetica",            "Helvetica"),
        "Helvetica Bold":        ("Helvetica-Bold",       "Helvetica"),
        "Arial":                 ("ArialMT",              "Arial"),
        "Arial Bold":            ("Arial-BoldMT",         "Arial"),
        "Avenir Next":           ("AvenirNext-Regular",   "Avenir Next"),
        "Avenir Next Demi Bold": ("AvenirNext-DemiBold",  "Avenir Next"),
        "Avenir Next Bold":      ("AvenirNext-Bold",      "Avenir Next"),
        "Futura":                ("Futura-Medium",        "Futura"),
        "Gill Sans":             ("GillSans",             "Gill Sans"),
        "Optima":                ("Optima-Regular",       "Optima"),
        "Georgia":               ("Georgia",              "Georgia"),
        "Times New Roman":       ("TimesNewRomanPSMT",    "Times New Roman"),
        "Verdana":               ("Verdana",              "Verdana"),
        "Trebuchet MS":          ("TrebuchetMS",          "Trebuchet MS"),
        # Noto Sans SC has Latin letters too (install it first, see above)
        "Noto Sans SC":          ("NotoSansSC-Regular",   "Noto Sans SC"),
        "Noto Sans SC Medium":   ("NotoSansSC-Medium",    "Noto Sans SC"),
        "Noto Sans SC SemiBold": ("NotoSansSC-SemiBold",  "Noto Sans SC"),
        "Noto Sans SC Bold":     ("NotoSansSC-Bold",      "Noto Sans SC"),
    },
}


# Which font (chinese / latin) each text tier uses, unless the tier sets its own.
_TIER_KIND = {
    ("chinese", "pinyin"): "latin",
    ("chinese", "primary"): "chinese",
    ("chinese", "translation"): "latin",    # e.g. the Dutch translation
    ("latin", "primary"): "latin",
    ("latin", "translation"): "chinese",    # the Chinese translation
    ("title",): "latin",                    # a Chinese title uses the Chinese font
}


def font_names(name, kind):
    """(PostScript name, family) for a font given by its config.yaml name.
    Accepts catalog names (any case) and PostScript names; anything else is
    used as-is for both (a font you installed yourself)."""
    want = str(name).strip().lower()
    for k in [kind] + [x for x in FONT_CATALOG if x != kind]:
        for key, val in FONT_CATALOG[k].items():
            if want in (key.lower(), val[0].lower()):
                return val
    return str(name).strip(), str(name).strip()


_BOLD_RE = re.compile(r"(semi|demi|extra|ultra)?bold|heavy|black|^w[6-9]$", re.I)


def is_bold_font(ps_name):
    """True for a bold face (Arial-BoldMT, PingFangSC-Semibold, ...): macOS marks
    such text bold in the RTF, so ProPresenter's own files do too."""
    style = str(ps_name).rsplit("-", 1)[-1] if "-" in str(ps_name) else ""
    return bool(_BOLD_RE.search(style))


def resolve_fonts(cfg):
    """Return a copy of cfg where every text tier has "font" and "family".

    Tiers that already set "font" (older config files) keep it; the others get
    the font from the "fonts" section (chinese / latin)."""
    import copy
    cfg = copy.deepcopy(cfg)
    fonts = cfg.get("fonts") or {}
    for path, kind in _TIER_KIND.items():
        tier = cfg
        for k in path:
            tier = tier.setdefault(k, {})
        if not tier.get("font"):
            name = fonts.get(kind) or DEFAULT_CONFIG["fonts"][kind]
            tier["font"], tier["family"] = font_names(name, kind)
        elif not tier.get("family"):
            tier["family"] = font_names(tier["font"], kind)[1]
    cfg["_cjk_font"] = font_names(fonts.get("chinese") or DEFAULT_CONFIG["fonts"]["chinese"],
                                  "chinese")
    return cfg


# Each tier is {"size": pt} plus, optionally, its own "font" (PostScript name)
# and "family"; without them the tier uses the "fonts" section (see resolve_fonts).
DEFAULT_CONFIG = {
    "slide":      {"width": 1920, "height": 1080},
    "text_color": [255, 255, 255],                 # white
    # outline (stroke) on ALL text: ProPresenter's stroke width (0 = off)
    "stroke":     {"width": 6, "color": [0, 0, 0]},
    "translation_gap": 70,     # blank space (pt) between a lyric and its translation
    # keep text this far (px) from each slide edge; per-side
    "margins": {"left": 96, "right": 96, "top": 54, "bottom": 54},
    "vertical_align": "middle",   # where lyric text sits: top | middle | bottom
    # chinese: all Chinese text; latin: pinyin, Dutch/English text and the title
    "fonts": {"chinese": "PingFang SC", "latin": "Helvetica Neue"},
    "chinese": {   # when the MAIN lyric line is Chinese
        "pinyin":      {"size": 65},
        "primary":     {"size": 120},
        "translation": {"size": 80},
    },
    "latin": {     # when the MAIN lyric line is Dutch / English
        "primary":     {"size": 110},
        "translation": {"size": 95},
    },
    "title": {"size": 70,
              "align": "right", "left_margin": 50, "right_margin": 110,
              "bottom_margin": 20},
    "markers": {"page_break": "//", "line_break": "//",
                "translation_sep": "|｜∣│"},  # any of these splits lyric | translation
    # a big title as the first slide of each song, made from the [Title] line:
    # "中文 | Dutch" -> Chinese on top; "Dutch | 中文" -> Dutch/English on top
    "title_page": {
        "enabled": True,
        "chinese":       {"font": "PingFang SC Medium", "size": 140},  # on top, or alone
        "latin":         {"font": "Arial Bold",         "size": 120},  # on top, Chinese below
        "latin_only":    {"font": "Arial Bold",         "size": 130},  # alone
        "chinese_below": {"font": "PingFang SC",        "size": 120},  # under a Dutch title
        "latin_below":   {"font": "Arial",              "size": 120},  # under a Chinese title
    },
}


def _deep_merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _read_config_file(path):
    import json
    if path.endswith((".yaml", ".yml")):
        import yaml
        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_config(path=None):
    """Return DEFAULT_CONFIG merged with a user config, searched in order:
    1) explicit `path`, 2) ./config.{yaml,yml,json} in the current directory,
    3) ~/.config/propresenter-lyrics/config.{yaml,yml,json}. First one found
    wins; if none exist, the built-in defaults are used."""
    import os
    candidates = []
    if path:
        candidates.append(path)
    for d in (os.getcwd(), os.path.expanduser("~/.config/propresenter-lyrics")):
        for ext in ("yaml", "yml", "json"):
            candidates.append(os.path.join(d, "config." + ext))
    for cand in candidates:
        if cand and os.path.exists(cand):
            return _deep_merge(DEFAULT_CONFIG, _read_config_file(cand))
    return DEFAULT_CONFIG


def split_linebreaks(s, marker="//"):
    """Split one line into visual sub-lines at an in-line '//'. 'a // b' -> ['a','b']."""
    return [p.strip() for p in s.split(marker) if p.strip()]


def paginate(section_lines, page_marker="//"):
    """Split a section's lines into pages.

    Default: one line per page. If the section contains a standalone '//' line,
    that switches to explicit paging: lines between '//' (or blank) lines share
    a page.
    """
    has_marker = any(l.strip() == page_marker for l in section_lines)
    pages, cur = [], []
    if has_marker:
        for l in section_lines:
            if l.strip() == page_marker or l.strip() == "":
                if cur:
                    pages.append(cur); cur = []
            else:
                cur.append(l)
        if cur:
            pages.append(cur)
    else:
        for l in section_lines:
            if l.strip():
                pages.append([l])
    return pages


def chunk_lines(lines, lines_per_slide):
    """Split a list of raw text lines into slides; each slide is a list of lines.

    A blank line acts as a forced slide break (common for verse/chorus gaps).
    Otherwise lines are grouped `lines_per_slide` at a time.
    """
    slides, current = [], []
    for raw in lines:
        line = raw.rstrip()
        if line == "":                       # blank line -> break the slide
            if current:
                slides.append(current)
                current = []
            continue
        current.append(line)
        if len(current) >= lines_per_slide:
            slides.append(current)
            current = []
    if current:
        slides.append(current)
    return slides


# ProPresenter's standard group label colours (matched from a real file).
# Keyed by the first word of the group name, lower-cased.
GROUP_COLORS = {
    "intro":   (0.70, 0.65, 0.14),
    "verse":   (0.00, 0.47, 0.80),
    "chorus":  (0.80, 0.00, 0.31),
    "prechorus": (0.90, 0.35, 0.13),
    "bridge":  (0.46, 0.00, 0.80),
    "tag":     (0.13, 0.59, 0.95),
    "outro":   (0.40, 0.40, 0.40),
    "ending":  (0.40, 0.40, 0.40),
}


def group_color(name):
    """Pick a colour for a group from its name; grey if unknown."""
    key = re.sub(r"[^a-z]", "", name.split()[0].lower()) if name.split() else ""
    return GROUP_COLORS.get(key, (0.40, 0.40, 0.40))


def parse_color(spec):
    """Parse '#RRGGBB' or 'r,g,b' (0-1 floats or 0-255 ints) -> (r,g,b) floats."""
    spec = spec.strip()
    if spec.startswith("#") and len(spec) == 7:
        return tuple(int(spec[i:i+2], 16) / 255.0 for i in (1, 3, 5))
    parts = [float(x) for x in spec.split(",")]
    if any(x > 1 for x in parts):
        parts = [x / 255.0 for x in parts]
    return tuple(parts[:3])


TITLE_SECTION_NAMES = _tags.TITLE_TAGS


# Standard ProPresenter group tags come from _tags.GROUP_TAGS. Only sections
# whose name matches one (by first word) become slides; other tags are metadata.
def parse_sections(text, default_name="Lyrics", group_tags=None):
    """Split text into sections by '[Group Name]' header lines.

    A section named [Title] / [标题] / [歌名] is special: its text is taken as the
    song title (not turned into slides). Only sections whose tag is a standard
    ProPresenter group tag (see DEFAULT_GROUP_TAGS) become slides; any other tag
    is metadata and skipped. Un-tagged content before the first header is always
    kept. Returns (title, sections, skipped_names)."""
    group_tags = group_tags or _tags.GROUP_TAGS
    header_re = re.compile(r"^\s*[\[\u3010](.+?)[\]\u3011]\s*$")  # ASCII [] or full-width 【】
    title = None
    sections, skipped = [], []
    cur = {"name": default_name, "color": None, "lines": [], "explicit": False}

    def flush(section):
        nonlocal title
        if not any(l.strip() for l in section["lines"]):
            return
        nm = section["name"].strip().lower()
        first = nm.split()[0] if nm.split() else nm
        if nm in TITLE_SECTION_NAMES:
            if title is None:                       # first title wins
                title = next(l.strip() for l in section["lines"] if l.strip())
        elif not section["explicit"]:
            sections.append(section)                # un-tagged default content
        elif first in group_tags or nm in group_tags:
            sections.append(section)                # standard group tag
        else:
            skipped.append(section["name"].strip())  # metadata -> skip

    for raw in text.splitlines():
        m = header_re.match(raw)
        if m:
            flush(cur)
            header = m.group(1)
            if "|" in header:
                nm, col = header.split("|", 1)
                color = parse_color(col)
            else:
                nm, color = header, None
            cur = {"name": nm.strip(), "color": color, "lines": [], "explicit": True}
        else:
            cur["lines"].append(raw)
    flush(cur)
    return title, sections, skipped


# Default font used for any text box that contains CJK characters.
CJK_FONT_NAME = "PingFangSC-Regular"


CJK_FONT_FAMILY = "PingFang SC"


def pick_font(text, latin_name, latin_family, cjk_font=None):
    """Use the Chinese font if the text has CJK glyphs, else the given Latin font."""
    if has_cjk(text):
        return cjk_font or (CJK_FONT_NAME, CJK_FONT_FAMILY)
    return latin_name, latin_family


def pinyin_line(text):
    """ALL-CAPS toneless pinyin, e.g. 使我们合一 -> 'SHI WO MEN HE YI'.
    Returns None if pypinyin is unavailable.

    Reverence pronouns are read as their ordinary counterparts for pinyin only:
    祢 -> NI (not MI), 祂 -> TA. The displayed character is unchanged.
    """
    if not _HAS_PYPINYIN:
        return None
    for rev, plain in (("祢", "你"), ("祂", "他")):
        text = text.replace(rev, plain)
    syl = _pinyin(text, style=_PyStyle.NORMAL, errors="ignore")
    return " ".join(w[0] for w in syl if w and w[0]).upper().strip() or None


DEFAULT_SEPS = "|｜∣│"      # ascii pipe, full-width pipe, divides, box-vertical


def split_pair(raw, seps=DEFAULT_SEPS):
    """Split a lyric line into (primary, translation) at the first separator char.
    Accepts several 'vertical bar' characters, not just the ascii '|'."""
    idxs = [raw.find(s) for s in seps if raw.find(s) != -1]
    if idxs:
        i = min(idxs)
        return raw[:i].strip(), raw[i + 1:].strip()
    return raw.strip(), None


def _row(text, tier, cjk=None, role="primary"):
    """One text row. role: pinyin | primary | translation | spacer (lets an
    editor know which pinyin row belongs to which Chinese row)."""
    is_cjk = has_cjk(text) if cjk is None else cjk
    if not is_cjk:                       # Latin row -> ，。！？（） etc. become ASCII
        text = normalize_latin_punct(text)
    return {"text": text, "font": tier["font"], "family": tier["family"],
            "size": tier["size"], "cjk": is_cjk, "role": role}


def _spacer_row(gap, cfg):
    """A blank row (non-breaking space) that pushes the translation down by ~gap pt."""
    f = cfg["latin"]["primary"]
    return {"text": "\u00a0", "font": f["font"], "family": f["family"],
            "size": gap, "cjk": False, "role": "spacer"}


def build_page_rows(page_lines, cfg):
    """Turn a page's source lines into stacked rows using the config tiers.

    Each source line 'primary <sep> translation' becomes:
      Chinese primary -> PINYIN / 中文 (per // sub-line) then translation sub-lines.
      Latin primary   -> primary sub-lines then Chinese-translation sub-lines.
    In-line '//' splits a long line into visual sub-lines. Returns list of rows.
    """
    lb = cfg["markers"]["line_break"]
    seps = cfg["markers"].get("translation_sep", DEFAULT_SEPS)
    if isinstance(seps, (list, tuple)):
        seps = "".join(seps)
    gap = cfg.get("translation_gap", 0)
    rows = []
    for raw in page_lines:
        primary, trans = split_pair(raw, seps)
        if not primary:
            continue
        if has_cjk(primary):                          # Chinese scenario
            t = cfg["chinese"]
            for sub in split_linebreaks(primary, lb):
                py = pinyin_line(sub)
                if py:
                    rows.append(_row(py, t["pinyin"], cjk=False, role="pinyin"))
                rows.append(_row(sub, t["primary"], cjk=True))
            if trans:
                if gap:
                    rows.append(_spacer_row(gap, cfg))
                for sub in split_linebreaks(trans, lb):
                    rows.append(_row(sub, t["translation"], role="translation"))
        else:                                         # Dutch / English scenario
            t = cfg["latin"]
            for sub in split_linebreaks(primary, lb):
                rows.append(_row(sub, t["primary"], cjk=False))
            if trans:
                if gap:
                    rows.append(_spacer_row(gap, cfg))
                for sub in split_linebreaks(trans, lb):
                    rows.append(_row(sub, t["translation"], role="translation"))
    return rows


def has_cjk(s):
    """True if the string contains actual CJK / Japanese / Korean characters.
    Full-width punctuation (e.g. the Chinese comma ，U+FF0C) does NOT count, so a
    Dutch/English line with a stray full-width mark stays non-Chinese."""
    for ch in s:
        o = ord(ch)
        if (0x4E00 <= o <= 0x9FFF          # CJK Unified Ideographs (Han)
                or 0x3400 <= o <= 0x4DBF       # CJK Extension A
                or 0xF900 <= o <= 0xFAFF       # CJK Compatibility Ideographs
                or 0x3040 <= o <= 0x30FF       # Hiragana + Katakana
                or 0xAC00 <= o <= 0xD7A3       # Hangul syllables
                or 0x20000 <= o <= 0x2FA1F):   # CJK ideographs, supplementary planes
            return True
    return False


def normalize_latin_punct(s):
    """Convert full-width CJK punctuation/letters to their ASCII equivalents.
    Applied only to non-Chinese (Latin) rows, so Chinese text keeps ，。、 etc."""
    out = []
    for ch in s:
        o = ord(ch)
        if 0xFF01 <= o <= 0xFF5E:        # fullwidth ! \" # ... ~  ->  ASCII 0x21-0x7E
            out.append(chr(o - 0xFEE0))
        elif ch == "\u3000":             # ideographic space -> normal space
            out.append(" ")
        elif ch == "\u3001":             # 、 -> ,
            out.append(",")
        elif ch == "\u3002":             # 。 -> .
            out.append(".")
        else:
            out.append(ch)
    return "".join(out)


def parse_title(text):
    """Pull a title directive out of the text and return (title, cleaned_text).

    Recognised (case-insensitive), anywhere in the file, on its own line:
        @title Amazing Grace
        Title: Amazing Grace
        标题：使我们合一        (full-width or half-width colon)
    The directive line is removed so it never becomes a slide.
    """
    title = None
    kept = []
    pat = re.compile(r"^\s*(?:@title|title\s*[:：]|标题\s*[:：])\s*(.+?)\s*$",
                     re.IGNORECASE)
    for raw in text.splitlines():
        m = pat.match(raw)
        if m and title is None:
            title = m.group(1).strip()
        else:
            kept.append(raw)
    return title, "\n".join(kept)


# ---------------------------------------------------------------------------
# Song order:  [Order] V1 C V2 C   (or the codes on the lines below the tag)
# ---------------------------------------------------------------------------

_ORDER_HEADER_RE = re.compile(r"^\s*[\[\u3010]\s*(.+?)\s*[\]\u3011]\s*(.*)$")


def parse_order(text):
    """Pull an [Order] section out of the text. Returns (tokens, cleaned_text).

    The codes can follow the tag on the same line or fill the lines below it
    (up to the next [tag] or blank line). Codes are separated by spaces; use
    commas instead to give full names with spaces ("Verse 1, Chorus").
    tokens is None when there is no [Order] section."""
    tokens, kept, in_order = None, [], False
    for raw in text.splitlines():
        m = _ORDER_HEADER_RE.match(raw)
        if m and m.group(1).strip().lower() in _tags.ORDER_TAGS:
            tokens = [] if tokens is None else tokens
            in_order = True
            if m.group(2).strip():
                tokens += _order_tokens(m.group(2))
            continue
        if in_order:
            if m or not raw.strip():
                in_order = False             # next tag or blank line ends it
            else:
                tokens += _order_tokens(raw)
                continue
        kept.append(raw)
    return tokens, "\n".join(kept)


def _order_tokens(s):
    parts = re.split(r"[,，、;；]", s) if re.search(r"[,，、;；]", s) else s.split()
    return [p.strip() for p in parts if p.strip()]


def section_code(name):
    """Short code for a section name: Verse 1 -> V1, Chorus -> C,
    Pre-Chorus -> PC, Chorus 2 -> C2. The title page stays "Title" (T is Tag)."""
    if name.strip() == "Title":
        return "Title"
    words = [w for w in re.split(r"[\s\-_]+", name.strip()) if w]
    num = ""
    if words and words[-1].isdigit():
        num = words.pop()
    return "".join(w[0] for w in words).upper() + num


def resolve_order(tokens, sections):
    """Map order tokens to section indexes. Accepts codes (V1, C, PC, B) and
    full names (Verse 1, chorus). Returns (indexes, notes)."""
    def norm(s):
        return re.sub(r"[\s\-_]+", "", s).lower()
    codes = [section_code(s["name"]) for s in sections]
    names = [norm(s["name"]) for s in sections]
    out, notes = [], []
    for tok in tokens:
        t = norm(tok)
        idx = None
        for cands in ([i for i, c in enumerate(codes) if c.lower() == t],
                      [i for i, n in enumerate(names) if n == t],
                      # "V" / "Verse" also find "Verse 1", and "C1" also finds "Chorus"
                      [i for i, c in enumerate(codes) if c.lower() == t + "1"],
                      [i for i, n in enumerate(names) if n == t + "1"],
                      [i for i, c in enumerate(codes) if t.endswith("1") and c.lower() == t[:-1]],
                      [i for i, n in enumerate(names) if t.endswith("1") and n == t[:-1]]):
            if cands:
                idx = cands[0]
                break
        if idx is None:
            notes.append("order: no section matches \"%s\" (skipped). Sections: %s"
                         % (tok, ", ".join("%s = %s" % (c, s["name"])
                                           for c, s in zip(codes, sections))))
        else:
            out.append(idx)
    return out, notes


def play_slides(song):
    """The slides in the order they are shown: following [Order] if there is
    one (repeats included), else section by section. Yields dicts with the
    section, its index, the slide and its index within the section."""
    order = song.get("order")
    seq = order if order else range(len(song["sections"]))
    for si in seq:
        sec = song["sections"][si]
        for k, sl in enumerate(sec["slides"]):
            yield {"section_index": si, "slide_index": k, "section": sec, "slide": sl}


# ---------------------------------------------------------------------------
# Whole-song layout
# ---------------------------------------------------------------------------

def lyric_box(cfg):
    """(x, y, w, h) of the lyric text box: the slide minus the margins."""
    slide_w = float(cfg["slide"]["width"]); slide_h = float(cfg["slide"]["height"])
    mgn = cfg.get("margins", {})
    # per-side margins; fall back to x/y (symmetric) then 0 for back-compat
    mx = float(mgn.get("x", 0)); my = float(mgn.get("y", 0))
    ml = float(mgn.get("left",   mx))
    mr = float(mgn.get("right",  mx))
    mt = float(mgn.get("top",    my))
    mb = float(mgn.get("bottom", my))
    return (ml, mt, slide_w - ml - mr, slide_h - mt - mb)


# ---------------------------------------------------------------------------
# Title page: a big title as the first slide of each song
# ---------------------------------------------------------------------------
# Text boxes (x, y, w, h) on a 1920x1080 slide, copied from the church's
# ProPresenter template (Title_-1.pro); scaled for other slide sizes.
TITLE_PAGE_BOXES = {
    "chinese_only": [(81.0, 222.2, 1757.93, 392.0)],
    "chinese_top":  [(81.0, 187.2, 1757.93, 392.0),     # Chinese title
                     (48.9, 507.9, 1822.19, 187.34)],   # Dutch/English below
    "latin_only":   [(81.0, 296.4, 1757.93, 243.6)],
    "latin_top":    [(81.0, 239.2, 1757.93, 243.6),     # Dutch/English title
                     (48.9, 482.8, 1822.19, 187.34)],   # Chinese below
}
TITLE_PAGE_COLOR = (0.0, 0.55, 0.55)     # the "Title" group in ProPresenter


# Widths of the printable ASCII characters (space .. ~) in Arial / Helvetica,
# in 1/1000 of the font size (the standard metrics; Liberation Sans has the same).
_ARIAL_W = [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
_ARIAL_BOLD_W = [
    278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611,
    975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556,
    333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
    611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584]


def _text_width_em(text, bold=False):
    """Approximate width of one line, in multiples of the font size: Arial's
    widths for Latin letters (é counts as e), 1 for Chinese characters. Other
    fonts differ a little; this only decides when a long title needs two lines."""
    table = _ARIAL_BOLD_W if bold else _ARIAL_W
    w = 0.0
    for ch in text:
        if has_cjk(ch) or unicodedata.east_asian_width(ch) in ("W", "F"):
            w += 1.0
            continue
        base = unicodedata.normalize("NFD", ch)[:1] or ch
        o = ord(base)
        w += (table[o - 32] if 32 <= o <= 126 else 600) / 1000.0
    return w


_LINE_HEIGHT = {True: 1.4, False: 1.15}   # x font size: Chinese fonts / Latin
_BREAK_AFTER = ",;:.!?-–—，、；：。！？"


def _two_lines(text, bold=False):
    """Split a title over two lines, as evenly as possible: Latin text at a
    space (preferring one after a comma), Chinese between characters
    (preferring after punctuation or a space)."""
    text = text.strip()
    cands = []
    for i in range(1, len(text)):
        a, b = text[:i], text[i:]
        if text[i - 1] == " " or text[i] == " ":
            pass                                   # at a space
        elif has_cjk(text[i - 1]) and has_cjk(text[i]):
            pass                                   # between Chinese characters
        elif text[i - 1] in _BREAK_AFTER and has_cjk(text[i - 1]):
            pass                                   # after Chinese punctuation
        else:
            continue
        a, b = a.rstrip(), b.lstrip()
        if not a or not b:
            continue
        w = max(_text_width_em(a, bold), _text_width_em(b, bold))
        cands.append((w, a[-1] in _BREAK_AFTER or text[i - 1] in _BREAK_AFTER, a, b))
    if not cands:
        return [text]
    best = min(c[0] for c in cands)
    # a break after punctuation wins if its longer line is at most ~12% longer
    nice = [c for c in cands if c[1] and c[0] <= best * 1.12]
    w, _, a, b = min(nice or cands, key=lambda c: c[0])
    return [a, b]


def _title_lines(text, size, width, bold, line_break):
    """The lines of one title and their font size. '//' breaks are kept; a
    title too wide for one line goes over two lines at the same size; only
    if a line is still too wide does the size go down (to at least 40%)."""
    lines = split_linebreaks(text, line_break) or [text.strip()]
    fits = lambda ln, sz: _text_width_em(ln, bold) * sz <= width * 0.98
    if len(lines) == 1 and not fits(lines[0], size):
        lines = _two_lines(lines[0], bold)
    widest = max(_text_width_em(ln, bold) for ln in lines)
    if widest * size > width * 0.98:
        size = max(round(size * 0.4), int(width * 0.98 / widest))
    return lines, size


def _title_page_font(tp, style):
    """(PostScript name, family, size) for one place on the title page."""
    st = dict(DEFAULT_CONFIG["title_page"][style]); st.update(tp.get(style) or {})
    font, family = font_names(st["font"], style.split("_")[0])
    if st.get("family"):
        family = st["family"]
    try:
        size = float(st["size"])
    except (TypeError, ValueError):
        size = float(DEFAULT_CONFIG["title_page"][style]["size"])
    return font, family, size


def title_page_slide(title, cfg):
    """The title page for a [Title] line, or None (no title / turned off).

        "中文 | Dutch"  -> Chinese title on top, Dutch/English below
        "中文"          -> Chinese title only
        "Dutch | 中文"  -> Dutch/English title on top, Chinese below
        "Dutch"         -> Dutch/English title only (English likewise)
    A title too long for one line goes over two lines at the same font size
    ('//' inside a part breaks it where you want). Its box then grows away
    from the other title (the top one upwards, the lower one downwards), so
    the two never overlap. cfg must have gone through resolve_fonts."""
    tp = cfg.get("title_page") or {}
    if not title or not tp.get("enabled", True):
        return None
    seps = cfg["markers"].get("translation_sep", DEFAULT_SEPS)
    if isinstance(seps, (list, tuple)):
        seps = "".join(seps)
    top, below = split_pair(title, seps)
    if not top:
        return None
    lb = cfg["markers"]["line_break"]
    top_cjk = has_cjk(top)
    kind = "chinese" if top_cjk else "latin"
    layout = kind + ("_top" if below else "_only")
    if below:
        parts = [(top, kind, "up"),
                 (below, ("latin" if top_cjk else "chinese") + "_below", "down")]
    else:   # a Chinese title alone uses the Chinese place; Dutch has its own
        parts = [(top, "chinese" if top_cjk else "latin_only", "centre")]
    sx = float(cfg["slide"]["width"]) / 1920.0
    sy = float(cfg["slide"]["height"]) / 1080.0
    boxes = []
    for (text, style, grow), b in zip(parts, TITLE_PAGE_BOXES[layout]):
        font, family, size = _title_page_font(tp, style)
        cjk = has_cjk(text)
        if cjk and style.startswith("latin") and \
                (font, family) not in FONT_CATALOG["chinese"].values():
            # Chinese text where a Latin title goes ("中文 | 中文"): a font with
            # Chinese glyphs, at this place's size
            font, family, _ = _title_page_font(
                tp, "chinese_below" if style == "latin_below" else "chinese")
        x, y, w, h = b[0] * sx, b[1] * sy, b[2] * sx, b[3] * sy
        bold = is_bold_font(font)
        lines, size = _title_lines(text, size, w, bold, lb)
        # more lines: keep the edge of the text that faces the other title
        # where one line would have it, and make the box tall enough
        line_h = size * _LINE_HEIGHT[cjk]
        extra = (len(lines) - 1) * line_h
        cy = y + h / 2 + {"up": -extra / 2, "down": extra / 2}.get(grow, 0.0)
        h = max(h, len(lines) * line_h)
        box = (x, cy - h / 2, w, h)
        rows = []
        for ln in lines:
            r = _row(ln, {"font": font, "family": family, "size": size}, role="title")
            r["bold"] = bold
            rows.append(r)
        boxes.append({"rows": rows, "box": box, "valign": "middle"})
    return {"rows": [], "box": None, "valign": "middle", "title": None,
            "boxes": boxes, "title_page": True}


def layout_song(text, cfg, *, group_name="Lyrics", footer_title=None):
    """Lay out a song. Returns a plain dict (no output format involved):

    {"title": str|None, "notes": [str],          # notes = tag fixes / skipped tags
     "cfg": resolved config,                      # fonts filled in for every tier
     "slide_size": (w, h), "text_color": [r,g,b], "stroke": {...},
     "order": [section index, ...] | None,       # from [Order]; repeats allowed
     "sections": [{"name", "color": (r,g,b) 0-1,
                   "slides": [{"rows": [{text, font, family, size, cjk}],
                               "box": (x,y,w,h) | None, "valign": top|middle|bottom,
                               "title": {text, font, family, size, box, align} | None,
                               "boxes": [{"rows", "box", "valign"}]  (title page only)}]}]}
    With a [Title] the first section is the title page (see title_page_slide;
    config title_page.enabled: false leaves it out).
    """
    notes = []
    # take out the [Order] section first, so it is never read as lyrics
    order_tokens, text = parse_order(text)
    # fix typo'd standard tags FIRST (so [Chrous] -> [Chorus] is kept, not skipped)
    text, tag_warnings = _tags.correct_tags(text)
    notes.extend(tag_warnings)
    # title can come from: footer_title (CLI) > [Title] section > @title directive
    directive_title, text = parse_title(text)
    section_title, sections, skipped = parse_sections(text, default_name=group_name)
    for nm in skipped:
        notes.append("skipping non-standard section [%s] "
                     "(not a ProPresenter group tag)" % nm)
    title = footer_title or section_title or directive_title

    cfg = resolve_fonts(cfg)
    slide_w = float(cfg["slide"]["width"]); slide_h = float(cfg["slide"]["height"])
    tcfg = cfg["title"]
    valign = str(cfg.get("vertical_align", "middle")).lower()
    if valign not in ("top", "middle", "bottom"):
        valign = "middle"
    box = lyric_box(cfg)

    # the small corner title shows ONE title, in the main language of each
    # slide: "中文 | Dutch" -> 中文 on Chinese slides, Dutch on Dutch/English ones.
    # It keeps its size, and only gets smaller if it would not fit on one line.
    seps = cfg["markers"].get("translation_sep", DEFAULT_SEPS)
    if isinstance(seps, (list, tuple)):
        seps = "".join(seps)
    corner = {}                              # "chinese"/"latin" -> title text
    if title:
        parts = [p for p in split_pair(title, seps) if p] or [title]
        for part in parts:
            corner.setdefault("chinese" if has_cjk(part) else "latin", part)
    title_infos = {}

    def title_info(rows):
        """The corner title for a slide with these rows (None: no title)."""
        if not corner:
            return None
        prim = [r for r in rows if r.get("role") == "primary"]
        n_cjk = sum(1 for r in prim if r.get("cjk"))
        if prim and n_cjk * 2 != len(prim):
            lang = "chinese" if n_cjk * 2 > len(prim) else "latin"
        else:                    # no lyrics, or as many of each: the first one
            lang = "chinese" if prim and prim[0].get("cjk") else None
        text = corner.get(lang) or next(iter(corner.values()))
        if text not in title_infos:
            # a CJK title needs a font with the glyphs
            tfont, tfamily = pick_font(text, tcfg["font"], tcfg["family"], cfg["_cjk_font"])
            h = tcfg["size"] * 2.2
            x = tcfg["left_margin"]
            w = slide_w - tcfg["left_margin"] - tcfg["right_margin"]
            # normal size, smaller only if it would not fit on one line
            size = float(tcfg["size"])
            em = _text_width_em(text, is_bold_font(tfont))
            if em * size > w * 0.98:
                size = max(round(size * 0.4), int(w * 0.98 / em))
            title_infos[text] = {"text": text, "font": tfont, "family": tfamily,
                                 "size": size, "align": tcfg["align"],
                                 "box": (x, slide_h - h - tcfg["bottom_margin"], w, h)}
        return title_infos[text]

    out_sections = []
    for sec in sections:
        slides = []
        for page_lines in paginate(sec["lines"], cfg["markers"]["page_break"]):
            rows = build_page_rows(page_lines, cfg)
            slides.append({"rows": rows, "box": box if rows else None,
                           "valign": valign, "title": title_info(rows)})
        out_sections.append({"name": sec["name"],
                             "color": tuple(sec["color"] if sec["color"]
                                            else group_color(sec["name"])),
                             "slides": slides})

    order = None
    if order_tokens is not None:
        order, order_notes = resolve_order(order_tokens, out_sections)
        notes.extend(order_notes)
        order = order or None              # nothing matched -> written order

    tp_slide = title_page_slide(title, cfg)
    if tp_slide:                           # the title page comes first
        out_sections.insert(0, {"name": "Title", "color": TITLE_PAGE_COLOR,
                                "slides": [tp_slide], "title_page": True})
        if order:
            order = [0] + [i + 1 for i in order]

    return {"title": title, "notes": notes, "cfg": cfg,
            "slide_size": (slide_w, slide_h), "text_color": cfg["text_color"],
            "stroke": cfg["stroke"], "sections": out_sections, "order": order}
