#!/usr/bin/env python3
r"""
make_pro.py  --  write a ProPresenter 7 (.pro) file from lyrics text.

    pp-make song.txt -o ~/Downloads/song.pro [--config config.yaml]

What goes on each slide (sections, pages, pinyin, fonts, sizes, positions) is
decided in slide_layout.py, which also documents the lyrics format. This file
only writes that layout in ProPresenter's format; preview.py draws the same
layout as HTML, so the two always agree.

    song = slide_layout.layout_song(text, cfg)
    pres = write_presentation(song)          # a Presentation protobuf
    open("song.pro", "wb").write(pres.SerializeToString())

THE .PRO FORMAT. A .pro file is a protobuf message. The compiled modules
(*_pb2.py) ship in the proto/ folder; scripts/compile_protos.sh regenerates
them from greyshirtguy/ProPresenter7-Proto if a future ProPresenter version
changes the format. The slide text lives at:

    Presentation
      .cues[i]                                  -> one entry == one SLIDE
        .actions[j].slide.presentation.base_slide
          .elements[k].element.text.rtf_data    -> the text, as RTF bytes
      .cue_groups[g]                            -> a named, coloured section

Each text box carries its text twice: as RTF (fonts per line, font size as
\fsN with N = points x 2, outline as \strokewidth) and as default attributes
(font, size, colour, outline) taken from the largest line.

For backward compatibility the layout names (load_config, DEFAULT_CONFIG,
has_cjk, ...) can still be imported from here.
"""

import sys, re, uuid

# --- locate the compiled proto modules (*_pb2.py) ---------------------------
# Look in a 'proto' subfolder next to this script first, then next to it, then
# an optional $PROPRESENTER_PROTO dir. This lets you keep make_pro.py in a tidy
# folder while the 115 generated *_pb2.py files live in ./proto.
import os as _os
_HERE = _os.path.dirname(_os.path.abspath(__file__))
for _p in (_os.path.join(_HERE, "proto"), _HERE, _os.environ.get("PROPRESENTER_PROTO", "")):
    if _p and _os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

# --- compiled proto modules ---
import presentation_pb2 as pres_pb2
import applicationInfo_pb2 as appinfo_pb2
import action_pb2
import graphicsData_pb2
import color_pb2

# shared deterministic tag handling (typo fix + standard-tag sets)
import _tags

# ---------------------------------------------------------------------------
# Configuration and slide layout live in slide_layout.py (no ProPresenter code
# there). They are imported here so make_pro.<name> keeps working.
# ---------------------------------------------------------------------------
import slide_layout
from slide_layout import (  # noqa: F401  (re-exported)
    _HAS_PYPINYIN, FONT_CATALOG, _TIER_KIND, font_names, resolve_fonts,
    DEFAULT_CONFIG, _deep_merge, _read_config_file, load_config,
    split_linebreaks, paginate, chunk_lines, GROUP_COLORS, group_color,
    parse_color, TITLE_SECTION_NAMES, parse_sections, CJK_FONT_NAME,
    CJK_FONT_FAMILY, pick_font, pinyin_line, DEFAULT_SEPS, split_pair, _row,
    _spacer_row, build_page_rows, has_cjk, normalize_latin_punct, parse_title,
    lyric_box, layout_song, parse_order, section_code, resolve_order, play_slides,
    is_bold_font, title_page_slide, TITLE_PAGE_BOXES)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def new_uuid(target):
    """Fill a rv.data.UUID message with a fresh random uuid."""
    target.string = str(uuid.uuid4())


def rtf_escape(s):
    """Escape a single line of text for RTF (handles unicode incl. CJK)."""
    out = []
    for ch in s:
        o = ord(ch)
        if ch in "\\{}":
            out.append("\\" + ch)
        elif o < 128:
            out.append(ch)
        else:
            # RTF \uN? : N is a signed 16-bit int; values >32767 wrap negative.
            code = o - 65536 if o > 32767 else o
            out.append("\\u%d?" % code)
    return "".join(out)


# The ProPresenter version our files say they were made with. ProPresenter
# treats files differently by version, so we write exactly what ProPresenter 22
# itself writes (checked against files saved by ProPresenter 22.0.0 on macOS).
PROPRESENTER_VERSION = (22, 0, 0, "369098928")   # major, minor, patch, build


