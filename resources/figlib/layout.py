"""Panel grid, axis ranges and margins -- all in PostScript points.

Margins are derived from the text that actually has to fit in them, not from a
fixed guess: each column gets its own left gutter sized to its widest tick label
and axis title, so neighbouring panels never collide. A 600 dpi export with a
clipped y label is unrecoverable, so the validator re-measures the rendered
result afterwards.
"""

import math

from . import geom

PT_PER_MM = 72.0 / 25.4


def nice_ticks(vmin, vmax, target=5):
    """Round ticks that contain the data. Returns (ticks, (lo, hi))."""
    if vmin is None or vmax is None:
        return [0.0, 1.0], (0.0, 1.0)
    if not (vmax > vmin):
        pad = 1.0 if vmax == 0 else abs(vmax) * 0.1
        vmin, vmax = vmin - pad, vmax + pad
    raw = (vmax - vmin) / float(max(1, target))
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    step = 10
    for candidate in (1, 2, 2.5, 5, 10):
        if raw <= candidate * mag:
            step = candidate
            break
    step *= mag
    lo = math.floor(vmin / step) * step
    hi = math.ceil(vmax / step) * step
    ticks, value, guard = [], lo, 0
    while value <= hi + step * 0.5 and guard < 64:
        ticks.append(round(value, 10))
        value += step
        guard += 1
    return ticks, (lo, hi)


def fmt_tick(value):
    if value == 0:
        return "0"
    if abs(value) >= 1e5 or (0 < abs(value) < 1e-3):
        return "%.1e" % value
    if abs(value - round(value)) < 1e-9:
        return "%d" % int(round(value))
    return "%g" % value


def _push(extent, value):
    if value is None:
        return extent
    lo, hi = extent
    return (value if lo is None else min(lo, value),
            value if hi is None else max(hi, value))


def panel_extent(panel):
    """Data range including error bars, stacked totals and significance brackets."""
    extent = (None, None)
    if panel["kind"] == "heatmap":
        for row in panel["matrix"]:
            for value in row:
                extent = _push(extent, value)
    elif panel["kind"] == "scatter":
        for value in panel["ys"]:
            extent = _push(extent, value)
        for mark in panel["marks"]:
            if mark.get("error"):
                extent = _push(extent, mark["value"] - mark["error"])
                extent = _push(extent, mark["value"] + mark["error"])
    elif panel["kind"] == "box":
        for box in panel["boxes"]:
            extent = _push(extent, box["whisker_low"])
            extent = _push(extent, box["whisker_high"])
            for out in box["outliers"]:
                extent = _push(extent, out)
    elif panel["kind"] == "stacked_bar":
        for ci in range(len(panel["categories"])):
            total, total_err = 0.0, 0.0
            for gi, row in enumerate(panel["values"]):
                if row[ci] is not None:
                    total += row[ci]
                    total_err += (panel["errors"][gi][ci] or 0.0)
            extent = _push(extent, total)
            extent = _push(extent, total + total_err)
        extent = _push(extent, 0.0)
    else:
        for gi, row in enumerate(panel["values"]):
            for ci, value in enumerate(row):
                if value is None:
                    continue
                extent = _push(extent, value)
                err = panel["errors"][gi][ci] if gi < len(panel["errors"]) else None
                if err:
                    extent = _push(extent, value - err)
                    extent = _push(extent, value + err)
    for ann in panel.get("annotations") or []:
        if ann.get("y") is not None:
            try:
                extent = _push(extent, float(ann["y"]))
            except (TypeError, ValueError):
                pass
    lo, hi = extent
    if lo is None:
        lo, hi = 0.0, 1.0
    return lo, hi


def y_range(panel):
    if panel.get("ylim"):
        return float(panel["ylim"][0]), float(panel["ylim"][1])
    lo, hi = panel_extent(panel)
    if panel["kind"] in ("bar", "grouped_bar", "stacked_bar"):
        # A bar chart whose axis starts at 20 exaggerates every difference; zero
        # is the only defensible baseline unless the author asks otherwise.
        base = panel.get("baseline")
        base = 0.0 if base is None else float(base)
        if base == 0.0 and lo > 0:
            lo = 0.0
    if panel.get("logy"):
        lo = max(lo, 1e-12)
        return lo, (hi * 1.06 if hi > lo else lo * 10)
    span = hi - lo
    if span <= 0:
        span = abs(hi) if hi else 1.0
    pad = span * 0.06
    if panel["kind"] in ("bar", "grouped_bar", "stacked_bar") and lo == 0.0:
        return 0.0, hi + pad
    return lo - pad, hi + pad


