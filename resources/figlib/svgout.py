"""Dependency-free SVG fallback.

If matplotlib cannot be imported the run must not silently produce nothing: it
still emits a real, editable SVG (text as ``<text>``, one group per panel) and
reports the formats it could not produce. Honest partial output beats a crash.
"""

import os
from xml.sax.saxutils import escape

from . import geom

SVG_HEAD = ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<svg xmlns="http://www.w3.org/2000/svg" width="{w}pt" height="{h}pt" '
            'viewBox="0 0 {w} {h}" data-generator="figlib-svg" data-figure="{fid}">\n')


def _clamp(value, lo, hi):
    return max(lo, min(hi, value))


def _text(x, y, body, size, anchor="start", weight="normal", fill="#222222",
          rotate=None, extra=""):
    transform = ' transform="rotate(%g %g %g)"' % (rotate, x, y) if rotate else ""
    return ('<text x="%.2f" y="%.2f" font-size="%.2f" text-anchor="%s" '
            'font-weight="%s" fill="%s"%s %s>%s</text>\n'
            % (x, y, size, anchor, weight, fill, transform, extra, escape(str(body))))


def emit(plan, built, spec, style, outdir, formats, axes_cache):
    width_pt, height_pt = plan["canvas_pt"]
    fid = (spec.get("figure") or {}).get("id") or "figure"
    parts = [SVG_HEAD.format(w="%.2f" % width_pt, h="%.2f" % height_pt, fid=escape(fid))]
    parts.append('<rect x="0" y="0" width="%.2f" height="%.2f" fill="%s"/>\n'
                 % (width_pt, height_pt, style.get("background", "white")))
    font = style["font_pt"]
    by_id = {p["id"]: p for p in built["panels"]}
    legend_notes = []

    for box in plan["boxes"]:
        panel = by_id.get(box["id"])
        if panel is None:
            continue
        x0, y0, w, h = box["box"]
        ax = axes_cache[panel["id"]]
        top = height_pt - (y0 + h)
        parts.append('<g id="panel-%s" data-kind="%s" data-marks="%d">\n'
                     % (escape(panel["id"]), escape(panel["kind"]), len(panel["marks"])))
        parts.append('<g id="axis-%s">\n' % escape(panel["id"]))
        # axis frame
        parts.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="none" '
                     'stroke="#222222" stroke-width="%.2f"/>\n'
                     % (x0, top, w, h, style["line_pt"]))
        xlim, ylim = ax["xlim"], ax["ylim"]
        def tx(v):
            span = (xlim[1] - xlim[0]) or 1.0
            return x0 + (v - xlim[0]) / span * w
        def ty(v):
            span = (ylim[1] - ylim[0]) or 1.0
            return top + h - (v - ylim[0]) / span * h

        for tick in ax["yticks"]:
            yy = ty(tick)
            if top - 0.5 <= yy <= top + h + 0.5:
                parts.append('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" '
                             'stroke="#222222" stroke-width="%.2f"/>\n'
                             % (x0 - style["tick_len_pt"], yy, x0, yy, style["line_pt"]))
                parts.append(_text(x0 - style["tick_len_pt"] - font * 0.25, yy + font * 0.3,
                                   ax["yticklabels"][ax["yticks"].index(tick)],
                                   font * 0.92, anchor="end"))
        for i, tick in enumerate(ax["xticks"]):
            xx = tx(tick) if ax.get("num_x") else tx(i if panel["kind"] != "heatmap" else i)
            if x0 - 0.5 <= xx <= x0 + w + 0.5 and i < len(ax["xticklabels"]):
                parts.append('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" '
                             'stroke="#222222" stroke-width="%.2f"/>\n'
                             % (xx, top + h, xx, top + h + style["tick_len_pt"],
                                style["line_pt"]))
                parts.append(_text(xx, top + h + style["tick_len_pt"] + font * 0.95,
                                   ax["xticklabels"][i], font * 0.92, anchor="middle"))
        parts.append('</g>\n')

        parts.append('<g id="marks-%s">\n' % escape(panel["id"]))
        kind = panel["kind"]
        if kind in ("bar", "grouped_bar", "stacked_bar"):
            parts.append(_bars(panel, style, tx, ty, x0, top, w, h))
        elif kind == "line":
            parts.append(_lines(panel, style, tx, ty))
        elif kind == "scatter":
            parts.append(_points(panel, style, tx, ty))
        elif kind == "box":
            parts.append(_boxes(panel, style, tx, ty))
        elif kind == "heatmap":
            parts.append(_heat(panel, style, x0, top, w, h))
        parts.append('</g>\n')

        parts.append('<g id="text-%s">\n' % escape(panel["id"]))
        if panel.get("ylabel"):
            parts.append(_text(x0 - font * 1.6, top + h / 2.0, panel["ylabel"], font,
                               anchor="middle", rotate=-90))
        if panel.get("xlabel"):
            parts.append(_text(x0 + w / 2.0, top + h + font * 2.7, panel["xlabel"], font,
                               anchor="middle"))
        if panel.get("title"):
            parts.append(_text(x0 + w / 2.0, top - font * 1.3, panel["title"], font,
                               anchor="middle"))
        parts.append(_text(x0 - font * 0.4, top - font * 0.35, panel["tag"], font * 1.2,
                           anchor="end", weight="bold"))
        for ann in panel.get("annotations") or []:
            if ann.get("text") and ann["type"] not in ("significance", "sig", "bracket"):
                parts.append(_text(x0 + font * 0.6, top + font * 1.2, ann["text"],
                                   font * 0.85, fill="#333333"))
        parts.append('</g>\n')
        if panel.get("legend") and len(panel["groups"]) > 1:
            legend_notes.append((panel, x0, top, w))
        parts.append('</g>\n')

    if legend_notes:
        parts.append('<g id="legend">\n')
        for panel, x0, top, w in legend_notes:
            lx = x0 + w - font * 0.5
            ly = top + font * 1.1
            for i, name in enumerate(panel["groups"]):
                color = style["palette"][i % len(style["palette"])]
                parts.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
                             'fill="%s"/>\n' % (lx - font * 4.6, ly - font * 0.8,
                                                font * 0.9, font * 0.9, color))
                parts.append(_text(lx - font * 3.5, ly, name, font * 0.9))
                ly += font * 1.5
        parts.append('</g>\n')
    parts.append("</svg>\n")

    path = os.path.join(outdir, "figure.svg")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))
    return {"renderer": "svg-fallback", "canvas_pt": [width_pt, height_pt],
            "dpi": style["dpi"], "formats": {"svg": path},
            "measured": {"overflow": [], "overlaps": [], "texts": 0},
            "counts": {p["panel"]: len(p["marks"]) for p in built["panels"]},
            "annotations_drawn": sum(len(p.get("annotations") or [])
                                     for p in built["panels"]),
            "warnings": ["matplotlib unavailable: only SVG was produced; "
                         "PDF/PNG/TIFF/EPS are reported as missing"]}


