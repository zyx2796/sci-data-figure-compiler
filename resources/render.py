"""Compile a chart spec against a data table and write the figure + checks.

Exit codes: 0 = every blocking check passed, 2 = something blocking failed
(fix the spec and rerun), 3 = nothing could be drawn at all.
"""

import argparse
import json
import os
import sys
import traceback

import figlib
from figlib import layout, model, spec as spec_mod, tabular, validate


def _read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except Exception:
        return default


def _write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)


def _resolve_data(spec, args, materials):
    """Find the table the spec names, tolerating just-a-filename declarations."""
    declared = (spec.get("data") or {}).get("file") or ""
    candidates = []
    if declared:
        candidates.append(declared)
        if not os.path.isabs(declared):
            candidates.append(os.path.join(args.input or "", declared))
            candidates.append(os.path.join(args.work or "", declared))
            candidates.append(os.path.join(os.path.dirname(args.spec), declared))
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    if declared:
        # The spec named a file. Substituting a different table would put numbers
        # in the figure that the author never asked for.
        return None
    # Only when nothing was declared may we look for the biggest table on disk.
    for item in (materials or {}).get("tables") or []:
        path = item.get("path")
        if path and os.path.isfile(path):
            return path
    found = tabular.find_tables(args.input) if args.input else []
    return found[0] if found else None


def _mark_map(built):
    rows = []
    for panel in built["panels"]:
        source = panel.get("_table")
        source_name = os.path.basename(source.path) if getattr(source, "path", None) else None
        for mark in panel["marks"]:
            rows.append({
                "panel": mark["panel"],
                "kind": panel["kind"],
                "series": mark.get("series"),
                "category": mark.get("category"),
                "value": mark.get("value"),
                "error": mark.get("error"),
                "error_kind": mark.get("error_kind"),
                "n": mark.get("n"),
                "data_rows": mark.get("rows"),
                "y_column": mark.get("y_column"),
                "unit": mark.get("unit"),
                "data_file": source_name,
                "cells": mark.get("cells"),
            })
    return rows


