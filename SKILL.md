---
name: sci-data-figure-compiler
description: Source-bound scientific data-figure compiler. Use whenever a task supplies a data table and asks for a publication figure or a style/label edit of one - grouped or stacked bars, line/kinetics, scatter, box, heat map, or a multi-panel figure - with an editable vector source plus print-ready exports. Every drawn mark remembers the rows, columns and raw cells it came from, so a reviewer can go from a bar to a spreadsheet row and back. Triggers 科研数据图表, 柱状图, 条形图, 折线图, 散点图, 箱线图, 热图, 多面板, 误差线, 显著性标注, figure, chart, bar plot, line plot, scatter, boxplot, heatmap, error bars, editable figure.
---

# 科研数据图表编译器

把「源数据表 → 图元 → 可编辑矢量图 → 合规导出件」做成一条确定性流水线。模型只做一件需要判断的事：**说清哪一列画成哪个通道**（x / y / 分组 / 误差），写成 `chart_spec.json`；取数、聚合、布局、绘制、导出、核验全部由脚本完成。

产出恒定：`figure.svg`（文字仍是 `<text>`，可在 Illustrator/Inkscape 改字改色）、`figure.pdf`（TrueType 子集嵌入，文字可选中）、`figure.png`（按声明 dpi），另加 `EVIDENCE.csv` 与 `result.json`（每个图元 → 源表行号与单元格原文）。

## 何时用

- 给一张表（csv/tsv/xlsx/json）或一份含表的 PDF，要求画柱状图/折线图/散点图/箱线图/热图/多面板图。
- 已有图稿要改：改配色、改轴范围、改分组顺序、改显著性标注、换目标期刊尺寸——改 `chart_spec.json` 后重跑，数据对应关系不丢。
- 要求「图上的每根柱子能对上源数据」「误差线必须说明是 SD 还是 SEM」「导出可编辑矢量」。

不适用：统计检验方法的选择与 p 值计算（本 Skill 只画数据，不算统计量）、机制示意图/流程图（无数据坐标）、海报版式与插画。

## 三条命令

```bash
SKILL_DIR="/skills/weekly-skill"
[ -f "$SKILL_DIR/resources/render.py" ] || SKILL_DIR="$(cd "$(dirname "$(find /skills /app -maxdepth 5 -name render.py 2>/dev/null | head -1)")/.." && pwd)"
S="$SKILL_DIR/resources"

# 1. 读真实输入：产出 work/inputs.json、work/materials.json、work/TASK_PLAN.md
python3 "$S/scan_inputs.py" --input /input --work /app/work

# 2. 写 /app/work/chart_spec.json，然后渲染 + 自检（退出码 0 全过 / 2 有阻断 / 3 画不出）
python3 "$S/render.py" --spec /app/work/chart_spec.json --out /app/output \
        --work /app/work --materials /app/work/materials.json --input /input

# 3. 绑定官方合同字段，写 result.json / REPORT.md / EVIDENCE.csv
python3 "$S/finalize.py" --case /input/case.json --output /app/output --work /app/work

# 反查（可选）：从行号或数值找回图元
python3 "$S/traced.py" --work /app/work --row 7 --data /input/data.csv
```

## Step 1：写 `chart_spec.json`

先读 `work/TASK_PLAN.md`（含列名、类型、单位、前几行）和 `work/materials.json`。**列名照抄，不要翻译**——取数按列名精确匹配。

最小骨架：

```json
{
  "figure": {"id": "figure03A", "preset": "nature_single",
             "caption": "Tumor volume (mean ± SEM, n = 4 per group)."},
  "data":   {"file": "tumor.csv"},
  "panels": [
    {"id": "A", "kind": "grouped_bar",
     "x": "genotype", "y": "tumor volume (mm^3)", "group": "treatment",
     "error": "sem",
     "ylabel": "Tumor volume (mm³)", "xlabel": "Genotype",
     "annotations": [{"type": "significance",
                      "pairs": [["vehicle:WT", "vehicle:KO"]], "text": "**"}]}
  ]
}
```

字段表：

| 位置 | 字段 | 说明 |
|---|---|---|
| figure | `preset` | `nature_single`(89mm) / `nature_double`(183mm) / `science_single`(55mm) / `cell_single`(85mm) / `thesis`(150mm) / `slide`(240mm) |
| figure | `width_mm` / `height_mm` | 覆盖预设宽度；给了 `height_mm` 就严格按它出图 |
| figure | `dpi` | 默认 600；PNG 像素 = mm/25.4×dpi，导出后按此校验 |
| figure | `formats` | 默认 `["svg","pdf","png"]`，可加 `eps`/`tiff`；只出声明过的格式 |
| figure | `caption` | 图注；里面写 `n = 6` 会与数据里的重复数比对 |
| figure | `grid` | `[行, 列]`；不给则 1 图 1 列、2–4 图 2 列 |
| panel | `kind` | `bar` / `grouped_bar` / `stacked_bar` / `line` / `scatter` / `box` / `heatmap` |
| panel | `x` / `y` / `group` | 列名；`y` 是数值列，`group` 是系列列 |
| panel | `error` | `sem` / `sd` / `ci95`（按重复行算），或写一个误差列名，或留 `none`；单元格写成 `102.4 ± 8.1` 时自动取 ± 值 |
| panel | `data` | 本面板单独用另一张表（多面板常见） |
| panel | `ylabel` / `xlabel` | 轴标题；不给则由列名与单位自动拼 |
| panel | `ylim` / `xlim` / `baseline` / `logy` | 轴控制；柱图默认基线 0 |
| panel | `sort` | `value` 按总量降序；默认按数据出现顺序 |
| panel | `annotations` | `{"type":"significance","pairs":[["A","B"]],"text":"**"}`；`y` 不给则自动放在数据之上 |
| heatmap | `x` + 数值列 | 宽表：`x` 是行标签，所有数值列成为列；长表则再给 `row` 与 `y` |

