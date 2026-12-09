"""Normalise the chart spec: fill defaults, never raise, record every repair.

The spec is the only thing the model writes. Everything downstream is a pure
function of it plus the data file, so the same spec always yields the same
figure -- which is what makes a rerun comparable and a change reviewable.
"""

import copy

# Column widths are the real constraint in journal art: 89 mm is Nature's
# single column, 183 mm its double column. Charts drawn at an arbitrary width
# get rescaled by the production house and every font size silently changes.
PRESETS = {
    "nature_single": {"width_mm": 89, "font_pt": 7.0, "line_pt": 0.6, "dpi": 600,
                      "panel_gap_mm": 4.0, "tick_len_pt": 2.4, "axes_pt": 0.6},
    "nature_double": {"width_mm": 183, "font_pt": 7.0, "line_pt": 0.6, "dpi": 600,
                      "panel_gap_mm": 5.0, "tick_len_pt": 2.4, "axes_pt": 0.6},
    "science_single": {"width_mm": 55, "font_pt": 6.0, "line_pt": 0.5, "dpi": 600,
                       "panel_gap_mm": 3.0, "tick_len_pt": 2.0, "axes_pt": 0.5},
    "cell_single": {"width_mm": 85, "font_pt": 7.0, "line_pt": 0.6, "dpi": 600,
                    "panel_gap_mm": 4.0, "tick_len_pt": 2.4, "axes_pt": 0.6},
    "thesis": {"width_mm": 150, "font_pt": 9.0, "line_pt": 0.8, "dpi": 300,
               "panel_gap_mm": 8.0, "tick_len_pt": 3.0, "axes_pt": 0.8},
    "slide": {"width_mm": 240, "font_pt": 13.0, "line_pt": 1.2, "dpi": 300,
              "panel_gap_mm": 12.0, "tick_len_pt": 4.0, "axes_pt": 1.2},
}

PALETTES = {
    "okabe_ito": ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00",
                  "#56B4E9", "#F0E442", "#000000"],
    "nature": ["#3C5488", "#E64B35", "#00A087", "#4DBBD5", "#F39B7F",
               "#8491B4", "#91D1C2", "#DC0000"],
    "greys": ["#1a1a1a", "#4d4d4d", "#808080", "#b3b3b3", "#d9d9d9"],
    "npq": ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
            "#8c564b", "#e377c2", "#7f7f7f"],
}

MARK_KINDS = ("bar", "grouped_bar", "stacked_bar", "line", "scatter", "box", "heatmap")
ERROR_KINDS = ("sd", "sem", "ci95", "none")
FORMATS = ("svg", "pdf", "png", "eps", "tiff")


def _num(value, default, low, high, notes, name):
    if value is None:
        return default
    try:
        out = float(value)
    except (TypeError, ValueError):
        notes.append("%s %r is not a number; used %s" % (name, value, default))
        return default
    if out < low or out > high:
        notes.append("%s %s outside [%s, %s]; used %s" % (name, out, low, high, default))
        return default
    return out


def _text(value, default=""):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return default
    return str(value)


