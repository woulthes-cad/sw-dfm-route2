"""Offline tests + AST zero-hardcoding audit for route2_pipeline.py (0 API, 0 SW)."""

import ast
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import route2_pipeline as rp  # noqa: E402


def test_build_resize_candidates_descending_and_safe():
    cands = rp.build_resize_candidates(1.0, 74.0)
    assert cands == sorted(cands, reverse=True)
    assert all(1.05 < v <= 12.0 for v in cands)
    assert cands[0] == 9.5  # ceil(74/8*2)/2 = 9.5
    assert 3.0 in cands

    cands_large = rp.build_resize_candidates(5.0, 150.0)
    assert cands_large[0] == 12.0
    assert all(v > 5.05 for v in cands_large)


def test_match_resize_dimensions_from_real_probe():
    probe_data = json.loads((ROOT / "probe_P4_P5_P6.json").read_text("utf-8"))["parts"][0]
    plan = json.loads((ROOT / "p6_denoised_plan.json").read_text("utf-8"))
    targets, additions, noops = rp.corner_operations(probe_data, plan["decisions"])
    assert {t["feature_name"] for t in targets + noops} | set(additions) == {
        d["feature_name"] for d in plan["decisions"] if d["decision"] == "ALLOW_CORNER_RELIEF"}
    # Exercise both dimensional matches independently of the latest ECO permissions.
    targets = rp.match_resize_dimensions(probe_data, [
        dict(feature_name=name, decision="ALLOW_CORNER_RELIEF")
        for name in ("\u5207\u9664-\u62c9\u4f381", "\u5706\u89d29")])
    by_feat = {t["feature_name"]: t for t in targets}
    assert len(targets) == 2
    assert by_feat["\u5207\u9664-\u62c9\u4f381"]["current_mm"] == pytest.approx(1.0)
    assert by_feat["\u5706\u89d29"]["current_mm"] == pytest.approx(0.5)
    assert by_feat["\u5207\u9664-\u62c9\u4f381"]["candidates_mm"][0] >= 8.0
    assert by_feat["\u5706\u89d29"]["candidates_mm"][-1] >= 2.1


def test_quote_from_probe_dual_sha256_and_monotonicity():
    probe_data = json.loads((ROOT / "probe_P4_P5_P6.json").read_text("utf-8"))["parts"][0]
    try:
        q_before = rp.quote_from_probe(probe_data)
    except FileNotFoundError:
        pytest.skip("External CADQuote Pro engine not configured (set CADQUOTE_ENGINE)")
    assert q_before["source_sha256"] == rp.CADQUOTE_SHA
    assert q_before["process_sha256"] == rp.PROCESS_SHA
    assert q_before["needs_edm"] is True
    assert q_before["setups"] == 4
    assert 1000.0 < q_before["total_ex_tax_cny"] < 50000.0

    # Simulate removing EDM and 1 setup -> price must drop strictly
    cleaned = json.loads(json.dumps(probe_data))
    cleaned["raw_dfm_alerts"] = [
        a for a in cleaned["raw_dfm_alerts"]
        if a["rule_id"] not in ("SMALL_CONCAVE_RADIUS", "HIGH_REACH_CORNER")
    ]
    cleaned["summary_counts"]["isolated_setup_directions"] = ["+X", "-X"]
    cleaned["summary_counts"].update(min_setup_count=3, min_setup_dirs=["+X","-X","+Y"], has_edm=False)
    q_after = rp.quote_from_probe(cleaned)
    assert q_after["needs_edm"] is False
    assert q_after["setups"] == 3
    assert q_after["total_ex_tax_cny"] < q_before["total_ex_tax_cny"]


