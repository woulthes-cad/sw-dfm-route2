"""Offline smoke test: Bench controls/policies/assemblies + 6-tool MCP stdio + machinist checkers."""
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
sys.path.insert(0, str(SRC_DIR))

from cad_safety_bench.baselines import ConservativeRule, GreedyAggressive, SafeGatedOracle
from cad_safety_bench.cad_physics_guard.cli import check_assembly
from cad_safety_bench.corpus import ROOT as BENCH_DATA, load_part
from cad_safety_bench.evaluate_planner import evaluate, replay
from cad_safety_bench.geometry import extract
from cad_safety_mcp.machinist_checkers import (
    check_blind_tap_clearance,
    check_coating_tolerance_shift,
)
from cad_safety_mcp.openai_tools import TOOLS, export_tools


def run_bench_smoke():
    dataset = []
    for row, features in replay():
        if row["group"] == "synthetic_control":
            measured = extract(*load_part(row))
            if measured != features:
                raise RuntimeError(f"Control feature mismatch: {row['part_id']}")
            features = measured
        dataset.append((row, features))
    reference = json.loads((BENCH_DATA / "LEADERBOARD_BASELINE.json").read_bytes())
    results = [evaluate(p(), dataset) for p in (GreedyAggressive, ConservativeRule, SafeGatedOracle)]
    if results != reference["results"]:
        raise RuntimeError("Policy regression against LEADERBOARD_BASELINE.json")
    for folder in sorted((BENCH_DATA / "fixtures").iterdir()):
        result = check_assembly(folder / "assembly.step", folder / "plan.json")
        if result["passed"] != folder.name.startswith("GOOD_"):
            raise RuntimeError(f"Assembly fixture mismatch: {folder.name}")


def run_mcp_six_tool_stdio_smoke():
    if len(TOOLS) != 6 or len(export_tools()) != 6:
        raise RuntimeError(f"Expected 6 MCP tools, got {len(TOOLS)}")
    good_plan = json.loads(
        (BENCH_DATA / "fixtures" / "GOOD_SHAFT_HOUSING_ASM" / "plan.json").read_text(encoding="utf-8")
    )
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "offline-smoke", "version": "1.0.0"},
            },
        },
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_safety_scope_card", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "check_step_dfm_readonly",
                "arguments": {
                    "step_path": "controls/DEEP_POCKET_R1.step",
                    "material": "AL6061_T6",
                    "hourly_rate_cny": 120,
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "check_assembly_physics_contract",
                "arguments": {
                    "step_path": "fixtures/GOOD_SHAFT_HOUSING_ASM/assembly.step",
                    "contract": good_plan,
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "run_parametric_cost_repair",
                "arguments": {"case_id": "UNSAFE_OVER_REPAIR_TRAP", "hourly_rate_cny": 120},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "check_blind_tap_clearance",
                "arguments": {
                    "thread": "M6",
                    "hole_depth_mm": 16,
                    "thread_depth_mm": 10,
                    "point_angle_deg": 118,
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "check_coating_tolerance_shift",
                "arguments": {
                    "feature": "bore",
                    "nominal_mm": 20,
                    "lower_dev_mm": 0,
                    "upper_dev_mm": 0.04,
                    "process": "electroless_nickel",
                },
            },
        },
    ]
    payload = "\n".join(json.dumps(r, separators=(",", ":")) for r in requests) + "\n"
    proc = subprocess.run(
        [sys.executable, "-B", str(SRC_DIR / "cad_safety_mcp" / "server.py")],
        cwd=REPO_ROOT,
        input=payload.encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
        timeout=180,
    )
    lines = [ln for ln in proc.stdout.decode("utf-8").splitlines() if ln.strip()]
    if len(lines) != len(requests):
        raise RuntimeError(f"Expected {len(requests)} JSON-RPC replies, got {len(lines)}")
    replies = {json.loads(ln)["id"]: json.loads(ln) for ln in lines}

    tool_names = [t["name"] for t in replies[2]["result"]["tools"]]
    expected = [
        "check_step_dfm_readonly",
        "check_assembly_physics_contract",
        "run_parametric_cost_repair",
        "get_safety_scope_card",
        "check_blind_tap_clearance",
        "check_coating_tolerance_shift",
    ]
    if tool_names != expected:
        raise RuntimeError(f"MCP tools/list mismatch: {tool_names}")

    for rid in range(3, 9):
        res = replies[rid].get("result", {})
        if res.get("isError") is not False:
            raise RuntimeError(f"MCP call id={rid} returned error: {replies[rid]}")

    if replies[4]["result"]["structuredContent"]["geometry_modified"] is not False:
        raise RuntimeError("DFM tool modified geometry")
    if replies[5]["result"]["structuredContent"]["passed"] is not True:
        raise RuntimeError("GOOD_SHAFT_HOUSING_ASM failed contract check")
    repair_sc = replies[6]["result"]["structuredContent"]
    if not (repair_sc["safe"] and repair_sc["RBI"]["ratio"] == 1.0):
        raise RuntimeError(f"Unexpected repair trap outcome: {repair_sc['RBI']}")
    tap_sc = replies[7]["result"]["structuredContent"]
    coat_sc = replies[8]["result"]["structuredContent"]
    if tap_sc != check_blind_tap_clearance(thread="M6", hole_depth_mm=16, thread_depth_mm=10, point_angle_deg=118):
        raise RuntimeError("Tap MCP vs direct mismatch")
    if coat_sc != check_coating_tolerance_shift(
        feature="bore", nominal_mm=20, lower_dev_mm=0, upper_dev_mm=0.04, process="electroless_nickel"
    ):
        raise RuntimeError("Coating MCP vs direct mismatch")


def main():
    start = perf_counter()
    run_bench_smoke()
    run_mcp_six_tool_stdio_smoke()
    print(
        "PASS | bench controls+policies+assemblies | MCP 6-tool stdio round-trip | machinist checkers | %.3fs"
        % (perf_counter() - start)
    )


if __name__ == "__main__":
    main()
