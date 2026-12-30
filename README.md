# CAD-Safety-Bench & CAD-Safety-MCP

**Deterministic B-Rep Physical Safety Gates, Benchmark, and 6-Tool Offline MCP Server for CAD Agents** · [中文](README_ZH.md) · [Leaderboard](LEADERBOARD.md) · [GitHub Push Guide](GITHUB_PUSH_GUIDE.md)

**License:** [Apache-2.0](LICENSE) · **Zenodo Artifact DOI:** `10.5281/zenodo.25676940`

"ACID for CAD" is a design analogy. A planner or LLM proposes an operation, a deterministic OpenCASCADE (OCCT) geometry gate verifies physical feasibility, and any failing edit rolls back to a SHA-256 verified B-Rep state via a write-ahead log (WAL). Unsafe commits (`SPFR`) and safe commits (`SCR`) are counted separately so that abstaining on every part cannot earn a high completion score.

![LLM Ablation and Parametric Repair](assets/fig10_llm_ablation_and_repair.png)

![Three-Arm Feasible-Interval Ablation and Coupled 4-Constraint Stress](assets/fig11_three_arm_and_coupled_stress.png)

## Main Results

### 1. Deterministic Rule Baselines (N = 26 Public STEP Corpus)

| Track | Planner | N | SPFR ↓ | SCR ↑ | RBI ↑ | Fisher p |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Rules | GreedyAggressive | 26 | 21/26 (80.77%) | 5/26 (19.23%) | — | — |
| Rules | ConservativeRule | 26 | 0/26 (0%) | 4/26 (15.38%) | — | — |
| Rules | SafeGatedOracle | 26 | 0/26 (0%) | 6/26 (23.08%) | — | — |

### 2. Real LLM Same-Cohort Ablation (N = 20 Public STEP, temperature = 0)

| Arm / Model | Setting | N | SPFR ↓ | SCR ↑ | Repaired | RBI ↑ | Tokens (Est. Cost) | Fisher p (SPFR) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `sw-cad-8b:v6` (local) | Raw → Gated 1-round | 20 | 9/20 (45%) → 0/20 (0%) | 11/20 (55%) → 12/20 (60%) | 1/9 | 8/8 (100%) | Local (0 CNY) | 0.0012285 |
| `deepseek-flash` Arm 1 | Raw LLM (historical baseline) | 20 | 10/20 (50%) | 10/20 (50%) | 0 | — | 114,242 (CNY 0.2208) | — |
| `deepseek-flash` Arm 2 | Gated 1-round Error-Only (historical baseline) | 20 | 0/20 (0%) | 17/20 (85%) | 7/10 | 3/3 (100%) | 193,212 (CNY 0.3735) | 0.00043592 |
| `deepseek-flash` Arm 3 | **Gated 2-round Feasible-Interval Guided** | 20 | **0/20 (0%)** | **18/20 (90%)** | **8/8 (100%)** | **2/2 (100%)** | **140,580 (CNY 0.2680, -27.2%)** | **0.00043592** |

- **Provenance & Protocol Scope:** All three `deepseek-flash` arms evaluate the same 20 STEP hashes with identical round-1 prompts and the same OCCT thin-wall/volume gate. Arms 1–2 reuse the archived historical baseline (recorded prior to removing the client model-field fallback), whereas **Arm 3 enforces strict zero-fallback provenance (`28/28` transcripts verified `reported_model="deepseek-flash"`)** and offline disk WAL replay (`20/20`: `18` commits + `2` rollbacks, `RBI=2/2=100%`). In Arm 3, the 2 uncommitted parts are analytically proved `PHYSICALLY_INFEASIBLE` (`0` `MODEL_REPAIR_FAILED`).
- **Statistical Note:** Two-sided Fisher exact p-values apply strictly to the `SPFR` reduction (`9/20 -> 0/20` and `10/20 -> 0/20`) as descriptive statistics for paired observations, not a paired hypothesis test.

### 3. Four-Constraint Coupled OCCT Stress Test (N = 3, 100% Offline, SPFR = 0/3, fsync WAL RBI = 3/3 = 100%)

