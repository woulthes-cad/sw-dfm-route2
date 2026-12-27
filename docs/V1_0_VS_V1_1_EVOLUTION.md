# Route 2 v1.0 (`08d6b44`) vs v1.1 架构收口对比报告

> **基线与隔离声明**：
> - v1.0 不可变基线：`exp/route2-brep-probe` @ `08d6b44`，历史产物（`blind_run_v1/`、`combined_33_summary.json`、`paper_outputs_real/`）零改动保留。
> - v1.1 产物目录：`blind_run_v1_1/`、`combined_33_summary_v1_1.json`、`paper_outputs_v1_1/`、`bench_v1_1/`。
> - 固定口径：全部实验均使用 `deepseek-flash`（非思考模式，`temperature=0`）、未修改任何 `benchmark_ecos.json` / `blind_ecos_draft.json`、Route 1 (`experiments/dfm_eco_probe/`) 零改动。

---

## 1. 5 件开发基准回归（零退化守底线）

| 零件 | v1.0 降幅 (`08d6b44`) | v1.1 降幅 | 偏差 | Setups | EDM | Alerts | 3-Metric 漂移 | Render Warnings | 状态 |
|---|---:|---:|---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `P6_reducer_base` | 58.83% | 58.83% | 0.00% | 4→3 | T→F | 21→7 | 0 | 0 | `SUCCESS` |
| `P5_ribbed_servo_bracket` | 58.21% | 58.21% | 0.00% | 3→2 | T→F | 9→4 | 0 | 0 | `SUCCESS` |
| `P4_servo_bearing_housing` | 59.28% | 59.28% | 0.00% | 3→2 | T→F | 16→3 | 0 | 0 | `SUCCESS` |
| `printnc_z_motor_mount` | 49.60% | 49.60% | 0.00% | 3→3 | T→F | 13→11 | 0 | 0 | `SUCCESS` |
| `gearbox_housing` | 3.98% | 3.98% | 0.00% | 3→3 | F→F | 17→17 | 0 | 0 | `SUCCESS` |

- **结论**：5/5 `SUCCESS`、`0.00%` 偏差、`0` 重建错误、`0` 漂移、总耗时 `5m18s`、API 实花 `0.0000 CNY`（`11,482 tokens`）。

---

## 2. 33 件陌生开源件盲测：v1.0 vs v1.1 核心指标对照

| 指标 | v1.0 (`08d6b44`) | v1.1 (Task 40) | 变化说明 |
|---|---:|---:|---|
| 总样本池（Batch 1: 18 + Batch 2: 15） | 33 | 33 | 样本与 ECO 完全一致 |
| `ELIGIBLE_WITH_ALERTS`（送入闭环） | 25 | 23 | `B05` 转 `ELIGIBLE_CLEAN`、`B16` 转 `OUT_OF_SCOPE_LATHE` |
| `ELIGIBLE_CLEAN`（零告警免改） | 6 | 7 | 新增 `B05`（六角防转槽免误报） |
| `OUT_OF_SCOPE_MULTIBODY` | 2 | 2 | `B09`, `B18` 不变 |
| `OUT_OF_SCOPE_LATHE`（车削工艺域拦截） | 0 | **1** | 精准拦截 `B16` 气密接头（0 API、不进三轴铣削报价） |
| `INVALID_OR_FAILED`（探针失败） | 0 | 0 | 33/33 有效 |
| **`FAILED_OR_TIMEOUT`（闭环中止/超时）** | **9** | **0** | **9/9 (100.0%) 外围误杀与超时全部救回** |
| **`KR-ZW`（全盲测闭环完成率）** | 16/25 (**64.0%**) | **23/23 (100.0%)** | **+36.0 pp** |
| **`UDP`（三项保护面零漂移率）** | 16/16 (100.0%) | **23/23 (100.0%)** | 全 33 件持续 0 静默漂移 |
| `EFFECTIVE_COST_REDUCTION` | 8 | 7 | -3 误改修正（`B05`/`B08`/`B16`），+2 新救回降本（`B2_12`/`B2_14`） |
| `APPLIED_ZERO_COST_DELTA` | 1 | 3 | 新增救回 `B14`、`B2_09` |
| `SAFE_NOOP_OR_ALL_PROTECTED` | 7 | 13 | 新增救回 5 件 + `B08` 六角槽受保护 |
| 有效降本件均值 / 中位数 | 50.47% / 54.52% | 48.76% / 54.37% | 剔除 3 件误改虚高后仍保持 ~48.8% 真实有效降本 |
| 全部完成件均值 / 中位数 | 25.24% / 12.05% | 14.84% / 0.00% | 9 件多为安全无操作/保护件救回使分母扩大（16→23） |
| 装夹减少件数 | 2 (`B10`, `B16`) | 2 (`B10`, **`B2_12`**) | `B16` 正确拦截，`B2_12` 新救回实现 `2→1` 装夹减少 |
| EDM 消除率（完成件） | 7/8 (87.5%) | 6/9 (66.7%) | 新增救回 `B04`(63特征)/`B2_13` 等非改型件与 `B2_14` 消除 EDM |
| 渲染优雅降级件数（`render_warnings > 0`） | N/A（直接致命崩溃） | 4 (`B01`, `B14`, `B2_12`, `B2_15`) | 工程状态均保 `SUCCESS` 且保留对比图 |
| 总 API 消耗（盲测闭环） | 25 calls / 45,431 tok / 0.00 CNY | 23 calls / 43,736 tok / 0.00 CNY | 节省 2 次无效 API 调用 |
| 33 件总墙钟耗时 | >60 min（含 5×300s 超时） | **24m39s**（1,477.85s） | 探针无头+复用提速 2.5×+ |