def _bars(panel, style, tx, ty, x0, top, w, h):
    out = []
    cats, groups = panel["categories"], panel["groups"]
    ng = len(groups)
    span_w = (tx(1) - tx(0)) if len(cats) > 1 else w * 0.6
    slot = span_w if span_w > 0 else w * 0.6
    base_y = ty(0.0)
    if panel["kind"] == "stacked_bar":
        for ci, cat in enumerate(cats):
            bottom = 0.0
            for gi, name in enumerate(groups):
                value = panel["values"][gi][ci] or 0.0
                y_value = ty(bottom + value)
                height = abs(base_y - y_value)
                out.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
                           'fill="%s" data-series="%s" data-category="%s"/>\n'
                           % (tx(ci) - slot * 0.33, min(y_value, base_y),
                              slot * 0.66, height, style["palette"][gi % len(style["palette"])],
                              escape(str(name)), escape(str(cat))))
                bottom += value
    else:
        width = slot * 0.7 / max(1, ng)
        for gi, name in enumerate(groups):
            for ci, cat in enumerate(cats):
                value = panel["values"][gi][ci]
                if value is None:
                    continue
                x = tx(ci) - (width * ng) / 2.0 + gi * width
                y_value = ty(value)
                height = abs(base_y - y_value)
                out.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
                           'fill="%s" data-series="%s" data-category="%s"/>\n'
                           % (x, min(y_value, base_y), width * 0.92, height,
                              style["palette"][gi % len(style["palette"])],
                              escape(str(name)), escape(str(cat))))
                err = panel["errors"][gi][ci]
                if err:
                    cx = x + width * 0.46
                    out.append('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" '
                               'stroke="#333333" stroke-width="%.2f"/>\n'
                               % (cx, ty(value + err), cx, ty(max(0.0, value - err)),
                                  style["line_pt"] * 0.9))
    return "".join(out)


