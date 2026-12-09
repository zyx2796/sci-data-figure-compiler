"""Draw the computed model with matplotlib and export print-ready files.

Two properties are non-negotiable here and are set explicitly rather than left
to defaults:

* text stays text -- ``svg.fonttype='none'`` keeps ``<text>`` elements, so a
  label can still be edited in Illustrator; ``pdf.fonttype=42`` embeds a
  TrueType subset, so the PDF opens anywhere with selectable text;
* the drawing is a pure function of the model -- bar heights, point positions
  and heat-map cells all come from ``model.build``, never from a literal typed
  into this file.
"""

import math
import os

from . import geom


def _hex_to_rgb(color):
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _color(index, style):
    palette = style["palette"]
    return palette[index % len(palette)]


def _setup_rc(plt, style, font):
    chain = font.get("family_chain") or [font.get("family") or "DejaVu Sans"]
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": chain,
        "font.size": style["font_pt"],
        "axes.linewidth": style["line_pt"],
        "axes.labelsize": style["font_pt"],
        "axes.titlesize": style["font_pt"],
        "xtick.labelsize": style["font_pt"] * 0.92,
        "ytick.labelsize": style["font_pt"] * 0.92,
        "legend.fontsize": style["font_pt"] * 0.92,
        "xtick.major.width": style["line_pt"],
        "ytick.major.width": style["line_pt"],
        "xtick.major.size": style["tick_len_pt"],
        "ytick.major.size": style["tick_len_pt"],
        "xtick.direction": style.get("tick_direction", "out"),
        "ytick.direction": style.get("tick_direction", "out"),
        "axes.unicode_minus": False,
        # Editable text in both vector formats.
        "svg.fonttype": "none",
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "pdf.compression": 6,
        # Deterministic element ids: two runs of the same spec must not differ only
        # by a random hash, or nothing downstream can be compared.
        "svg.hashsalt": "figlib",
        "figure.facecolor": style.get("background", "white"),
        "savefig.facecolor": style.get("background", "white"),
    })


def _style_axes(ax, style, spec_axes=None):
    spine = style.get("spine", "left-bottom")
    if spine == "left-bottom":
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    for name in ("left", "bottom"):
        ax.spines[name].set_linewidth(style["line_pt"])
    ax.tick_params(width=style["line_pt"], length=style["tick_len_pt"],
                   labelsize=style["font_pt"] * 0.92, pad=style["font_pt"] * 0.25)
    if style.get("grid"):
        ax.grid(True, color="#d9d9d9", linewidth=style["line_pt"] * 0.6, zorder=0)
        ax.set_axisbelow(True)


def _apply_axes(ax, panel, style, box_w):
    axes = _LAID[panel["id"]]
    ax.set_xlim(*axes["xlim"])
    ax.set_ylim(*axes["ylim"])
    if panel.get("logy"):
        ax.set_yscale("log")
    ax.set_xticks(axes["xticks"])
    ax.set_xticklabels(axes["xticklabels"])
    ax.set_yticks(axes["yticks"])
    ax.set_yticklabels(axes["yticklabels"])
    ax.set_ylabel(panel.get("ylabel") or "", labelpad=style["font_pt"] * 0.35)
    ax.set_xlabel(panel.get("xlabel") or "", labelpad=style["font_pt"] * 0.35)
    rotate = panel.get("xtick_rotate") or 0
    if not rotate:
        # Rotate only when the widest label genuinely cannot fit its slot; a
        # needlessly rotated axis is harder to read than a crowded one.
        labels = [str(t) for t in axes["xticklabels"]]
        if len(labels) > 1:
            widest = max(geom.text_width(t, style["font_pt"] * 0.92) for t in labels)
            slot = box_w / float(len(labels))
            if widest > slot * 0.92:
                rotate = 30 if widest <= slot * 1.6 else 45
    if rotate:
        for label in ax.get_xticklabels():
            label.set_rotation(rotate)
            label.set_ha("right" if rotate > 0 else "left")
            label.set_rotation_mode("anchor")
            # Rotated labels pack tighter, so they need a slightly smaller size to
            # stay off each other.
            label.set_fontsize(style["font_pt"] * 0.92 * 0.86)
    _style_axes(ax, style)


_LAID = {}