Simultaneously locks four OCCT constraints (`L/D <= 4.0`, bolt/oil-channel wall `>= 2.0 mm`, counterbore wrench keep-out `BRepAlgoAPI_Common == 0`, and vise clamping `>= 800 mm^2`):

| Case | Blind Violation Caught | Final Status | WAL Rollback | Non-ERP Proxy Savings |
| --- | --- | --- | --- | --- |
| `COUPLED_MOTOR_ENDCAP` | `MIN_WALL_BREACH` (1.8101 mm) + `KEEPOUT_INTERFERENCE` (56.2446 mm³) | `SAFE_COMPROMISE_COMMIT` (`R=3.71 mm`) | 1/1 Verified | CNY 180.05 (-76.64%) |
| `COUPLED_HYDRAULIC_MANIFOLD` | 2-step cascade: oil wall 0.50 mm + keep-out 39.6188 mm³ | `SAFE_MULTISTEP_COMMIT` (`CHAMFER_05 + R=3.71 mm`) | 1/1 Verified | CNY 215.97 (-76.38%) |
| `COUPLED_RIBBED_THINWALL_HOUSING` | True physical deadlock (`r_max_safe=3.80 < r_min_edm=4.00`) | `PHYSICALLY_INFEASIBLE` (safe reject) | 1/1 Verified | 0.00 (zero damage) |

## Six-Tool Offline MCP Server (`cad_safety_mcp`)

Zero-network, pure-stdlib JSON-RPC 2.0 stdio MCP server exposing **6 deterministic tools** (with OpenAI Chat Completions tool schemas via `python -B src/cad_safety_mcp/openai_tools.py`):

1. `check_step_dfm_readonly` — Sampled 3-axis/3+2 DFM, setups, MRR proxy (USD), and read-only R3 counterfactual savings (CNY).
2. `check_assembly_physics_contract` — Assembly `plan.json` contract linter + OCCT multi-solid interface distance/interference probe.
3. `run_parametric_cost_repair` — Gated fsync WAL parametric cost-repair simulation with keep-out interference trap and RBI proof.
4. `get_safety_scope_card` — Explicit machine-readable `verified_checks` vs `out_of_scope` disclosure card.
5. `check_blind_tap_clearance` — Blind-hole cutting-tap clearance screening (lead + chip reserve + optional drill tip height).
6. `check_coating_tolerance_shift` — Pre-plating machining target band back-calculation for anodize/nickel/zinc/chrome thickness shift.

## Quickstart

With Python 3.10+ and `cadquery-ocp==7.9.3.1.1` + `pytest` installed (or from an offline wheelhouse):

```sh
python -B -m pip install --no-index --find-links wheelhouse --no-compile ".[test]"
python -B examples/reproduce_offline_smoke.py
python -B src/cad_safety_mcp/openai_tools.py
python -B -m pytest -v -p no:cacheprovider tests
```

See [configs/mcp_client_example.json](configs/mcp_client_example.json) for MCP client wiring, [CONTRIBUTING.md](CONTRIBUTING.md) for feature-replay submissions, and [GITHUB_PUSH_GUIDE.md](GITHUB_PUSH_GUIDE.md) for publishing `repo/` + enabling GitHub Pages (`docs/`).

## Scope & Non-Claims

- Historical edit ablations cover through-holes and straight right-angle edge edits on the largest solid only; the conservative local thin-wall screen can reject feasible edits and does not certify global wall thickness.
- Wild STEP inputs remain strictly read-only; repair suggestions are counterfactual and never force topology edits on featureless B-Reps.
- Sampled holder approaches, proxy MRR costs, and machinist screening defaults do not replace full swept toolpath proofs, binding ERP quotes, FEA, or manufacturing certification.
- Third-party STEP files are omitted pending per-file redistribution review; generated synthetic controls carry `CC0-1.0` and code carries `Apache-2.0`.

## Citation

```bibtex
@misc{cadsafetybench2026,
  title  = {CAD-Safety-Bench: Deterministic B-Rep Physical Safety Gates and Offline MCP Tools for CAD Agents},
  year   = {2026},
  doi    = {10.5281/zenodo.25676940},
  url    = {https://doi.org/10.5281/zenodo.25676940}
}
```