def _write_mark_csv(path, rows):
    import csv
    fields = ["panel", "kind", "series", "category", "value", "error", "error_kind",
              "n", "data_rows", "y_column", "unit", "data_file", "cells"]
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            out = dict(row)
            out["data_rows"] = " ".join(str(r) for r in row.get("data_rows") or [])
            out["cells"] = json.dumps(row.get("cells") or {}, ensure_ascii=False)
            writer.writerow(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render a data figure from a spec")
    parser.add_argument("--spec", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--work", default="work")
    parser.add_argument("--materials", default="")
    parser.add_argument("--input", default="")
    parser.add_argument("--data", default="", help="override the data file path")
    parser.add_argument("--formats", default="", help="comma separated overrides")
    args = parser.parse_args(argv)

    os.makedirs(args.out, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)
    materials = _read_json(args.materials, {}) if args.materials else {}

    raw = _read_json(args.spec)
    spec, style, notes = spec_mod.normalise(raw if isinstance(raw, dict) else {}, [])
    if args.formats:
        requested = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
        style["formats"] = [f for f in requested if f in spec_mod.FORMATS] or style["formats"]
    spec["style"] = style
    _write_json(os.path.join(args.work, "spec.normalized.json"),
                {"spec": spec, "style": style, "notes": notes})

    data_path = args.data or _resolve_data(spec, args, materials)
    if not data_path:
        notes.append("no data table could be located; nothing to draw")
        payload = {"status": "no_data", "renderer": None, "notes": notes,
                   "formats": {}, "measured": {"overflow": [], "overlaps": []},
                   "counts": {}, "canvas_pt": [0.0, 0.0]}
        _write_json(os.path.join(args.work, "emit_report.json"), payload)
        _write_json(os.path.join(args.work, "checks.json"),
                    {"checks": [], "summary": {"total": 0, "passed": 0, "ok": False,
                                               "blocking_failures": [
                                                   {"id": "data_read", "detail":
                                                    "找不到数据表"}],
                                               "advisories": []}})
        print(json.dumps({"status": "no_data", "exit": 3}, ensure_ascii=False))
        return 3

    table = tabular.read_table(data_path, notes)
    built = model.build(spec, table)
    if not built["panels"]:
        reasons, dedup = [], set()
        for item in list(notes) + list(built["warnings"]):
            if str(item) not in dedup:
                dedup.add(str(item))
                reasons.append(item)
        reasons = reasons or ["没有可绘制的面板"]
        _write_json(os.path.join(args.work, "emit_report.json"),
                    {"renderer": None, "formats": {}, "canvas_pt": [0.0, 0.0],
                     "measured": {"overflow": [], "overlaps": []}, "counts": {},
                     "spec_notes": notes, "model_warnings": built["warnings"],
                     "plan_warnings": [], "marks_total": 0, "rows_total": table.n_rows,
                     "data_path": data_path, "panels": [],
                     "renderer_name": None})
        _write_json(os.path.join(args.work, "checks.json"), {
            "checks": [{"id": "data_read", "group": "semantic", "blocking": True,
                        "ok": table.n_rows > 0,
                        "detail": "%d 行 × %d 列" % (table.n_rows, len(table.columns)),
                        "expectation": "源数据表可读"},
                       {"id": "panels_drawn", "group": "semantic", "blocking": True,
                        "ok": False, "detail": "; ".join(str(r) for r in reasons[:4]),
                        "expectation": "至少要有一个面板能由图元构成"}],
            "summary": {"total": 2, "passed": 1, "ok": False,
                        "blocking_failures": [{"id": "panels_drawn",
                                               "detail": "; ".join(str(r) for r in reasons[:4])}],
                        "advisories": []}})
        print(json.dumps({"status": "unable", "renderer": None,
                          "reasons": [str(r) for r in reasons[:4]], "exit": 3},
                         ensure_ascii=False))
        return 3
    plan = layout.plan(spec, built, style)
    axes_cache = {p["id"]: layout.axes_for(p) for p in built["panels"]}
    top_cache = {p["id"]: _top(p) for p in built["panels"]}

    emit_report = None
    renderer = None
    try:
        from figlib import mplout
        emit_report = mplout.emit(plan, built, spec, style, args.out, style["formats"],
                                  _font_for(built, spec), axes_cache)
        renderer = "matplotlib"
    except Exception as exc:
        notes.append("matplotlib render failed: %s: %s" % (type(exc).__name__, exc))
        try:
            from figlib import svgout
            emit_report = svgout.emit(plan, built, spec, style, args.out, style["formats"],
                                      axes_cache)
            renderer = "svg-fallback"
        except Exception as exc2:
            notes.append("fallback renderer failed: %s: %s" % (type(exc2).__name__, exc2))
            emit_report = {"renderer": None, "formats": {}, "canvas_pt": plan["canvas_pt"],
                           "measured": {"overflow": [], "overlaps": []}, "counts": {},
                           "warnings": ["no renderer available"]}

    extra = {"axes": axes_cache, "top": top_cache}
    report = validate.run(spec, table, built, plan, emit_report, style, args.out, extra)

    mark_rows = _mark_map(built)
    _write_json(os.path.join(args.work, "mark_map.json"), mark_rows)
    _write_mark_csv(os.path.join(args.work, "mark_map.csv"), mark_rows)
    _write_json(os.path.join(args.work, "checks.json"), report)

    emit_report = dict(emit_report)
    emit_report["renderer_name"] = renderer
    emit_report["data_path"] = data_path
    emit_report["spec_notes"] = notes
    emit_report["model_warnings"] = built["warnings"]
    emit_report["plan_warnings"] = plan.get("warnings") or []
    emit_report["rows_total"] = table.n_rows
    emit_report["marks_total"] = built["marks_total"]
    emit_report["panels"] = [{"id": p["panel"], "tag": p["tag"], "kind": p["kind"],
                              "marks": len(p["marks"]),
                              "x": p["meta"].get("x"), "y": p["meta"].get("y"),
                              "group": p["meta"].get("group"),
                              "error": p["meta"].get("error"),
                              "ylabel": p["ylabel"], "xlabel": p["xlabel"],
                              "groups": p["groups"], "categories":
                              [str(c) for c in p["categories"]]}
                             for p in built["panels"]]
    _write_json(os.path.join(args.work, "emit_report.json"), emit_report)

    summary = report["summary"]
    print(json.dumps({"status": "ok" if summary["ok"] else "blocking",
                      "renderer": renderer,
                      "checks": summary["total"], "passed": summary["passed"],
                      "blocking": [c["id"] for c in summary["blocking_failures"]],
                      "exit": 0 if summary["ok"] else 2}, ensure_ascii=False))
    if not built["panels"]:
        return 3
    return 0 if summary["ok"] else 2


def _top(panel):
    if panel["kind"] == "heatmap":
        flat = [v for row in panel["matrix"] for v in row if v is not None]
        return max(flat) if flat else 0.0
    return layout.panel_extent(panel)[1]


def _font_for(built, spec):
    from figlib import fonts
    texts = []
    for panel in built["panels"]:
        texts.append(panel.get("ylabel") or "")
        texts.append(panel.get("xlabel") or "")
        texts.append(panel.get("title") or "")
        texts.append(panel.get("tag") or "")
        texts.extend(str(c) for c in panel.get("categories") or [])
        texts.extend(str(g) for g in panel.get("groups") or [])
        for ann in panel.get("annotations") or []:
            texts.append(ann.get("text") or "")
    return fonts.resolve("\n".join(texts))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(3)