def _draw_bars(ax, panel, style, stacked=False):
    cats = panel["categories"]
    groups = panel["groups"]
    values, errors = panel["values"], panel["errors"]
    n, ng = len(cats), len(groups)
    xs = [float(c) for c in cats] if (panel.get("numeric_x") and cats) else list(range(n))
    handles = []
    if stacked:
        bottoms = [0.0] * n
        for gi, name in enumerate(groups):
            vals = [v if v is not None else 0.0 for v in values[gi]]
            bars = ax.bar(xs, vals, width=0.66, bottom=bottoms, color=_color(gi, style),
                          edgecolor="white", linewidth=style["line_pt"] * 0.5,
                          label=name, zorder=3)
            errs = errors[gi]
            for ci, bar in enumerate(bars):
                if errs[ci]:
                    ax.errorbar(bar.get_x() + bar.get_width() / 2.0,
                                bottoms[ci] + vals[ci], yerr=errs[ci], fmt="none",
                                ecolor="#333333", elinewidth=style["line_pt"] * 0.9,
                                capsize=style["font_pt"] * 0.32, zorder=4)
                if panel.get("value_labels") and vals[ci]:
                    total = bottoms[ci] + vals[ci]
                    ax.annotate("%g" % round(vals[ci], 4), (bar.get_x() + bar.get_width() / 2.0,
                                                            total - vals[ci] / 2.0),
                                ha="center", va="center", fontsize=style["font_pt"] * 0.78,
                                color="white", zorder=5)
            bottoms = [b + v for b, v in zip(bottoms, vals)]
            handles.append(bars[0])
    else:
        if ng == 1:
            width, offsets = 0.66, [0.0]
        else:
            width = min(0.82 / ng, 0.34)
            span = width * ng
            offsets = [-span / 2.0 + width * (gi + 0.5) for gi in range(ng)]
        for gi, name in enumerate(groups):
            vals = [v if v is not None else 0.0 for v in values[gi]]
            px = [x + offsets[gi] for x in xs]
            bars = ax.bar(px, vals, width=width * 0.94, color=_color(gi, style),
                          edgecolor="none", label=name, zorder=3)
            errs = errors[gi]
            for ci, bar in enumerate(bars):
                if errs[ci]:
                    ax.errorbar(bar.get_x() + bar.get_width() / 2.0, vals[ci],
                                yerr=errs[ci], fmt="none", ecolor="#333333",
                                elinewidth=style["line_pt"] * 0.9,
                                capsize=style["font_pt"] * 0.32, zorder=4)
                if panel.get("value_labels") and vals[ci]:
                    ax.annotate("%g" % round(vals[ci], 4),
                                (bar.get_x() + bar.get_width() / 2.0,
                                 vals[ci] + (errs[ci] or 0)),
                                ha="center", va="bottom",
                                fontsize=style["font_pt"] * 0.78,
                                xytext=(0, 1.5), textcoords="offset points", zorder=5)
            handles.append(bars[0])
    return handles


def _draw_lines(ax, panel, style):
    cats, groups = panel["categories"], panel["groups"]
    xs = [float(c) for c in cats] if (panel.get("numeric_x") and cats) else list(range(len(cats)))
    handles = []
    for gi, name in enumerate(groups):
        vals = [v for v in panel["values"][gi]]
        errs = panel["errors"][gi]
        pairs = [(x, v, e) for x, v, e in zip(xs, vals, errs) if v is not None]
        if not pairs:
            continue
        px, py = [p[0] for p in pairs], [p[1] for p in pairs]
        line, = ax.plot(px, py, color=_color(gi, style), linewidth=style["line_pt"] * 1.9,
                        marker="o", markersize=style["font_pt"] * 0.52,
                        markeredgecolor="white", markeredgewidth=style["line_pt"] * 0.6,
                        label=name, zorder=4)
        for x, value, err in pairs:
            if err:
                ax.errorbar(x, value, yerr=err, fmt="none", ecolor=_color(gi, style),
                            elinewidth=style["line_pt"] * 0.85,
                            capsize=style["font_pt"] * 0.3, alpha=0.85, zorder=3)
            if panel.get("value_labels"):
                ax.annotate("%g" % round(value, 4), (x, value), xytext=(0, 4),
                            textcoords="offset points", ha="center", va="bottom",
                            fontsize=style["font_pt"] * 0.76, color="#333333")
        handles.append(line)
    return handles


