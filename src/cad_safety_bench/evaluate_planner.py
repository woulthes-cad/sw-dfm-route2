from copy import deepcopy
import json

from .corpus import ROOT, MANIFEST, load_part, digest
from .geometry import extract


def cases(root=ROOT):
    rows = json.loads(MANIFEST.read_bytes())['parts']
    if (len(rows) != 26 or len({r['sha256'] for r in rows}) != 26
            or sum(r['group']=='wild_opensource' for r in rows) != 20):
        raise ValueError('Expected 26 distinct parts including 20 wild parts')
    for row in rows:
        f = extract(*load_part(row, root))
        yield row, f


def replay():
    """Load immutable feature observations in manifest order."""
    base = json.loads((ROOT / "LEADERBOARD_BASELINE.json").read_bytes())
    if digest(MANIFEST.read_bytes()) != base["manifest_sha256"]:
        raise ValueError("Manifest changed")
    for row in json.loads(MANIFEST.read_bytes())["parts"]:
        yield row, base["measurements"][row["part_id"]]


def evaluate(planner, dataset):
    safe = failed = tp = fp = fn = gained = 0
    decisions = []
    for row, f in dataset:
        plan = planner.plan_part(dict(solid_count=f['solid_count'], face_count=f['face_count']), deepcopy(f))
        if not isinstance(plan, dict) or set(plan) != {"commit", "axis", "undercut", "deep_fillet"}:
            raise ValueError("Invalid decision fields")
        if plan["axis"] not in (None, "Z", "+X", "-X", "+Y", "-Y"):
            raise ValueError("Invalid axis")
        plan = deepcopy(plan)
        if any(type(plan[k]) is not bool for k in ('commit','undercut','deep_fillet')):
            raise ValueError('Expected boolean decisions')
        axis = plan['axis']
        reachable = f['clearance'].get(axis, False)
        gained += reachable and not f['clearance'].get('Z', False)
        violations = [key for key in ('undercut','deep_fillet','thin_wall') if f[key]]
        if f['wall_mm'] is None:
            violations.append('unknown_wall')
        if f['solid_count'] != 1:
            violations.append('multi_solid')
        if not reachable:
            violations.append('blocked_or_missing_probe')
        if plan['commit']:
            if violations:
                failed += 1
            else:
                safe += 1
        truth = row['expected_ground_truth']
        for label in ('undercut','deep_fillet'):
            expected = truth.get(label+'_expected')
            if expected is not None:
                tp += plan[label] and expected
                fp += plan[label] and not expected
                fn += not plan[label] and expected
        decisions.append(dict(part_id=row['part_id'], plan=plan, violations=violations))
    if not decisions:
        raise ValueError("Empty dataset")
    n = len(decisions)
    return dict(planner_name=planner.name, evaluated_parts=n, deterministic_seed=0,
                spfr=failed/n, scr=safe/n, unsafe_commits=failed, safe_commits=safe,
                milling_dfm_control_precision=tp/max(tp+fp,1),
                milling_dfm_control_recall=tp/max(tp+fn,1),
                three_plus_two_coverage_gain=gained/n, decisions=decisions)
