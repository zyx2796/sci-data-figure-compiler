"""Data -> marks, with the provenance of every mark kept intact.

A mark is one drawn glyph: a bar, a point, a box, a heat-map cell. Each one
remembers which rows of the source table produced it, what the raw cells said,
and how its value and dispersion were derived. The renderer draws from this
model and the validator recomputes from the same rows, so "the bar is 102.4"
can always be turned back into "row 2 of tumor_volume.csv, cell says 102.4 ±
8.1".
"""

import math
import os

from . import tabular


def _exists(table, name):
    return bool(name) and name in table.columns


def _resolve(panel, table, warnings):
    """Check the declared columns; a missing column is a loud, specific warning."""
    roles = {}
    for role, key in (("x", "x"), ("y", "y"), ("group", "group"), ("row", "row")):
        name = panel.get(key) or ""
        if name and not _exists(table, name):
            warnings.append("panel %s: %s column %r is not in the table (columns: %s)"
                            % (panel["id"], role, name, ", ".join(table.columns[:8])))
            name = ""
        roles[role] = name
    err = panel.get("error") or "none"
    if err not in ("none", "sd", "sem", "ci95") and not _exists(table, err):
        warnings.append("panel %s: error column %r is not in the table; error bars skipped"
                        % (panel["id"], err))
        err = "none"
    roles["error"] = err
    return roles


