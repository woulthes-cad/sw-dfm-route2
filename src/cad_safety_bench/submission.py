"""Score a trusted local planner and verify submissions by replaying decisions."""
import argparse
from importlib import import_module
import json
from pathlib import Path
from .corpus import MANIFEST, digest, encode
from .evaluate_planner import evaluate, replay


def score(planner, revision):
    if any(type(x) is not str or not x.strip() for x in (planner.name, revision)):
        raise ValueError("Missing model or revision")
    return dict(track="feature-replay-v1", revision=revision,
                manifest_sha256=digest(MANIFEST.read_bytes()), **evaluate(planner, replay()))


def verify(report):
    plans = iter(row["plan"] for row in report["decisions"])

    class Recorded:
        name = report["planner_name"]

        def plan_part(self, part_spec, features):
            return next(plans, None)

    if encode(score(Recorded(), report["revision"])) != encode(report):
        raise ValueError("Submission differs from deterministic replay")


def main():
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--planner", help="module:Class")
    action.add_argument("--verify", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.verify:
        verify(json.loads(args.verify.read_bytes()))
        print("Verified feature replay")
        return
    if not args.out or not args.revision:
        parser.error("Supply --revision and --out")
    module, name = args.planner.split(":")
    result = score(getattr(import_module(module), name)(), args.revision)
    verify(result)
    with args.out.open("xb") as stream:
        stream.write(encode(result))
    print(json.dumps({k: v for k, v in result.items() if k != "decisions"}))


if __name__ == "__main__":
    main()
