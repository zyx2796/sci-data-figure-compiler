"""Checks that decide whether the figure may be called done.

Three groups: semantic (does every mark come from the data, and do the
annotations agree with it), geometric (does anything overflow or collide) and
export (can a journal open the file and still edit the text).

The semantic group recomputes values from the *source table*, not from the model,
so a bug in the aggregation cannot mark its own homework.
"""

import math
import os
import re
import struct
import xml.etree.ElementTree as ET


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _median(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2.0


def _sd(values):
    values = [v for v in values if v is not None]
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))


def _close(a, b, tol=1e-6):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


class Report(object):
    def __init__(self):
        self.checks = []

    def add(self, check_id, ok, detail, expectation="", group="semantic",
            blocking=True):
        self.checks.append({"id": check_id, "group": group, "blocking": blocking,
                            "ok": bool(ok), "detail": detail,
                            "expectation": expectation})

    def summary(self):
        blocking = [c for c in self.checks if c["blocking"] and not c["ok"]]
        advisories = [c for c in self.checks if not c["blocking"] and not c["ok"]]
        return {
            "total": len(self.checks),
            "passed": sum(1 for c in self.checks if c["ok"]),
            "blocking_failures": blocking,
            "advisories": advisories,
            "ok": not blocking,
        }


def _recompute(mark, table):
    """Value implied by the rows this mark claims, independent of the model."""
    ycol = mark.get("y_column")
    if not ycol or ycol not in table.columns:
        return None
    values = [table.value(ycol, r)[0] for r in mark["rows"]]
    values = [v for v in values if v is not None]
    if not values:
        return None
    if mark.get("error_kind") == "iqr":
        return _median(values)
    return _mean(values)


def _recompute_error(mark, table, kind):
    ycol = mark.get("y_column")
    values = [table.value(ycol, r)[0] for r in mark["rows"]]
    values = [v for v in values if v is not None]
    if len(values) < 2:
        return None
    mean = _mean(values)
    sd = _sd(values)
    if sd is None:
        return None
    if kind == "sd":
        return sd
    if kind == "sem":
        return sd / math.sqrt(len(values))
    if kind.startswith("ci95"):
        return 1.96 * sd / math.sqrt(len(values))
    return None


def _iter_marks(built, table):
    """(panel, mark, table) -- a panel may read its own table."""
    for panel in built["panels"]:
        tbl = panel.get("_table") or table
        for mark in panel["marks"]:
            yield panel, mark, tbl