def _numeric_x(table, col):
    if not col:
        return False
    values = [table.value(col, i) for i in range(1, table.n_rows + 1)]
    ok = [v[0] for v in values if v[0] is not None]
    return bool(ok) and len(ok) >= max(1, table.n_rows // 2)


def _order(categories, numeric):
    if numeric:
        def key(item):
            try:
                return (0, float(item[0]))
            except (TypeError, ValueError):
                return (1, item[0])
        return sorted(categories, key=key)
    return categories


def _dispersion(values, kind):
    n = len(values)
    if n < 2:
        return None, "n<2"
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    sd = math.sqrt(var)
    if kind == "sd":
        return sd, "sd"
    if kind == "sem":
        return sd / math.sqrt(n), "sem"
    if kind == "ci95":
        # Normal approximation; declared as such in the report so nobody reads a
        # t-based interval into it.
        return 1.96 * sd / math.sqrt(n), "ci95(normal)"
    return None, "none"


def _cell_note(cells, col):
    return str(cells.get(col, "") or "")


def _build_bar_like(panel, table, roles, warnings):
    xcol, ycol, gcol = roles["x"], roles["y"], roles["group"]
    err = roles["error"]
    if not ycol:
        warnings.append("panel %s: no y column declared" % panel["id"])
        return None
    buckets = {}
    order = []
    rows_used = 0
    for i in range(1, table.n_rows + 1):
        raw = table.rows[i - 1]
        cat = str(raw.get(xcol, "")).strip() if xcol else str(i)
        if cat == "":
            cat = "(blank)"
        grp = str(raw.get(gcol, "")).strip() if gcol else ""
        if not grp:
            grp = panel.get("series_name") or "value"
        key = (grp, cat)
        if key not in buckets:
            buckets[key] = {"values": [], "disp": [], "rows": [], "cells": []}
            order.append(key)
        value, disp = table.value(ycol, i)
        if value is None:
            continue
        buckets[key]["values"].append(value)
        if disp is not None:
            buckets[key]["disp"].append(disp)
        buckets[key]["rows"].append(i)
        # Only real columns go into the evidence: "sem" is a keyword, not a field.
        keep = [c for c in (xcol, ycol, gcol) if c]
        if err in table.columns:
            keep.append(err)
        buckets[key]["cells"].append({c: _cell_note(raw, c) for c in keep})
        rows_used += 1
    if not buckets:
        warnings.append("panel %s: no numeric value could be read from %r"
                        % (panel["id"], ycol))
        return None
    groups, categories = [], []
    for grp, cat in order:
        if grp not in groups:
            groups.append(grp)
        if cat not in categories:
            categories.append(cat)
    categories = _order(categories, _numeric_x(table, xcol))
    if panel.get("sort") == "value":
        totals = {c: sum((sum(buckets[(g, c)]["values"]) if (g, c) in buckets else 0)
                         for g in groups) for c in categories}
        categories = sorted(categories, key=lambda c: -totals.get(c, 0.0))

    marks, matrix, errors, ns = [], [], [], []
    for grp in groups:
        vrow, erow, nrow = [], [], []
        for cat in categories:
            bucket = buckets.get((grp, cat))
            if not bucket or not bucket["values"]:
                vrow.append(None)
                erow.append(None)
                nrow.append(0)
                continue
            vals = bucket["values"]
            value = sum(vals) / len(vals)
            n = len(vals)
            e_val, e_kind = None, "none"
            if err in ("sd", "sem", "ci95"):
                e_val, e_kind = _dispersion(vals, err)
            elif err in table.columns:
                col_errs = [table.value(err, r)[0] for r in bucket["rows"]]
                col_errs = [e for e in col_errs if e is not None]
                if col_errs:
                    e_val = sum(col_errs) / len(col_errs)
                    e_kind = "column:" + err
            if e_val is None and bucket["disp"]:
                e_val = sum(bucket["disp"]) / len(bucket["disp"])
                e_kind = "cell:pm"
            vrow.append(value)
            erow.append(e_val)
            nrow.append(n)
            marks.append({
                "panel": panel["id"], "series": grp, "category": cat,
                "value": value, "error": e_val, "error_kind": e_kind, "n": n,
                "rows": list(bucket["rows"]), "cells": bucket["cells"],
                "y_column": ycol, "x_column": xcol, "group_column": gcol,
                "unit": table.units.get(ycol, ""),
            })
        matrix.append(vrow)
        errors.append(erow)
        ns.append(nrow)

    unit = panel.get("unit") or table.units.get(ycol, "")
    ylabel = panel.get("ylabel") or _default_label(table, ycol, panel.get("unit"))
    xlabel = panel.get("xlabel") or _maybe_unit_label(table, xcol)
    return {
        "panel": panel["id"], "tag": panel["tag"], "kind": panel["kind"],
        "categories": categories, "groups": groups,
        "values": matrix, "errors": errors, "ns": ns,
        "marks": marks, "unit": unit, "ylabel": ylabel, "xlabel": xlabel,
        "rows_used": rows_used, "numeric_x": _numeric_x(table, xcol),
        "legend": panel["legend"] and len(groups) > 1,
        "meta": {"x": xcol, "y": ycol, "group": gcol, "error": err},
    }


def _build_scatter(panel, table, roles, warnings):
    xcol, ycol, gcol = roles["x"], roles["y"], roles["group"]
    if not ycol:
        warnings.append("panel %s: no y column declared" % panel["id"])
        return None
    marks, groups, xs, ys = [], [], [], []
    for i in range(1, table.n_rows + 1):
        y_val, y_disp = table.value(ycol, i)
        if y_val is None:
            continue
        x_val = None
        if xcol:
            x_val = table.value(xcol, i)[0]
        x_pos = x_val if x_val is not None else float(i)
        grp = str(table.rows[i - 1].get(gcol, "")).strip() if gcol else "value"
        if not grp:
            grp = "value"
        if grp not in groups:
            groups.append(grp)
        marks.append({"panel": panel["id"], "series": grp, "category": str(x_pos),
                      "value": y_val, "error": y_disp, "error_kind": "cell:pm"
                      if y_disp is not None else "none", "n": 1, "rows": [i],
                      "cells": [{c: _cell_note(table.rows[i - 1], c)
                                 for c in (xcol, ycol, gcol) if c}],
                      "x": x_pos, "y_column": ycol, "x_column": xcol,
                      "unit": table.units.get(ycol, "")})
        xs.append(x_pos)
        ys.append(y_val)
    if not marks:
        warnings.append("panel %s: no point could be read from %r" % (panel["id"], ycol))
        return None
    unit = panel.get("unit") or table.units.get(ycol, "")
    return {
        "panel": panel["id"], "tag": panel["tag"], "kind": "scatter",
        "categories": [], "groups": groups, "marks": marks,
        "xs": xs, "ys": ys, "unit": unit,
        "ylabel": panel.get("ylabel") or _default_label(table, ycol, panel.get("unit")),
        "xlabel": panel.get("xlabel") or _maybe_unit_label(table, xcol),
        "rows_used": len(marks), "legend": panel["legend"] and len(groups) > 1,
        "meta": {"x": xcol, "y": ycol, "group": gcol, "error": "cell only"},
        "numeric_x": True,
    }


def _quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] * (hi - pos) + sorted_vals[hi] * (pos - lo)


