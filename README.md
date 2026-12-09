# figlib — 从源数据表到可投稿图表

一个可被 Agent 调用的 Skill：给一张数据表，产出**可编辑矢量源文件 + 合规导出件 + 图元级溯源**。
每一根柱子、每一个点、每一个箱体都记住自己来自哪一行、哪一列、原始单元格写的什么。

```
data.csv ──▶ 数据模型（图元 + 行号）──▶ 布局 ──▶ 渲染 ──▶ SVG / PDF / PNG
                    │                              │
                    └──── mark_map / EVIDENCE ◀────┴── 29 项阻断检查
```

## 为什么不是"让模型画图"

通用做法是让模型写一段 matplotlib 脚本。它能画得好看，但有三件事做不到，而这三件正是这个 Skill 存在的理由：

1. **数值可回查**：脚本里的 `ax.bar([102.4, 61.2])` 是模型抄进去的字面量，抄错没人知道。这里每个图元都由 `y` 列现算，且校验器会**按图元记录的行号回读源表重算一遍**与图上数值比对（`values_match_source`）。
2. **改数据能重绘**：系列、图例、n、误差线全部由表派生。加一行重复，均值与 SEM 自动变，图例不会与数据脱节。
3. **可编辑且合规**：`svg.fonttype=none` 保 `<text>`，`pdf.fonttype=42` 嵌 TrueType 子集，PNG 像素数按声明 dpi 校验；热图用矢量网格而非 `imshow` 位图，色标也是矢量。

## 安装

```bash
# 必需：Python 3.8+
# 完整后端（推荐）：matplotlib；PDF 字体校验与中文覆盖检查：fontTools
pip install matplotlib fonttools
# 可选：TIFF 导出需要 Pillow
pip install pillow
```

没有 matplotlib 时自动降级为零依赖 SVG 渲染器：只出 SVG，并把 PDF/PNG 在 `result.json` 里标为未落实（`status=partial`）。降级是**如实上报**，不是假装成功。

字体：自动在系统字体目录、`fc-list`、matplotlib 字体表里找**真正覆盖所需字符**的中文字体（用 `fontTools.getBestCmap()` 逐字验证，不靠字体名猜）。可用 `DIAG_FONT=/path/to/font.ttf` 固定。

## 用法

```bash
S=/path/to/chart-skill/resources

python3 $S/scan_inputs.py --input /input --work /app/work
# 写 /app/work/chart_spec.json（唯一需要模型判断的产物）
python3 $S/render.py  --spec /app/work/chart_spec.json --out /app/output \
        --work /app/work --materials /app/work/materials.json --input /input
python3 $S/finalize.py --case /input/case.json --output /app/output --work /app/work
python3 $S/traced.py  --work /app/work --row 7 --data /input/data.csv
```

`render.py` 退出码：`0` 阻断项全过；`2` 有阻断项（按 `checks.json` 修规格重跑）；`3` 画不出（缺数据/缺列/空规格）。

## 支持的图型与数据形态

| 图型 | 数据形态 | 说明 |
|---|---|---|
| `bar` / `grouped_bar` / `stacked_bar` | 长表（一行一个观测）或已汇总表 | 有重复行则聚合成均值；误差按 `sd`/`sem`/`ci95` 或误差列、单元格 `±` |
| `line` | 长表，x 为数或类别 | 数值 x 不会引入负刻度 |
| `scatter` | 长表，一行一点 | 按组着色，可带 y 误差 |
| `box` | 长表 | 四分位 + 1.5×IQR 须线 + 离群点，离群点仍是数据里的真实行 |
| `heatmap` | 宽表（行=实体，列=样本）或长表（`row`+`x`+`y`） | 矢量网格 + 矢量色标 |
| 多面板 | 每个面板可指向不同的表 | 网格布局、面板字母、共享图例 |

数据读取：`.csv/.tsv/.txt`（分隔符自动嗅探）、`.xlsx`（标准库直接解 zip+XML，不依赖 openpyxl）、`.json`。`NA`/`-`/空 视为缺失，不参与聚合，箱线图的 n 也不含缺失行。

## 检查项（29 阻断 + 3 提示）

- **语义**：数据可读、列可解析、图元有来源行、数值与源表重算一致、误差与源表一致、误差含义已声明、轴标题含单位、图例条目=系列数、坐标范围覆盖数据、柱图基线为 0、显著性标注指向真实分组、每个图元记录了源单元格。
- **几何**：文字不溢出画布、面板编号唯一、轴标题存在、每面板有可画内容。
- **导出**：声明格式全部落盘、SVG 是合法 XML 且 `<text>` 保留、按面板分组且 id 唯一、尺寸与声明画布一致、PDF 头尾合法且字体嵌入且非 Type3、PNG 可解码且像素数符合 dpi。
- **提示**：图注 n 与数据一致、文字重叠（≤2 处不阻断）、色彩空间为 RGB（印刷需 CMYK 时另行转图）。

阻断项任一不过 → `status=partial` 并列出 `blocking_failures`，不会把没做完的说成完成。

## 目录

```
chart-skill/
├── SKILL.md                    调用契约与规格字段表
├── README.md                   本文件
├── TEST_RESULTS.md             自检真实输出与修过的缺陷
├── examples/minimal_example.md 一组完整输入 + 实测输出
├── environment/resources.yaml  文件清单、依赖、版本
└── resources/
    ├── scan_inputs.py          读输入，出 TASK_PLAN.md / materials.json
    ├── render.py               规格 + 数据 → 图 + checks.json + mark_map
    ├── finalize.py             绑定合同字段，写 result.json / REPORT.md / EVIDENCE.csv
    ├── traced.py               行号/数值/图元 三向反查
    ├── selftest.py             24 项真跑断言
    └── figlib/
        ├── tabular.py          读表、单位拆分、`mean ± sd` 单元格解析
        ├── spec.py             规格归一化、期刊预设、调色板
        ├── model.py            数据 → 图元（含行号与原始单元格）
        ├── layout.py           面板网格、坐标范围、边距（按文字实测预留）
        ├── mplout.py           matplotlib 绘制与导出
        ├── svgout.py           零依赖 SVG 兜底
        ├── validate.py         29 项阻断检查
        ├── fonts.py            字形覆盖验证的字体发现
        └── geom.py             文本度量（按 pt 计算）
```

## 限制（如实说明）

- 不做统计检验：p 值、方差分析、多重比较校正都不计算；`**` 这类标记由作者在规格里声明，本 Skill 只保证它指向真实分组且不压数据。
- 只能从**表格**出图。若案例只给一张位图要求"照着重画"，无法反推原始数值——此时应重建数据表再出图，并在 `uncertainty` 说明。
- EPS/TIFF 依赖 matplotlib 与 Pillow；缺失时在合同字段里标为未落实。
- 色彩空间固定 RGB。需要 CMYK 的印刷稿须在导出后另行转换，`checks.json` 的 `color_space` 会提示。
- 极密分类（>30 组）时标签仍需人工决定是否换图型；`text_no_overlap` 会给出提示。

## 自查

```bash
python3 resources/selftest.py          # 24 项断言；无 matplotlib 时自动收窄为 23 项
python3 resources/selftest.py --keep   # 保留临时工作区以便看产物
```
