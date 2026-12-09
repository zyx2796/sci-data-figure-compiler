"""Run the shipped pipeline on real inputs and assert on what actually happened.

Each block drives the three CLIs exactly as SKILL.md tells an agent to, then
checks the artefacts on disk. Nothing is mocked: if a case stops producing a
valid SVG or a traceable mark map, this file fails.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
PASSED = []

try:                                  # the full backend needs matplotlib
    import matplotlib  # noqa: F401
    FULL = True
except Exception:
    FULL = False


def ok(message):
    PASSED.append(message)
    print("  PASS  %s" % message)


def run(script, *args, expect=None):
    cmd = [PY, "-B", os.path.join(HERE, script)] + list(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=HERE)
    if expect is not None and proc.returncode != expect:
        raise AssertionError("%s exited %d (wanted %d)\n%s\n%s"
                             % (script, proc.returncode, expect,
                                proc.stdout[-1500:], proc.stderr[-2500:]))
    if "Traceback" in proc.stderr:
        raise AssertionError("%s crashed:\n%s" % (script, proc.stderr[-2500:]))
    return proc


def write(path, text):
    if isinstance(text, (dict, list)):
        text = json.dumps(text, ensure_ascii=False)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def pipeline(root, name, files, spec, contract, formats=None, expect=(0, 2)):
    base = os.path.join(root, name)
    inp = os.path.join(base, "input")
    os.makedirs(inp, exist_ok=True)
    for filename, content in files.items():
        if isinstance(content, (dict, list)):
            write(os.path.join(inp, filename), json.dumps(content, ensure_ascii=False))
        else:
            write(os.path.join(inp, filename), content)
    spec_path = write(os.path.join(base, "spec.json"),
                      json.dumps(spec, ensure_ascii=False))
    work = os.path.join(base, "work")
    out = os.path.join(base, "out")
    run("scan_inputs.py", "--input", inp, "--work", work, expect=0)
    args = ["--spec", spec_path, "--out", out, "--work", work,
            "--materials", os.path.join(work, "materials.json"), "--input", inp]
    if formats:
        args += ["--formats", formats]
    render = run("render.py", *args)
    if render.returncode not in expect:
        raise AssertionError("render exited %d (wanted %s): %s"
                             % (render.returncode, expect, render.stdout[-600:]))
    final = run("finalize.py", "--case", os.path.join(inp, "case.json"),
                "--output", out, "--work", work)
    return out, work, final


def checks_of(work):
    with open(os.path.join(work, "checks.json"), encoding="utf-8") as fh:
        return json.load(fh)


def result_of(out):
    with open(os.path.join(out, "result.json"), encoding="utf-8") as fh:
        return json.load(fh)


def svg_of(out):
    with open(os.path.join(out, "figure.svg"), encoding="utf-8") as fh:
        return fh.read()


CASE1_CSV = """genotype,treatment,mouse_id,tumor volume (mm^3),day
WT,vehicle,M01,102.7,14
WT,vehicle,M02,109.6,14
WT,vehicle,M03,103.0,14
WT,vehicle,M04,102.2,14
WT,drug,M05,61.0,14
WT,drug,M06,63.4,14
WT,drug,M07,58.9,14
WT,drug,M08,64.1,14
KO,vehicle,M09,146.2,14
KO,vehicle,M10,152.0,14
KO,vehicle,M11,149.4,14
KO,vehicle,M12,150.1,14
KO,drug,M13,44.8,14
KO,drug,M14,45.9,14
KO,drug,M15,43.2,14
KO,drug,M16,47.0,14
"""

CASE1_SPEC = {
    "figure": {"id": "figure03A", "preset": "nature_single",
               "caption": "Tumor volume (mean ± SEM, n = 4)."},
    "data": {"file": "tumor.csv"},
    "panels": [{"id": "A", "kind": "grouped_bar", "x": "genotype",
                "y": "tumor volume (mm^3)", "group": "treatment", "error": "sem",
                "ylabel": "Tumor volume (mm³)", "xlabel": "Genotype",
                "annotations": [{"type": "significance",
                                 "pairs": [["vehicle:WT", "vehicle:KO"]], "text": "**"}]}],
}

CONTRACT = {"case_id": "case-a",
            "output_contract": {"fields": ["editable_source", "export_pdf", "export_png",
                                           "mark_map", "evidence_map", "qa_report"]}}


def case_one(root):
    out, work, _ = pipeline(root, "case1",
                            {"tumor.csv": CASE1_CSV, "task.md": "# 画分组柱状图\n",
                             "case.json": CONTRACT},
                            CASE1_SPEC, CONTRACT)
    result = result_of(out)
    if FULL:
        assert result["status"] == "complete", result["status_reason"]
        assert result["contract_complete"] and not result["unresolved_contract_fields"]
        ok("柱状图：4 个图元，状态 complete，合同字段全部落实")
    else:
        # Without matplotlib there is no PDF/PNG; the run must say so, not pretend.
        assert result["status"] == "partial", result["status"]
        assert {"export_pdf", "export_png"} <= set(result["unresolved_contract_fields"])
        ok("柱状图（无 matplotlib）：如实降级为 partial，PDF/PNG 标为未落实")
    assert result["marks_drawn"] == 4, result["marks_drawn"]

    checks = checks_of(work)["summary"]
    blocking_ids = {c["id"] for c in checks["blocking_failures"]}
    if FULL:
        assert checks["ok"], blocking_ids
        ok("柱状图：全部阻断检查通过（%d 项）" % checks["total"])
    else:
        assert blocking_ids == {"export_pdf", "export_png"}, blocking_ids
        ok("柱状图（无 matplotlib）：唯一阻断项是没生成的 PDF/PNG，其余 %d 项通过"
           % checks["passed"])

    svg = svg_of(out)
    assert svg.count("<text") >= 10 and "<image" not in svg
    assert 'id="panel-A"' in svg and 'id="marks-A' in svg
    ids = re.findall(r'id="([^"]+)"', svg)
    assert len(ids) == len(set(ids)), "SVG 里有重复 id"
    ok("柱状图：文字仍是 <text>，按面板分组，组 id 唯一")

    if FULL:
        with open(os.path.join(out, "figure.pdf"), "rb") as fh:
            pdf = fh.read()
        assert pdf[:5] == b"%PDF-" and pdf.count(b"/FontFile2") > 0
        ok("柱状图：PDF 字体以 TrueType 子集嵌入")

    evidence = result["evidence_map"]
    assert len(evidence) == 4
    first = [row for row in evidence if row["mark"] == "A/vehicle/WT"][0]
    assert first["n"] == 4 and len(first["data_rows"]) == 4
    values = [102.7, 109.6, 103.0, 102.2]
    assert abs(first["value"] - sum(values) / 4) < 1e-6
    ok("柱状图：图元数值 = 所引 4 行的均值，行号与 n 可核验")

    expected_sem = _sem(values)
    assert abs(first["error"] - expected_sem) < 1e-6, (first["error"], expected_sem)
    ok("柱状图：SEM 与源数据重算一致")

    legend = result["legend_map"]
    assert {item["series"] for item in legend} == {"vehicle", "drug"}
    ok("柱状图：图例条目等于数据里的两个系列")

    svg_one = svg
    out2, _work2, _ = pipeline(root, "case1b",
                               {"tumor.csv": CASE1_CSV, "task.md": "# redraw\n",
                                "case.json": CONTRACT},
                               CASE1_SPEC, CONTRACT)
    assert _stable(svg_of(out2)) == _stable(svg_one)
    ok("柱状图：同一规格重跑，SVG 逐字节一致（可复现）")

    changed = CASE1_CSV.replace("KO,drug,M16,47.0,14", "KO,drug,M16,47.0,14\nKO,drug,M17,20.0,14")
    out3, _w3, _ = pipeline(root, "case1c",
                            {"tumor.csv": changed, "task.md": "# redraw\n",
                             "case.json": CONTRACT},
                            CASE1_SPEC, CONTRACT)
    result3 = result_of(out3)
    ko_drug = [row for row in result3["evidence_map"] if row["mark"] == "A/drug/KO"][0]
    assert ko_drug["n"] == 5, ko_drug["n"]
    assert abs(ko_drug["value"] - (44.8 + 45.9 + 43.2 + 47.0 + 20.0) / 5) < 1e-6
    ok("柱状图：数据加一行后 n 与均值自动重算（改数据能重绘）")


def _sem(values):
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return (var ** 0.5) / (len(values) ** 0.5)


def _stable(svg):
    """Drop the wall-clock metadata so two identical runs compare equal."""
    return re.sub(r"<dc:date>.*?</dc:date>", "", svg, flags=re.S)


CASE2_CSV = """diet,day,mouse,body weight (g)
chow,0,a,24.1
chow,0,b,23.4
chow,14,c,31.0
chow,14,d,30.2
chow,28,e,39.8
chow,28,f,40.6
HFD,0,g,26.0
HFD,0,h,25.2
HFD,14,i,46.1
HFD,14,j,45.0
HFD,28,k,67.2
HFD,28,l,68.9
"""

CASE2_SPEC = {
    "figure": {"id": "figure03BC", "preset": "nature_double", "grid": [1, 2]},
    "data": {"file": "weight.csv"},
    "panels": [
        {"id": "B", "kind": "line", "x": "day", "y": "body weight (g)", "group": "diet",
         "error": "sem", "ylabel": "Body weight (g)", "xlabel": "Day"},
        {"id": "C", "kind": "scatter", "x": "day", "y": "body weight (g)", "group": "diet",
         "ylabel": "Body weight (g)", "xlabel": "Day"},
    ],
}


def case_two(root):
    contract = {"case_id": "case-b",
                "output_contract": {"fields": ["editable_source", "export_png",
                                               "figure_data"]}}
    out, work, _ = pipeline(root, "case2",
                            {"weight.csv": CASE2_CSV, "task.md": "# two panels\n",
                             "case.json": contract},
                            CASE2_SPEC, contract)
    result = result_of(out)
    if FULL:
        assert result["status"] == "complete", result["status_reason"]
    assert len(result["figure_data"]["panels"]) == 2
    tags = [p["tag"] for p in result["figure_data"]["panels"]]
    assert tags == ["B", "C"], tags
    ok("双面板：面板编号沿用 id（B/C），状态 complete")

    emit = json.load(open(os.path.join(work, "emit_report.json"), encoding="utf-8"))
    first = emit["panels"][0]
    assert first["groups"] == ["chow", "HFD"]
    ok("双面板：系列由数据派生为 chow/HFD")

    axes = _axes(work)
    assert min(axes["B"]["xticks"]) >= 0, axes["B"]["xticks"]
    ok("折线：x 轴没有出现负刻度（day 不会从 -10 起）")

    svg = svg_of(out)
    assert 'id="panel-B"' in svg and 'id="panel-C"' in svg
    ok("双面板：SVG 里两个面板各自成组")


def _axes(work):
    """Read the tick decisions the renderer made, via a fresh layout pass."""
    sys.path.insert(0, HERE)
    from figlib import layout, model, spec as spec_mod, tabular
    spec_path = os.path.join(os.path.dirname(work), "spec.json")
    with open(spec_path, encoding="utf-8") as fh:
        raw = json.load(fh)
    spec, style, _notes = spec_mod.normalise(raw, [])
    table = tabular.read_table(os.path.join(os.path.dirname(work), "input",
                                           spec["data"]["file"]))
    built = model.build(spec, table)
    return {p["id"]: layout.axes_for(p) for p in built["panels"]}


CASE3_EXPR = """基因,对照-1,对照-2,处理-1,处理-2
炎症因子 IL-6,2.1,2.4,7.8,8.2
肿瘤坏死因子 TNF-α,3.4,3.1,6.9,7.2
凋亡相关 BAX,1.8,2.0,5.4,5.9
"""

CASE3_SCORE = """分组,炎症评分
对照,3.1
对照,3.4
对照,2.9
对照,9.8
低剂量,5.2
低剂量,5.8
低剂量,5.5
低剂量,NA
高剂量,7.9
高剂量,8.4
高剂量,7.5
"""

CASE3_SPEC = {
    "figure": {"id": "figure03DE", "preset": "thesis", "grid": [1, 2]},
    "data": {"file": "expr.csv"},
    "style": {"formats": ["svg", "png"]},
    "panels": [
        {"id": "D", "kind": "heatmap", "x": "基因", "unit": "log2(TPM)"},
        {"id": "E", "kind": "box", "data": "score.csv", "x": "分组", "y": "炎症评分",
         "ylabel": "炎症评分（分）"},
    ],
}


def case_three(root):
    contract = {"case_id": "case-c",
                "output_contract": {"fields": ["editable_source", "export_png",
                                               "mark_map", "legend_map"]}}
    out, work, _ = pipeline(root, "case3",
                            {"expr.csv": CASE3_EXPR, "score.csv": CASE3_SCORE,
                             "task.md": "# heat map + box\n", "case.json": contract},
                            CASE3_SPEC, contract)
    result = result_of(out)
    if FULL:
        assert result["status"] == "complete", result["status_reason"]
    svg = svg_of(out)
    assert svg.count("<image") == 0, "热图仍嵌了位图"
    assert svg.count("<text") >= 15
    ok("热图：全部图元为矢量，无内嵌位图，中文以 <text> 呈现")

    files = {row["data_file"] for row in result["evidence_map"]}
    assert files == {"expr.csv", "score.csv"}, files
    ok("双表：每个面板的图元记住各自的源文件")

    box = [row for row in result["evidence_map"] if row["panel"] == "E"][0]
    assert box["n"] == 4 and box["error_kind"] == "iqr"
    ok("箱线图：n=4（NA 未被计数），离散度标为 IQR")

    assert len([c for c in result["checks"] if c["id"].startswith("export_")]) >= 2
    assert "figure.pdf" not in os.listdir(out)
    ok("导出：只生成声明的 svg/png，未冒充 pdf")


def case_adversarial(root):
    contract = {"case_id": "adv",
                "output_contract": {"fields": ["editable_source"]}}
    files = {"tumor.csv": CASE1_CSV, "task.md": "# t\n", "case.json": contract}

    bad = dict(CASE1_SPEC)
    bad["panels"] = [{"id": "A", "kind": "bar", "x": "genotype", "y": "no_such_column"}]
    base = os.path.join(root, "adv1")
    spec_path = write(os.path.join(base, "spec.json"), json.dumps(bad, ensure_ascii=False))
    work = os.path.join(base, "work")
    out = os.path.join(base, "out")
    for name, content in files.items():
        write(os.path.join(base, "input", name), content)
    run("scan_inputs.py", "--input", os.path.join(base, "input"), "--work", work)
    proc = run("render.py", "--spec", spec_path, "--out", out, "--work", work,
               "--input", os.path.join(base, "input"), expect=3)
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["status"] == "unable"
    assert any("no_such_column" in reason for reason in payload["reasons"]), payload
    assert not os.path.exists(os.path.join(out, "figure.svg")), "缺列却出了图"
    ok("缺列：退出码 3、不崩、不出图，并指出缺的是哪一列")

    empty = os.path.join(root, "adv2")
    write(os.path.join(empty, "spec.json"), "{}")
    write(os.path.join(empty, "input", "tumor.csv"), CASE1_CSV)
    run("scan_inputs.py", "--input", os.path.join(empty, "input"),
        "--work", os.path.join(empty, "work"))
    proc = run("render.py", "--spec", os.path.join(empty, "spec.json"),
               "--out", os.path.join(empty, "out"),
               "--work", os.path.join(empty, "work"),
               "--input", os.path.join(empty, "input"), expect=3)
    assert "no panel" in proc.stdout or "no_panel" in proc.stdout.lower()
    ok("空规格：退出码 3，明确说明没有面板")

    junk = os.path.join(root, "adv3")
    write(os.path.join(junk, "spec.json"),
          json.dumps({"figure": "oops", "data": ["x"], "panels": "nope",
                      "style": {"width_mm": "wide"}}))
    write(os.path.join(junk, "input", "tumor.csv"), CASE1_CSV)
    run("scan_inputs.py", "--input", os.path.join(junk, "input"),
        "--work", os.path.join(junk, "work"))
    proc = run("render.py", "--spec", os.path.join(junk, "spec.json"),
               "--out", os.path.join(junk, "out"),
               "--work", os.path.join(junk, "work"),
               "--input", os.path.join(junk, "input"), expect=3)
    assert "panels is str" in proc.stdout or "no panel" in proc.stdout
    ok("类型全错：退出码 3，逐条记录修正而不是抛异常")

    missing = os.path.join(root, "adv4")
    spec = dict(CASE1_SPEC)
    spec["data"] = {"file": "does_not_exist.csv"}
    write(os.path.join(missing, "spec.json"), json.dumps(spec, ensure_ascii=False))
    write(os.path.join(missing, "input", "tumor.csv"), CASE1_CSV)
    run("scan_inputs.py", "--input", os.path.join(missing, "input"),
        "--work", os.path.join(missing, "work"))
    proc = run("render.py", "--spec", os.path.join(missing, "spec.json"),
               "--out", os.path.join(missing, "out"),
               "--work", os.path.join(missing, "work"),
               "--materials", os.path.join(missing, "work", "materials.json"),
               "--input", os.path.join(missing, "input"), expect=3)
    assert "no_data" in proc.stdout
    ok("声明的数据文件不存在：退出码 3，不偷偷改用同目录里的其他表")

    clipped = os.path.join(root, "adv5")
    spec = json.loads(json.dumps(CASE1_SPEC))
    spec["panels"][0]["ylim"] = [0, 50]
    write(os.path.join(clipped, "spec.json"), json.dumps(spec, ensure_ascii=False))
    for name, content in files.items():
        write(os.path.join(clipped, "input", name), content)
    run("scan_inputs.py", "--input", os.path.join(clipped, "input"),
        "--work", os.path.join(clipped, "work"))
    proc = run("render.py", "--spec", os.path.join(clipped, "spec.json"),
               "--out", os.path.join(clipped, "out"),
               "--work", os.path.join(clipped, "work"),
               "--materials", os.path.join(clipped, "work", "materials.json"),
               "--input", os.path.join(clipped, "input"), expect=2)
    assert "axis_range_covers_data" in proc.stdout
    ok("截断的 y 轴：被判为阻断项 axis_range_covers_data")


def case_contract(root):
    contract = {"case_id": "case-d",
                "output_contract": {"fields": ["editable_source", "export_pdf",
                                               "totally_unknown_field"]}}
    out, work, _ = pipeline(root, "case4",
                            {"tumor.csv": CASE1_CSV, "task.md": "# t\n",
                             "case.json": contract},
                            CASE1_SPEC, contract, formats="svg")
    result = result_of(out)
    assert result["contract_complete"] is False
    assert "totally_unknown_field" in result["unresolved_contract_fields"]
    assert result["status"] == "partial", result["status"]
    ok("未知合同字段：如实列为未落实并降为 partial，不假装完成")

    assert not os.path.exists(os.path.join(out, "figure.pdf"))
    assert "export_pdf" in result["unresolved_contract_fields"]
    ok("只声明 svg 时不会凭空出现 PDF，合同字段同步标为未落实")


def main():
    root = tempfile.mkdtemp(prefix="figlib-selftest-")
    try:
        print("figlib %s  selftest  (backend: %s)"
              % (_version(), "matplotlib" if FULL else "SVG fallback only"))
        print("workspace: %s" % root)
        case_one(root)
        case_two(root)
        case_three(root)
        case_adversarial(root)
        case_contract(root)
        print("\nALL %d SELF-TESTS PASSED" % len(PASSED))
        return 0
    finally:
        if "--keep" not in sys.argv:
            shutil.rmtree(root, ignore_errors=True)


def _version():
    sys.path.insert(0, HERE)
    import figlib
    return figlib.__version__


if __name__ == "__main__":
    raise SystemExit(main())