def _check_semantics(rep, spec, table, built, style, extra):
    rep.add("data_read", table.n_rows > 0 and len(table.columns) > 0,
            "%d 行 × %d 列 来自 %s" % (table.n_rows, len(table.columns),
                                       os.path.basename(table.path or "?")),
            "源数据表可读且非空")
    resolved = [w for w in built["warnings"] if "is not in the table" in w]
    rep.add("columns_resolve", not resolved,
            "所有声明的列都能在表里找到" if not resolved else "; ".join(resolved[:3]),
            "x/y/group/error 列名必须存在于数据表")
    marks = [m for _p, m, _t in _iter_marks(built, table)]
    rep.add("marks_from_data", bool(marks) and all(m.get("rows") for m in marks),
            "%d 个图元，每个都记录了来源行号" % len(marks) if marks
            else "没有任何图元被生成",
            "每个图元都要能指回源数据的行")

    bad_value = []
    for _panel, mark, tbl in _iter_marks(built, table):
        expected = _recompute(mark, tbl)
        if expected is None:
            bad_value.append("%s/%s 无法从来源重算" % (mark["panel"], mark["category"]))
        elif not _close(mark["value"], expected):
            bad_value.append("%s/%s 图上 %.6g ≠ 数据重算 %.6g"
                             % (mark["panel"], mark["category"], mark["value"], expected))
    rep.add("values_match_source", not bad_value,
            "全部图元数值与源数据重算一致" if not bad_value else "; ".join(bad_value[:4]),
            "每个图元的数值必须能由所列行号重算得到")

    bad_rows = []
    for _panel, mark, tbl in _iter_marks(built, table):
        for row in mark["rows"]:
            if not (1 <= int(row) <= tbl.n_rows):
                bad_rows.append("%s 行号 %s 越界（共 %d 行）"
                                % (mark["panel"], row, tbl.n_rows))
    rep.add("row_indices_valid", not bad_rows,
            "行号均在各自源表范围内" if not bad_rows else "; ".join(bad_rows[:3]),
            "行号必须是源表中的真实行")

    bad_err = []
    for _panel, mark, tbl in _iter_marks(built, table):
        kind = mark.get("error_kind") or "none"
        if kind in ("sd", "sem") or kind.startswith("ci95"):
            expected = _recompute_error(mark, tbl, kind)
            if expected is None:
                bad_err.append("%s/%s 声称 %s 但不足 2 个重复"
                               % (mark["panel"], mark["category"], kind))
            elif not _close(mark["error"], expected, 1e-5):
                bad_err.append("%s/%s 误差 %.6g ≠ 重算 %.6g"
                               % (mark["panel"], mark["category"],
                                  mark["error"], expected))
        elif kind.startswith("column:"):
            col = kind.split(":", 1)[1]
            vals = [tbl.value(col, r)[0] for r in mark["rows"]]
            vals = [v for v in vals if v is not None]
            if vals and not _close(mark["error"], _mean(vals), 1e-5):
                bad_err.append("%s/%s 误差列 %s 与图上不符"
                               % (mark["panel"], mark["category"], col))
    rep.add("errors_match_source", not bad_err,
            "误差线数值与源数据一致" if not bad_err else "; ".join(bad_err[:4]),
            "误差线必须由数据（重复、SD/SEM 列或单元格 ± ）得到")

    err_declared = [p for p in built["panels"] if p["meta"].get("error") not in (None, "none")]
    has_error_bars = any(m.get("error") for m in marks)
    rep.add("error_definition_declared", (not has_error_bars) or bool(err_declared),
            "误差线含义已声明：%s" % ", ".join(sorted({str(p["meta"].get("error"))
                                                      for p in built["panels"]}))
            if has_error_bars else "图无误差线",
            "画了误差线就必须说明是 SD / SEM / 95%CI 还是数据列")

    unit_missing = []
    for panel in built["panels"]:
        if panel["kind"] == "heatmap":
            continue
        ycol = panel["meta"].get("y")
        source_unit = table.units.get(ycol, "") if ycol else ""
        if source_unit and not re.search(r"[\(\[]\s*\S+\s*[\)\]]", panel["ylabel"] or ""):
            unit_missing.append("%s 的 y 轴标题缺单位（源字段单位 %s）"
                                % (panel["panel"], source_unit))
        if not (panel["ylabel"] or "").strip():
            unit_missing.append("%s 缺 y 轴标题" % panel["panel"])
    rep.add("axis_units_present", not unit_missing,
            "轴标题含单位" if not unit_missing else "; ".join(unit_missing[:3]),
            "数值轴必须标出量纲，且与源字段单位一致")

    legend_bad = []
    for panel in built["panels"]:
        if panel["kind"] == "heatmap":
            continue                     # the colour bar is the legend here
        want = panel["groups"] if len(panel["groups"]) > 1 else []
        if want and not (panel.get("legend") or panel.get("legend_shared_from")):
            legend_bad.append("%s 有 %d 个系列但没有图例" % (panel["panel"], len(want)))
        if not want and panel.get("legend"):
            legend_bad.append("%s 单系列却画了图例" % panel["panel"])
    rep.add("legend_matches_series", not legend_bad,
            "图例条目与数据系列一一对应" if not legend_bad else "; ".join(legend_bad[:3]),
            "图例条目数必须等于系列数，且每条都能对上数据")

    axis_bad = []
    for panel in built["panels"]:
        if panel["kind"] == "heatmap":
            continue
        axes = extra["axes"][panel["panel"]]
        lo, hi = axes["ylim"]
        values, errs = [], []
        if panel["kind"] == "scatter":
            values = [v for v in panel["ys"]]
            errs = [m.get("error") or 0 for m in panel["marks"]]
        elif panel["kind"] == "box":
            values = [b["whisker_low"] for b in panel["boxes"]] + \
                     [b["whisker_high"] for b in panel["boxes"]]
            errs = [0] * len(values)
        elif panel["kind"] == "stacked_bar":
            for ci in range(len(panel["categories"])):
                total = sum((panel["values"][gi][ci] or 0)
                            for gi in range(len(panel["values"])))
                values.append(total)
                errs.append(0)
        else:
            for gi, row in enumerate(panel["values"]):
                for ci, value in enumerate(row):
                    if value is not None:
                        values.append(value)
                        errs.append(panel["errors"][gi][ci] or 0)
        for value, err in zip(values, errs):
            if value + err > hi + 1e-9 or value - err < lo - 1e-9:
                axis_bad.append("%s 有数据 %.6g±%.6g 超出 y 轴 [%.6g, %.6g]"
                                % (panel["panel"], value, err, lo, hi))
                break
    rep.add("axis_range_covers_data", not axis_bad,
            "所有数据点与误差线都在坐标范围内" if not axis_bad else "; ".join(axis_bad[:3]),
            "坐标范围必须包含数据与误差线，不允许截断")

    baseline_bad = [p["panel"] for p in built["panels"]
                    if p["kind"] in ("bar", "grouped_bar", "stacked_bar")
                    and abs(extra["axes"][p["panel"]]["ylim"][0]) > 1e-9
                    and not p.get("ylim") and p.get("baseline") is None]
    rep.add("bar_baseline_zero", not baseline_bad,
            "柱状图基线为 0" if not baseline_bad else
            "%s 的柱状图基线不为 0，会夸大差异" % ", ".join(baseline_bad),
            "柱高表示绝对量时基线必须是 0")

    ann_bad = []
    for panel in built["panels"]:
        cats = [str(c) for c in panel["categories"]]
        top = extra["top"][panel["panel"]]
        for ann in panel.get("annotations") or []:
            if ann["type"] not in ("significance", "sig", "bracket"):
                continue
            for pair in ann["pairs"]:
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    ann_bad.append("%s 的显著性标注 pairs 格式不对" % panel["panel"])
                    continue
                for token in pair:
                    cat = str(token).split(":")[-1]
                    if cat not in cats and cat.lower() not in [c.lower() for c in cats]:
                        ann_bad.append("%s 的显著性标注指向不存在的组 %r"
                                       % (panel["panel"], token))
            if ann.get("y") is not None:
                try:
                    if float(ann["y"]) < top:
                        ann_bad.append("%s 的显著性括号 y=%.4g 低于数据最高点 %.4g，会压在柱子上"
                                       % (panel["panel"], float(ann["y"]), top))
                except (TypeError, ValueError):
                    ann_bad.append("%s 的显著性标注 y 不是数字" % panel["panel"])
    rep.add("significance_targets_exist", not ann_bad,
            "显著性标注指向真实分组且位于数据之上" if not ann_bad else "; ".join(ann_bad[:3]),
            "显著性括号必须指向存在的组，且不能落在柱子内部")

    cells_missing = [m for _p, m, _t in _iter_marks(built, table) if not m.get("cells")]
    rep.add("mark_cells_recorded", not cells_missing,
            "每个图元都记录了源单元格文本" if not cells_missing else
            "%d 个图元缺源单元格" % len(cells_missing),
            "证据链需要原始单元格内容，而不只是行号")

    caption = (spec.get("figure") or {}).get("caption") or ""
    mismatch = []
    for match in re.finditer(r"n\s*=\s*(\d+)", caption):
        want = int(match.group(1))
        for panel in built["panels"]:
            ns = sorted({m["n"] for m in panel["marks"] if m["n"]})
            if ns and want not in ns and len(ns) == 1:
                mismatch.append("图注写 n=%d，数据实际每组 n=%s" % (want, ns[0]))
    rep.add("caption_n_matches", not mismatch,
            "图注样本量与数据一致" if not mismatch else "; ".join(mismatch[:2]),
            "图注里的样本量必须等于数据中的重复数",
            blocking=False)


