import ast
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace as Obj
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import generic_brep_probe as g
import route2_pipeline as rp


def test_exact_cover():
    assert g.minimum_cover([]) == []
    assert g.minimum_cover([["+X", "+Y"], ["+X", "-Y"], ["+Y"], ["-Y"]]) == ["+Y", "-Y"]
    data = json.loads((ROOT / "probe_P4_P5_P6.json").read_text("utf8"))
    part = next(p for p in data["parts"] if p["part_id"].startswith("P5"))
    groups = {f["feature_name"]: f["accessible_dirs"] for f in part["face_to_feature_map"]}
    assert set(g.minimum_cover(groups.values())) == {"+Y", "+Z", "-Z"}
    del groups["\u5012\u89d21"]
    assert set(g.minimum_cover(groups.values())) == {"+Y", "+Z"}


def test_corner_orientation_and_concavity():
    def wall(n):
        return Obj(GetSurface=Obj(IsPlane=True), Normal=n, GetFeature=Obj(Name="cut"),
                   GetClosestPointOn=lambda *p:p)
    walls = [wall([1.,0.,0.]), wall([0.,1.,0.])]
    e = Obj(GetTwoAdjacentFaces2=walls, GetCurve=Obj(IsLine=True),
            GetStartVertex=Obj(GetPoint=[0.,0.,0.]), GetEndVertex=Obj(GetPoint=[0.,0.,.02]))
    row = g.sharp_edge(e, {"cut":["+Z"]})
    assert row["h_mm"] == 20 and row["midpoint_mm"] == [0,0,10]
    for height in (1.3, 2.999, 3., 3.001):
        e.GetEndVertex.GetPoint[2] = height / 1000
        assert (g.sharp_edge(e, {"cut":["+Z"]}) is not None) == (height >= 3.)
    assert g.sharp_edge(e, {"cut":["+X"]}) is None
    walls[1].GetClosestPointOn = lambda *p:(0.,0.,.01)
    assert g.sharp_edge(e, {"cut":["+Z"]}) is None


def snap(area=100, radius=3):
    return {"lock": dict(total_area_mm2=area, cyl_radii_mm=[radius], face_count=1)}


@pytest.mark.parametrize("changed", [snap(106), snap(100,3.051), {}])
def test_fillet_rollback(monkeypatch, changed):
    model, edge = MagicMock(), MagicMock()
    model.GetBodies2.return_value = [object()]
    monkeypatch.setattr(g, "sharp_edges", lambda *_: [(edge, dict(feature_name="slot", h_mm=5.))])
    monkeypatch.setattr(rp, "scan_rebuild_errors", lambda *_: [])
    snapshots = iter([changed, snap()])
    monkeypatch.setattr(rp, "protected_snapshot", lambda *_: next(snapshots))
    monkeypatch.setattr(rp, "find_feature_by_name", lambda *_: None)
    model.EditDelete = lambda: setattr(model, "deleted", True)
    blocks = []
    assert rp.fillet_attempt(model, "slot", {}, 3., snap(), blocks) == "rolled_back"
    assert model.deleted is True and blocks[0]["reason"].startswith("lock:")
    assert rp.drift(snap(), snap(105,3.05)) is None


def test_multibody(monkeypatch):
    monkeypatch.setattr(rp, "load_cadquote_engine", lambda: None)
    with pytest.raises(ValueError, match="OUT_OF_SCOPE"):
        rp.quote_from_probe(dict(geometry_overview=dict(solid_body_count=2,part_extents_mm=[1]*3,
                                                        volume_mm3=1), summary_counts={}))


@pytest.mark.parametrize("module", ["generic_brep_probe","route2_pipeline","eco_semantic_denoiser"])
def test_no_part_or_feature_literals(module):
    tree = ast.parse((ROOT / (module+".py")).read_text("utf8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert not re.search(r"(?i)\bP[456](?:_|\b)|BK10|Gearbox Housing|\bM(?:3|10)\b|[\u4e00-\u9fff]\d+", node.value)


@pytest.mark.parametrize("radius", [3., 2.])
def test_shortest_edge_blocks_whole_batch(monkeypatch, radius):
    model = MagicMock()
    rows = [(MagicMock(), dict(feature_name="slot", h_mm=h)) for h in (8., 1.3)]
    monkeypatch.setattr(g, "sharp_edges", lambda *_: rows)
    assert rp.fillet_attempt(model, "slot", {}, radius, {}, []) == "skipped_short_edge"
    for edge, _ in rows:
        edge.Select4.assert_not_called()
    model.FeatureManager.FeatureFillet3.assert_not_called()
    model.ForceRebuild3.assert_not_called()