---

## 3. 12 件状态变化明细（9 件救回 + 3 件门禁纠偏）

### 3.1 9 件外围误杀/超时全部救回（9/9 = 100%）
| 零件 | v1.0 失败原因 | v1.1 结果 | 耗时 | 降幅 / 关键变化 | `render_warnings` |
|---|---|---|---:|---|---:|
| `B01_openamr_cover_flange` | 薄板像素门禁 (`0.018`) | `SAFE_NOOP_OR_ALL_PROTECTED` | 34.07s | 0.00% (`1→1` setups) | 4 |
| `B04_openamr_center_bracket` | `>300s` 超时 (63 特征) | `SAFE_NOOP_OR_ALL_PROTECTED` | **64.17s** | 0.00% (`3→3` setups) | 0 |
| `B14_nigel_rplidar_adapter` | 渲染清材质异常 | `APPLIED_ZERO_COST_DELTA` | 29.0s | 0.00%（已安全倒圆/改型） | 2 |
| `B2_05_nist_ctc_01` | `>300s` 超时 | `SAFE_NOOP_OR_ALL_PROTECTED` | **59.27s** | 0.00%（2 保护孔保持） | 0 |
| `B2_08_go2_arc_swiss` | `>300s` 超时 | `SAFE_NOOP_OR_ALL_PROTECTED` | **81.37s** | 0.00%（保护特征零漂移） | 0 |
| `B2_09_go2_lidar_support` | `>300s` 超时 | `APPLIED_ZERO_COST_DELTA` | **49.03s** | 0.00%（圆角改型 0 漂移） | 0 |
| **`B2_12_guto_wangenplatte`** | 薄板像素门禁 (`0.044`) | **`EFFECTIVE_COST_REDUCTION`** | **27.52s** | **`-23.89%`，装夹 `2→1`** | 2 |
| **`B2_14_pgeki1_box`** | `>300s` 超时 | **`EFFECTIVE_COST_REDUCTION`** | **79.33s** | **`-44.41%`，EDM `True→False`** | 0 |
| `B2_15_laser_motor_clipper` | 渲染清材质异常 | `SAFE_NOOP_OR_ALL_PROTECTED` | **19.90s** | 0.00%（安全无操作） | 2 |

### 3.2 3 件纯通用高阶 B-Rep 门禁纠偏（100% 精准命中）
1. **`B05_joystick_bearing_carrier`**：v1.1 `FASTENER_HEX_POCKET` 纯几何检出 `Вырез-Вытянуть1`（正六边形防转槽），自动排除 120° 告警 → 从 v1.0 误磨圆（-60.74%）转为 `ELIGIBLE_CLEAN`（0 告警、0 API、完全保护）。
2. **`B08_gimbalpaper_fork`**：v1.1 `FASTENER_HEX_POCKET` 检出 `Cut-Extrude4`、`Mirror3` 两个六角防转槽 → 去噪与执行层双重保护判 `KEEP_PROTECTED` → 从 v1.0 误磨圆（-45.88%）转为 `SAFE_NOOP_OR_ALL_PROTECTED`（0.00%、完全保护）。
3. **`B16_shrimprov_airtight_fitting`（`气密接头.SLDPRT`）**：v1.1 `OUT_OF_SCOPE_LATHE` 纯几何识别 `Revolution` 基体 + 同轴回转面占比 ≥ 75% → 初筛直接拦截为 `OUT_OF_SCOPE_LATHE`（0 API、不再送入三轴铣削报价）。

---

## 4. 前轮只读查账补答

