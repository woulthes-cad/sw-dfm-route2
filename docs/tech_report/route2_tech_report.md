# Zero-Hardcode Neuro-Symbolic B-Rep DFM/ECO Redesign for Native SolidWorks (Technical Report)

> **LaTeX Source & Overleaf Build**: Full academic LaTeX source is provided in [`route2_tech_report.tex`](route2_tech_report.tex) (reuses [`benchmarks/tables/paper_tables.tex`](../../benchmarks/tables/paper_tables.tex), [`assets/figures/PAPER_01..04.png`](../../assets/figures/), and [`assets/cases/`](../../assets/cases/)). To compile PDF on Overleaf, upload the repository ZIP (or `docs/tech_report/`, `benchmarks/tables/`, `assets/`), set main document to `docs/tech_report/route2_tech_report.tex`, and **select the `XeLaTeX` compiler** (required for CJK and Cyrillic glyphs via `xeCJK` + `fontspec`).

---

## Abstract

Recent CAD-agent research focuses on from-scratch parametric generation or script-level CadQuery editing, leaving open a core industrial requirement: modifying **existing** native SolidWorks (`.SLDPRT`) parts under strict Engineering Change Orders (ECOs) without silently corrupting mating interfaces, datum faces, or fastener pockets. We present **sw-cad-agent (Route 2 v1.1, commit `b5992cf`)**, a zero-hardcode neuro-symbolic closed-loop redesign system operating directly over the SolidWorks 2026 COM API.

- **33-Part Cross-Lingual Blind Pool** (14 independent open-source repositories + 4 unseen parts from PrintNC; English/Chinese/Russian feature trees): evolving from strict zero-shot blind test `v1.0 (08d6b44)` to same-pool regression `v1.1 (b5992cf)` lifts alerted-subset `KR-ZW` from **64.0% (16/25) → 100.0% (23/23)**, rescues **9/9 (100%)** peripheral aborts/timeouts, cuts wall-clock time from `>60 min` to **24m38s** (pipeline stage `<85s` for all 23 parts; max end-to-end incl. probe+denoise **`106.33s`** on `B2_08`), and records **0 above-threshold drifts across all 23 completed parts (`UDP = 100.0%`)**, with **48.76% mean / 54.37% median** cost reduction on effective parts (**14.84%** completed mean across `N=23`, `CNY`).
- **10-Part Live SolidWorks Ablation (frozen on `08d6b44`)**: removing deterministic B-Rep protection gates yields **10/10 (100%)** green kernel rebuilds yet **20.0% (2/10)** silent topological corruption (`P6` `M3 螺纹孔1` face count `3→5`; `B07` `Вырез-Вытянуть8` area `-53.3%`), which the gated pipeline reduces to **0.0% SFR**.

---

## 1. Introduction & Orthogonal Research Niche

| System | Native SolidWorks? | Existing-Part ECO Redesign? | Deterministic B-Rep Zero-Drift Gate? | Closed-Loop Setup & CNC Quote? |
|---|:---:|:---:|:---:|:---:|
| *Workflow-CAD* (`arXiv:2611.38444`) | Yes | No (from-scratch) | No | No |
| *LLM-Aided DFM* (`arXiv:2609.05559`) | No (CadQuery) | Yes | Visual/heuristic only | No |
| **sw-cad-agent Route 2 (`b5992cf`)** | **Yes (SW 2026 COM)** | **Yes (3-language trees)** | **Yes (`face_count` + area + radius)** | **Yes (Exact 6-axis Set Cover + CADQuote Pro CNY)** |

---

## 2. Three-Stage Neuro-Symbolic Architecture

1. **Generic B-Rep Probe (`src/route2/generic_brep_probe.py`)**: Headless COM scan bound to `source_sha256`; detects concave radii, deep-reach corners, 90° vertical sharp edges (`h >= 3.0 mm`), pure hole candidates, exact 6-axis Minimum Set Cover (`2^6 = 64`), coaxial hex nut anti-rotation pockets (`FASTENER_HEX_POCKET`), and turned parts (`OUT_OF_SCOPE_LATHE`).
2. **ECO Semantic Denoiser (`src/route2/eco_semantic_denoiser.py`)**: Uses `deepseek-flash` (`temperature=0`, non-thinking) with neutral B-Rep spatial/hole summaries to emit three mutually exclusive permissions: `KEEP_PROTECTED`, `ALLOW_CORNER_RELIEF`, or `ALLOW_SUPPRESS` (Strict Opt-In applies only to `ALLOW_SUPPRESS`; pure holes and hex pockets default to protected).
3. **Deterministic Execution & Multi-Gate Pipeline (`src/route2/route2_pipeline.py`)**: Disposable temp-copy execution (no `ActiveDoc` takeover), `--probe-in` SHA-256 cache reuse, deterministic `FeatureFillet3(195)` / radial resize routing, Set Cover marginal setup-gain gating, 3-metric protected-surface drift rollback with post-save reopen verification, and decoupled rendering (`engineering_status` isolated from `render_warnings`).