def _stroke_units(stroke):
    """Stroke width in RTF units (ProPresenter writes width 6 as -120)."""
    try:
        w = abs(float(stroke.get("width", 0)))
    except (TypeError, ValueError):
        w = 0
    return int(round(20 * w))


def _stroke_tokens(stroke):
    r"""RTF outline (stroke) tokens, or '' if disabled. Written as ProPresenter
    22 writes them, after the text colour:  \cf2 \CocoaLigature0
    \outl0\strokewidth-120 \strokec3 text  (stroke 6 -> -120; negative =
    outline AND fill; colour 3 = the stroke colour in the colour table)."""
    units = _stroke_units(stroke)
    if not units:
        return ""
    return "\\outl0\\strokewidth%d \\strokec3 " % -units


def _css_c(v):
    r"""RTF \cssrgb component: 0-255 -> 0-100000."""
    return int(round(float(v) / 255.0 * 100000))


def _pp_rtf(runs, color_rgb, stroke, align="center"):
    """RTF for one text box, in ProPresenter 22's own layout.

    runs: list of (font_name, is_cjk, size_pt, text), one per line."""
    tr, tg, tb = color_rgb
    sc = stroke.get("color", [0, 0, 0])
    qcode = {"center": "\\qc", "left": "\\ql", "right": "\\qr"}.get(align, "\\qc")
    fonts = []
    for fn, _, _, _ in runs:
        if fn not in fonts:
            fonts.append(fn)
    ftbl = "".join(
        "\\f%d\\fnil\\fcharset%d %s;" % (
            i, 134 if any(cjk and f == fn for f, cjk, _, _ in runs) else 0, fn)
        for i, fn in enumerate(fonts))
    fidx = {fn: i for i, fn in enumerate(fonts)}
    stok = _stroke_tokens(stroke)
    head = (
        "{\\rtf1\\ansi\\ansicpg1252\\cocoartf2822\n"
        "\\cocoatextscaling0\\cocoaplatform0{\\fonttbl%s}\n"
        # entry 1 is ProPresenter's unused white; 2 = text colour; 3 = stroke colour
        "{\\colortbl;\\red255\\green255\\blue255;\\red%d\\green%d\\blue%d;\\red%d\\green%d\\blue%d;}\n"
        "{\\*\\expandedcolortbl;;\\cssrgb\\c%d\\c%d\\c%d;\\cssrgb\\c%d\\c%d\\c%d;}\n"
        "\\deftab1680\n"
        "\\pard\\pardeftab1680\\pardirnatural%s\\partightenfactor0\n\n"
    ) % (ftbl, tr, tg, tb, sc[0], sc[1], sc[2],
         _css_c(tr), _css_c(tg), _css_c(tb), _css_c(sc[0]), _css_c(sc[1]), _css_c(sc[2]), qcode)
    body = []
    for i, (fn, _, size, text) in enumerate(runs):
        nl = "\\\n" if i < len(runs) - 1 else ""
        # a bold face (Arial-BoldMT, ...) is marked \b, as ProPresenter does
        bold = "\\b" if is_bold_font(fn) else ""
        body.append("\\f%d%s\\fs%d \\cf2 \\CocoaLigature0 %s%s%s"
                    % (fidx[fn], bold, int(round(float(size) * 2)), stok,
                       rtf_escape(text), nl))
    return (head + "".join(body) + "}").encode("utf-8")


def make_multitier_rtf(rows, color_rgb, stroke, align="center"):
    """RTF for a stack of rows, each with its own font + size, plus a text stroke."""
    return _pp_rtf([(r["font"], r["cjk"], r["size"], r["text"]) for r in rows],
                   color_rgb, stroke, align)


def _utf16_len(text):
    return len(text.encode("utf-16-le")) // 2


def _add_original_fonts(txt, runs):
    """Per-line font info ProPresenter 22 writes next to the RTF
    (custom_attributes.original_font; ranges in UTF-16 units, lines joined
    by a newline that belongs to no range)."""
    pos = 0
    for fn, family, size, text in runs:
        n = _utf16_len(text)
        ca = txt.attributes.custom_attributes.add()
        if pos:
            ca.range.start = pos
        ca.range.end = pos + n
        ca.original_font.name = fn
        ca.original_font.size = float(size)
        ca.original_font.family = family
        if is_bold_font(fn):
            ca.original_font.bold = True
        pos += n + 1


