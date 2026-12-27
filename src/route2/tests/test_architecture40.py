"""Offline regression checks for geometry, cache integrity and presentation isolation."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import generic_brep_probe as g
import route2_pipeline as pipeline
import eco_semantic_denoiser as eco


def ring():
    points = [(np.cos(i*np.pi/3), np.sin(i*np.pi/3)) for i in range(6)]
    edges = [((x, y, 0.), (x, y, .002)) for x, y in points]
    walls = []
    for i in range(6):
        outward = np.add(points[i-1], points[i])
        inward = -outward / np.linalg.norm(outward)
        walls.append(("wall", np.r_[inward, 0.], {edges[i-1], edges[i]}))
    return walls


def test_ring_closure_concavity_and_width():
    walls = ring()
    names, loop = next(g.hex_rings(walls))
    assert names == {"wall"} and len(loop) == 6
    assert not list(g.hex_rings(walls[:-1]))
    assert not list(g.hex_rings([(name, -n, e) for name, n, e in walls]))
    stretched = [(name, n, {tuple((2*x, y, z) for x,y,z in edge) for edge in edges})
                 for name, n, edges in walls]
    assert not list(g.hex_rings(stretched))


@pytest.mark.parametrize("action", ["ALLOW_CORNER_RELIEF", "ALLOW_SUPPRESS"])
def test_hex_default_deny(action):
    part = dict(feature_graph=[dict(name="wall", is_hex_nut_pocket=True)],
                raw_dfm_alerts=[dict(feature_name="wall", feature_type="Cut", children_count=0,
                                    accessible_dirs=[], rule_id="extra", measured_value="side")])
    assert eco.spatial_alerts(part)[0]["is_hex_nut_pocket"]
    row = dict(feature_name="wall", decision=action)
    assert pipeline.protect_hex(part, [row], [("other", action)]) == ({"wall"}, ["wall"])
    assert row["decision"] == "KEEP_PROTECTED"
    assert pipeline.protect_hex(part, [], []) == ({"wall"}, [])
    row["decision"] = action
    assert pipeline.protect_hex(part, [row], [("wall", action)]) == (set(), [])


def test_turning_area_axis_and_scope():
    z, origin = np.array([0., 0., 1.]), np.zeros(3)
    stock = [(50, "boss", origin, z), (25, "boss", None, -z)]
    assert g.lathe_scope(stock + [(25, "other", None, None)])
    assert not g.lathe_scope(stock + [(26, "other", None, None)])
    assert not g.lathe_scope(stock + [(1, "hole", np.array([.002,0,0]), z)])
    assert not g.lathe_scope(stock + [(1, "cut", None, np.roll(z, 1))])
    part = dict(scope="OUT_OF_SCOPE_LATHE", measurement_valid=True)
    for check in (pipeline.quote_from_probe, pipeline.require_valid, lambda p: eco.generate(p,"test","unit")):
        with pytest.raises(ValueError, match="OUT_OF_SCOPE_LATHE"):
            check(part)


def test_restore_after_failure():
    doc = SimpleNamespace(FeatureManager=SimpleNamespace(EnableFeatureTree=True),
                          ActiveView=SimpleNamespace(EnableGraphicsUpdate=True))
    with pytest.raises(RuntimeError):
        with g.quiet_model(doc):
            assert not doc.ActiveView.EnableGraphicsUpdate and not doc.FeatureManager.EnableFeatureTree
            raise RuntimeError
    assert doc.ActiveView.EnableGraphicsUpdate and doc.FeatureManager.EnableFeatureTree


def test_cache_and_render_failure(tmp_path, monkeypatch):
    src = tmp_path / "sample.part"
    src.write_bytes(b"geometry")
    digest = g.file_digest(src)
    data = dict(probe_revision=g.PROBE_REVISION, part_id="unit", source_sha256=digest,
                measurement_valid=True, scope="IN_SCOPE", geometry_overview=dict(solid_body_count=1),
                raw_dfm_alerts=[], feature_graph=[], face_to_feature_map=[dict(feature_name="plane", accessible_dirs=["+Z"])],
                summary_counts=dict(min_setup_dirs=["+Z"], min_setup_count=1,
                                    isolated_setup_directions=[], raw_alert_count=0))
    app = Mock(Visible=False)
    scan = Mock(side_effect=AssertionError("Unexpected scan"))
    monkeypatch.setattr(g, "probe_part", scan)
    monkeypatch.setattr(g, "open_checked", Mock(return_value=Mock()))
    monkeypatch.setattr(g, "byref_int", lambda n: Mock(value=n))
    monkeypatch.setattr(pipeline, "quote_from_probe", lambda _: dict(total_ex_tax_cny=1))
    monkeypatch.setattr(pipeline, "scan_rebuild_errors", lambda _: [])
    monkeypatch.setattr(pipeline, "verify_saved", lambda *_: {})
    monkeypatch.setattr(pipeline, "render_copy", Mock(side_effect=RuntimeError("render")))
    result = pipeline.execute_closed_loop(app, src, data, dict(decisions=[],part_id="unit",
                                          source_sha256=digest), "unit", tmp_path/"comparison.png")
    assert result["engineering_status"] == "SUCCESS" and len(result["render_warnings"]) == 2
    assert app.Visible is False
    scan.assert_not_called()
    for change in (dict(source_sha256="bad"), dict(measurement_valid=False), dict(probe_revision="old")):
        with pytest.raises(AssertionError, match="Unexpected scan"):
            pipeline.source_probe(app, src, "unit", digest, dict(data, **change))


def test_cjk_font(monkeypatch):
    monkeypatch.setattr(Path, "exists", lambda self: self.name == "simhei.ttf")
    monkeypatch.setattr(pipeline.ImageFont, "truetype", lambda path, size: Path(path).name)
    assert pipeline._load_render_font(20) == "simhei.ttf"


def test_lathe_cli_no_external_calls(tmp_path, monkeypatch):
    import json
    src, cache, plan, out = [tmp_path / name for name in ("source", "cache", "plan", "result")]
    src.write_bytes(b"solid")
    part = dict(part_id="turned", source_sha256=g.file_digest(src), measurement_valid=True,
                scope="OUT_OF_SCOPE_LATHE")
    cache.write_text(json.dumps(dict(parts=[part])))
    monkeypatch.setattr(eco, "generate", Mock(side_effect=AssertionError))
    monkeypatch.setattr(pipeline.pythoncom, "CoInitialize", Mock(side_effect=AssertionError))
    eco.main(["--probe", str(cache), "--eco-text", "review", "--out", str(plan)])
    assert json.loads(plan.read_text())["cost_cny"] == 0
    assert pipeline.main(["--probe-in", str(cache), "--part", str(src), "--part-id", "turned",
                          "--plan", str(plan), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["status"] == "OUT_OF_SCOPE_LATHE"


def test_revolution_base_and_unclassified_revolved_cut():
    assert g.detect_feature_operation_role(None, "Revolution") == "boss"
    role = g.detect_feature_operation_role(None, "RevCut")
    assert role == "cut"
    surf = SimpleNamespace(IsTorus=False)
    z = np.array([0., 0., 1.])
    stock = [(80, "boss", np.zeros(3), z)]
    transition = g.lathe_surface(None, surf, "other", 20, role, "RevCut")
    assert g.lathe_scope(stock + [transition])
    assert not g.lathe_scope(stock + [transition]*2)
    assert not g.lathe_scope(stock + [g.lathe_surface(None, surf, "other", 1, role, "Cut")])
    side = g.lathe_surface(SimpleNamespace(Normal=np.roll(z, 1)), surf, "plane", 1, role, "RevCut")
    assert not g.lathe_scope(stock + [side])
    bore = SimpleNamespace(CylinderParams=[.00005, 0., 0., 0., 0., 1., .005])
    assert not g.lathe_scope(stock + [g.lathe_surface(None, bore, "cylinder", 1, role, "RevCut")])