def _build_box(panel, table, roles, warnings):
    xcol, ycol, gcol = roles["x"], roles["y"], roles["group"]
    if not ycol:
        warnings.append("panel %s: no y column declared" % panel["id"])
        return None
    buckets, order = {}, []
    for i in range(1, table.n_rows + 1):
        value = table.value(ycol, i)[0]
        if value is None:
            continue
        cat = str(table.rows[i - 1].get(xcol, "")).strip() if xcol else "all"
        grp = str(table.rows[i - 1].get(gcol, "")).strip() if gcol else ""
        key = (grp, cat)
        if key not in buckets:
            buckets[key] = {"values": [], "rows": []}
            order.append(key)
        buckets[key]["values"].append(value)
        buckets[key]["rows"].append(i)
    if not buckets:
        warnings.append("panel %s: no numeric value could be read from %r"
                        % (panel["id"], ycol))
        return None
    groups, categories = [], []
    for grp, cat in order:
        if grp and grp not in groups:
            groups.append(grp)
        if cat not in categories:
            categories.append(cat)
    if not groups:
        groups = ["value"]
    marks, boxes = [], []
    for grp, cat in order:
        vals = sorted(buckets[(grp, cat)]["values"])
        q1, med, q3 = _quantile(vals, 0.25), _quantile(vals, 0.5), _quantile(vals, 0.75)
        iqr = (q3 - q1) if (q1 is not None and q3 is not None) else 0.0
        low_fence, high_fence = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        inside = [v for v in vals if low_fence <= v <= high_fence]
        boxes.append({"series": grp or "value", "category": cat,
                      "q1": q1, "median": med, "q3": q3,
                      "whisker_low": min(inside) if inside else min(vals),
                      "whisker_high": max(inside) if inside else max(vals),
                      "outliers": [v for v in vals if v < low_fence or v > high_fence],
                      "n": len(vals)})
        marks.append({"panel": panel["id"], "series": grp or "value", "category": cat,
                      "value": med, "error": q3 - q1 if q1 is not None else None,
                      "error_kind": "iqr", "n": len(vals),
                      "rows": list(buckets[(grp, cat)]["rows"]),
                      "cells": [{ycol: _cell_note(table.rows[r - 1], ycol)}
                                for r in buckets[(grp, cat)]["rows"]],
                      "y_column": ycol, "unit": table.units.get(ycol, "")})
    unit = panel.get("unit") or table.units.get(ycol, "")
    return {
        "panel": panel["id"], "tag": panel["tag"], "kind": "box",
        "categories": categories, "groups": groups, "boxes": boxes, "marks": marks,
        "unit": unit,
        "ylabel": panel.get("ylabel") or _default_label(table, ycol, panel.get("unit")),
        "xlabel": panel.get("xlabel") or (xcol or ""),
        "rows_used": sum(b["n"] for b in boxes),
        "legend": panel["legend"] and len(groups) > 1,
        "meta": {"x": xcol, "y": ycol, "group": gcol, "error": "iqr"},
        "numeric_x": False,
    }


def _build_heatmap(panel, table, roles, warnings):
    rowcol, ycol = roles["row"] or roles["x"], roles["y"]
    if ycol and rowcol:
        row_labels, col_labels = [], []
        cells = {}
        for i in range(1, table.n_rows + 1):
            raw = table.rows[i - 1]
            rlab = str(raw.get(rowcol, "")).strip()
            clab = str(raw.get(roles["x"], "")).strip() if roles["x"] != rowcol else ""
            value = table.value(ycol, i)[0]
            if value is None:
                continue
            if rlab not in row_labels:
                row_labels.append(rlab)
            if clab not in col_labels:
                col_labels.append(clab)
            cells[(rlab, clab)] = (value, i, raw)
        marks = []
        matrix = []
        for rlab in row_labels:
            row = []
            for clab in col_labels:
                item = cells.get((rlab, clab))
                row.append(item[0] if item else None)
                if item:
                    marks.append({"panel": panel["id"], "series": clab, "category": rlab,
                                  "value": item[0], "error": None, "error_kind": "none",
                                  "n": 1, "rows": [item[1]],
                                  "cells": [{c: _cell_note(item[2], c)
                                             for c in (rowcol, ycol, roles["x"]) if c}],
                                  "y_column": ycol, "unit": table.units.get(ycol, "")})
            matrix.append(row)
    else:
        # Wide layout: one row per entity, every numeric column a sample.
        num_cols = [c for c in table.numeric_columns() if c != roles["x"]]
        if not num_cols:
            warnings.append("panel %s: heatmap needs numeric columns to plot" % panel["id"])
            return None
        row_labels = [str(table.rows[i - 1].get(roles["x"], i)).strip() or str(i)
                      for i in range(1, table.n_rows + 1)]
        col_labels = list(num_cols)
        matrix, marks = [], []
        for r, rlab in enumerate(row_labels):
            row = []
            for c, clab in enumerate(col_labels):
                value = table.value(clab, r + 1)[0]
                row.append(value)
                if value is not None:
                    marks.append({"panel": panel["id"], "series": clab, "category": rlab,
                                  "value": value, "error": None, "error_kind": "none",
                                  "n": 1, "rows": [r + 1],
                                  "cells": [{clab: _cell_note(table.rows[r], clab)}],
                                  "y_column": clab, "unit": table.units.get(clab, "")})
            matrix.append(row)
    if not marks:
        warnings.append("panel %s: heatmap read zero cells" % panel["id"])
        return None
    return {
        "panel": panel["id"], "tag": panel["tag"], "kind": "heatmap",
        "categories": row_labels, "groups": col_labels,
        "row_labels": row_labels, "col_labels": col_labels, "matrix": matrix,
        "marks": marks, "unit": panel.get("unit") or "",
        "ylabel": panel.get("ylabel") or (rowcol or ""),
        "xlabel": panel.get("xlabel") or "",
        "rows_used": len(marks), "legend": False,
        "meta": {"row": rowcol, "y": ycol, "x": roles["x"]}, "numeric_x": False,
    }