def _pp_text_defaults(gel, sl_el):
    """Settings ProPresenter 22 writes on every text box, with their default
    values (box fill / stroke / shadow / feather are present but switched off)."""
    set_color(gel.fill.color, 0.13, 0.59, 0.95)
    gel.stroke.width = 3.0
    set_color(gel.stroke.color, 1.0, 1.0, 1.0)
    for sh in (gel.shadow, gel.text.shadow):
        sh.angle = 315.0; sh.offset = 5.0; sh.radius = 5.0
        set_color(sh.color, 0.0, 0.0, 0.0); sh.opacity = 0.75
    gel.feather.radius = 0.05
    t = gel.text
    a = t.attributes
    a.underline_style.SetInParent()
    a.strikethrough_style.SetInParent()
    a.paragraph_style.minimum_line_height = 1.0
    a.paragraph_style.default_tab_interval = 84.0
    a.paragraph_style.text_list.SetInParent()
    t.margins.SetInParent()
    t.is_superscript_standardized = True
    t.transformDelimiter = "  \u2022  "
    set_color(t.chord_pro.color, 0.993, 0.76, 0.032)
    gel.text_line_mask.SetInParent()
    sl_el.text_scroller.scroll_rate = 0.5
    sl_el.text_scroller.should_repeat = True
    sl_el.text_scroller.repeat_distance = 0.055370518964133794


def _apply_text_attrs(txt, *, font_name, font_family, size, color_rgb, stroke,
                      align="center"):
    """Set the proto text attributes PP renders from (font, colour, stroke, align)."""
    r, g, b = color_rgb
    txt.attributes.font.name = font_name
    txt.attributes.font.family = font_family
    txt.attributes.font.size = float(size)
    if is_bold_font(font_name):
        txt.attributes.font.bold = True
    txt.attributes.text_solid_fill.red = r / 255.0
    txt.attributes.text_solid_fill.green = g / 255.0
    txt.attributes.text_solid_fill.blue = b / 255.0
    txt.attributes.text_solid_fill.alpha = 1.0
    txt.attributes.paragraph_style.alignment = getattr(
        graphicsData_pb2.Graphics.Text.Attributes, _ALIGN_ENUM[align])
    txt.attributes.paragraph_style.line_height_multiple = 1.0
    if stroke.get("width", 0):
        sc = stroke.get("color", [0, 0, 0])
        # negative = outline AND fill, as ProPresenter 22 writes it (stroke 6 -> -6)
        txt.attributes.stroke_width = -abs(float(stroke["width"]))
        txt.attributes.stroke_color.red = sc[0] / 255.0 if sc[0] > 1 else sc[0]
        txt.attributes.stroke_color.green = sc[1] / 255.0 if sc[1] > 1 else sc[1]
        txt.attributes.stroke_color.blue = sc[2] / 255.0 if sc[2] > 1 else sc[2]
        txt.attributes.stroke_color.alpha = 1.0


def add_lyric_element(base, page_lines, cfg):
    """Add the main multi-tier lyric text box for one page, per the config."""
    cfg = resolve_fonts(cfg)
    rows = build_page_rows(page_lines, cfg)
    valign = str(cfg.get("vertical_align", "middle")).lower()
    return _add_rows_element(base, rows, lyric_box(cfg), valign, cfg)


def _add_rows_element(base, rows, box, valign, cfg):
    """Write one laid-out text box (stacked rows) into a slide."""
    if not rows:
        return None
    color = cfg["text_color"]; stroke = cfg["stroke"]
    base_row = max(rows, key=lambda r: r["size"])     # biggest tier = element default

    sl_el = base.elements.add()
    sl_el.info = 2
    gel = sl_el.element
    new_uuid(gel.uuid)
    gel.name = "TextElement"
    gel.opacity = 1.0
    gel.bounds.origin.x, gel.bounds.origin.y = box[0], box[1]
    gel.bounds.size.width, gel.bounds.size.height = box[2], box[3]
    set_rect_path(gel.path)

    if valign not in ("top", "middle", "bottom"):
        valign = "middle"

    txt = gel.text
    txt.rtf_data = make_multitier_rtf(rows, color, stroke, align="center")
    txt.vertical_alignment = getattr(txt, "VERTICAL_ALIGNMENT_" + valign.upper())
    _apply_text_attrs(txt, font_name=base_row["font"], font_family=base_row["family"],
                      size=base_row["size"], color_rgb=color, stroke=stroke,
                      align="center")
    _add_original_fonts(txt, [(r["font"], r["family"], r["size"], r["text"]) for r in rows])
    _pp_text_defaults(gel, sl_el)
    return gel


