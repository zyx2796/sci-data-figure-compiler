# 自检结果

真实运行记录，不是描述。命令：

```bash
python3 resources/selftest.py            # 完整后端（matplotlib 3.11 / fontTools 4.69 / Pillow 13）
python3 resources/selftest.py            # 纯标准库环境（无 matplotlib）
```

## 完整后端：24 项断言全过

```
figlib 1.0.0  selftest  (backend: matplotlib)
  PASS  柱状图：4 个图元，状态 complete，合同字段全部落实
  PASS  柱状图：全部阻断检查通过（32 项）
  PASS  柱状图：文字仍是 <text>，按面板分组，组 id 唯一
  PASS  柱状图：PDF 字体以 TrueType 子集嵌入
  PASS  柱状图：图元数值 = 所引 4 行的均值，行号与 n 可核验
  PASS  柱状图：SEM 与源数据重算一致
  PASS  柱状图：图例条目等于数据里的两个系列
  PASS  柱状图：同一规格重跑，SVG 逐字节一致（可复现）
  PASS  柱状图：数据加一行后 n 与均值自动重算（改数据能重绘）
  PASS  双面板：面板编号沿用 id（B/C），状态 complete
  PASS  双面板：系列由数据派生为 chow/HFD
  PASS  折线：x 轴没有出现负刻度（day 不会从 -10 起）
  PASS  双面板：SVG 里两个面板各自成组
  PASS  热图：全部图元为矢量，无内嵌位图，中文以 <text> 呈现
  PASS  双表：每个面板的图元记住各自的源文件
  PASS  箱线图：n=4（NA 未被计数），离散度标为 IQR
  PASS  导出：只生成声明的 svg/png，未冒充 pdf
  PASS  缺列：退出码 3、不崩、不出图，并指出缺的是哪一列
  PASS  空规格：退出码 3，明确说明没有面板
  PASS  类型全错：退出码 3，逐条记录修正而不是抛异常
  PASS  声明的数据文件不存在：退出码 3，不偷偷改用同目录里的其他表
  PASS  截断的 y 轴：被判为阻断项 axis_range_covers_data
  PASS  未知合同字段：如实列为未落实并降为 partial，不假装完成
  PASS  只声明 svg 时不会凭空出现 PDF，合同字段同步标为未落实

ALL 24 SELF-TESTS PASSED
```

## 纯标准库环境：23 项断言全过（按能力收窄）

没有 matplotlib 时不硬要求 PDF，而是断言"如实降级"：

```
figlib 1.0.0  selftest  (backend: SVG fallback only)
  PASS  柱状图（无 matplotlib）：如实降级为 partial，PDF/PNG 标为未落实
  PASS  柱状图（无 matplotlib）：唯一阻断项是没生成的 PDF/PNG，其余 26 项通过
  ...
ALL 23 SELF-TESTS PASSED
```

也就是说：降级路径不会让 `status` 变成 `complete`，也不会在 `unresolved_contract_fields` 里漏掉 `export_pdf`/`export_png`。

## 三个案例的实测数据

| 案例 | 图型 | 检查项 | 阻断 | 画布 | 图元 | 产物 |
|---|---|---|---|---|---|---|
| case1 | 分组柱状图 + SEM + 显著性括号 | 32 | 29 | 89 × 77.2 mm @600dpi | 4 | svg 11,982 B / pdf 19,709 B / png 2102×1824 |
| case2 | 双面板：折线 + 散点 | 32 | 29 | 183 mm 双栏 | 12 | svg 全矢量，两面板分组 |
| case3 | 热图 + 箱线图（中文、缺失值、双表） | 28 | 25 | 150 × 62.5 mm @300dpi | 28 | svg 49,669 B，0 个 `<image>` |

case3 的关键点：热图 28 个格子全是 `<path>` 矢量，色标也是矢量；中文行名（`肿瘤坏死因子 TNF-α`、`凋亡相关 BAX`）完整显示，`NA` 不计入箱线图 n。

## 开发中修掉的真实缺陷（都由实际出图或断言暴露，不是猜的）

| 现象 | 根因 | 修法 |
|---|---|---|
| 刻度与 y 轴标题跑到画布外 | 布局算了 `col_need` 却没加进 x 坐标，第 0 列从 0 起 | `x = sum(col_need[:col+1]) + …` |
| SVG 里没有面板分组，`svg_layers` 失败 | matplotlib 不输出未设置的 gid | 给 axes / 图元容器 / 轴标题分别设唯一 gid |
| PDF 被误判"文字已转曲" | 用字节 `Tj` 判断，但内容流是 Flate 压缩 | 改判 `/Type3` 字体 |
| 22 段文字互相"重叠" | `set_xticklabels` 留下的 detached Text 报 1×1 包围盒在原点 | 过滤退化包围盒并按 (文本, 盒) 去重 |
| 热图在 SVG 里变成内嵌位图 | `imshow` 必然嵌图 | 改 `pcolormesh`；色标也自绘 128 段矢量 |
| 中文行名被左侧裁掉 | 热图的"刻度"是文字不是数字，宽度未计入边距 | 按最宽行标签算左边距 |
| 旋转刻度被判定互相重叠 | 旋转文本的轴对齐包围盒必然相交 | 旋转项只查画布越界，不查 AABB 重叠 |
| 面板 B/C 被改成 A/B | 默认字母覆盖了声明 id | id 是短字母时沿用 id |
| `day` 轴出现 −10 刻度 | 数值轴套用了外扩的 nice ticks | 范围收紧到数据并过滤刻度 |
| 声明的数据文件不存在却出了图 | 回退到目录里最大的表 | 声明了就必须存在，否则 `no_data` 退出 3 |
| 空规格仍产出空画布 | 没有早停 | 无面板时只写诊断，退出 3，不出图 |
| 两个面板重复同一个图例 | 每个面板各自画 | 相同系列集共用首个图例并记录来源 |
| 箱线图图元的 `data_file` 写成主表 | 溯源用了全局数据路径 | 逐面板记录自己的源文件 |
| 溯源单元格里混入 `sem` 这种关键词 | 构造证据时把 error kind 也当列名 | 只记真实存在的列 |
| 旋转标签仍拥挤 | 旋转后未调字号 | 旋转标签字号 ×0.86 |

## 未覆盖的部分

- 没有真实论文 PDF 附表的端到端案例：`scan_inputs.py` 会抽 PDF 文本，但把它变成结构化表格仍需模型判断，自检没有断言这一环。
- 不验证统计正确性（p 值、检验选择），只验证"图上标的内容与数据一致"。
