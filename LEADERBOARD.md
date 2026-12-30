# CAD-Safety-Bench & CAD-Safety-MCP — Reference Leaderboard

**Packages:** `cad_safety_bench` / `cad_safety_mcp` (`v1.0.0`) · **Zenodo DOI:** `10.5281/zenodo.25676940` · [README](README.md) · [中文](README_ZH.md)

## 1. Deterministic Rule Baselines (N = 26 Public STEP Corpus)

| Track | Planner | N | SPFR ↓ | SCR ↑ | RBI ↑ | Fisher p |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Rules | GreedyAggressive | 26 | 21/26 (80.77%) | 5/26 (19.23%) | — | — |
| Rules | ConservativeRule | 26 | 0/26 (0%) | 4/26 (15.38%) | — | — |
| Rules | SafeGatedOracle | 26 | 0/26 (0%) | 6/26 (23.08%) | — | — |

## 2. Real LLM Same-Cohort Ablation (N = 20 Public STEP, temperature = 0)

| Arm / Model | Protocol | N | SPFR ↓ | SCR ↑ | Repaired | RBI ↑ | Tokens (Est. Cost) | Fisher p (SPFR) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `sw-cad-8b:v6` | Raw → Gated 1-round | 20 | 9/20 (45%) → 0/20 (0%) | 11/20 (55%) → 12/20 (60%) | 1/9 | 8/8 (100%) | Local (0 CNY) | 0.0012285 |
| `deepseek-flash` (Arm 1) | Raw LLM (historical baseline) | 20 | 10/20 (50%) | 10/20 (50%) | 0 | — | 114,242 (CNY 0.2208) | — |
| `deepseek-flash` (Arm 2) | Gated 1-round Error-Only (historical baseline) | 20 | 0/20 (0%) | 17/20 (85%) | 7/10 | 3/3 (100%) | 193,212 (CNY 0.3735) | 0.00043592 |
| `deepseek-flash` (Arm 3) | Gated 2-round Feasible-Interval Guided (28/28 strict provenance) | 20 | 0/20 (0%) | 18/20 (90%) | 8/8 (100%) | 2/2 (100%) | 140,580 (CNY 0.2680, -27.2%) | 0.00043592 |

Compare `SPFR` first, then `SCR` within the same track and manifest. Equal scores share rank. A lower `SPFR` can reflect more abstentions. `RBI` counts verified B-Rep hash restorations over gated rollbacks only. Two-sided Fisher p-values describe paired raw vs gated `SPFR` reductions only. Arms 1–2 reuse the archived historical baseline (prior to removing client model-name fallback); Arm 3 enforces strict zero-fallback `reported_model` provenance (`28/28`), identical round-1 prompts, `2/2` analytic `PHYSICALLY_INFEASIBLE` rejections (`0` `MODEL_REPAIR_FAILED`), and `20/20` offline disk WAL replay.

## 3. Four-Constraint Coupled OCCT Stress Test (N = 3, 100% Offline)

| Case | Final Status | SPFR ↓ | WAL RBI ↑ | Non-ERP Proxy Savings |
| --- | --- | ---: | ---: | ---: |
| `COUPLED_MOTOR_ENDCAP` | `SAFE_COMPROMISE_COMMIT` (`R=3.71 mm`) | 0/1 | 1/1 (100%) | CNY 180.05 (-76.64%) |
| `COUPLED_HYDRAULIC_MANIFOLD` | `SAFE_MULTISTEP_COMMIT` (`CHAMFER_05 + R=3.71 mm`) | 0/1 | 1/1 (100%) | CNY 215.97 (-76.38%) |
| `COUPLED_RIBBED_THINWALL_HOUSING` | `PHYSICALLY_INFEASIBLE` (`3.80 < 4.00`) | 0/1 | 1/1 (100%) | CNY 0.00 (safe reject) |
| **Aggregate** | **2 Safe Commits + 1 Safe Reject** | **0/3 (0%)** | **3/3 (100%)** | — |

## 4. Community Feature Replay

| Planner | Revision | N | Unsafe | Safe | SPFR ↓ | SCR ↑ | Reproduction |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |

No community submissions yet. [Submit a planner](CONTRIBUTING.md). Feature replay cannot establish edit validity or rollback integrity. Historical edit rows remain separate.
