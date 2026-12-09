"""Bind the run to the official output contract and write result.json.

The contract field names are the case author's, not ours -- so the mapping is
keyword based and every unresolved field is listed explicitly instead of being
silently dropped.
"""

import argparse
import csv
import hashlib
import json
import os

import figlib
from figlib import spec as spec_mod

SLOT_KEYWORDS = (
    ("editable_source", ("editable", "source", "svg", "vector", "raw")),
    ("export_pdf", ("pdf",)),
    ("export_png", ("png", "preview", "raster")),
    ("export_eps", ("eps", "postscript")),
    ("export_tiff", ("tiff", "tif")),
    ("mark_map", ("mark", "mapping", "map", "binding", "data_map", "provenance")),
    ("legend_map", ("legend", "color", "colour", "series_map")),
    ("evidence_map", ("evidence", "source_map", "trace", "citation", "reference")),
    ("style_spec", ("style", "theme", "preset", "spec")),
    ("qa_report", ("check", "qa", "valid", "report", "audit")),
    ("figure_data", ("data", "value", "table", "series", "stats")),
    ("change_record", ("change", "diff", "history", "revision")),
    ("caption", ("caption", "legend_text", "note")),
)


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except Exception:
        return default


def sha256(path):
    if not path or not os.path.isfile(path):
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def match_slot(field):
    key = str(field).lower()
    for slot, words in SLOT_KEYWORDS:
        for word in words:
            if word in key:
                return slot
    return None


def build_slots(outdir, work, emit, checks, mark_map, spec, style):
    formats = emit.get("formats") or {}
    slots = {
        "editable_source": formats.get("svg"),
        "export_pdf": formats.get("pdf"),
        "export_png": formats.get("png"),
        "export_eps": formats.get("eps"),
        "export_tiff": formats.get("tiff"),
        "mark_map": os.path.join(work, "mark_map.csv"),
        "legend_map": _legend_map(emit, style),
        "evidence_map": _evidence(mark_map, emit),
        "style_spec": os.path.join(work, "spec.normalized.json"),
        "qa_report": os.path.join(work, "checks.json"),
        "figure_data": _figure_data(emit, mark_map),
        "caption": (spec.get("figure") or {}).get("caption") or "",
        "change_record": None,
    }
    return slots


def _legend_map(emit, style):
    mapping = []
    for panel in emit.get("panels") or []:
        groups = panel.get("groups") or []
        for index, name in enumerate(groups):
            mapping.append({"panel": panel["id"], "series": name,
                            "color": style["palette"][index % len(style["palette"])],
                            "source_column": panel.get("group"),
                            "data_values": _series_values(panel)})
    return mapping


def _series_values(panel):
    return {"y_column": panel.get("y"), "error": panel.get("error")}


def _evidence(mark_map, emit):
    rows = []
    for mark in mark_map:
        rows.append({
            "mark": "%s/%s/%s" % (mark["panel"], mark["series"], mark["category"]),
            "panel": mark["panel"],
            "value": mark["value"],
            "error": mark["error"],
            "error_kind": mark["error_kind"],
            "n": mark["n"],
            "data_file": mark.get("data_file")
            or os.path.basename(emit.get("data_path") or ""),
            "data_rows": mark.get("data_rows"),
            "y_column": mark.get("y_column"),
            "raw_cells": mark.get("cells"),
        })
    return rows


def _figure_data(emit, mark_map):
    return {
        "data_file": emit.get("data_path"),
        "rows_in_source": emit.get("rows_total"),
        "marks_drawn": emit.get("marks_total"),
        "panels": [{"id": p["id"], "tag": p["tag"], "kind": p["kind"],
                    "marks": p["marks"], "categories": p["categories"],
                    "series": p["groups"], "y_column": p["y"],
                    "x_column": p["x"], "group_column": p["group"],
                    "error": p["error"], "ylabel": p["ylabel"]}
                   for p in emit.get("panels") or []],
        "values": [{"panel": m["panel"], "series": m["series"],
                    "category": m["category"], "value": m["value"],
                    "n": m["n"], "rows": m.get("data_rows")} for m in mark_map][:2000],
    }


def _coerce(value):
    if value is None:
        return None
    if isinstance(value, str) and value and os.path.isfile(value):
        return value
    return value


def resolve_contract(contract, slots):
    fields = contract.get("fields") or []
    if isinstance(fields, dict):
        fields = list(fields.keys())
    resolved, unresolved = {}, []
    for field in fields:
        slot = match_slot(field)
        value = slots.get(slot) if slot else None
        value = _coerce(value)
        empty = value is None or value == "" or value == []
        if empty:
            unresolved.append(field)
            resolved[field] = None
        else:
            resolved[field] = value
    return resolved, unresolved