### 4.1 `Ablation_NoSpatial` vs `Full_Route2` 原始 LLM `decision` 与门禁差异（10 件消融池）
经逐文件核对 `ablation_v1/nospatial/*_plan.json` 与 `Full_Route2` 计划：
- **原始 LLM `decision` 差异**：**0 / 42 特征**（10 件全部特征裁决完全一致：`P4` 4项、`P5` 5项、`P6` 6项、`printnc_z_motor_mount` 6项、`gearbox_housing` 6项、`B05` 1项、`B07` 4项、`B08` 5项、`B10` 3项、`B16` 2项，均无任何分歧）。
- **门禁拦截/回滚差异**：**0 差异**（`P6` 均为 1 次保护回滚、`B07` 均为 3 次保护回滚，其余 8 件均为 0 次）。原因：在 v1.0 已引入严格 `Strict Opt-In` 规则、`hole_summary` 孔摘要与互斥三枚举后，`deepseek-flash` 在这 10 件上即使剥离空间坐标也能做出一致裁决。

### 4.2 Batch 2 15 件完整初筛与盲测明细（v1.0 → v1.1）
| 零件 ID | 特征数 | v1.0 初筛 | v1.0 盲测去向 / 中止原因 | v1.1 盲测去向与结果 |
|---|---:|---|---|---|
| `B2_01_printnc_ballscrew_nut_block` | 7 | `ELIGIBLE_WITH_ALERTS` | `SAFE_NOOP_OR_ALL_PROTECTED` (0%) | `SAFE_NOOP_OR_ALL_PROTECTED` (0%) |
| `B2_02_printnc_bk12_block` | 13 | `ELIGIBLE_WITH_ALERTS` | `EFFECTIVE_COST_REDUCTION` (-54.68%) | `EFFECTIVE_COST_REDUCTION` (-54.68%) |
| `B2_03_printnc_bk12_block_gantry` | 13 | `ELIGIBLE_WITH_ALERTS` | `EFFECTIVE_COST_REDUCTION` (-55.02%) | `EFFECTIVE_COST_REDUCTION` (-55.02%) |
| `B2_04_printnc_nema23_mount` | 12 | `ELIGIBLE_WITH_ALERTS` | `EFFECTIVE_COST_REDUCTION` (-54.37%) | `EFFECTIVE_COST_REDUCTION` (-54.37%) |
| `B2_05_nist_ctc_01` | 12 | `ELIGIBLE_WITH_ALERTS` | `FAILED_OR_TIMEOUT` (`>300s`) | **救回** `SAFE_NOOP_OR_ALL_PROTECTED` (0%, 59.3s) |
| `B2_06_eurobot_base_slide` | 6 | `ELIGIBLE_WITH_ALERTS` | `APPLIED_ZERO_COST_DELTA` (0%, 4→0) | `APPLIED_ZERO_COST_DELTA` (0%) |
| `B2_07_eurobot_weighted_base` | 3 | `ELIGIBLE_CLEAN` | 免改 | `ELIGIBLE_CLEAN` |
| `B2_08_go2_arc_swiss` | 10 | `ELIGIBLE_WITH_ALERTS` | `FAILED_OR_TIMEOUT` (`>300s`) | **救回** `SAFE_NOOP_OR_ALL_PROTECTED` (0%, 81.4s) |
| `B2_09_go2_lidar_support` | 20 | `ELIGIBLE_WITH_ALERTS` | `FAILED_OR_TIMEOUT` (`>300s`) | **救回** `APPLIED_ZERO_COST_DELTA` (0%, 49.0s) |
| `B2_10_go2_camera_support` | 12 | `ELIGIBLE_CLEAN` | 免改 | `ELIGIBLE_CLEAN` |
| `B2_11_guto_frasaufgabe_fi04` | 3 | `ELIGIBLE_CLEAN` | 免改 | `ELIGIBLE_CLEAN` |
| `B2_12_guto_wangenplatte` | 10 | `ELIGIBLE_WITH_ALERTS` | `FAILED_OR_TIMEOUT` (薄板 `shaded=0.044`) | **救回** `EFFECTIVE_COST_REDUCTION` (**-23.89%, 2→1 setups**) |
| `B2_13_guto_stempel` | 10 | `ELIGIBLE_WITH_ALERTS` | `SAFE_NOOP_OR_ALL_PROTECTED` (0%) | `SAFE_NOOP_OR_ALL_PROTECTED` (0%) |
| `B2_14_pgeki1_box` | 17 | `ELIGIBLE_WITH_ALERTS` | `FAILED_OR_TIMEOUT` (`>300s`) | **救回** `EFFECTIVE_COST_REDUCTION` (**-44.41%, EDM→F**) |
| `B2_15_laser_motor_clipper` | 6 | `ELIGIBLE_WITH_ALERTS` | `FAILED_OR_TIMEOUT` (渲染清材质失败) | **救回** `SAFE_NOOP_OR_ALL_PROTECTED` (0%, 19.9s) |