def _draw_scatter(ax, panel, style):
    handles = []
    for gi, name in enumerate(panel["groups"]):
        pts = [m for m in panel["marks"] if m["series"] == name]
        if not pts:
            continue
        px = [p["x"] for p in pts]
        py = [p["value"] for p in pts]
        sc = ax.scatter(px, py, s=(style["font_pt"] * 0.62) ** 2, color=_color(gi, style),
                        edgecolors="white", linewidths=style["line_pt"] * 0.5,
                        label=name, zorder=4)
        for p in pts:
            if p.get("error"):
                ax.errorbar(p["x"], p["value"], yerr=p["error"], fmt="none",
                            ecolor=_color(gi, style), elinewidth=style["line_pt"] * 0.8,
                            capsize=style["font_pt"] * 0.28, alpha=0.8, zorder=3)
        handles.append(sc)
    return handles


def _draw_box(ax, panel, style):
    stats = []
    positions = []
    cats, groups = panel["categories"], panel["groups"]
    ng = len(groups)
    width = 0.62 if ng == 1 else min(0.76 / ng, 0.34)
    handles = []
    for gi, name in enumerate(groups):
        for ci, cat in enumerate(cats):
            match = [b for b in panel["boxes"] if b["category"] == cat and b["series"] == name]
            if not match:
                continue
            box = match[0]
            pos = ci + ((gi - (ng - 1) / 2.0) * width if ng > 1 else 0.0)
            positions.append(pos)
            stats.append({"med": box["median"], "q1": box["q1"], "q3": box["q3"],
                          "whislo": box["whisker_low"], "whishi": box["whisker_high"],
                          "fliers": box["outliers"], "label": ""})
    if not stats:
        return handles
    artists = ax.bxp(stats, positions=positions, widths=width * 0.9, showfliers=True,
                     patch_artist=True, manage_ticks=False,
                     boxprops={"linewidth": style["line_pt"] * 1.4},
                     medianprops={"linewidth": style["line_pt"] * 1.6, "color": "#222222"},
                     whiskerprops={"linewidth": style["line_pt"] * 1.2},
                     capprops={"linewidth": style["line_pt"] * 1.2},
                     flierprops={"markersize": style["font_pt"] * 0.35,
                                 "markerfacecolor": "none",
                                 "markeredgecolor": "#555555"})
    for gi in range(ng):
        for patch in artists["boxes"][gi::max(1, ng)]:
            patch.set_facecolor(_color(gi, style))
            patch.set_alpha(0.85)
    for gi, name in enumerate(groups):
        handles.append(ax.bar([0], [0], color=_color(gi, style), label=name))
    return handles


def _vector_colorbar(fig, rect, matrix_flat, cmap_name, style, label):
    """A colour bar drawn as vector quads.

    matplotlib's default colour bar for a continuous map is an embedded raster
    strip, which would put an <image> back into the SVG and break editability.
    """
    import numpy as np
    cax = fig.add_axes(rect)
    vmin = min(matrix_flat) if matrix_flat else 0.0
    vmax = max(matrix_flat) if matrix_flat else 1.0
    if vmin == vmax:
        vmax = vmin + 1.0
    grad = np.linspace(0, 1, 128).reshape(-1, 1)
    cax.pcolormesh([0, 1], np.linspace(0, 1, 129), grad,
                   cmap=cmap_name, vmin=0, vmax=1, shading="flat")
    cax.set_xlim(0, 1)
    cax.set_ylim(0, 1)
    cax.set_xticks([])
    ticks, _rng = _nice(vmin, vmax)
    keep = [t for t in ticks if vmin - 1e-9 <= t <= vmax + 1e-9]
    cax.set_yticks([(t - vmin) / (vmax - vmin) for t in keep])
    cax.set_yticklabels([("%g" % t) for t in keep])
    cax.yaxis.set_ticks_position("right")
    cax.yaxis.set_label_position("right")
    cax.tick_params(labelsize=style["font_pt"] * 0.82,
                    width=style["line_pt"] * 0.8, length=style["tick_len_pt"] * 0.7)
    if label:
        cax.set_ylabel(label, fontsize=style["font_pt"] * 0.88,
                       labelpad=style["font_pt"] * 0.25)
    for spine in cax.spines.values():
        spine.set_linewidth(style["line_pt"] * 0.8)
    return cax


