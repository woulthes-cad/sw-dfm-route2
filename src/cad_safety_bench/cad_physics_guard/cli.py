"""Run with python -B -m cad_safety_bench.cad_physics_guard.cli --step ... --plan ... --out-json ..."""
import argparse
import json
from pathlib import Path

from .occt_interface_probe import probe_assembly_interfaces
from .plan_linter import lint_plan, violation


def check_assembly(step_path, plan_path) -> dict:
    try:
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        plan = None
    lint = lint_plan(plan)
    if plan is None:
        lint["violations"].append(violation("INVALID_PLAN", "Cannot read plan object"))
        lint["summary"]["violation_count"] = len(lint["violations"])
    probe = probe_assembly_interfaces(step_path, plan)
    errors = lint["violations"] + [e for e in probe["violations"] if e not in lint["violations"]]
    return dict(passed=lint["passed"] and probe["passed"], plan_lint=lint,
                occt_probe=probe, violations=errors)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check assembly contracts")
    parser.add_argument("--step", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out-json", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.out_json.resolve() in (args.step.resolve(), args.plan.resolve()):
            parser.error("Choose a separate output file")
        report = check_assembly(args.step, args.plan)
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_bytes((json.dumps(report, indent=2, sort_keys=True,
                                              allow_nan=False) + "\n").encode())
    except OSError:
        parser.error("Cannot access report destination")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