def normalise(raw, notes=None):
    """Return (spec, style, notes). Tolerates any shape of input."""
    notes = [] if notes is None else notes
    if not isinstance(raw, dict):
        notes.append("spec is %s, not an object" % type(raw).__name__)
        raw = {}
    spec = {}

    figure = raw.get("figure") if isinstance(raw.get("figure"), dict) else {}
    preset_name = _text(figure.get("preset") or raw.get("preset"), "nature_double")
    if preset_name not in PRESETS:
        notes.append("unknown preset %r; nature_double used" % preset_name)
        preset_name = "nature_double"
    style = copy.deepcopy(PRESETS[preset_name])
    style["preset"] = preset_name
    user_style = raw.get("style") if isinstance(raw.get("style"), dict) else {}
    for key in list(user_style.keys()):
        if key in ("width_mm", "font_pt", "line_pt", "dpi", "panel_gap_mm",
                   "tick_len_pt", "axes_pt"):
            style[key] = _num(user_style[key], style[key], 1.0, 2000.0, notes,
                              "style." + key)
        elif key in ("palette", "font", "background", "legend_loc", "grid",
                     "tick_direction", "spine", "formats"):
            style[key] = user_style[key]
        else:
            notes.append("style.%s is not a recognised style key; ignored" % key)
    for key in ("width_mm", "height_mm", "dpi"):
        if key in figure:
            style[key] = _num(figure[key], style.get(key, 300), 1.0, 5000.0, notes,
                              "figure." + key)
    style["dpi"] = int(_num(style.get("dpi"), 600, 72, 2400, notes, "dpi"))
    style["width_mm"] = _num(style.get("width_mm"), 183, 20, 1000, notes, "width_mm")
    style["height_mm"] = _num(figure.get("height_mm"), None, 20, 2000, notes, "height_mm")
    palette_name = _text(style.get("palette"), "okabe_ito")
    style["palette_name"] = palette_name
    style["palette"] = PALETTES.get(palette_name)
    if style["palette"] is None:
        notes.append("unknown palette %r; okabe_ito used" % palette_name)
        style["palette"] = PALETTES["okabe_ito"]
        style["palette_name"] = "okabe_ito"
    style["background"] = _text(style.get("background"), "white")
    style["legend_loc"] = _text(style.get("legend_loc"), "auto")
    style["grid"] = bool(style.get("grid", False))
    style["tick_direction"] = _text(style.get("tick_direction"), "out")
    style["spine"] = _text(style.get("spine"), "left-bottom")

    formats = (figure.get("formats") or raw.get("formats")
               or (style.get("formats") if isinstance(style.get("formats"), list) else None)
               or ["svg", "pdf", "png"])
    if isinstance(formats, str):
        formats = [formats]
    clean_formats = []
    for item in formats if isinstance(formats, list) else []:
        f = _text(item).lower().lstrip(".")
        if f in FORMATS and f not in clean_formats:
            clean_formats.append(f)
        elif f:
            notes.append("unsupported export format %r skipped" % f)
    if not clean_formats:
        clean_formats = ["svg", "pdf", "png"]
        notes.append("no usable export format declared; svg/pdf/png used")
    style["formats"] = clean_formats

    spec["figure"] = {
        "id": _text(figure.get("id") or raw.get("figure_id"), "figure"),
        "title": _text(figure.get("title") or raw.get("title")),
        "caption": _text(figure.get("caption") or raw.get("caption")),
    }
    data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    spec["data"] = {
        "file": _text(data.get("file") or raw.get("data_file") or raw.get("csv")),
        "sheet": _text(data.get("sheet")),
    }
    grid = figure.get("grid") or raw.get("grid")
    spec["grid"] = {}
    if isinstance(grid, dict):
        spec["grid"] = {"cols": grid.get("cols"), "rows": grid.get("rows")}
    elif isinstance(grid, (list, tuple)) and len(grid) == 2:
        spec["grid"] = {"rows": grid[0], "cols": grid[1]}
    elif grid is not None:
        notes.append("grid must be [rows, cols] or an object; ignored")
    spec["panels"] = _normalise_panels(raw.get("panels") or raw.get("charts"), notes)
    spec["style"] = style
    if not spec["panels"]:
        notes.append("spec declares no panel; nothing can be drawn")
    if style.get("height_mm"):
        pass
    return spec, style, notes


def _normalise_panels(raw_panels, notes):
    if isinstance(raw_panels, dict):
        raw_panels = [raw_panels]
    if not isinstance(raw_panels, list):
        if raw_panels is not None:
            notes.append("panels is %s, not a list" % type(raw_panels).__name__)
        return []
    panels = []
    for i, item in enumerate(raw_panels):
        if not isinstance(item, dict):
            notes.append("panel %d is not an object; skipped" % i)
            continue
        panel = _normalise_one(item, i, notes)
        panels.append(panel)
    # A declared id like "B" already is the panel letter; keep it. Otherwise
    # fall back to A, B, C ... in order.
    for i, panel in enumerate(panels):
        if panel["tag"]:
            continue
        ident = panel["id"]
        if len(ident) <= 2 and ident.isalnum() and not ident.isdigit():
            panel["tag"] = ident
        else:
            panel["tag"] = chr(ord("A") + i) if i < 26 else str(i + 1)
    return panels


