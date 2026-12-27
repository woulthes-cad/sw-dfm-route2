<div align="center">

# sw-cad-agent（Route 2）：面向原生 SolidWorks 2026 的神经符号 B-Rep DFM/ECO 自动改型闭环

**零硬编码 B-Rep 几何探针 · ECO 语义去噪 · 确定性 SolidWorks COM 零漂移硬门禁**

[English](README.md) | **简体中文** · [v1.0→v1.1 演进报告](docs/V1_0_VS_V1_1_EVOLUTION.md) · [离线验货看板](dashboard/swagent_dashboard.html) · [第三方协议声明](THIRD_PARTY_NOTICES.md)

[![SolidWorks 2026 COM](https://img.shields.io/badge/CAD-SolidWorks%202026%20COM-E31937?style=flat-square)](#系统架构)
[![Python 3.10](https://img.shields.io/badge/Python-3.10-3776AB?style=flat-square)](#快速复现)
[![Offline Tests](https://img.shields.io/badge/Offline%20Tests-86%20Passed-16A34A?style=flat-square)](#快速复现)
[![Blind Pool](https://img.shields.io/badge/Blind%20Pool-33%20Wild%20Parts-2563EB?style=flat-square)](#1-33-件外部盲测演进v10-08d6b44-vs-v11-b5992cf)
[![License: MIT](https://img.shields.io/badge/License-MIT-0F172A?style=flat-square)](LICENSE)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25676940.svg)](https://doi.org/10.5281/zenodo.25676940)

</div>

<!-- DEMO_VIDEO_SLOT -->
> **24 秒 1080p 真动效演示视频**：[`assets/demo/route2_demo.mp4`](assets/demo/route2_demo.mp4) *(H.264 1080p @ 30fps，含 Before/After 卷帘特写、20%→0% SFR 消融高亮、看板真图实录)* · **英文技术报告**：[LaTeX 源码](docs/tech_report/route2_tech_report.tex) | [Markdown 版](docs/tech_report/route2_tech_report.md)

---

## 核心痛点与项目定位

现有 Text-to-CAD 与 CAD Agent 研究多聚焦于**从零建模**或 **CadQuery 脚本级修改**，缺少确定性拓扑零漂移保护与闭环 CNC 报价验证。真实制造现场面临的是另一类更严苛的工程问题：**在严格工程变更单（ECO）约束下，对已有原生 `.SLDPRT` 零件执行三轴 CNC 降本改型**，同时绝对不能静默破坏装配孔系、基准面或紧固件防转槽。

`sw-cad-agent`（Route 2）直接补齐三大工程与学术空白：
1. **原生 SolidWorks 2026 COM 已有件 ECO 改型**：直接操作原生特征树，零零件名/零特征名硬编码（AST 静态审计强制约束），天然通吃**英/中/俄**三种原生特征树命名。
2. **确定性 B-Rep 零漂移硬门禁**：内核重建零报错（`KR-ZW = 100%`）只是必要条件而非充分条件——10 件真机消融证明，缺少保护面三项门禁（面数 + 表面积 + 圆柱半径）时静默拓扑破坏率高达 **20.0%**，开启门禁后压至 **0.0%**。
3. **精确 6 轴 Set Cover 装夹与闭环报价**：穷举 $2^6=64$ 精确最小集合覆盖估算装夹次数，接入双 SHA-256 校验只读 `CADQuote Pro` 闭环量化成本（`CNY`）。

---

## 系统架构

```mermaid
flowchart LR
    A["原生 .SLDPRT<br/>（仅操作临时副本）"] --> B["1. 通用 B-Rep 探针<br/>（无头 COM + SHA-256 绑定）"]
    B -->|"多实体 / 车削回转体"| OOS["工艺域干净拦截<br/>（0 API，不进三轴铣削报价）"]
    B -->|"0 告警 / 六角防转槽受保护"| CLN["ELIGIBLE_CLEAN<br/>（0 API）"]
    B -->|"在域告警 + 空间/孔几何摘要"| C["2. ECO 语义去噪器<br/>（deepseek-flash, temp=0, 三态互斥枚举）"]
    C -->|"KEEP_PROTECTED / ALLOW_CORNER_RELIEF / ALLOW_SUPPRESS"| D["3. 确定性执行与多道门禁<br/>（装夹收益门禁 · FeatureFillet3(195) · 三项漂移回滚）"]
    D --> E["改型后复扫 + CADQuote Pro (CNY)<br/>+ 渲染解耦一次性副本出图"]
```

- **第一层（`src/route2/generic_brep_probe.py`）**：纯几何扫描小凹圆角、深腔长径比、90° 内凹竖向尖角（`h >= 3.0 mm`）、纯圆孔候选、同轴六角螺母防转槽（`FASTENER_HEX_POCKET`）及车削回转体（`OUT_OF_SCOPE_LATHE`）；支持无头探针与 `--probe-in` SHA-256 缓存复用。
- **第二层（`src/route2/eco_semantic_denoiser.py`）**：将几何告警、纯通用 B-Rep 空间/孔摘要与 ECO 文本映射为三态互斥权限（`KEEP_PROTECTED` / `ALLOW_CORNER_RELIEF` / `ALLOW_SUPPRESS`），对抑制执行 Strict Opt-In，对纯孔与六角防转槽默认保护。
- **第三层（`src/route2/route2_pipeline.py`）**：确定性分流径向尺寸放大、原生 `FeatureFillet3(195)` 清根倒圆或减装夹抑制；执行 Set Cover 装夹边际收益硬门禁与三项保护面防漂移自动回滚；将 `engineering_status` 与非致命 `render_warnings` 彻底解耦。

---

## 实机评测结果（SolidWorks 2026 COM）

以下全部数字与 [`benchmarks/results/v1_1_b5992cf.json`](benchmarks/results/v1_1_b5992cf.json)、[`benchmarks/results/ablation_summary.json`](benchmarks/results/ablation_summary.json) 及 [`benchmarks/tables/summary_tables.md`](benchmarks/tables/summary_tables.md) / [`paper_tables.tex`](benchmarks/tables/paper_tables.tex) 严格一致。

### 1. 33 件外部盲测演进：`v1.0 (08d6b44)` vs `v1.1 (b5992cf)`

> **样本池口径披露**：33 件外部开源原生 `.SLDPRT` 横跨 **14 个全新开源仓库** + `bhowiebkr/PrintNC_Solidworks` 仓库内 **4 个未见新件**（与开发基准零零件重叠），原生特征树覆盖**俄/英/中**三种语言，全程零硬编码。

| 核心指标 | `v1.0 (08d6b44)` 严格零样本盲测 | `v1.1 (b5992cf)` 同池复测（Same-Pool Regression） | 变化说明 |
|---|---:|---:|---|
| 外部盲测入池总数 | 33 | 33 | 样本与冻结中立 ECO 完全一致 |
| 初筛漏斗（`告警 / 干净 / 多实体 / 车削`） | `25 / 6 / 2 / 0` | `23 / 7 / 2 / 1` | `B05` 六角槽转干净；`B16` 拦截为 `OUT_OF_SCOPE_LATHE` |
| 外围误杀与超时（`FAILED_OR_TIMEOUT`） | **9** | **0** | **9/9 (100.0%) 全部救回**（渲染解耦 + 无头探针复用） |
| `KR-ZW`（全盲测闭环完成率） | `16/25`（**64.0%**） | **`23/23`（100.0%）** | **+36.0 pp** |
| `UDP`（三项保护面零漂移率） | `16/16`（100.0%） | **`23/23`（100.0%）** | 23 件完成样本中三项保护指标均未观察到超阈值漂移 |
| 有效降本件数（`>0%`） | 8 | 7 | `-3` 误改纠偏（`B05/B08/B16`），`+2` 新救回（`B2_12/B2_14`） |
| 有效降本件均值 / 中位数 | `50.47%` / `54.52%` | **`48.76%` / `54.37%`** | 剔除 3 件虚高误改后仍保持 ~48.8% 真实降本 |
| 全部完成件均值 / 中位数 | `25.24%` / `12.05%` | **`14.84%` / `0.00%`** | 9 件救回件以安全保护/无操作件为主，分母由 `16→23` |
| 装夹减少件数 / EDM 消除率（完成件） | `2` / `7/8` (87.5%) | `2`（`B10`, `B2_12`）/ `6/9` (66.7%) | `B2_12` 新救回 `2→1` 装夹，`B2_14` 新救回消 EDM |
| 33 件全流程墙钟耗时 | `>60 min`（含 5×`>300s` 超时） | **`24m38s`**（`1,477.85s`） | pipeline 阶段全部 `<85s`；含探针+去噪最长端到端 `B2_08` 为 **`106.33s`**；63 特征 `B04` pipeline `64.17s` / e2e `92.44s` |

*5 件开发基准零回退验证（`v1.1` vs `v1.0`）*：**5/5 `SUCCESS`**，逐件 **0.00% 偏差**（`P6 -58.83%`、`P5 -58.21%`、`P4 -59.28%`、`printnc_z_motor_mount -49.60%`、`gearbox_housing -3.98%`），0 漂移、0 渲染告警。

### 2. 10 件真机消融矩阵（冻结于 `v1.0 / 08d6b44`）

固定 10 件消融池（5 件开发基准 + 5 件 Batch 1 盲测件），SolidWorks 2026 实机运行：

| 消融组 | KR-ZW（内核重建） | UDP（保护面零漂移） | SFR（静默破坏率 ↓） | 均值降幅 | 装夹净减 | EDM 消除 | 核心结论 |
|---|---:|---:|---:|---:|---:|---:|---|
| **`Full Route 2`** | 100.0% (10/10) | **100.0% (10/10)** | **0.0% (0/10)** | 46.96% | 5 | 8/8 (100%) | 零漂移保护与降本兼得 |
| `Ablation_NoSpatial` | 100.0% (10/10) | 100.0% (10/10) | 0.0% (0/10) | 46.96% | 5 | 8/8 (100%) | 移除包围盒、空间范围、驱动尺寸及孔摘要后，10 件样本的 42 项裁决未观察到变化（见 [`ablation_nospatial_decisions.json`](benchmarks/results/ablation_nospatial_decisions.json)）；当前 10 件样本规模尚不足以单独剥离各空间字段的独立贡献 |
| **`Ablation_NoGates`** | 100.0% (10/10) | **80.0% (8/10)** | **20.0% (2/10)** | 46.97% | 5 | 8/8 (100%) | **内核重建 10/10 绿灯但暴露 2/10 真实静默破坏**：`P6`（`M3 螺纹孔1` 面数 `3→5`）与 `B07`（`Вырез-Вытянуть8` 面数 `5→3`、面积 `-53.3%`） |

### 3. 真实门禁拦截实战记录（`v1.1` 盲测池）

`v1.1` 盲测中共有 3 个陌生工业件触发保护面防漂移自动回滚，全部以 **0 漂移** 安全收口：

| 零件 ID | 回滚次数 | 触发动作与拦截原因 | 最终工程状态与结果 |
|---|---:|---|---|
| `B07_joystick_lever_arm` | 3 | `Скругление18` → `Вырез-Вытянуть8`（`face count drift` ×1、`area drift` ×2） | `SUCCESS` · `-50.18%`（EDM 消除，0 漂移） |
| `B2_08_go2_arc_swiss`（Unitree GO2） | 6 | `圆角5`（×3）、`圆角6`（×3）→ `切除-拉伸4`（`area drift`） | `SUCCESS` · `0.00%`（`SAFE_NOOP_OR_ALL_PROTECTED`，0 漂移） |
| `B2_09_go2_lidar_support`（Unitree GO2） | 3 | `圆角1`（×3）→ `切除-拉伸2`（`area drift`） | `SUCCESS` · `0.00%`（`APPLIED_ZERO_COST_DELTA`，0 漂移） |

---

## 论文级图表与实机对比画廊

### 300 DPI 评测主图（`v1.1`，`CNY`）

| 盲测筛选漏斗与归因（`N=33 → 23/23`） | 跨家族配对报价与 EDM 降幅（`CNY`） |
| :---: | :---: |
| ![盲测漏斗](assets/figures/PAPER_01_blind_funnel.png) | ![报价与装夹](assets/figures/PAPER_02_cost_setup.png) |
| **10 件真机消融矩阵（`SFR 20% → 0%`）** | **特征复杂度 vs 耗时与降幅（`N=23`）** |
| ![消融矩阵](assets/figures/PAPER_03_ablation.png) | ![复杂度散点](assets/figures/PAPER_04_complexity.png) |

### 精选 SolidWorks 2026 前后对比画廊

| 案例 | 实机成绩与工程核验 | 前后对比图 |
|---|---|---|
| **1. `P4_servo_bearing_housing`** | `-59.28%` · 12 处竖向尖角清根，底面倒角抑制（装夹 `3→2`），0 漂移 | ![P4](assets/cases/case_01_P4_bearing_housing.png) |
| **2. `P6_reducer_base`** | `-58.83%` · 内腔圆角 `R1→R8` + 装夹 `4→3`；精确拦截并回滚 `M3` 螺纹孔漂移 | ![P6](assets/cases/case_02_P6_reducer_base.png) |
| **3. `printnc_z_motor_mount`** | `-49.60%` · 内部方腔竖向尖角补加圆角（EDM 消除），电机轴孔零漂移 | ![PrintNC Z Mount](assets/cases/case_03_printnc_z_motor_mount.png) |
| **4. `B2_04_printnc_nema23_mount`** | `-54.37%` · 盲测标杆件（EDM 消除），0 漂移 | ![B2_04](assets/cases/case_04_B2_04_nema23_mount.png) |
| **5. `B10_gimbalpaper_iiwa_connector`** | `-58.80%` · 盲测装夹减少（`3→2`）+ EDM 消除，0 漂移 | ![B10](assets/cases/case_05_B1_10_iiwa_connector.png) |
| **6. `B08_gimbalpaper_fork`（`v1.1` 门禁）** | `FASTENER_HEX_POCKET` 精准检出 `Cut-Extrude4`、`Mirror3` 六角防转槽 → **100% 保护** | ![B08](assets/cases/case_06_B08_hex_pocket_guard.png) |
| **7. `B2_12_guto_wangenplatte`（`v1.1` 救回）** | `-23.89%` · 渲染解耦救回薄板件（装夹 `2→1`，`engineering_status=SUCCESS`） | ![B2_12](assets/cases/case_07_B2_12_thin_plate_rescued.png) |

---

## 诚实边界与失效分析（Honest Limitations）

- **由 `v1.0` 盲测驱动补齐的两类高阶拓扑盲区**：`v1.0` 盲测中曾暴露 120° 六角螺母防转槽误磨圆（`B05`、`B08`）及车削气密接头误入三轴铣削报价（`B16`）。`v1.1` 已通过纯几何门禁（`FASTENER_HEX_POCKET` 与 `OUT_OF_SCOPE_LATHE`）彻底解决，全程零零件名特判。
- **当前固有边界**：
  1. 缺乏同轴/六角拓扑特征的非标功能窗口（如 `B2_14` 方形接插件安装窗，其功能等价性未经独立装配验证）仍依赖 ECO 文本清晰声明功能语义，以区别于普通减重腔。
  2. **三层复现环境拆分**：（a）指标复算、300 DPI 出图及单文件离线看板可跨平台运行（不依赖 Windows / SolidWorks）；（b）Windows 离线逻辑单测（`src/route2/tests`）依赖 `pywin32`（未配外部 `CADQuote Pro` 时为 `79 passed, 1 skipped`，配置后 `80 passed`）；（c）完整实机改型依赖本地 Windows + SolidWorks 2026 COM。
  3. 本仓库不二次分发任何第三方 `.SLDPRT` 原件，所有外部基准均通过 `benchmarks/manifests/` 提供的原始 URL + SHA-256 复现（详见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)）。

---

## 快速复现

### 1. 分层离线验证（无需 SolidWorks、无需 API Key）
```bash
# 第一层：跨平台指标/出图/单文件看板验证（不依赖 Windows / SolidWorks）
pip install -r requirements.txt
pytest eval_toolkit/tests -q        # 6 passed（6+1 指标、300 DPI 出图、v1.1 非空硬断言）
node dashboard/verify_dashboard.mjs # 7/7 项通过（脚本当前仅搜索 Windows 浏览器路径）

# 第二层：Windows 离线逻辑单测（需 pywin32）
# 未配置外部 CADQuote Pro 引擎时：79 passed, 1 skipped；配置后：80 passed
pytest src/route2/tests -q
```

### 2. 离线重绘 `v1.1` 300 DPI 论文图与 LaTeX 表格
```bash
python eval_toolkit/eval_metrics.py \
  --summary benchmarks/results/v1_1_b5992cf.json \
  --ablation benchmarks/results/ablation_summary.json \
  --output /tmp/eval_report_v1_1.json

python eval_toolkit/plot_figures.py --report /tmp/eval_report_v1_1.json --out-dir /tmp/figs --strict-v1-1
python eval_toolkit/export_tables.py --report /tmp/eval_report_v1_1.json --out-dir /tmp/tables --strict-v1-1
```

### 3. 预览离线验货看板（100% 本地单文件 HTML，0 外链）
直接用浏览器打开 [`dashboard/swagent_dashboard.html`](dashboard/swagent_dashboard.html)，拖入 `benchmarks/results/v1_1_b5992cf.json` 即可交互查看；或运行无头验证脚本（Node.js + 本地 Edge/Chrome）：
```bash
node dashboard/verify_dashboard.mjs
```

### 4. 基于 SHA-256 清单一键复现 33 件外部盲测池
```bash
python benchmarks/fetch_blind_pool.py --dry-run
python benchmarks/fetch_blind_pool.py --out-dir ./blind_pool_downloaded  # 如需拉取 GPL-3.0 / CERN-OHL-S-2.0 请显式加 --include-copyleft
```

---

## 引用格式

```bibtex
@software{sw_cad_agent_route2_2026,
  title   = {sw-cad-agent (Route 2): Zero-Hardcode Neuro-Symbolic B-Rep DFM/ECO Redesign for Native SolidWorks},
  author  = {sw-cad-agent Contributors},
  year    = {2026},
  version = {v1.1.0 (b5992cf)},
  doi     = {10.5281/zenodo.25676940},
  url     = {https://doi.org/10.5281/zenodo.25676940},
  license = {MIT}
}
```