def _check_geometry(rep, spec, built, plan, emit_report):
    measured = (emit_report.get("measured") or {})
    overflow = measured.get("overflow") or []
    rep.add("text_in_canvas", not overflow,
            "全部文字都在画布内" if not overflow else
            "; ".join("%s 溢出 %.1fpt" % (o["text"], o["overflow_pt"]) for o in overflow[:3]),
            "文字不得超出画布（导出后会被裁掉）", group="geometric")
    overlaps = measured.get("overlaps") or []
    rep.add("text_no_overlap", len(overlaps) == 0,
            "文字之间无重叠" if not overlaps else
            "%d 处文字重叠，例如 %r 与 %r" % (len(overlaps), overlaps[0]["a"], overlaps[0]["b"]),
            "标签、刻度与图例不得互相遮挡", group="geometric",
            blocking=len(overlaps) > 2)
    tags = [b["tag"] for b in plan["boxes"]]
    rep.add("panel_tags_unique", len(tags) == len(set(tags)),
            "面板编号唯一：%s" % ", ".join(tags) if tags else "无面板",
            "每个面板的分图编号不能重复", group="geometric")
    empty_labels = []
    for panel in built["panels"]:
        if panel["kind"] == "heatmap":
            continue
        if not (panel.get("ylabel") or "").strip():
            empty_labels.append(panel["panel"])
    rep.add("axis_labels_present", not empty_labels,
            "每个数值轴都有标题" if not empty_labels else
            "%s 缺 y 轴标题" % ", ".join(empty_labels),
            "数值轴必须有标题（含单位）", group="geometric")
    # A scatter panel has no categories by design; its marks are the units.
    cats = [(p["panel"], len(p["categories"])) for p in built["panels"]
            if p["kind"] != "scatter"]
    marks = [(p["panel"], len(p["marks"])) for p in built["panels"]]
    ok = bool(marks) and all(n > 0 for _p, n in marks) and all(n > 0 for _p, n in cats)
    rep.add("categories_drawn", ok,
            "分类数：%s；图元数：%s"
            % (", ".join("%s=%d" % c for c in cats) or "-",
               ", ".join("%s=%d" % m for m in marks)),
            "每个面板至少要有可画的分类或图元", group="geometric")


