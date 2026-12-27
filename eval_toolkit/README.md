# Route 2 盲测与消融 300 DPI 图表 + LaTeX 制表工具箱

100% 离线、零硬编码、零外部付费 API 的 Python 3.10 统计分析与论文级出图/制表工具箱，严格对齐 `metrics_checklist.md` 的 **6+1 核心评估指标**。

## 目录结构

```text
route2_eval_toolkit/
├── eval_metrics.py        # 读取 triage/route2_summary/*_e2e/ablation JSON，汇总 6+1 核心指标
├── plot_figures.py        # 生成 4 张统一浅底学术风 300 DPI PNG + 矢量 PDF 图表
├── export_tables.py       # 导出 Markdown 汇总表与论文 LaTeX booktabs 表格
├── mock_eval_data/        # 标注 MOCK_ONLY 的 15 件仿真自验数据集（含 triage / summary / e2e / ablation）
├── outputs/               # 运行流水线后的输出目录（eval_report.json、figures/、tables/）
├── tests/test_toolkit.py  # pytest 自动化验证（DPI / 字体无告警 / 无负零 / 缺省字段降级）
└── README.md
```

## 快速运行（全链路一键跑通）

```powershell
# 1. 汇总计算 6+1 核心指标
py -3.10 eval_toolkit/eval_metrics.py `
  --input-dir eval_toolkit/mock_eval_data `
  --output eval_toolkit/outputs/eval_report.json

# 2. 生成 4 张 300 DPI PNG + 矢量 PDF 论文图表
py -3.10 eval_toolkit/plot_figures.py `
  --report eval_toolkit/outputs/eval_report.json `
  --out-dir eval_toolkit/outputs/figures

# 3. 导出 Markdown 与 LaTeX booktabs 表格
py -3.10 eval_toolkit/export_tables.py `
  --report eval_toolkit/outputs/eval_report.json `
  --out-dir eval_toolkit/outputs/tables

# 4. 运行 pytest 离线自验
py -3.10 -m pytest eval_toolkit/tests/test_toolkit.py -v
```

> 真实盲测数据就绪后，只需将 `--input-dir` 指向真实结果目录（或分别用 `--triage`、`--summary`、`--e2e`、`--ablation` 指定路径）即可直接复用。

## 对齐 `metrics_checklist.md` 的 6+1 核心指标

| 编号 | 指标 | 统计口径 |
| :--- | :--- | :--- |
| **1. KR-ZW** | 内核重建与拓扑零告警通过率 | `rebuild_errors == 0` 且 `rebuild_warnings == 0` 且水密 B-Rep 有效 |
| **2. DF-Pass** | 确定性工程规格达成率 | 单项确定性检查加权均分 + 全项通过率（`Exact Pass@1`） |
| **3. SFR & UDP** | 静默失效拦截率 & 保护面三项零漂移 | `SFR = 静默失效件 / KR-ZW 通过件`；`UDP` 校验面积/法向/质心三项零偏移 |
| **4. PER@±10%** | 参数扰动改型存活率 | `PER-Rebuild` 与 `PER-Geometry`（缺测时自动降级为 `—` / `---`） |
| **5. ΔDFM** | 可量化 DFM 闭环收益 | 警报削减、Set Cover 装夹削减、EDM 消除率、CADQuote Pro 降幅（全量 Mean + Median） |
| **6. Geom & Asm** | 全局几何保真度与装配门控 | `Volumetric IoU`、`Chamfer Distance (CD)`、装配零干涉与自由度通过率 |
| **+1. Overhead** | 单任务闭环开销 | 交互步数、回滚重试次数、Token 消耗、端到端耗时（s）与 API 成本（USD） |

## 输出图表清单（300 DPI PNG + 矢量 PDF）

1. `fig1_blind_funnel.{png,pdf}`：盲测筛选漏斗与回滚/门禁拦截模式归因分布
2. `fig2_cost_setup_reduction.{png,pdf}`：跨零件家族前后报价降幅与 Set Cover 装夹/EDM 变化对照
3. `fig3_ablation_matrix.{png,pdf}`：消融实验对比（`No Spatial Context` / `No Gate / Rollback` / `Full Route 2`）
4. `fig4_complexity_vs_outcome.{png,pdf}`：几何复杂度（按 CADFit Easy/Med/Hard 分区）与运行耗时/降幅散点分布

## 注意事项
- `mock_eval_data/` 内所有 JSON 均显式标注 `"MOCK_ONLY": true`，仅用于离线自验，切勿混入论文真实实验结果。
- `export_tables.py` 内置负零归一化（严禁出现 `-0.00%` / `-0.0`）与缺失字段降级（Markdown 显示 `—`，LaTeX 显示 `---`）。