def ticks_for(panel):
    lo, hi = y_range(panel)
    if panel["kind"] == "heatmap":
        return [], (0, 1)
    if panel.get("logy"):
        ticks, value = [], 10 ** math.floor(math.log10(max(lo, 1e-12)))
        while value <= hi and len(ticks) < 8:
            if value >= lo * 0.999:
                ticks.append(value)
            value *= 10
        return ticks, (lo, hi)
    return nice_ticks(lo, hi, 5)


def _legend_width(panel, style):
    if not panel.get("legend"):
        return 0.0
    names = panel["groups"]
    return max([geom.text_width(str(n), style["font_pt"]) for n in names] or [0]) \
        + style["font_pt"] * 3.4


def plan(spec, built, style):
    """Compute canvas, panel boxes, ticks and margins. Pure, no drawing."""
    panels = built["panels"]
    font = style["font_pt"]
    if not panels:
        return {"canvas_pt": [style["width_mm"] * PT_PER_MM,
                              style["width_mm"] * PT_PER_MM * 0.6],
                "boxes": [], "grid": [0, 0],
                "warnings": ["no panel could be built from this spec"]}

    grid = spec.get("grid") or {}
    cols = int(grid.get("cols") or 0)
    if not cols:
        cols = 1 if len(panels) == 1 else (2 if len(panels) <= 4 else 3)
    cols = max(1, min(cols, len(panels)))
    rows = int(math.ceil(len(panels) / float(cols)))
    width_pt = style["width_mm"] * PT_PER_MM
    gap = style["panel_gap_mm"] * PT_PER_MM

    def slot(index):
        return index % cols, index // cols

    col_need = [0.0] * cols
    bottom_need = 0.0
    # Room for the panel letter, which sits above the axes and outside the frame.
    top_need = font * 3.0
    for index, panel in enumerate(panels):
        col, _row = slot(index)
        ticks, _rng = ticks_for(panel)
        if panel["kind"] == "heatmap":
            # A heat map's "ticks" are its row labels, which are words not numbers
            # and can be much wider than any numeric tick.
            tick_w = max([geom.text_width(str(r), font * 0.92)
                          for r in panel["row_labels"]] or [0.0])
        else:
            tick_w = max([geom.text_width(fmt_tick(t), font * 0.92) for t in ticks] or [0.0])
        need = tick_w + style["tick_len_pt"] + font * 0.7
        if panel.get("ylabel"):
            need += font * 1.95          # rotated title costs one line height
        col_need[col] = max(col_need[col], need)
        labels = [str(c) for c in panel["categories"]] or ["1"]
        widest = max([geom.text_width(t, font * 0.92) for t in labels] or [0.0])
        rotate = panel.get("xtick_rotate") or 0
        tick_h = (widest * abs(math.sin(math.radians(rotate))) + font * 0.35) if rotate \
            else font * 1.15
        need_b = tick_h + style["tick_len_pt"] + font * 0.45
        if panel.get("xlabel"):
            need_b += font * 1.7
        bottom_need = max(bottom_need, need_b)
        if panel.get("title"):
            top_need = max(top_need, font * 4.0)

    right = font * 0.6
    for index, panel in enumerate(panels):
        col, _row = slot(index)
        if col == cols - 1 and style.get("legend_loc") == "outside":
            right = max(right, _legend_width(panel, style) + font * 1.2)

    avail = width_pt - sum(col_need) - right - gap * (cols - 1)
    if avail < cols * 25.0:
        # Not enough room: shrink gutters proportionally rather than hand
        # matplotlib a negative width, which it silently clamps and hides.
        room = width_pt - right - gap * (cols - 1) - cols * 25.0
        total = sum(col_need)
        if total > 0 and room > 0:
            col_need = [c * (room / total) for c in col_need]
        avail = width_pt - sum(col_need) - right - gap * (cols - 1)
    panel_w = max(18.0, avail / cols)

    # Extra gap when an upper row carries its own x title, so the label cannot
    # land on the next row's panel tag.
    extra = 0.0
    for index, panel in enumerate(panels):
        _col, row = slot(index)
        if row < rows - 1 and panel.get("xlabel"):
            extra = max(extra, font * 1.2)
    row_gap = gap + extra

    if style.get("height_mm"):
        height_pt = style["height_mm"] * PT_PER_MM
        panel_h = (height_pt - top_need - bottom_need - row_gap * (rows - 1)) / rows
        if panel_h < 22:
            panel_h = 22.0
            height_pt = top_need + bottom_need + row_gap * (rows - 1) + 22.0 * rows
    else:
        ratio = 0.80 if len(panels) == 1 else 0.92
        panel_h = panel_w * ratio
        height_pt = top_need + bottom_need + row_gap * (rows - 1) + panel_h * rows

    boxes = []
    for index, panel in enumerate(panels):
        col, row = slot(index)
        # The gutter belongs to the left of its own column: column 0 starts at
        # col_need[0], not at zero, or its tick labels fall off the canvas.
        x = sum(col_need[:col + 1]) + col * (panel_w + gap)
        y = height_pt - top_need - (row + 1) * panel_h - row * row_gap
        boxes.append({"id": panel["id"], "tag": panel["tag"],
                      "box": [x, y, panel_w, panel_h]})

    return {
        "canvas_pt": [width_pt, height_pt],
        "grid": [rows, cols],
        "boxes": boxes,
        "margins": {"col_need": col_need, "right": right,
                    "bottom": bottom_need, "top": top_need},
        "gap": gap, "row_gap": row_gap, "panel_w": panel_w, "panel_h": panel_h,
        "font_pt": font, "warnings": [],
    }