def make_rtf(lines, font_pt, font_name="HelveticaNeue", color_rgb=(255, 255, 255),
             align="center", stroke=None):
    """Build RTF bytes for one single-tier text box (e.g. the title footer)."""
    runs = [(font_name, has_cjk(ln), font_pt, ln) for ln in lines]
    return _pp_rtf(runs, color_rgb, stroke or {"width": 0}, align)


def set_color(c, r, g, b, a=1.0):
    c.red, c.green, c.blue, c.alpha = r, g, b, a


def set_rect_path(path):
    """Give an element a rectangular shape path (unit square, scaled by bounds).

    ProPresenter needs this geometry to actually draw the element; without it
    the text box has no drawable area and renders nothing.
    """
    path.closed = True
    for (x, y) in [(0, 0), (1, 0), (1, 1), (0, 1)]:
        bp = path.points.add()
        bp.point.x = x; bp.point.y = y
        bp.q0.x = x;    bp.q0.y = y
        bp.q1.x = x;    bp.q1.y = y
    path.shape.type = path.shape.TYPE_RECTANGLE


_ALIGN_ENUM = {
    "center": "ALIGNMENT_CENTER",
    "left":   "ALIGNMENT_LEFT",
    "right":  "ALIGNMENT_RIGHT",
}


def add_text_element(base, lines, *, font_pt, font_name, font_family,
                     color_rgb, bounds, align="center", valign="middle",
                     stroke=None):
    """Add one single-tier text box to a slide. bounds = (x, y, w, h)."""
    stroke = stroke or {"width": 0}
    sl_el = base.elements.add()
    sl_el.info = 2  # INFO_IS_TEXT_ELEMENT
    gel = sl_el.element
    new_uuid(gel.uuid)
    gel.name = "TextElement"
    gel.opacity = 1.0
    gel.bounds.origin.x, gel.bounds.origin.y = bounds[0], bounds[1]
    gel.bounds.size.width, gel.bounds.size.height = bounds[2], bounds[3]
    set_rect_path(gel.path)

    txt = gel.text
    txt.rtf_data = make_rtf(lines, font_pt, font_name, color_rgb, align, stroke)
    txt.vertical_alignment = getattr(txt, "VERTICAL_ALIGNMENT_" + valign.upper())
    _apply_text_attrs(txt, font_name=font_name, font_family=font_family,
                      size=font_pt, color_rgb=color_rgb, stroke=stroke, align=align)
    _add_original_fonts(txt, [(font_name, font_family, font_pt, ln) for ln in lines])
    _pp_text_defaults(gel, sl_el)
    return gel


# ---------------------------------------------------------------------------
# Core builder
# ---------------------------------------------------------------------------

def build_presentation(name, text, cfg, *, group_name="Lyrics", footer_title=None):
    """Lay out the lyrics (slide_layout.layout_song) and write a Presentation.
    Notes about tags (typo fixes, skipped sections) go to stderr."""
    song = layout_song(text, cfg, group_name=group_name, footer_title=footer_title)
    for n in song["notes"]:
        sys.stderr.write("note: %s\n" % n)
    return write_presentation(song, name)