def _normalise_one(item, index, notes):
    panel = {}
    panel["id"] = _text(item.get("id") or item.get("tag") or "panel%d" % (index + 1))
    panel["tag"] = _text(item.get("tag") or item.get("letter") or "")
    kind = _text(item.get("kind") or item.get("type") or "bar").lower()
    aliases = {"column": "bar", "grouped": "grouped_bar", "stacked": "stacked_bar",
               "bars": "bar", "boxplot": "box", "box_plot": "box", "point": "scatter",
               "points": "scatter", "line_chart": "line"}
    kind = aliases.get(kind, kind)
    if kind not in MARK_KINDS:
        notes.append("panel %s: unknown kind %r; bar used" % (panel["id"], kind))
        kind = "bar"
    panel["kind"] = kind
    panel["x"] = _text(item.get("x") or item.get("xcol"))
    panel["y"] = _text(item.get("y") or item.get("ycol") or item.get("value"))
    panel["row"] = _text(item.get("row") or item.get("rowcol"))
    panel["group"] = _text(item.get("group") or item.get("series") or item.get("hue"))
    panel["error"] = _text(item.get("error") or item.get("err") or "none").strip()
    if panel["error"].lower() in ("", "none", "no", "false"):
        panel["error"] = "none"
    elif panel["error"].lower() in ("sd", "std", "stdev"):
        panel["error"] = "sd"
    elif panel["error"].lower() in ("sem", "se", "stderr", "s.e.m."):
        panel["error"] = "sem"
    elif panel["error"].lower() in ("ci95", "ci", "95ci", "ci_95"):
        panel["error"] = "ci95"
    # Anything else is treated as the name of a column holding the dispersion.
    panel["xlabel"] = _text(item.get("xlabel"))
    panel["data"] = _text(item.get("data") or item.get("data_file"))
    panel["ylabel"] = _text(item.get("ylabel"))
    panel["title"] = _text(item.get("title"))
    panel["unit"] = _text(item.get("unit"))
    panel["legend"] = bool(item.get("legend", True))
    panel["legend_title"] = _text(item.get("legend_title"))
    panel["value_labels"] = bool(item.get("value_labels", False))
    panel["logy"] = bool(item.get("logy", False))
    panel["xtick_rotate"] = _num(item.get("xtick_rotate"), 0, -90, 90, notes,
                                 "panel.%s.xtick_rotate" % panel["id"])
    panel["baseline"] = item.get("baseline")
    panel["ylim"] = _pair(item.get("ylim"), notes, panel["id"], "ylim")
    panel["xlim"] = _pair(item.get("xlim"), notes, panel["id"], "xlim")
    panel["annotations"] = _annotations(item.get("annotations"), panel, notes)
    panel["highlight"] = item.get("highlight") if isinstance(item.get("highlight"), dict) else {}
    panel["sort"] = _text(item.get("sort"))
    extra = set(item) - {
        "id", "tag", "letter", "kind", "type", "x", "xcol", "y", "ycol", "value",
        "row", "rowcol", "group", "series", "hue", "error", "err", "data",
        "data_file", "xlabel",
        "ylabel", "title", "unit",
        "legend", "legend_title", "value_labels", "logy", "xtick_rotate", "baseline",
        "ylim", "xlim", "annotations", "highlight", "sort",
    }
    for key in sorted(extra):
        notes.append("panel %s: unknown key %r ignored" % (panel["id"], key))
    return panel


def _pair(value, notes, pid, name):
    if value is None:
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return [float(value[0]), float(value[1])]
        except (TypeError, ValueError):
            notes.append("panel %s: %s is not numeric; ignored" % (pid, name))
            return None
    notes.append("panel %s: %s needs two numbers; ignored" % (pid, name))
    return None


def _annotations(raw, panel, notes):
    if raw is None:
        return []
    if not isinstance(raw, list):
        notes.append("panel %s: annotations is not a list; ignored" % panel["id"])
        return []
    out = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            notes.append("panel %s: annotation %d is not an object" % (panel["id"], i))
            continue
        kind = _text(item.get("type") or item.get("kind"), "note").lower()
        ann = {"type": kind, "text": _text(item.get("text") or item.get("label")),
               "y": item.get("y"), "x": item.get("x"),
               "pairs": item.get("pairs") if isinstance(item.get("pairs"), list) else [],
               "source": item.get("source") if isinstance(item.get("source"), dict) else {}}
        if kind in ("significance", "sig", "bracket") and not ann["pairs"]:
            notes.append("panel %s: significance annotation without pairs; ignored"
                         % panel["id"])
            continue
        out.append(ann)
    return out