## 三条硬规则

1. **数值只能来自数据表**：柱高、点位、箱体、热图格子全部由 `y` 列算出，规格里不许出现手写数值。误差线必须声明含义（`sem`/`sd`/`ci95`/误差列/单元格 ±），否则 `error_definition_declared` 阻断。
2. **图和图例都由数据派生**：系列名取自 `group` 列的唯一值，图例条目数必须等于系列数；同一组系列在多面板里只出一个图例（`legend_shared_from`）。
3. **轴必须诚实**：柱图基线 0；坐标范围必须包住数据与误差线；`day` 这类数值轴不引入负刻度；y 轴标题必须带源字段的单位。

## 检查项（29 项阻断 + 3 项提示）

| 组 | 阻断项 | 修法 |
|---|---|---|
| 语义 | `data_read` `columns_resolve` `marks_from_data` `values_match_source` `row_indices_valid` `errors_match_source` `error_definition_declared` `axis_units_present` `legend_matches_series` `axis_range_covers_data` `bar_baseline_zero` `significance_targets_exist` `mark_cells_recorded` | 看 `checks.json` 里 `detail`，多数是列名写错或 `error` 未声明 |
| 几何 | `text_in_canvas` `panel_tags_unique` `axis_labels_present` `categories_drawn` | 缩短标签、减少分类、加 `width_mm` |
| 导出 | `export_*` `svg_valid` `svg_text_editable` `svg_layers` `svg_size_matches` `pdf_valid` `pdf_fonts_embedded` `pdf_text_selectable` `png_valid` `png_dpi_matches` | 多为环境缺 matplotlib，见下方兜底 |

提示项（进 `uncertainty`，不阻断）：`caption_n_matches`、`text_no_overlap`（≤2 处）、`color_space`。

`values_match_source` 会**独立重算**每个图元：按图元记录的行号回读源表，重新求均值/中位数，与图上数值比对。所以聚合写错不可能自查通过。

## 改图 / 改数据后重绘

- 改样式、配色、轴范围、标注：只改 `chart_spec.json`，重跑第 2、3 步；`mark_map` 行号不变，图注里的 n 会自动与数据核对。
- 数据更新：直接用新表覆盖同名文件重跑；系列、图例、误差、n 全部跟着变。
- 需要留修改记录：把上一版规格存成 `work/chart_spec.prev.json`，`finalize.py` 会把它与本版的差异写进 `result.json.change_record` 与 `REPORT.md`。

## 环境与兜底

| 情况 | 行为 |
|---|---|
| 有 matplotlib | 全格式输出（SVG/PDF/PNG，声明了才出 EPS/TIFF） |
| 没有 matplotlib | 自动切到零依赖 SVG 渲染器，只出 SVG；`export_pdf`/`export_png` 在 `result.json` 里**如实标为未落实**，`status=partial`。绝不假装出过 PDF |
| 没有 fontTools | 字体按家族名选择，`provenance.font.verified=false` 并写入 `uncertainty` |
| 中文标签 | 用 fontTools 逐字验证字形覆盖后再用；无覆盖时 `status` 与 `uncertainty` 会说明可能出方框 |
| 缺列 / 类型写错 / 空规格 / 数据文件不存在 | 退出码 3，不生成空图，`checks.json` 指出具体哪一列/哪个字段 |

**预算纪律**：`render.py` 一次约 2–4 秒。规格改一轮就重跑一次，最多修两轮；剩余问题写进 `uncertainty` 后交付。

## 交付清单

- `figure.svg`（可编辑文字、按面板分组、组 id 唯一）
- `figure.pdf` / `figure.png`（字体嵌入、dpi 与声明一致）
- `result.json`（`case_id`、合同字段、`status`、`uncertainty`、`change_record`）
- `EVIDENCE.csv`（每个图元：数值、误差、n、源行号、源单元格）
- `REPORT.md`（面板表、图元溯源前 12 条、阻断项、限制）

## 兜底 result.json（无数据时）

```json
{"case_id": "<case_id>", "status": "unable",
 "status_reason": "输入里没有可读的数据表，未生成图件",
 "unresolved_contract_fields": ["editable_source", "export_pdf", "export_png"],
 "uncertainty": ["需要提供源数据表；不得凭空编造数值"]}
```