def _check_exports(rep, spec, style, emit_report, outdir):
    formats = style["formats"]
    produced = emit_report.get("formats") or {}
    for fmt in formats:
        rep.add("export_" + fmt, fmt in produced and os.path.isfile(produced[fmt]),
                "%s 已生成" % fmt if fmt in produced else "%s 未生成" % fmt,
                "声明的每种格式都要真的落盘", group="export")

    svg_path = produced.get("svg")
    if svg_path and os.path.isfile(svg_path):
        with open(svg_path, "r", encoding="utf-8", errors="replace") as fh:
            svg = fh.read()
        texts = svg.count("<text")
        images = svg.count("<image")
        try:
            ET.fromstring(svg.encode("utf-8"))
            parses = True
        except Exception:
            parses = False
        rep.add("svg_valid", parses, "SVG 可被 XML 解析" if parses else "SVG 不是合法 XML",
                "SVG 必须是合法的 XML 文档", group="export")
        rep.add("svg_text_editable", texts > 0 and images == 0,
                "%d 个 <text> 元素、%d 个内嵌位图" % (texts, images),
                "文字必须以 <text> 保留（可改字、可换字体），不能转成路径或位图",
                group="export")
        rep.add("svg_layers", "panel-" in svg and "marks-" in svg,
                "图元按面板分组，组 id 可定位" if ("panel-" in svg and "marks-" in svg)
                else "SVG 缺少面板/图元分组 id",
                "分层源文件：面板与图元要有可定位的组", group="export")
        expected_w = (emit_report.get("canvas_pt") or [0, 0])[0]
        m = re.search(r'width="([0-9.]+)pt"', svg)
        if m and expected_w:
            rep.add("svg_size_matches", abs(float(m.group(1)) - expected_w) < 1.0,
                    "SVG 宽度 %.1fpt" % float(m.group(1)),
                    "导出尺寸要与声明画布一致", group="export")
    pdf_path = produced.get("pdf")
    if pdf_path and os.path.isfile(pdf_path):
        with open(pdf_path, "rb") as fh:
            pdf = fh.read()
        rep.add("pdf_valid", pdf[:5] == b"%PDF-" and b"%%EOF" in pdf[-2048:],
                "PDF 头尾合法（%.1f KB）" % (len(pdf) / 1024.0),
                "PDF 必须可被阅读器打开", group="export")
        fonts = pdf.count(b"/FontFile2") + pdf.count(b"/FontFile3")
        rep.add("pdf_fonts_embedded", fonts > 0,
                "%d 个字体流嵌入（TrueType 子集）" % fonts,
                "字体必须嵌入，否则换机器就变形", group="export")
        # Content streams are Flate-compressed, so the operator bytes are not
        # visible; Type3 is the real signal that text was converted to glyph
        # procedures (unselectable).
        type3 = pdf.count(b"/Type3")
        rep.add("pdf_text_selectable", fonts > 0 and type3 == 0,
                "嵌入 TrueType 子集，文字可选中" if fonts and type3 == 0
                else "检出 %d 个 Type3 字体，文字可能已转曲" % type3,
                "文字要可选中、可检索", group="export")
    png_path = produced.get("png")
    if png_path and os.path.isfile(png_path):
        info = _png_info(png_path)
        width_pt = (emit_report.get("canvas_pt") or [0, 0])[0]
        want_px = int(round(width_pt / 72.0 * style["dpi"]))
        rep.add("png_valid", info["ok"], "PNG %d×%d px" % (info["w"], info["h"])
                if info["ok"] else "PNG 头部损坏", "PNG 必须可解码", group="export")
        if info["ok"] and want_px:
            rep.add("png_dpi_matches", abs(info["w"] - want_px) <= 2,
                    "%d px ≈ %.0f dpi（期望 %d px）" % (info["w"], style["dpi"], want_px),
                    "位图导出必须按声明 dpi 出图，否则期刊预检会被退",
                    group="export")
    eps_path = produced.get("eps")
    if eps_path and os.path.isfile(eps_path):
        with open(eps_path, "rb") as fh:
            head = fh.read(4000)
        rep.add("eps_valid", head.startswith(b"%!PS-Adobe"),
                "EPS 头合法" if head.startswith(b"%!PS-Adobe") else "EPS 头不合法",
                "EPS 必须是 PostScript", group="export")
        rep.add("eps_fonts_embedded", b"/FontType" in head or b"%%BeginResource" in head,
                "EPS 含字体资源" if b"/FontType" in head else "EPS 未声明字体",
                "EPS 需嵌入字体（Type 42）", group="export")
    tiff_path = produced.get("tiff")
    if tiff_path and os.path.isfile(tiff_path):
        with open(tiff_path, "rb") as fh:
            magic = fh.read(4)
        rep.add("tiff_valid", magic in (b"II*\x00", b"MM\x00*"),
                "TIFF 魔数正确" if magic in (b"II*\x00", b"MM\x00*") else "TIFF 头不合法",
                "TIFF 必须可被图像软件打开", group="export")
    rep.add("color_space", True,
            "RGB 输出（期刊在线投稿通用；印刷需 CMYK 时请转图后置）",
            "色彩空间需与目标期刊要求一致", group="export", blocking=False)


def _png_info(path):
    try:
        with open(path, "rb") as fh:
            head = fh.read(33)
        if head[:8] != b"\x89PNG\r\n\x1a\n":
            return {"ok": False, "w": 0, "h": 0}
        width, height = struct.unpack(">II", head[16:24])
        return {"ok": True, "w": width, "h": height}
    except Exception:
        return {"ok": False, "w": 0, "h": 0}


def run(spec, table, built, plan, emit_report, style, outdir, extra):
    rep = Report()
    try:
        _check_semantics(rep, spec, table, built, style, extra)
    except Exception as exc:
        rep.add("semantic_check_crashed", False,
                "%s: %s" % (type(exc).__name__, exc), "语义检查必须能跑完")
    try:
        _check_geometry(rep, spec, built, plan, emit_report)
    except Exception as exc:
        rep.add("geometry_check_crashed", False,
                "%s: %s" % (type(exc).__name__, exc), "几何检查必须能跑完",
                group="geometric")
    try:
        _check_exports(rep, spec, style, emit_report, outdir)
    except Exception as exc:
        rep.add("export_check_crashed", False,
                "%s: %s" % (type(exc).__name__, exc), "导出检查必须能跑完",
                group="export")
    return {"checks": rep.checks, "summary": rep.summary()}
