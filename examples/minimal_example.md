# 最小调用示例

> **这是一组示例，不是正式案例结果。** 输入是构造的演示数据，输出是本仓库跑出来的真实文件。
> 正式案例由平台提供，本 Skill 不内置任何答案。

## 1. 输入

`input/tumor.csv`（4 组 × 4 只小鼠，一行一个观测）：

```csv
genotype,treatment,mouse_id,tumor volume (mm^3)
WT,vehicle,M01,102.7
WT,vehicle,M02,109.6
WT,vehicle,M03,103.0
WT,vehicle,M04,102.2
WT,drug,M05,61.0
...
KO,drug,M16,47.0
```

`input/task.md`：

```
用 tumor.csv 画分组柱状图，误差线用 SEM，在 vehicle 组的 WT 与 KO 之间标 **。
交付可编辑 SVG、600 dpi 的 PDF 与 PNG，图注写 n = 4。
```

`input/case.json`：

```json
{"case_id": "example-fig03a",
 "output_contract": {"fields": ["editable_source", "export_pdf", "export_png",
                                "mark_map", "evidence_map"]}}
```

`chart_spec.json`（唯一需要人/模型判断的产物）：

```json
{"figure": {"id": "figure03A", "preset": "nature_single",
            "caption": "Tumor volume (mean ± SEM, n = 4 per group)."},
 "data":   {"file": "tumor.csv"},
 "panels": [{"id": "A", "kind": "grouped_bar",
             "x": "genotype", "y": "tumor volume (mm^3)", "group": "treatment",
             "error": "sem",
             "ylabel": "Tumor volume (mm³)", "xlabel": "Genotype",
             "annotations": [{"type": "significance",
                              "pairs": [["vehicle:WT", "vehicle:KO"]], "text": "**"}]}]}
```

注意：规格里没有任何手写数值。`tumor volume (mm^3)` 是列名，`sem` 是误差含义，
`vehicle:WT` 是"treatment=vehicle 的 WT 柱"。

## 2. 调用

```bash
S=/path/to/chart-skill/resources
python3 $S/scan_inputs.py --input input --work work
python3 $S/render.py  --spec chart_spec.json --out out --work work \
        --materials work/materials.json --input input
python3 $S/finalize.py --case input/case.json --output out --work work
```

三次命令的输出：

```
{"files": 3, "tables": 1, "pdf_text": 0, "contract_fields": 5, "notes": []}
{"status": "ok", "renderer": "matplotlib", "checks": 32, "passed": 32,
 "blocking": [], "exit": 0}
{"status": "complete", "contract_complete": true, "unresolved": [],
 "blocking": [], "formats": ["svg", "pdf", "png"]}
```

## 3. 实际产出

```
out/
├── figure.svg     10,171 B   13 个 <text>，0 个 <image>，按 panel-A/marks-A-* 分组
├── figure.pdf     19,645 B   2 个 TrueType 子集字体流（/FontFile2），文字可选中
├── figure.png     65,070 B   2102 × 1824 px @600 dpi（= 89.0 × 77.2 mm）
├── result.json    14,242 B   合同字段全部落实，32 项检查全过
├── EVIDENCE.csv    1,776 B   4 行，每个图元一行
└── REPORT.md                 人读报告：面板表 + 溯源前 12 条 + 限制
```

`result.json` 里的第一条证据：

```json
{"mark": "A/vehicle/WT", "panel": "A",
 "value": 104.375, "error": 1.7494642036920884, "error_kind": "sem", "n": 4,
 "data_file": "tumor.csv", "data_rows": [1, 2, 3, 4],
 "y_column": "tumor volume (mm^3)",
 "raw_cells": [{"genotype": "WT", "tumor volume (mm^3)": "102.7", "treatment": "vehicle"},
               {"genotype": "WT", "tumor volume (mm^3)": "109.6", "treatment": "vehicle"},
               {"genotype": "WT", "tumor volume (mm^3)": "103.0", "treatment": "vehicle"},
               {"genotype": "WT", "tumor volume (mm^3)": "102.2", "treatment": "vehicle"}]}
```

核对：`(102.7 + 109.6 + 103.0 + 102.2) / 4 = 104.375`；`sd = 3.4989`，`SEM = 3.4989 / √4 = 1.7495`。
图上那根柱子画的就是 104.375，误差线画的就是 1.7495——不是抄的，是算的，而且校验器会自己再算一遍。

## 4. 反查

```bash
python3 $S/traced.py --work work --row 3 --data input/tumor.csv
```

```json
{"query": {"row": 3}, "matches": 1,
 "marks": [{"mark": "A/vehicle/WT", "value": 104.375, "n": 4, "data_rows": [1,2,3,4],
            "y_column": "tumor volume (mm^3)"}],
 "source_line": "WT,vehicle,M03,103.0"}
```

反过来也行：`--value 104.375` 会找回这根柱子，`--mark A/vehicle/WT` 会列出它引用的 4 行。

## 5. 改数据 / 改样式之后

- **只改样式**（配色、轴范围、标注文字）：改 `chart_spec.json` 重跑，`data_rows` 不变，图注里的 `n = 4` 仍与数据一致。
- **数据更新**（例如 KO/drug 多一只小鼠）：覆盖 `tumor.csv` 重跑，`n` 变 5、均值与 SEM 自动重算、图例与柱子跟着变。
- **留修改记录**：把上一版规格存成 `work/chart_spec.prev.json`，`finalize.py` 会把差异写进 `result.json.change_record` 与 `REPORT.md`。

## 6. 这个示例能证明什么、不能证明什么

能证明：源数据 → 图元 → 可编辑矢量 → 合规导出这条链路真实跑通；每个图元可回查；
同一规格重跑逐字节一致；改数据会重绘。

不能证明：统计结论成立（本 Skill 不做检验）；这张图符合某本期刊的具体排版细则
（预设只覆盖列宽、字号、线宽、dpi 这些通用参数）。
