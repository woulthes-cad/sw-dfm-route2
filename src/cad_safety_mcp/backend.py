"""One isolated process per OCCT CAD calculation (100% self-contained inside repo)."""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import FunctionType

PKG_DIR = Path(__file__).resolve().parent
SRC_DIR = PKG_DIR.parent
REPO_ROOT = SRC_DIR.parent
ENGINES_DIR = PKG_DIR / "_engines"
BENCH_DATA = SRC_DIR / "cad_safety_bench" / "data"

sys.path[:0] = [
    str(SRC_DIR),
    str(ENGINES_DIR),
    str(ENGINES_DIR / "cost_repair"),
]


def _is_reparse_point(path: Path) -> bool:
    st = path.lstat()
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & 1024) or path.is_symlink()


def step_path(name):
    parts = name.replace("\\", "/").split("/")
    if (
        any(
            not p
            or p in (".", "..")
            or p.endswith((" ", "."))
            or ":" in p
            or Path(p).is_reserved()
            or any(ord(c) < 32 for c in p)
            for p in parts
        )
        or Path(name).suffix.lower() not in (".step", ".stp")
    ):
        raise ValueError("Invalid STEP relative path")
    root_map = {
        "inputs": REPO_ROOT / "inputs",
        "fixtures": BENCH_DATA / "fixtures",
        "controls": BENCH_DATA / "corpus" / "controls",
    }
    if parts[0] not in root_map or len(parts) < 2:
        raise ValueError("STEP path must start with inputs/, fixtures/, or controls/")
    path = root_map[parts[0]]
    if not path.exists() or _is_reparse_point(path):
        raise ValueError("Root directory unavailable or symbolic")
    for piece in parts[1:]:
        path = path / piece
        if _is_reparse_point(path):
            raise ValueError("Symbolic links and junctions are not allowed")
    if not path.is_file() or path.stat().st_size > 64000000:
        raise ValueError("STEP file missing or exceeds 64 MB limit")
    return path


def dfm(step_path, material, hourly_rate_cny, hourly_rate_usd=85):
    from unified_dfm_v04.unified_cli import estimate_mrr, inspect_part_v04
    from cost_repair_engine import analyze_wild_step_readonly

    report = inspect_part_v04(step_path, "bt40_standard", material)
    p = report["mrr_quote"]["mrr_formula_params"]
    report["mrr_quote"] = estimate_mrr(
        report["bbox_mm"],
        p["V_part_mm3"],
        p["A_part_mm2"],
        p["setup_count"],
        p["undercut_count"],
        p["deep_fillet_count"],
        p["tilted_setup_count"],
        material,
        hourly_rate_usd,
    )
    cf = analyze_wild_step_readonly(step_path, "input", hourly_rate_cny)
    if report["sha256"] != cf["sha256"]:
        raise ValueError("STEP hash mismatch between DFM and counterfactual pass")
    return dict(
        edit_mode="READ_ONLY_COUNTERFACTUAL_ADVISORY",
        geometry_modified=False,
        dfm=report,
        material=material,
        hourly_rate_cny=hourly_rate_cny,
        deep_fillets=cf["deep_fillets"],
        counterfactual_target_radius_mm=3,
        counterfactual=cf["counterfactual_savings_by_material"][material],
    )


def assembly(step_path, contract):
    from cad_safety_bench.cad_physics_guard.cli import lint_plan, probe_assembly_interfaces

    lint = lint_plan(contract)
    probe = probe_assembly_interfaces(step_path, contract)
    for row in [lint, probe, *probe["interfaces"]]:
        row["status"] = "PASS" if row["passed"] else "FAIL"
    return dict(passed=lint["passed"] and probe["passed"], plan_lint=lint, occt_probe=probe)


def repair(case_id, params=None, hourly_rate_cny=120):
    import cost_repair_engine as engine

    baseline = engine.default_params(case_id)
    spec = dict(baseline, **(params or {}))
    if any(spec[k] < baseline[k] for k in params or {}):
        raise ValueError("Custom stock dimensions must be >= baseline dimensions")
    fn = engine.run_parametric_case
    run = FunctionType(fn.__code__, dict(fn.__globals__, default_params=lambda _: spec.copy()))
    with tempfile.TemporaryDirectory(prefix="cad_safety_wal_") as tmp:
        result = run(case_id, Path(tmp), hourly_rate_cny)
    for side in ("before", "after"):
        result.pop(side + "_mesh", None)
    rolls = [t for t in result["wal_transactions"] if t["state"] == "ROLLED_BACK"]
    verified = sum(
        t["rollback_verified"] and t["orig_brep_sha256"] == t["final_brep_sha256"]
        for t in rolls
    )
    result["RBI"] = dict(
        verified=verified,
        attempts=len(rolls),
        ratio=verified / len(rolls) if rolls else None,
    )
    result["safe"] = (
        verified == len(rolls)
        and result["before_gate"]["passed"]
        and result["after_gate"]["passed"]
        and result["outcome_status"] in ("COMMITTED", "ROLLED_BACK_THEN_SAFE_FALLBACK_COMMITTED")
    )
    result["geometry_modified"] = result["before_params"] != result["after_params"]
    return result


if __name__ == "__main__":
    channel = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    method, args = json.load(sys.stdin.buffer)
    if "step_path" in args:
        args["step_path"] = step_path(args["step_path"])
    value = {
        "check_step_dfm_readonly": dfm,
        "check_assembly_physics_contract": assembly,
        "run_parametric_cost_repair": repair,
    }[method](**args)
    channel.write(json.dumps(value, allow_nan=False).encode("utf-8"))
    channel.close()