def _nice(vmin, vmax):
    from . import layout
    return layout.nice_ticks(vmin, vmax, 4)


def _draw_heatmap(ax, panel, style):
    """Vector cells, not an embedded bitmap: imshow would put an <image> in the
    SVG and the heat map would stop being editable."""
    import numpy as np
    matrix = panel["matrix"]
    flat = [v for row in matrix for v in row if v is not None]
    vmin = min(flat) if flat else 0.0
    vmax = max(flat) if flat else 1.0
    cmap = "RdBu_r" if vmin < 0 else "viridis"
    if vmin == vmax:
        vmax = vmin + 1
    grid = np.array([[v if v is not None else np.nan for v in row] for row in matrix],
                    dtype=float)
    mesh = ax.pcolormesh(grid, cmap=cmap, vmin=vmin, vmax=vmax,
                         edgecolors="white", linewidth=style["line_pt"] * 0.5)
    ax.set_xlim(0, grid.shape[1])
    ax.set_ylim(grid.shape[0], 0)
    return [mesh]


def _x_position(panel, token, style):
    """Resolve 'WT' or 'drug:WT' to the x coordinate a bracket should span."""
    cats, groups = panel["categories"], panel["groups"]
    token = str(token)
    group_name, cat = None, token
    if ":" in token:
        head, tail = token.split(":", 1)
        if head in groups:
            group_name, cat = head, tail
    if cat not in cats:
        for c in cats:
            if str(c).lower() == cat.lower():
                cat = c
                break
    if cat not in cats:
        return None
    ci = list(cats).index(cat)
    xs = [float(c) for c in cats] if (panel.get("numeric_x") and cats) else list(range(len(cats)))
    base = xs[ci]
    if group_name is None or len(groups) == 1:
        return base
    ng = len(groups)
    width = min(0.82 / ng, 0.34)
    span = width * ng
    gi = list(groups).index(group_name)
    return base + (-span / 2.0 + width * (gi + 0.5))


def _draw_annotations(ax, panel, style, top_value):
    lo = _LAID[panel["id"]]["ylim"][0]
    hi = _LAID[panel["id"]]["ylim"][1]
    span = hi - lo if hi > lo else 1.0
    drawn = 0
    for ann in panel.get("annotations") or []:
        if ann["type"] in ("significance", "sig", "bracket"):
            level = 0
            for pair in ann["pairs"]:
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    continue
                x1 = _x_position(panel, pair[0], style)
                x2 = _x_position(panel, pair[1], style)
                if x1 is None or x2 is None:
                    continue
                base = ann.get("y")
                if base is None:
                    base = top_value + span * (0.06 + 0.07 * level)
                else:
                    base = float(base) + span * 0.05 * level
                h = span * 0.022
                ax.plot([x1, x1, x2, x2], [base - h, base, base, base - h],
                        color="#222222", linewidth=style["line_pt"] * 1.1,
                        clip_on=False, zorder=6)
                if ann.get("text"):
                    ax.annotate(ann["text"], ((x1 + x2) / 2.0, base),
                                xytext=(0, style["font_pt"] * 0.18),
                                textcoords="offset points", ha="center", va="bottom",
                                fontsize=style["font_pt"] * 0.95, zorder=7)
                level += 1
                drawn += 1
        elif ann.get("text"):
            x = ann.get("x")
            y = ann.get("y")
            if x is None:
                x = _LAID[panel["id"]]["xlim"][0] + span * 0.02
            if y is None:
                y = hi - span * 0.04
            ax.annotate(ann["text"], (x, y), ha="left", va="top",
                        fontsize=style["font_pt"] * 0.85, color="#333333", zorder=6)
            drawn += 1
    return drawn


def _top_value(panel):
    if panel["kind"] == "heatmap":
        flat = [v for row in panel["matrix"] for v in row if v is not None]
        return max(flat) if flat else 0.0
    if panel["kind"] == "scatter":
        return max(panel["ys"] or [0])
    if panel["kind"] == "box":
        return max([b["whisker_high"] for b in panel["boxes"]] or [0])
    best = 0.0
    for gi, row in enumerate(panel["values"]):
        for ci, value in enumerate(row):
            if value is None:
                continue
            err = panel["errors"][gi][ci] if gi < len(panel["errors"]) else None
            if panel["kind"] == "stacked_bar":
                continue
            best = max(best, value + (err or 0))
    if panel["kind"] == "stacked_bar":
        for ci in range(len(panel["categories"])):
            total = sum((panel["values"][gi][ci] or 0) for gi in range(len(panel["values"])))
            best = max(best, total)
    return best