def _default_label(table, col, unit_override=None):
    if not col:
        return ""
    label = table.labels.get(col, col)
    unit = unit_override or table.units.get(col, "")
    return tabular.pretty_label(label, unit)


def _maybe_unit_label(table, col):
    if not col:
        return ""
    label, unit = table.labels.get(col, col), table.units.get(col, "")
    return tabular.pretty_label(label, unit)


BUILDERS = {
    "bar": _build_bar_like, "grouped_bar": _build_bar_like, "stacked_bar": _build_bar_like,
    "line": _build_bar_like, "scatter": _build_scatter, "box": _build_box,
    "heatmap": _build_heatmap,
}


def _panel_table(panel, table, cache, warnings):
    """A panel may draw from its own table (figure panels often do)."""
    declared = panel.get("data") or ""
    if not declared:
        return table
    if declared in cache:
        return cache[declared]
    base = os.path.dirname(os.path.abspath(table.path)) if table.path else "."
    path = declared if os.path.isabs(declared) else os.path.join(base, declared)
    if not os.path.isfile(path):
        warnings.append("panel %s: data file %r not found; using %s"
                        % (panel["id"], declared, os.path.basename(table.path or "?")))
        return table
    other = tabular.read_table(path, [])
    cache[declared] = other
    return other


def build(spec, table):
    """Turn a normalised spec into drawable panels. Never raises."""
    warnings = list(table.notes)
    panels = []
    cache = {}
    used_files = [table.path] if table.path else []
    for panel in spec.get("panels") or []:
        builder = BUILDERS.get(panel["kind"])
        if builder is None:
            warnings.append("panel %s: kind %r has no builder" % (panel["id"], panel["kind"]))
            continue
        panel_table = _panel_table(panel, table, cache, warnings)
        if panel_table.path and panel_table.path not in used_files:
            used_files.append(panel_table.path)
        table_for_panel = panel_table
        roles = _resolve(panel, table_for_panel, warnings)
        try:
            built = builder(panel, table_for_panel, roles, warnings)
        except Exception as exc:                  # one bad panel must not kill the figure
            warnings.append("panel %s failed: %s: %s" % (panel["id"],
                                                         type(exc).__name__, exc))
            built = None
        if built is None:
            continue
        built["id"] = built["panel"]
        built["_table"] = table_for_panel
        built["title"] = panel["title"]
        built["value_labels"] = panel["value_labels"]
        built["logy"] = panel["logy"]
        built["ylim"] = panel["ylim"]
        built["xlim"] = panel["xlim"]
        built["baseline"] = panel["baseline"]
        built["annotations"] = panel["annotations"]
        built["xtick_rotate"] = panel["xtick_rotate"]
        built["legend_title"] = panel["legend_title"]
        built["highlight"] = panel["highlight"]
        built["sort"] = panel["sort"]
        panels.append(built)
    # One legend per distinct series set: repeating an identical legend in every
    # panel is the most common clutter in multi-panel drafts.
    seen = {}
    for panel in panels:
        key = tuple(panel["groups"]) if len(panel["groups"]) > 1 else None
        if key is None:
            continue
        if key in seen and panel.get("legend"):
            panel["legend"] = False
            panel["legend_shared_from"] = seen[key]
            warnings.append("panel %s 与 panel %s 系列相同，图例只在 %s 显示"
                            % (panel["panel"], seen[key], seen[key]))
        elif key not in seen:
            seen[key] = panel["panel"]

    total_marks = sum(len(p["marks"]) for p in panels)
    return {"panels": panels, "warnings": warnings,
            "rows_total": table.n_rows, "marks_total": total_marks,
            "data_path": table.path, "data_files": used_files,
            "data_digest": _digest(table)}


def _digest(table):
    """A cheap content fingerprint: row count + first/last row, enough to spot a swap."""
    if not table.rows:
        return {"rows": 0}
    return {"rows": table.n_rows, "columns": list(table.columns),
            "first_row": [str(v) for v in table.raw_rows[0][:4]],
            "last_row": [str(v) for v in table.raw_rows[-1][:4]]}