def diff_specs(previous, current):
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return []
    changes = []

    def walk(old, new, path):
        if isinstance(old, dict) and isinstance(new, dict):
            for key in sorted(set(old) | set(new)):
                walk(old.get(key), new.get(key), path + [str(key)])
        elif isinstance(old, list) and isinstance(new, list):
            if len(old) != len(new):
                changes.append({"path": ".".join(path), "from": "%d items" % len(old),
                                "to": "%d items" % len(new)})
            else:
                for index, (a, b) in enumerate(zip(old, new)):
                    walk(a, b, path + ["%d" % index])
        elif old != new:
            changes.append({"path": ".".join(path), "from": old, "to": new})

    walk(previous, current, [])
    return changes


def write_report(path, result):
    lines = ["# %s" % (result.get("figure_id") or "figure"), ""]
    lines.append("状态：**%s** ・ 生成器：%s %s ・ 数据：%s"
                 % (result["status"], result["generator"], result["version"],
                    os.path.basename(result.get("data_file") or "?")))
    lines.append("")
    summary = result.get("check_summary") or {}
    lines.append("检查：%d 项，通过 %d，阻断失败 %d，提示 %d"
                 % (summary.get("total", 0), summary.get("passed", 0),
                    len(summary.get("blocking_failures") or []),
                    len(summary.get("advisories") or [])))
    lines.append("")
    lines.append("## 面板")
    lines.append("")
    lines.append("| 面板 | 图型 | 图元数 | y 字段 | 分组 | 误差 |")
    lines.append("|---|---|---|---|---|---|")
    for panel in result.get("figure_data", {}).get("panels") or []:
        lines.append("| %s | %s | %d | %s | %s | %s |"
                     % (panel["tag"], panel["kind"], panel["marks"],
                        panel.get("y_column") or "-", panel.get("group_column") or "-",
                        panel.get("error") or "none"))
    lines.append("")
    lines.append("## 图元 → 数据（前 12 条）")
    lines.append("")
    lines.append("| 图元 | 数值 | n | 来源行 | 单元格原文 |")
    lines.append("|---|---|---|---|---|")
    for row in (result.get("evidence_map") or [])[:12]:
        cells = row.get("raw_cells") or {}
        first = next(iter(cells.values()), "") if isinstance(cells, dict) else ""
        lines.append("| %s | %.6g | %s | %s | %s |"
                     % (row["mark"], row["value"] if row["value"] is not None else float("nan"),
                        row.get("n"), ",".join(str(r) for r in row.get("data_rows") or []),
                        str(first).replace("|", "/")[:40]))
    lines.append("")
    if result.get("check_summary", {}).get("blocking_failures"):
        lines.append("## 阻断项（必须修）")
        lines.append("")
        for check in result["check_summary"]["blocking_failures"]:
            lines.append("- `%s`：%s" % (check["id"], check["detail"]))
        lines.append("")
    if result.get("uncertainty"):
        lines.append("## 不确定性与限制")
        lines.append("")
        for item in result["uncertainty"]:
            lines.append("- %s" % item)
        lines.append("")
    if result.get("change_record"):
        lines.append("## 修改记录")
        lines.append("")
        for item in result["change_record"]:
            lines.append("- `%s`：%r → %r" % (item["path"], item["from"], item["to"]))
        lines.append("")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Bind results to the output contract")
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--work", default="work")
    parser.add_argument("--previous", default="", help="earlier spec for a change record")
    args = parser.parse_args(argv)

    case = read_json(args.case, {}) or {}
    contract = case.get("output_contract") or {}
    emit = read_json(os.path.join(args.work, "emit_report.json"), {}) or {}
    check_doc = read_json(os.path.join(args.work, "checks.json"), {}) or {}
    mark_map = read_json(os.path.join(args.work, "mark_map.json"), []) or []
    normalized = read_json(os.path.join(args.work, "spec.normalized.json"), {}) or {}
    spec = normalized.get("spec") or {}
    style = normalized.get("style") or spec_mod.normalise({}, [])[1]

    slots = build_slots(args.output, args.work, emit, check_doc, mark_map, spec, style)
    previous_path = args.previous or os.path.join(args.work, "diagram_spec.prev.json")
    previous = read_json(previous_path)
    changes = diff_specs(previous, spec) if previous else []

    resolved, unresolved = resolve_contract(contract, slots)
    summary = check_doc.get("summary") or {}
    blocking = summary.get("blocking_failures") or []
    drawn = bool(emit.get("formats"))
    if not drawn:
        status = "unable"
    elif unresolved or blocking:
        status = "partial"
    else:
        status = "complete"

    reasons = []
    if not drawn:
        reasons.append("没有生成任何图件")
    if blocking:
        reasons.append("阻断检查未通过：%s" % ", ".join(c["id"] for c in blocking))
    if unresolved:
        reasons.append("合同字段未落实：%s" % ", ".join(unresolved))

    uncertainty = []
    for adv in summary.get("advisories") or []:
        uncertainty.append("%s：%s" % (adv["id"], adv["detail"]))
    for note in (emit.get("spec_notes") or [])[:8]:
        uncertainty.append("规格修正：%s" % note)
    for warn in (emit.get("model_warnings") or [])[:8]:
        uncertainty.append("数据问题：%s" % warn)
    for warn in (emit.get("warnings") or [])[:8]:
        uncertainty.append("渲染问题：%s" % warn)
    if emit.get("renderer_name") == "svg-fallback":
        uncertainty.append("本次运行没有 matplotlib，只产出 SVG；PDF/PNG 未生成，"
                           "已在合同字段中如实标为未落实。")

    result = {
        "case_id": case.get("case_id") or case.get("id") or "",
        "figure_id": (spec.get("figure") or {}).get("id") or "figure",
        "status": status,
        "status_reason": "; ".join(reasons) if reasons else "全部阻断检查通过，合同字段已落实",
        "task_complete": status == "complete",
        "contract_complete": not unresolved,
        "unresolved_contract_fields": unresolved,
        "generator": "figlib",
        "version": figlib.__version__,
        "data_file": emit.get("data_path"),
        "data_sha256": sha256(emit.get("data_path")),
        "data_rows": emit.get("rows_total"),
        "marks_drawn": emit.get("marks_total"),
        "canvas_pt": emit.get("canvas_pt"),
        "canvas_mm": [round((emit.get("canvas_pt") or [0, 0])[0] / 2.834645669, 1),
                      round((emit.get("canvas_pt") or [0, 0])[1] / 2.834645669, 1)],
        "dpi": emit.get("dpi"),
        "formats": emit.get("formats"),
        "artifacts": sorted(set(p for p in (emit.get("formats") or {}).values() if p)),
        "editable_source": (emit.get("formats") or {}).get("svg"),
        "export_pdf": (emit.get("formats") or {}).get("pdf"),
        "export_png": (emit.get("formats") or {}).get("png"),
        "legend_map": slots["legend_map"],
        "mark_map": slots["mark_map"],
        "evidence_map": slots["evidence_map"],
        "figure_data": slots["figure_data"],
        "check_summary": {"total": summary.get("total", 0),
                          "passed": summary.get("passed", 0),
                          "blocking_failures": blocking,
                          "advisories": summary.get("advisories") or []},
        "checks": check_doc.get("checks") or [],
        "uncertainty": uncertainty,
        "change_record": changes,
        "provenance": {
            "renderer": emit.get("renderer_name"),
            "font": emit.get("font"),
            "style": {k: style.get(k) for k in ("preset", "width_mm", "font_pt",
                                                "line_pt", "dpi", "palette_name")},
            "data_sha256": sha256(emit.get("data_path")),
            "spec_sha256": sha256(os.path.join(args.work, "spec.normalized.json")),
        },
        "contract_resolution": resolved,
    }
    os.makedirs(args.output, exist_ok=True)
    with open(os.path.join(args.output, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(args.output, "EVIDENCE.csv"), "w", encoding="utf-8-sig",
              newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["mark", "panel", "value", "error", "error_kind", "n",
                         "data_rows", "y_column", "raw_cells"])
        for row in result["evidence_map"]:
            writer.writerow([row["mark"], row["panel"], row["value"], row["error"],
                             row["error_kind"], row["n"],
                             " ".join(str(r) for r in row.get("data_rows") or []),
                             row["y_column"],
                             json.dumps(row.get("raw_cells") or {}, ensure_ascii=False)])
    def _report_path():
        fmt = (case.get("output_contract") or {}).get("report_filename")
        return os.path.join(args.output, fmt or "REPORT.md")
    write_report(_report_path(), result)
    print(json.dumps({"status": status, "contract_complete": not unresolved,
                      "unresolved": unresolved,
                      "blocking": [c["id"] for c in blocking],
                      "formats": list((emit.get("formats") or {}).keys())},
                     ensure_ascii=False))
    return 0 if status != "unable" else 3


if __name__ == "__main__":
    raise SystemExit(main())