---

## 3. 33-Part Blind Evaluation & v1.0 → v1.1 Evolution

See full comparison in [`../V1_0_VS_V1_1_EVOLUTION.md`](../V1_0_VS_V1_1_EVOLUTION.md) and machine-generated tables in [`../../benchmarks/tables/summary_tables.md`](../../benchmarks/tables/summary_tables.md).

- **5-Part Development Benchmark Regression**: 5/5 `SUCCESS`, **0.00% delta** vs. `v1.0` (`P6 -58.83%`, `P5 -58.21%`, `P4 -59.28%`, `printnc_z_motor_mount -49.60%`, `gearbox_housing -3.98%`), 0 drift, 5m18s.
- **33-Part Blind Pool (`v1.1`)**:
  - Triage: `33` pooled → `30` single-body in-scope (`Multibody=2`, `Lathe=1`) → `23` alerted (`Clean=7`) → `23/23` `SUCCESS` (`0` timeouts/aborts) → `7` effective cost reduction.
  - 9/9 peripheral failures rescued (including `B2_12 -23.89%`, `2→1` setups; `B2_14 -44.41%`, EDM eliminated — *functional equivalence of rectangular connector windows has not been independently assembly-verified*; 63-feature `B04` pipeline in `64.17s` / `92.44s` end-to-end).
  - 3 known boundary cases intercepted cleanly in same-pool regression (`B05`/`B08` hex pockets protected; `B16` turned part intercepted as `OUT_OF_SCOPE_LATHE`).

---

## 4. Real-Kernel Ablation Study (10 Parts)

| Variant | KR-ZW | UDP | SFR (↓) | Mean Cut | Setups Cut | EDM Elim. |
|---|---:|---:|---:|---:|---:|---:|
| `Full Route 2` | 100.0% | **100.0%** | **0.0%** | 46.96% | 5 | 8/8 |
| `Ablation_NoSpatial` | 100.0% | 100.0% | 0.0% | 46.96% | 5 | 8/8 |
| `Ablation_NoGates` | 100.0% | **80.0%** | **20.0%** | 46.97% | 5 | 8/8 |

- **`NoGates` proves kernel green != geometric safety**: `P6` (`M3 螺纹孔1` faces `3→5`) and `B07` (`Вырез-Вытянуть8` faces `5→3`, area `-53.3%`) both rebuilt cleanly in SolidWorks while silently corrupting mating features.
- **`NoSpatial` conservative analysis (frozen on `08d6b44`)**: After removing bounding box, spatial extents, driving dimensions, and hole summary fields, no decision changes were observed across the 42 decisions on the 10-part pool (exported to [`benchmarks/results/ablation_nospatial_decisions.json`](../../benchmarks/results/ablation_nospatial_decisions.json)). The current 10-part sample size is insufficient to isolate the independent contribution of each spatial field.

---

## 5. Honest Failure Taxonomy & Boundaries

- **Real-Time Protected Rollbacks in `v1.1`**: `B07` (3 rollbacks, final `-50.18%`), `B2_08` Unitree GO2 (6 rollbacks, final `0.00%`), `B2_09` Unitree GO2 (3 rollbacks, final `0.00%`) — all closed with 0 drift.
- **Remaining Boundaries**: Rectangular functional windows without coaxial/hex signatures (e.g., `B2_14`, whose functional equivalence has not been independently assembly-verified) still rely on explicit ECO declarations; live CAD execution requires Windows + SolidWorks 2026 COM.

---

## 6. Stratified Reproducibility

1. **Cross-platform evaluation, plotting & dashboard**: `pytest eval_toolkit/tests -q` + `node dashboard/verify_dashboard.mjs` (no Windows / SolidWorks required).
2. **Windows offline logic unit tests**: `pytest src/route2/tests -q` (requires `pywin32`; `79 passed, 1 skipped` without external `CADQuote Pro`, `80 passed` with it).
3. **Full live execution**: Windows + SolidWorks 2026 COM + `CADQuote Pro`.
4. **SHA-256 blind-pool fetcher**: `python benchmarks/fetch_blind_pool.py --dry-run`.