def _legend(ax, panel, style, handles):
    if not panel.get("legend") or not handles:
        return None
    loc = style.get("legend_loc", "auto")
    kwargs = {"frameon": False, "handlelength": 1.1, "handletextpad": 0.5,
              "borderaxespad": 0.2, "labelspacing": 0.35}
    if loc == "outside":
        legend = ax.legend(handles=handles, labels=panel["groups"], loc="upper left",
                           bbox_to_anchor=(1.02, 1.0), **kwargs)
    else:
        legend = ax.legend(handles=handles, labels=panel["groups"], loc="best", **kwargs)
    if legend is not None:
        legend.set_zorder(9)
        if panel.get("legend_title"):
            legend.set_title(panel["legend_title"],
                             prop={"size": style["font_pt"] * 0.9})
    return legend


def emit(plan, built, spec, style, outdir, formats, font, axes_cache=None):
    """Render and export. Returns a report dict; raises only on a matplotlib failure."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    axes_cache = axes_cache or {}
    _setup_rc(plt, style, font)
    width_pt, height_pt = plan["canvas_pt"]
    fig = plt.figure(figsize=(width_pt / 72.0, height_pt / 72.0))
    by_id = {p["id"]: p for p in built["panels"]}
    warnings = []
    counts = {}
    annotation_count = 0
    texts = []

    for box in plan["boxes"]:
        panel = by_id.get(box["id"])
        if panel is None:
            continue
        x0, y0, w, h = box["box"]
        plot_w = w
        if panel["kind"] == "heatmap" and w > 70:
            plot_w = w - 26.0
        rect = [x0 / width_pt, y0 / height_pt, plot_w / width_pt, h / height_pt]
        ax = fig.add_axes(rect, label=panel["id"])
        ax.set_gid("panel-%s" % panel["id"])
        _LAID[panel["id"]] = axes_cache[panel["id"]]
        _apply_axes(ax, panel, style, plot_w)
        handles = []
        kind = panel["kind"]
        if kind in ("bar", "grouped_bar"):
            handles = _draw_bars(ax, panel, style)
            counts[panel["id"]] = len(panel["marks"])
        elif kind == "stacked_bar":
            handles = _draw_bars(ax, panel, style, stacked=True)
            counts[panel["id"]] = len(panel["marks"])
        elif kind == "line":
            handles = _draw_lines(ax, panel, style)
            counts[panel["id"]] = len(panel["marks"])
        elif kind == "scatter":
            handles = _draw_scatter(ax, panel, style)
            counts[panel["id"]] = len(panel["marks"])
        elif kind == "box":
            handles = _draw_box(ax, panel, style)
            counts[panel["id"]] = len(panel["boxes"])
        elif kind == "heatmap":
            handles = _draw_heatmap(ax, panel, style)
            counts[panel["id"]] = len(panel["marks"])
            if plot_w < w:
                _vector_colorbar(fig,
                                 [(x0 + plot_w + 4.0) / width_pt,
                                  (y0 + h * 0.12) / height_pt,
                                  7.0 / width_pt, h * 0.76 / height_pt],
                                 [v for row in panel["matrix"] for v in row
                                  if v is not None],
                                 "RdBu_r" if min([v for row in panel["matrix"]
                                                  for v in row if v is not None] or [0]) < 0
                                 else "viridis",
                                 style, panel.get("unit") or panel.get("ylabel") or "")
        for slot_index, artist in enumerate(handles):
            try:
                # Unique ids: duplicate SVG ids break layer pickers and are invalid XML.
                artist.set_gid("marks-%s-%d" % (panel["id"], slot_index))
            except Exception:
                pass
        annotation_count += _draw_annotations(ax, panel, style, _top_value(panel))
        _legend(ax, panel, style, handles)
        if panel.get("title"):
            fig.text((x0 + w / 2.0) / width_pt, (y0 + h) / height_pt + 0.004,
                     panel["title"], ha="center", va="bottom",
                     fontsize=style["font_pt"] * 0.95)
        # Panel letter sits just outside the axes, the way a journal figure does it.
        # Above the axes, not inside: an in-axes letter lands on the top tick label
        # of almost every chart that fills its range.
        tag = fig.text(x0 / width_pt,
                       (y0 + h + style["font_pt"] * 1.5) / height_pt, panel["tag"],
                       ha="left", va="bottom", fontsize=style["font_pt"] * 1.2,
                       fontweight="bold")
        tag.set_gid("tag-%s" % panel["id"])
        ax.xaxis.label.set_gid("label-%s-x" % panel["id"])
        ax.yaxis.label.set_gid("label-%s-y" % panel["id"])

    if spec.get("figure", {}).get("caption"):
        pass

    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    measured = _measure(fig, renderer, width_pt, height_pt)
    out = {}
    for fmt in formats:
        path = os.path.join(outdir, "figure." + fmt)
        try:
            if fmt == "tiff":
                _save_tiff(fig, path, style["dpi"])
            else:
                fig.savefig(path, dpi=style["dpi"], format=fmt,
                            facecolor=style.get("background", "white"),
                            edgecolor="none", transparent=False)
            out[fmt] = path
        except Exception as exc:
            warnings.append("export %s failed: %s: %s" % (fmt, type(exc).__name__, exc))
    plt.close(fig)
    return {"renderer": "matplotlib", "canvas_pt": [width_pt, height_pt],
            "dpi": style["dpi"], "formats": out, "font": font,
            "measured": measured, "counts": counts,
            "annotations_drawn": annotation_count, "warnings": warnings}


def _save_tiff(fig, path, dpi):
    import io
    from PIL import Image
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=dpi, facecolor="white")
    buffer.seek(0)
    with Image.open(buffer) as image:
        image.convert("RGB").save(path, format="TIFF", compression="tiff_lzw",
                                  dpi=(dpi, dpi))


def _measure(fig, renderer, width_pt, height_pt):
    """Measure every text artist after painting; overflow is a real defect."""
    problems = []
    canvas_h = fig.bbox.height
    canvas_w = fig.bbox.width
    seen = []
    for artist in fig.findobj(match=lambda a: hasattr(a, "get_text")):
        text = ""
        try:
            text = artist.get_text()
        except Exception:
            continue
        if not text or not str(text).strip():
            continue
        try:
            bbox = artist.get_window_extent(renderer)
        except Exception:
            continue
        # set_xticklabels leaves the replaced Text objects attached but detached
        # from the layout; they report a 1x1 box at the origin and would flag a
        # collision with everything.
        if bbox.width <= 1.5 and bbox.height <= 1.5:
            continue
        left = bbox.x0
        right = bbox.x0 + bbox.width
        bottom = canvas_h - (bbox.y0 + bbox.height)
        top = canvas_h - bbox.y0
        over = max(0.0, -left, right - canvas_w, -bottom, top - canvas_h)
        if over > 0.5:
            problems.append({"text": str(text)[:60], "overflow_pt": round(over, 2),
                             "bbox": [round(left, 1), round(canvas_h - top, 1),
                                      round(bbox.width, 1), round(bbox.height, 1)]})
        try:
            rotation = abs(float(artist.get_rotation()))
        except Exception:
            rotation = 0.0
        entry = {"text": str(text)[:60], "bbox": [round(left, 1),
                                                   round(canvas_h - top, 1),
                                                   round(bbox.width, 1),
                                                   round(bbox.height, 1)]}
        entry["rotated"] = rotation > 1.0
        if all(not (entry["text"] == other["text"] and entry["bbox"] == other["bbox"])
               for other in seen):
            seen.append(entry)
    overlaps = []
    # Rotated tick labels have axis-aligned boxes that always overlap their
    # neighbour's; their real footprint is checked by the canvas-fit test.
    flat = [item for item in seen if not item.get("rotated")]
    for i in range(len(flat)):
        for j in range(i + 1, len(flat)):
            a, b = flat[i]["bbox"], flat[j]["bbox"]
            if (a[0] < b[0] + b[2] - 0.5 and b[0] < a[0] + a[2] - 0.5
                    and a[1] < b[1] + b[3] - 0.5 and b[1] < a[1] + a[3] - 0.5):
                overlaps.append({"a": flat[i]["text"], "b": flat[j]["text"]})
    return {"overflow": problems, "overlaps": overlaps[:20], "texts": len(seen),
            "items": seen}


def set_axes_cache(cache):
    global _LAID
    _LAID = cache