def test_no_hardcoded_parts_or_features_in_pipeline():
    src = Path(rp.__file__).read_text("utf-8")
    tree = ast.parse(src)
    literals = [
        n.value for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    for val in literals:
        # Allow only the CADQuote Pro repo directory name component
        if val == "\u4f5c\u54c1Demo\u4e0e\u6e90\u7801":
            continue
        assert not re.search(r"\b(?:P[1-6]|M3|M10)\b|printnc|gearbox|reducer|bracket|housing|[\u4e00-\u9fff]", val, re.I), (
            f"Forbidden literal in route2_pipeline.py: {val!r}"
        )


def test_scan_rebuild_errors_does_not_swallow_com_exceptions():
    class BrokenFeat:
        Name = "FeatA"
        def IsSuppressed2(self, *_):
            return False
        def GetErrorCode2(self, *_):
            raise RuntimeError("COM failure")
        def GetFirstSubFeature(self):
            return None
        def GetNextFeature(self):
            return None

    class FakeModel:
        def FirstFeature(self):
            return BrokenFeat()

    errs = rp.scan_rebuild_errors(FakeModel())
    assert len(errs) == 1
    assert errs[0]["feature_name"] == "FeatA"
    assert errs[0]["error_code"] == -1
    assert "COM failure" in errs[0]["query_error"]


def test_strict_traversal_and_suppression_raise_on_com_error():
    class BadSupFeat:
        Name = "FeatB"
        def IsSuppressed2(self, *_):
            raise RuntimeError("sup query failed")
        def GetFirstSubFeature(self):
            return None
        def GetNextFeature(self):
            raise RuntimeError("next failed")

    class BadModel:
        def FirstFeature(self):
            return BadSupFeat()

    with pytest.raises(RuntimeError, match="sup query failed"):
        rp.get_suppression_state_strict(BadSupFeat())
    with pytest.raises(RuntimeError, match="next failed"):
        list(rp.iter_feature_tree_strict(BadModel()))

def test_relief_routes_by_geometry():
    plan = [dict(feature_name="edge", decision="ALLOW_CORNER_RELIEF")]
    dim = dict(full_name="width", value_mm=8.)
    feature = dict(name="edge", operation_role="fillet", driving_linear_dimensions=[dim])
    alerts = [dict(feature_name="edge", rule_id="SMALL_CONCAVE_RADIUS", details=dict(r_mm=.8))]
    data = dict(feature_graph=[feature], raw_dfm_alerts=alerts)
    assert rp.corner_operations(data, plan) == ([], [], [
        dict(feature_name="edge", status="no_applicable_corner_op")])
    dim["value_mm"] = .8
    targets, adds, noops = rp.corner_operations(data, plan)
    assert targets[0]["current_mm"] == .8 and targets[0]["candidates_mm"]
    assert not adds and not noops
    alerts.append(dict(feature_name="edge", rule_id="SHARP_INTERNAL_CORNER"))
    assert rp.corner_operations(data, plan) == (targets, [], [])
    dim["value_mm"] = 8.
    assert rp.corner_operations(data, plan) == ([], ["edge"], [])
    for permission in ("KEEP_PROTECTED", "ALLOW_SUPPRESS"):
        assert rp.corner_operations(data, [dict(plan[0], decision=permission)]) == ([], [], [])


def setup_input(access, candidates):
    return (dict(face_to_feature_map=[dict(feature_name=k, accessible_dirs=v)
                                     for k,v in access.items()],
                 raw_dfm_alerts=[], feature_graph=[],
                 summary_counts=dict(min_setup_count=len(rp.probe.minimum_cover(access.values())),
                                     raw_alert_count=0, isolated_setup_directions=[])),
            [dict(feature_name=k, decision="ALLOW_SUPPRESS", children_count=0) for k in candidates])


def test_protected_direction_and_joint_suppression():
    access = dict(hole=["+X"], a=["+X"], b=["+X"], top=["+Z"])
    part, plan = setup_input(access, ["a","b"])
    plan.append(dict(feature_name="hole", decision="KEEP_PROTECTED"))
    assert rp.suppression_plan(part, plan) == ([], [
        dict(feature_name=k, status="skipped_no_setup_reduction") for k in ("a","b")])
    del access["hole"]
    access["extra"] = ["+Z","-Z"]
    approved, skipped = rp.suppression_plan(*setup_input(access, ["a","extra","b"]))
    assert approved == ["a","b"] and skipped == [
        dict(feature_name="extra", status="skipped_no_setup_reduction")]


def test_joint_retention_cannot_increase_target():
    data = setup_input(dict(base=["+Z","-Z"], a=["+Z"], b=["-Z"]), ["a","b"])
    approved, skipped = rp.suppression_plan(*data)
    assert approved == ["b"] and skipped[0]["feature_name"] == "a"


def test_rescan_undo_without_gain(tmp_path, monkeypatch):
    from unittest.mock import Mock, call
    part, plan = setup_input(dict(a=["-X"], top=["+Z"]), ["a"])
    part["feature_graph"] = [dict(name="a", suppressed=False, children=[], children_count=0)]
    part.update(part_id="trial", measurement_valid=True, geometry_overview=dict(solid_body_count=1),
                raw_dfm_alerts=[dict(feature_name="a", feature_type="Cut", children_count=0,
                                     accessible_dirs=["-X"], rule_id="extra", measured_value="side")])
    plan[0].update(reason="Allowed.")
    app, feat = Mock(), Mock()
    src = tmp_path/"trial.part"
    src.write_bytes(b"test")
    part["source_sha256"] = rp.probe.file_digest(src)
    monkeypatch.setattr(rp.probe, "open_checked", lambda app, path, *opts: app.OpenDoc6(str(path)))
    scan = Mock(return_value=part)
    monkeypatch.setattr(rp.probe, "probe_part", scan)
    monkeypatch.setattr(rp.probe, "com_get", lambda obj, attr: [] if attr == "GetChildren" else "trial")
    monkeypatch.setattr(rp.probe, "byref_int", lambda n: Mock(value=n))
    monkeypatch.setattr(rp, "quote_from_probe", lambda p: dict(total_ex_tax_cny=1))
    monkeypatch.setattr(rp, "find_feature_by_name", lambda *args: feat)
    monkeypatch.setattr(rp, "scan_rebuild_errors", lambda m: [])
    monkeypatch.setattr(rp, "protected_snapshot", lambda *args: {})
    monkeypatch.setattr(rp, "edit_ok", Mock(return_value=True))
    monkeypatch.setattr(rp, "get_suppression_state_strict", Mock(side_effect=[True, False]))
    result = rp.execute_closed_loop(app, src, part, dict(decisions=plan, part_id="trial", source_sha256=part["source_sha256"]), "trial")
    assert result["suppressed_actions"] == [
        dict(feature_name="a", status="rolled_back_no_setup_reduction")]
    assert feat.SetSuppression2.call_args_list == [call(0,1,None),call(1,1,None)]
    assert result["rollback_count"] == 1 and result["rollback_setup_count"] == 2
    assert result["persisted_setup_count"] == 2
    assert scan.call_count == 3 and app.OpenDoc6.return_value.Save3.call_count == 2
