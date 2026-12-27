# Route 2 Blind-Test & Ablation Evaluation Tables (`v1.1 / b5992cf` Same-Pool Regression)

> Scope breakdown: **Total Pool = 33** · **In-Scope Single-Body = 30** (Multibody excluded = 2; Turning/lathe excluded = 1) · **Alerted In-Scope Subset = 23** (Clean = 7).

## Table 1: Core 6+1 Benchmark Metrics

| Metric | Value |
| :--- | ---: |
| Total Pool / In-Scope Single-Body / Alerted Subset | 33 / 30 / 23 |
| Alerted In-Scope Subset (Submitted / Completed / Pass) | 23 / 23 / 23 |
| 1. KR-ZW Rebuild Zero-Warning Rate (Alerted Subset) | 100.00% |
| 2a. DF-Pass Weighted Score (Mean) | — |
| 2b. DF-Pass Exact Pass@1 Rate | — |
| 3a. Silent-Failure Rate (SFR, lower is better) | 0.00% |
| 3b. Protected-Face 3-Item Zero-Drift (UDP, Completed N=23) | 100.00% |
| 4a. Parametric Edit Robustness PER-Rebuild (±10%) | — |
| 4b. Parametric Edit Robustness PER-Geometry (±10%) | — |
| 5a. DFM Alerts Cut (Mean / Part, N=23) | 1.26 |
| 5b. Set Cover Setups Cut (Total) | 2 |
| 5c. EDM Elimination Rate (Completed Alerted Parts) | 66.67% (6/9) |
| 5d. CADQuote Pro Cost Reduction (Completed Mean, N=23) | 14.84% |
| 5e. CADQuote Pro Cost Reduction (Completed Median, N=23) | 0.00% |
| 5f. CADQuote Pro Cost Reduction (Effective-Only Mean, N=7) | 48.76% |
| 6a. Global Volumetric IoU (Mean) | — |
| 6b. Chamfer Distance CD (Mean) | — |
| 6c. Assembly Interference-Free Rate | — |
| 7a. Mean Pipeline Wall-Clock Runtime (s, N=23) | 41.33 s |
| 7b. Total Tokens Consumed | 43736 |
| 7c. Total API Cost (CNY) | 0.0000 CNY |

## Table 2: Cross-Family Manufacturability & Cost Delta ($\Delta$DFM, Completed Alerted Subset N=23)

| Part Family | N (Pass) | Quote Before (CNY) | Quote After (CNY) | Mean Cut | Median Cut | Setups Cut | EDM Eliminated |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | :---: |
| Bracket / Mount | 11 (11) | 1666.45 CNY | 1568.46 CNY | 7.11% | 0.00% | 1 | 1/2 |
| Flange / Adapter | 4 (4) | 1279.46 CNY | 1024.97 CNY | 14.70% | 0.00% | 1 | 1/2 |
| Housing / Block | 6 (6) | 3143.17 CNY | 2650.96 CNY | 25.69% | 22.20% | 0 | 3/4 |
| Linkage / Other | 2 (2) | 1466.38 CNY | 1022.26 CNY | 25.09% | 25.09% | 0 | 1/1 |

## Table 3: 10-Part Live SolidWorks Ablation Study (Frozen on `v1.0 / 08d6b44`)

| Variant | KR-ZW | DF-Pass@1 | UDP (Zero-Drift) | SFR (↓) | Mean Cost Cut | Median Cost Cut | Total API Cost (CNY) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| No Spatial Context | 100.00% | — | 100.00% | 0.00% | 46.96% | 54.20% | 0.0000 CNY |
| No Gate / Rollback | 100.00% | — | 80.00% | 20.00% | 46.97% | 54.20% | 0.0000 CNY |
| Full Route 2 | 100.00% | — | 100.00% | 0.00% | 46.96% | 54.20% | 0.0000 CNY |