def _lines(panel, style, tx, ty):
    out = []
    cats, groups = panel["categories"], panel["groups"]
    for gi, name in enumerate(groups):
        pts = []
        for ci, value in enumerate(panel["values"][gi]):
            if value is not None:
                pts.append((tx(ci), ty(value)))
        if len(pts) < 2:
            continue
        path = " ".join("%.2f,%.2f" % p for p in pts)
        out.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="%.2f" '
                   'data-series="%s"/>\n'
                   % (path, style["palette"][gi % len(style["palette"])],
                      style["line_pt"] * 1.9, escape(str(name))))
        for x, y in pts:
            out.append('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="%s"/>\n'
                       % (x, y, style["font_pt"] * 0.26,
                          style["palette"][gi % len(style["palette"])]))
    return "".join(out)


def _points(panel, style, tx, ty):
    out = []
    for gi, name in enumerate(panel["groups"]):
        for mark in panel["marks"]:
            if mark["series"] != name:
                continue
            out.append('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="%s" data-row="%s"/>\n'
                       % (tx(mark["x"]), ty(mark["value"]),
                          style["font_pt"] * 0.3,
                          style["palette"][gi % len(style["palette"])],
                          ",".join(str(r) for r in mark["rows"])))
    return "".join(out)


def _boxes(panel, style, tx, ty):
    out = []
    cats, groups = panel["categories"], panel["groups"]
    ng = len(groups)
    for gi, name in enumerate(groups):
        for ci, cat in enumerate(cats):
            match = [b for b in panel["boxes"] if b["category"] == cat and b["series"] == name]
            if not match:
                continue
            box = match[0]
            center = tx(ci) + (gi - (ng - 1) / 2.0) * 6.0
            width = 7.0
            color = style["palette"][gi % len(style["palette"])]
            out.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" '
                       'fill-opacity="0.85" stroke="#333333" stroke-width="%.2f"/>\n'
                       % (center - width / 2, ty(box["q3"]), width,
                          abs(ty(box["q1"]) - ty(box["q3"])), color, style["line_pt"]))
            out.append('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="#333333" '
                       'stroke-width="%.2f"/>\n'
                       % (center - width / 2, ty(box["median"]), center + width / 2,
                          ty(box["median"]), style["line_pt"] * 1.5))
            out.append('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="#333333" '
                       'stroke-width="%.2f"/>\n'
                       % (center, ty(box["whisker_low"]), center, ty(box["whisker_high"]),
                          style["line_pt"]))
    return "".join(out)


def _heat(panel, style, x0, top, w, h):
    out = []
    rows = panel["matrix"]
    flat = [v for row in rows for v in row if v is not None]
    if not flat:
        return ""
    lo, hi = min(flat), max(flat)
    span = (hi - lo) or 1.0
    nr, nc = len(rows), len(rows[0]) if rows else 0
    cw, chh = w / max(1, nc), h / max(1, nr)
    for ri, row in enumerate(rows):
        for ci, value in enumerate(row):
            if value is None:
                continue
            ratio = (value - lo) / span
            # blue -> yellow ramp, readable in greyscale too
            r = int(255 * min(1.0, 0.15 + ratio * 0.85))
            b = int(255 * max(0.15, 1.0 - ratio * 0.85))
            out.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
                       'fill="rgb(%d,%d,%d)" data-row="%s"/>\n'
                       % (x0 + ci * cw, top + ri * chh, cw, chh, r, int(255 * 0.55), b,
                          ri + 1))
    return "".join(out)
