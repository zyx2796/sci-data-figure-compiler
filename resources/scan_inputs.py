"""Read what the case actually shipped, and write down what it says.

Nothing here assumes a file name or a column layout: the directory is walked,
every table is parsed far enough to describe its columns, PDFs are text-mined
when a parser is available, and the task statement is copied verbatim beside the
inventory so the next step works from evidence instead of from a guess.
"""

import argparse
import json
import os

import figlib
from figlib import tabular

TEXT_EXT = (".md", ".txt", ".json", ".csv", ".tsv", ".yaml", ".yml", ".tex",
            ".bib", ".ris", ".svg", ".htm", ".html")
TABLE_EXT = (".csv", ".tsv", ".xlsx", ".xlsm", ".json", ".dat", ".tab", ".txt")

TASK_HINTS = (
    ("figure_type", ("柱状图", "条形图", "bar", "grouped", "fold change")),
    ("error_bars", ("误差", "error bar", "sem", "sd", "标准差", "standard deviation")),
    ("significance", ("显著", "significance", "p<", "p <", "*", "anova", "t-test")),
    ("multipanel", ("面板", "panel", "a/b/c", "多图", "子图")),
    ("journal", ("期刊", "journal", "nature", "science", "cell", "投稿", "submission")),
    ("editable", ("可编辑", "editable", "svg", "矢量", "vector", "illustrator")),
    ("sample_size", ("n =", "样本量", "replicate", "重复")),
)


def _read_text(path, limit=400000):
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
            return fh.read(limit)
    except Exception:
        return ""


def _pdf_text(path):
    try:
        import fitz
    except Exception:
        return None, "PyMuPDF not available"
    try:
        doc = fitz.open(path)
        pages = []
        for page in doc:
            pages.append(page.get_text("text"))
        return "\n".join(pages), None
    except Exception as exc:
        return None, "%s: %s" % (type(exc).__name__, exc)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Inventory the case inputs")
    parser.add_argument("--input", default="/input")
    parser.add_argument("--work", default="/app/work")
    args = parser.parse_args(argv)

    os.makedirs(args.work, exist_ok=True)
    files = []
    for root, dirs, names in os.walk(args.input):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in sorted(names):
            path = os.path.join(root, name)
            files.append({"path": path, "name": name,
                          "rel": os.path.relpath(path, args.input),
                          "bytes": os.path.getsize(path),
                          "ext": os.path.splitext(name)[1].lower()})

    case = None
    for item in files:
        if item["name"] == "case.json":
            try:
                with open(item["path"], "r", encoding="utf-8-sig") as fh:
                    case = json.load(fh)
            except Exception:
                case = None
            break

    task_text = ""
    for item in files:
        if item["name"].lower() in ("task.md", "task.txt", "prompt.md"):
            task_text = _read_text(item["path"])
            break
    if not task_text:
        for item in files:
            if item["ext"] in (".md", ".txt") and item["bytes"] < 200000:
                task_text = _read_text(item["path"])
                break

    tables, materials, notes = [], [], []
    for item in files:
        if item["ext"] == ".pdf":
            text, error = _pdf_text(item["path"])
            if text:
                materials.append({"path": item["path"], "kind": "pdf",
                                  "chars": len(text), "text": text[:60000]})
            else:
                notes.append("PDF %s 未能抽文：%s" % (item["name"], error))
        elif item["ext"] in TABLE_EXT and item["rel"] != "case.json":
            table = tabular.read_table(item["path"])
            if table.n_rows:
                tables.append({"path": item["path"], "name": item["name"],
                               "rows": table.n_rows,
                               "columns": [{"name": c, "unit": table.units.get(c, ""),
                                            "kind": table.kinds.get(c, "")}
                                           for c in table.columns],
                               "preview": [[str(v) for v in row[:6]]
                                           for row in table.raw_rows[:5]]})
            materials.append({"path": item["path"], "kind": "table",
                              "chars": 0, "text": ""})
    tables.sort(key=lambda t: -t["rows"])

    hints = {}
    for key, words in TASK_HINTS:
        hits = [w for w in words if w.lower() in task_text.lower()]
        if hits:
            hints[key] = hits[:4]

    plan_lines = ["# TASK_PLAN", ""]
    plan_lines.append("## 任务原文（节选）")
    plan_lines.append("")
    plan_lines.append("```")
    plan_lines.append((task_text or "(没有找到 task.md)")[:2500])
    plan_lines.append("```")
    plan_lines.append("")
    plan_lines.append("## 输入文件")
    plan_lines.append("")
    plan_lines.append("| 文件 | 大小 | 类型 |")
    plan_lines.append("|---|---|---|")
    for item in files:
        plan_lines.append("| %s | %d B | %s |" % (item["rel"], item["bytes"],
                                                  item["ext"] or "?"))
    plan_lines.append("")
    plan_lines.append("## 数据表")
    plan_lines.append("")
    if tables:
        for table in tables:
            plan_lines.append("### %s（%d 行）" % (table["name"], table["rows"]))
            plan_lines.append("")
            plan_lines.append("| 列 | 类型 | 单位 |")
            plan_lines.append("|---|---|---|")
            for col in table["columns"]:
                plan_lines.append("| %s | %s | %s |" % (col["name"], col["kind"],
                                                        col["unit"] or "-"))
            plan_lines.append("")
            plan_lines.append("前几行：")
            plan_lines.append("")
            for row in table["preview"]:
                plan_lines.append("- %s" % " | ".join(row))
            plan_lines.append("")
    else:
        plan_lines.append("没有找到可读的数据表。若任务要求出图，需先确认数据来源；"
                          "不得凭空编造数值。")
        plan_lines.append("")
    plan_lines.append("## 任务书里出现的要求关键词")
    plan_lines.append("")
    for key, hits in hints.items():
        plan_lines.append("- **%s**：%s" % (key, "、".join(hits)))
    plan_lines.append("")
    plan_lines.append("## 输出合同")
    plan_lines.append("")
    contract = (case or {}).get("output_contract") or {}
    for field in contract.get("fields") or []:
        plan_lines.append("- `%s`" % field)
    if not (contract.get("fields")):
        plan_lines.append("- （case.json 没有声明 output_contract.fields，按题面自述交付）")

    with open(os.path.join(args.work, "TASK_PLAN.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(plan_lines) + "\n")
    with open(os.path.join(args.work, "inputs.json"), "w", encoding="utf-8") as fh:
        json.dump({"input_dir": args.input, "files": files,
                   "case": case, "task_excerpt": task_text[:4000],
                   "hints": hints}, fh, ensure_ascii=False, indent=1)
    with open(os.path.join(args.work, "materials.json"), "w", encoding="utf-8") as fh:
        json.dump({"tables": tables, "documents": materials, "notes": notes,
                   "generator": {"name": "figlib", "version": figlib.__version__}},
                  fh, ensure_ascii=False, indent=1)

    print(json.dumps({"files": len(files), "tables": len(tables),
                      "pdf_text": sum(1 for m in materials if m["kind"] == "pdf"),
                      "contract_fields": len((case or {}).get("output_contract", {})
                                             .get("fields") or []),
                      "notes": notes[:3]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