def write_presentation(song, name=None):
    """Turn a laid-out song (from slide_layout.layout_song) into a Presentation."""
    cfg = song["cfg"]
    title = song["title"]
    if title and (name is None or name == "Generated Song"):
        name = title
    slide_w, slide_h = song["slide_size"]
    color = song["text_color"]; stroke = song["stroke"]

    p = pres_pb2.Presentation()
    p.name = name or "Untitled"
    new_uuid(p.uuid)
    ai = p.application_info
    ai.application = appinfo_pb2.ApplicationInfo.APPLICATION_PROPRESENTER
    ai.platform = appinfo_pb2.ApplicationInfo.PLATFORM_MACOS
    (ai.application_version.major_version, ai.application_version.minor_version,
     ai.application_version.patch_version, ai.application_version.build) = PROPRESENTER_VERSION

    group_ids = []
    for sec in song["sections"]:
        sec_cue_ids = []
        for sl in sec["slides"]:
            cue = p.cues.add()
            new_uuid(cue.uuid)
            cue.isEnabled = True

            action = cue.actions.add()
            new_uuid(action.uuid)
            action.isEnabled = True
            action.type = action_pb2.Action.ACTION_TYPE_PRESENTATION_SLIDE

            base = action.slide.presentation.base_slide
            new_uuid(base.uuid)
            base.size.width = slide_w
            base.size.height = slide_h
            base.draws_background_color = False

            _add_rows_element(base, sl["rows"], sl["box"], sl["valign"], cfg)
            for bx in sl.get("boxes") or []:        # the title page's text boxes
                _add_rows_element(base, bx["rows"], bx["box"], bx["valign"], cfg)

            t = sl["title"]
            if t:
                add_text_element(
                    base, [t["text"]], font_pt=t["size"], font_name=t["font"],
                    font_family=t["family"], color_rgb=color, stroke=stroke,
                    bounds=t["box"], align=t["align"], valign="bottom")

            sec_cue_ids.append(cue.uuid.string)

        cg = p.cue_groups.add()
        new_uuid(cg.group.uuid)
        cg.group.name = sec["name"]
        set_color(cg.group.color, *sec["color"])
        for sid in sec_cue_ids:
            cg.cue_identifiers.add().string = sid
        group_ids.append(cg.group.uuid.string)

    # [Order] -> a ProPresenter arrangement (sections in play order, repeats
    # allowed), selected so ProPresenter follows it.
    if song.get("order"):
        arr = p.arrangements.add()
        new_uuid(arr.uuid)
        arr.name = "Order"
        for si in song["order"]:
            arr.group_identifiers.add().string = group_ids[si]
        p.selected_arrangement.string = arr.uuid.string

    return p


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    import argparse, os
    ap = argparse.ArgumentParser(description="Generate a ProPresenter 7 .pro from lyrics text")
    ap.add_argument("textfile", nargs="?", default=None,
                    help="lyrics file. Omit (or use '-') to read from stdin / a pipe.")
    ap.add_argument("-o", "--out", default="output.pro")
    ap.add_argument("-n", "--name", default="Generated Song")
    ap.add_argument("--title", default=None, help="Song title footer (overrides [Title] in the file)")
    ap.add_argument("--config", default=None,
                    help="config file (YAML or JSON) for fonts/sizes/stroke/title")
    ap.add_argument("--init-config", nargs="?", const="", default=None,
                    metavar="PATH",
                    help="write a commented config.yaml you can edit, then exit "
                         "(default: ~/.config/propresenter-lyrics/config.yaml)")
    args = ap.parse_args()

    if args.init_config is not None:
        import shutil
        dest = os.path.expanduser(
            args.init_config or "~/.config/propresenter-lyrics/config.yaml")
        template = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "config.template.yaml")
        d = os.path.dirname(dest)
        if d:
            os.makedirs(d, exist_ok=True)
        shutil.copyfile(template, dest)
        print("Wrote editable config to %s" % dest)
        return

    cfg = load_config(args.config)

    textfile = args.textfile
    if textfile in (None, "-"):
        if textfile is None and sys.stdin.isatty():
            ap.error("no lyrics file given and nothing piped to stdin")
        raw = sys.stdin.read()
    else:
        raw = open(os.path.expanduser(textfile), encoding="utf-8").read()
    raw = raw.lstrip("\ufeff")   # strip a leading UTF-8 BOM if the editor added one
    if not raw.strip():
        ap.error("no lyrics content (input was empty)")
    out_path = os.path.expanduser(args.out)
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    p = build_presentation(args.name, raw, cfg, footer_title=args.title)
    if not _HAS_PYPINYIN:
        sys.stderr.write("NOTE: pypinyin not installed -> no pinyin added. "
                         "Run: pip install pypinyin\n")
    with open(out_path, "wb") as fh:
        fh.write(p.SerializeToString())
    order = ""
    if len(p.arrangements):
        names = {cg.group.uuid.string: cg.group.name for cg in p.cue_groups}
        order = ", order: " + " ".join(
            section_code(names[g.string]) for g in p.arrangements[0].group_identifiers)
    print("Wrote %s : %d slides%s" % (out_path, len(p.cues), order))


if __name__ == "__main__":
    main()