def axes_for(panel):
    """Everything the renderer needs to set up one axes."""
    lo, hi = y_range(panel)
    yticks, _rng = ticks_for(panel)
    cats = panel.get("categories") or []
    labels = [str(c) for c in cats]
    if panel["kind"] == "heatmap":
        nrows = max(1, len(panel["row_labels"]))
        ncols = max(1, len(panel["col_labels"]))
        return {"xlim": (-0.5, ncols - 0.5), "ylim": (nrows - 0.5, -0.5),
                "xticks": list(range(ncols)), "yticks": list(range(nrows)),
                "xticklabels": [str(c) for c in panel["col_labels"]],
                "yticklabels": [str(r) for r in panel["row_labels"]],
                "num_x": False}
    if panel["kind"] == "scatter":
        xs = panel.get("xs") or [0.0, 1.0]
        return _numeric_x_axis(xs, lo, hi, yticks, 5)
    if panel.get("numeric_x") and cats:
        return _numeric_x_axis([float(c) for c in cats], lo, hi, yticks, 5)
    xlim = (-0.5, max(1, len(cats)) - 0.5)
    if panel.get("xlim"):
        xlim = (float(panel["xlim"][0]), float(panel["xlim"][1]))
    ylim = (float(panel["ylim"][0]), float(panel["ylim"][1])) if panel.get("ylim") \
        else (lo, hi)
    return {"xlim": xlim, "ylim": ylim,
            "xticks": list(range(len(cats))) if cats else [0],
            "yticks": yticks, "xticklabels": labels or [""],
            "yticklabels": [fmt_tick(t) for t in yticks], "num_x": False}


def _numeric_x_axis(xs, lo, hi, yticks, target):
    """A numeric x axis stays inside the data: 'day' must not gain a -10 tick.

    nice_ticks() rounds outwards to make round numbers, which is right for a
    shared scale but wrong at the edge of a time axis -- it invents a negative
    day. So the limits hug the data and the ticks are filtered to the inside.
    """
    lo_x, hi_x = min(xs), max(xs)
    if lo_x == hi_x:
        lo_x, hi_x = lo_x - 1, hi_x + 1
    pad = (hi_x - lo_x) * 0.03
    xlim = (lo_x - pad, hi_x + pad)
    ticks, _rng = nice_ticks(lo_x, hi_x, target)
    inside = [t for t in ticks if lo_x - 1e-9 <= t <= hi_x + 1e-9]
    if len(inside) < 2:
        inside = [lo_x, (lo_x + hi_x) / 2.0, hi_x]
    return {"xlim": xlim, "ylim": (lo, hi), "xticks": inside,
            "yticks": yticks, "xticklabels": [fmt_tick(t) for t in inside],
            "yticklabels": [fmt_tick(t) for t in yticks], "num_x": True}
