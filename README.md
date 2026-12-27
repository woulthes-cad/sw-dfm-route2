<div align="center">

# sw-cad-agent (Route 2): Neuro-Symbolic B-Rep DFM/ECO Redesign for Native SolidWorks 2026

**Zero-hardcode B-Rep probing · Semantic ECO denoising · Deterministic SolidWorks COM gates for existing-part CNC DFM redesign**

[![SolidWorks 2026 COM](https://img.shields.io/badge/CAD-SolidWorks%202026%20COM-E31937?style=flat-square)](#architecture)
[![Python 3.10](https://img.shields.io/badge/Python-3.10-3776AB?style=flat-square)](#quick-reproduction)
[![Offline Tests](https://img.shields.io/badge/Offline%20Tests-86%20Passed-16A34A?style=flat-square)](#quick-reproduction)
[![Blind Pool](https://img.shields.io/badge/Blind%20Pool-33%20Wild%20Parts-2563EB?style=flat-square)](#1-33-part-blind-test-evolution-v10-vs-v11)
[![License: MIT](https://img.shields.io/badge/License-MIT-0F172A?style=flat-square)](LICENSE)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25676940.svg)](https://doi.org/10.5281/zenodo.25676940)

**English** | [简体中文](README_ZH.md) · [Evolution Report](docs/V1_0_VS_V1_1_EVOLUTION.md) · [Offline Dashboard](dashboard/swagent_dashboard.html) · [Third-Party Notices](THIRD_PARTY_NOTICES.md)

</div>

<!-- DEMO_VIDEO_SLOT -->
> **24-Second 1080p Demo Video**: [`assets/demo/route2_demo.mp4`](assets/demo/route2_demo.mp4) *(H.264 1080p @ 30fps — Before/After curtain wipes, 20%→0% SFR ablation, live Edge CDP dashboard captures)* · **Technical Report**: [LaTeX Source](docs/tech_report/route2_tech_report.tex) | [Markdown Edition](docs/tech_report/route2_tech_report.md)

---

## Why This Project Exists

Recent Text-to-CAD and CAD-agent systems focus on **from-scratch part generation** or **script-level CadQuery editing** without deterministic topology verification or closed-loop CNC quoting. Real industrial manufacturing faces a different problem: **modifying existing native `.SLDPRT` parts under strict Engineering Change Orders (ECOs)** without silently corrupting mating holes, datum faces, or fastener pockets.

`sw-cad-agent` (Route 2) directly addresses three concrete gaps:
1. **Existing-Part Native SolidWorks 2026 COM Redesign**: Operates directly on native `.SLDPRT` feature trees across English, Chinese, and Russian modeling conventions with **zero part-name or feature-name hardcoding** (enforced by AST audit).
2. **Deterministic B-Rep Zero-Drift Gates**: SolidWorks kernel rebuild success (`KR-ZW = 100%`) is necessary but insufficient — our 10-part real-machine ablation proves **20.0% silent topological corruption** without deterministic B-Rep protection (`face_count` + surface area + cylindrical radius drift checks with automatic rollback).
3. **Closed-Loop Manufacturability & Cost Quantification**: Combines exact 6-axis Minimum Set Cover setup estimation (`2^6 = 64` exhaustive search) with read-only dual-SHA256 verified `CADQuote Pro` CNC quoting (in `CNY`).

---

## Architecture

```mermaid
flowchart LR
    A["Native .SLDPRT<br/>(Temp Copy Only)"] --> B["1. Generic B-Rep Probe<br/>(Headless COM, SHA-256 Bound)"]
    B -->|"Multibody / Lathe"| OOS["Clean Scope Intercept<br/>(0 API, No Milling Quote)"]
    B -->|"0 Alerts / Hex Pocket Safe"| CLN["ELIGIBLE_CLEAN<br/>(0 API)"]
    B -->|"In-Scope Alerts + Spatial & Hole Summary"| C["2. ECO Semantic Denoiser<br/>(deepseek-flash, temp=0, 3-Way Enum)"]
    C -->|"KEEP_PROTECTED / ALLOW_CORNER_RELIEF / ALLOW_SUPPRESS"| D["3. Deterministic Execution & Gates<br/>(Set Cover Gain · FeatureFillet3(195) · 3-Metric Drift Rollback)"]
    D --> E["Post-Edit Rescan + CADQuote Pro (CNY)<br/>+ Decoupled Disposable Render"]
```

- **Stage 1 (`src/route2/generic_brep_probe.py`)**: Detects small concave radii, deep-reach corners, 90° internal sharp edges (`h >= 3.0 mm`), pure hole candidates, coaxial hex nut anti-rotation pockets (`FASTENER_HEX_POCKET`), and turned parts (`OUT_OF_SCOPE_LATHE`). Supports headless probing and `--probe-in` SHA-256 cache reuse.
- **Stage 2 (`src/route2/eco_semantic_denoiser.py`)**: Maps geometric alerts + neutral B-Rep spatial/hole summaries + ECO text into three mutually exclusive permissions (`KEEP_PROTECTED`, `ALLOW_CORNER_RELIEF`, `ALLOW_SUPPRESS`) with strict opt-in for suppression and default protection for pure holes and hex pockets.
- **Stage 3 (`src/route2/route2_pipeline.py`)**: Executes deterministic radius resizing, native `FeatureFillet3(195)` corner relief, or setup-reducing suppression; enforces Set Cover marginal setup-gain gating and 3-metric protected-surface drift rollback (`face_count`, area, cylinder radius); decouples `engineering_status` from non-fatal `render_warnings`.

---

## Experimental Results (Real SolidWorks 2026 COM)

All metrics below are generated directly from [`benchmarks/results/v1_1_b5992cf.json`](benchmarks/results/v1_1_b5992cf.json) and [`benchmarks/results/ablation_summary.json`](benchmarks/results/ablation_summary.json) (see [`benchmarks/tables/summary_tables.md`](benchmarks/tables/summary_tables.md) and [`benchmarks/tables/paper_tables.tex`](benchmarks/tables/paper_tables.tex)).

### 1. 33-Part Blind-Test Evolution: `v1.0 (08d6b44)` vs `v1.1 (b5992cf)`

> **Pool Disclosure**: 33 unseen native `.SLDPRT` parts spanning **14 independent open-source repositories** plus **4 unseen new parts** from `bhowiebkr/PrintNC_Solidworks` (same repo as one development part, zero overlap in part files). Feature trees span **English, Chinese, and Russian** native SolidWorks names with zero code hardcoding.

| Metric | `v1.0 (08d6b44)` Strict Zero-Shot Blind Test | `v1.1 (b5992cf)` Same-Pool Regression | Delta / Explanation |
|---|---:|---:|---|
| Pooled Wild Parts | 33 | 33 | Identical pool & frozen neutral ECOs |
| Triage Funnel (`Alert / Clean / Multibody / Lathe`) | `25 / 6 / 2 / 0` | `23 / 7 / 2 / 1` | `B05` hex pocket → Clean; `B16` → `OUT_OF_SCOPE_LATHE` |
| Peripheral Failures / Timeouts (`FAILED_OR_TIMEOUT`) | **9** | **0** | **9/9 (100.0%) rescued** via render decoupling & headless probe reuse |
| `KR-ZW` (All Blind-Tested Completion) | `16/25` (**64.0%**) | **`23/23` (100.0%)** | **+36.0 pp** |
| `UDP` (3-Metric Protected Zero-Drift) | `16/16` (100.0%) | **`23/23` (100.0%)** | **0 above-threshold drifts** observed across 23 completed parts |
| Effective Cost Reduction Parts (`>0%`) | 8 | 7 | `-3` overreach fixed (`B05/B08/B16`), `+2` rescued (`B2_12/B2_14`) |
| Cost Reduction — Effective Parts (Mean / Median) | `50.47%` / `54.52%` | **`48.76%` / `54.37%`** | True milling savings after removing non-milling/hex overreach |
| Cost Reduction — All Completed (Mean / Median) | `25.24%` / `12.05%` | **`14.84%` / `0.00%`** | Denominator expanded `16 → 23` as 7 safe-noop/protected parts were rescued |
| Setups Reduced / EDM Eliminated (Completed) | `2` / `7/8` (87.5%) | `2` (`B10`, `B2_12`) / `6/9` (66.7%) | `B2_12` rescued (`2→1` setups), `B2_14` rescued (`EDM→False`) |
| Total 33-Part Wall-Clock Runtime | `>60 min` (5× `>300s` timeouts) | **`24m38s`** (`1,477.85s`) | Pipeline stage `<85s` for all 23 parts; max end-to-end (incl. probe+denoise) **`106.33s`** (`B2_08`); 63-feature `B04` pipeline `64.17s` / e2e `92.44s` |

*5-Part Development Benchmark Zero-Regression Check (`v1.1` vs `v1.0`)*: **5/5 `SUCCESS`**, **0.00% delta** on every part (`P6 -58.83%`, `P5 -58.21%`, `P4 -59.28%`, `printnc_z_motor_mount -49.60%`, `gearbox_housing -3.98%`), 0 drift, 0 render warnings.

### 2. 10-Part Real-Machine Ablation Matrix (Frozen on `v1.0 / 08d6b44`)

Fixed 10-part pool (5 development benchmarks + 5 Batch-1 blind parts), executed on live SolidWorks 2026 COM:

| Variant | KR-ZW (Kernel Rebuild) | UDP (Protected Zero-Drift) | SFR (Silent Failure Rate ↓) | Mean Cost Cut | Setups Cut | EDM Eliminated | Key Finding |
|---|---:|---:|---:|---:|---:|---:|---|
| **`Full Route 2`** | 100.0% (10/10) | **100.0% (10/10)** | **0.0% (0/10)** | 46.96% | 5 | 8/8 (100%) | Full geometric safety + cost reduction |
| `Ablation_NoSpatial` | 100.0% (10/10) | 100.0% (10/10) | 0.0% (0/10) | 46.96% | 5 | 8/8 (100%) | After removing bounding box, spatial extents, driving dimensions, and hole summary fields, no decision changes were observed across the 42 decisions (see [`ablation_nospatial_decisions.json`](benchmarks/results/ablation_nospatial_decisions.json)); this 10-part sample size is insufficient to isolate the independent contribution of each spatial field |
| **`Ablation_NoGates`** | 100.0% (10/10) | **80.0% (8/10)** | **20.0% (2/10)** | 46.97% | 5 | 8/8 (100%) | **Kernel rebuild passed 10/10, yet 2/10 silently corrupted protected features**: `P6` (`M3 螺纹孔1` faces `3→5`) & `B07` (`Вырез-Вытянуть8` faces `5→3`, area `-53.3%`) |

### 3. Real-Machine Protected-Drift Rollbacks (`v1.1` Blind Pool)

Three wild parts triggered deterministic protection rollbacks during `v1.1` execution and closed cleanly with **0 final drift**:

| Part ID | Rollbacks | Triggered Feature & Drift Reason | Final Engineering Status & Outcome |
|---|---:|---|---|
| `B07_joystick_lever_arm` | 3 | `Скругление18` → `Вырез-Вытянуть8` (`face count drift` ×1, `area drift` ×2) | `SUCCESS` · `-50.18%` (`EDM True→False`, 0 drift) |
| `B2_08_go2_arc_swiss` (Unitree GO2) | 6 | `圆角5` (×3), `圆角6` (×3) → `切除-拉伸4` (`area drift`) | `SUCCESS` · `0.00%` (`SAFE_NOOP_OR_ALL_PROTECTED`, 0 drift) |
| `B2_09_go2_lidar_support` (Unitree GO2) | 3 | `圆角1` (×3) → `切除-拉伸2` (`area drift`) | `SUCCESS` · `0.00%` (`APPLIED_ZERO_COST_DELTA`, 0 drift) |

---

## Publication-Grade Figures & Case Gallery

### 300 DPI Evaluation Figures (`v1.1`, `CNY`)

| Funnel & Attribution (`N=33 → 23/23`) | Cross-Family Cost & EDM Delta (`CNY`) |
| :---: | :---: |
| ![Blind Funnel](assets/figures/PAPER_01_blind_funnel.png) | ![Cost and Setup Reduction](assets/figures/PAPER_02_cost_setup.png) |
| **10-Part Real-Machine Ablation (`SFR 20% → 0%`)** | **Feature Complexity vs. Runtime & Cost Cut (`N=23`)** |
| ![Ablation Matrix](assets/figures/PAPER_03_ablation.png) | ![Complexity vs Outcome](assets/figures/PAPER_04_complexity.png) |

### Verified SolidWorks 2026 Before / After Gallery

| Case | Result & Engineering Verification | Visual Evidence |
|---|---|---|
| **1. `P4_servo_bearing_housing`** | `-59.28%` · 12 sharp internal corners filleted, bottom chamfer suppressed (`3→2` setups), 0 drift | ![P4](assets/cases/case_01_P4_bearing_housing.png) |
| **2. `P6_reducer_base`** | `-58.83%` · Cavity fillet `R1→R8` + `4→3` setups; `M3` threaded hole drift caught & rolled back | ![P6](assets/cases/case_02_P6_reducer_base.png) |
| **3. `printnc_z_motor_mount`** | `-49.60%` · Internal pocket vertical sharp edges filleted (`EDM True→False`), motor bore protected | ![PrintNC Z Mount](assets/cases/case_03_printnc_z_motor_mount.png) |
| **4. `B2_04_printnc_nema23_mount`** | `-54.37%` · Unseen blind-pool benchmark (`EDM True→False`), 0 drift | ![B2_04](assets/cases/case_04_B2_04_nema23_mount.png) |
| **5. `B10_gimbalpaper_iiwa_connector`** | `-58.80%` · Blind-pool setup reduction (`3→2`) + EDM elimination, 0 drift | ![B10](assets/cases/case_05_B1_10_iiwa_connector.png) |
| **6. `B08_gimbalpaper_fork` (`v1.1` Guard)** | `FASTENER_HEX_POCKET` detected `Cut-Extrude4` & `Mirror3` anti-rotation hex pockets → **100% protected** | ![B08](assets/cases/case_06_B08_hex_pocket_guard.png) |
| **7. `B2_12_guto_wangenplatte` (`v1.1` Rescued)** | `-23.89%` · Thin plate rescued by render decoupling (`2→1` setups, `engineering_status=SUCCESS`) | ![B2_12](assets/cases/case_07_B2_12_thin_plate_rescued.png) |

---

## Honest Limitations

- **Geometric Guards Added from `v1.0` Blind Failure Modes**: `v1.0` blind testing exposed two real domain-boundary gaps — rounding 120° hex nut anti-rotation pockets (`B05`, `B08`) and routing a turned pneumatic fitting (`B16`) into 3-axis milling quoting. Both were solved purely geometrically in `v1.1` (`FASTENER_HEX_POCKET` and `OUT_OF_SCOPE_LATHE`) with zero part-name rules.
- **Remaining Boundaries**:
  1. Non-standard functional cutouts without coaxial/hexagonal topological signatures (e.g., rectangular connector windows such as `B2_14`, whose functional equivalence has not been independently assembly-verified) still rely on ECO semantic specification to distinguish functional windows from weight-relief pockets.
  2. **Stratified Reproducibility**: (a) Evaluation metrics, 300 DPI plotting, and the HTML dashboard run cross-platform without Windows or SolidWorks; (b) Windows offline logic unit tests (`src/route2/tests`) require `pywin32` (`79 passed, 1 skipped` without external `CADQuote Pro`, `80 passed` with it); (c) live CAD execution requires Windows + SolidWorks 2026 COM.
  3. Third-party `.SLDPRT` files are not redistributed here; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and `benchmarks/manifests/` for SHA-256 verified upstream reproduction.

---

## Quick Reproduction

### 1. Stratified Offline Verification (No SolidWorks, No API Key Required)
```bash
# Tier 1 — Cross-platform evaluation toolkit & HTML dashboard (no Windows required)
pip install -r requirements.txt
pytest eval_toolkit/tests -q        # 6 passed (6+1 metrics, 300 DPI figures, v1.1 non-empty hard assertions)
node dashboard/verify_dashboard.mjs # 7/7 checks (Windows browser paths only)

# Tier 2 — Windows offline logic unit tests (requires pywin32)
# 79 passed, 1 skipped without external CADQuote Pro engine; 80 passed when configured
pytest src/route2/tests -q
```

### 2. Regenerate `v1.1` 300 DPI Figures & LaTeX Tables Offline
```bash
python eval_toolkit/eval_metrics.py \
  --summary benchmarks/results/v1_1_b5992cf.json \
  --ablation benchmarks/results/ablation_summary.json \
  --output /tmp/eval_report_v1_1.json

python eval_toolkit/plot_figures.py --report /tmp/eval_report_v1_1.json --out-dir /tmp/figs --strict-v1-1
python eval_toolkit/export_tables.py --report /tmp/eval_report_v1_1.json --out-dir /tmp/tables --strict-v1-1
```

### 3. Preview the Offline Dashboard (100% Local HTML, Zero External CDN)
Open [`dashboard/swagent_dashboard.html`](dashboard/swagent_dashboard.html) directly in any modern browser and drag-and-drop `benchmarks/results/v1_1_b5992cf.json`, or run the headless verification script (Node.js + local Edge/Chrome):
```bash
node dashboard/verify_dashboard.mjs
```

### 4. Reproduce the 33-Part Blind Pool via SHA-256 Manifest
```bash
python benchmarks/fetch_blind_pool.py --dry-run
python benchmarks/fetch_blind_pool.py --out-dir ./blind_pool_downloaded  # add --include-copyleft for GPL-3.0 / CERN-OHL-S-2.0
```

---

## Citation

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
