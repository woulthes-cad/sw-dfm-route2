"""Offline adversarial checks for document, plan, geometry and render isolation."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import route2_pipeline as r
import generic_brep_probe as g


@pytest.mark.parametrize("mode", ["missing", "error", "wrong", "ok"])
def test_identity(mode, tmp_path, monkeypatch):
    path = tmp_path / "copy.part"
    app = Mock()
    monkeypatch.setattr(g, "byref_int", lambda x: NS(value=x))

    def open_doc(_, kind, options, cfg, err, warn):
        err.value = int(mode == "error")
        return None if mode == "missing" else NS(GetPathName=lambda: str(path) + ("x" if mode == "wrong" else ""))

    app.OpenDoc6.side_effect = open_doc
    if mode == "ok":
        assert g.open_checked(app, path).GetPathName() == str(path)
    else:
        with pytest.raises(RuntimeError):
            g.open_checked(app, path)


def test_plan_never_trusts_cached_topology():
    alert = dict(feature_name="unit", rule_id="extra", feature_type="cut",
                 children_count=0, measured_value="side", accessible_dirs=["+X"])
    data = dict(measurement_valid=True, geometry_overview=dict(solid_body_count=1),
                part_id="sample", source_sha256="abc", raw_dfm_alerts=[alert],
                feature_graph=[dict(name="unit", suppressed=False, children=["child"], children_count=1)])
    row = dict(feature_name="unit", reason="optional", decision="ALLOW_SUPPRESS", children_count=0)
    plan = dict(part_id="sample", source_sha256="abc", decisions=[row])
    assert r.bind_plan(data, plan, "sample", "abc")[0]["children_count"] == 1
    for change in [dict(part_id="other"), dict(source_sha256="xyz"), dict(decisions=[]),
                   dict(decisions=[row,row]), dict(decisions=[dict(row, feature_name="other")]),
                   dict(decisions=[dict(row, decision="DELETE")])]:
        with pytest.raises(ValueError):
            r.bind_plan(data, dict(plan, **change), "sample", "abc")


@pytest.mark.parametrize("op", ["GetChildren", "IsSuppressed2", "GetArea", "GetBox",
                                "GetFeature", "GetMassProperties", "accessible"])
def test_invalid_measurements(op, tmp_path, monkeypatch):
    src = tmp_path / "part"
    src.write_bytes(b"sample")
    model, app = Mock(), Mock()
    model.GetTitle.return_value = "trial"
    model.GetPartBox.return_value = [0,0,0,1,1,1]
    body, face, feat = Mock(), Mock(), Mock()
    for obj in (model,body,face,feat):
        for key in ("GetTitle","GetTypeName2","GetChildren","GetParents","GetFirstDisplayDimension","GetFaces","GetFeature","GetArea","GetBox","GetSurface"):
            del getattr(obj,key)._oleobj_
    feat.Name = "unit"
    feat.GetTypeName2.return_value = "Cut"
    feat.GetChildren.return_value = feat.GetParents.return_value = []
    feat.IsSuppressed2.return_value = [False]
    feat.GetFirstDisplayDimension.return_value = None
    model.GetBodies2.return_value = [body]
    body.GetMassProperties.return_value = (0,0,0,1)
    body.GetFaces.return_value = [face]
    face.GetFeature.return_value = feat
    face.GetArea.return_value = 1.
    face.GetBox.return_value = model.GetPartBox.return_value
    face.GetTessTriangles.return_value = [0,0,0,1,0,0,0,1,0]
    face.Normal = [0,0,1]
    monkeypatch.setattr(g, "open_checked", lambda *_: model)
    monkeypatch.setattr(g, "iter_feature_tree", lambda _: [feat])
    error = RuntimeError("query failed")
    if op == "accessible":
        monkeypatch.setattr(g, "accessible", Mock(side_effect=error))
    else:
        target = feat if op in ("GetChildren", "IsSuppressed2") else body if op == "GetMassProperties" else face
        getattr(target, op).side_effect = error
    result = g.probe_part(app,src,"unit")
    assert result["measurement_valid"] is False and op in result["measurement_errors"][0]
    assert result["source_sha256"] == g.file_digest(src)
    for gate in (r.require_valid, r.quote_from_probe):
        with pytest.raises(ValueError):
            gate(result)


def test_dimension_types():
    feat = Mock()
    del feat.GetFirstDisplayDimension._oleobj_
    displays = []
    for kind in (1,2,3,5,6):
        disp = Mock(Type2=kind)
        disp.GetDimension2.return_value = NS(GetType=1 if kind == 3 else 0, ReadOnly=False, DrivenState=2,
                                            FullName=str(kind), SystemValue=.001)
        displays.append(disp)
    feat.GetFirstDisplayDimension.return_value = displays[0]
    feat.GetNextDisplayDimension.side_effect = displays[1:] + [None]
    dims = g.get_driving_linear_dimensions(feat)
    assert [d["dim_type"] for d in dims] == ["linear","radial","diameter"]
    data = dict(feature_graph=[dict(name="unit",driving_linear_dimensions=dims)],
                raw_dfm_alerts=[dict(feature_name="unit",rule_id="SMALL_CONCAVE_RADIUS",details=dict(r_mm=1))])
    def match():
        return r.match_resize_dimensions(data,[dict(feature_name="unit", decision="ALLOW_CORNER_RELIEF")])
    assert match()[0]["dim_full_name"] == "5"
    dims[1]["value_mm"] = 4
    assert not match()
    del dims[1]
    assert match()[0]["dim_full_name"] == "2"
    del dims[0]
    assert not match()


def test_persisted_face_drift(tmp_path, monkeypatch):
    app = Mock()
    monkeypatch.setattr(g, "open_checked", lambda *_: NS(GetTitle="trial"))
    monkeypatch.setattr(r, "verify_restore", lambda *_: None)
    a = dict(face_count=1, total_area_mm2=3., cyl_radii_mm=[])
    monkeypatch.setattr(r, "protected_snapshot", lambda *_: dict(unit=dict(a,face_count=2)))
    with pytest.raises(RuntimeError, match="face count"):
        r.verify_saved(app,tmp_path,dict(unit=a))
    app.CloseDoc.assert_called_once_with("trial")


@pytest.mark.parametrize("left,radius,concave,ok", [(1,3,True,False),(0,3.051,True,False),
                                                   (0,3,False,False),(0,3.05,True,True)])
def test_local_fillet(left,radius,concave,ok,monkeypatch):
    monkeypatch.setattr(g,"sharp_edges",lambda *_: [(None,dict(feature_name="unit"))]*left)
    monkeypatch.setattr(g,"analyze_cylinder_face",lambda *_: dict(is_concave=concave,r_mm=radius))
    feat = NS(GetFaces=[NS(GetSurface=NS(IsCylinder=True),GetArea=.001)])
    assert r.local_fillet_ok(Mock(),feat,"unit",{},3.,1) is ok


def test_local_failure_deletes(monkeypatch):
    model = Mock()
    del model.EditDelete._oleobj_
    monkeypatch.setattr(g,"sharp_edges",lambda *_: [(Mock(),dict(feature_name="unit",h_mm=6))])
    monkeypatch.setattr(r,"edit_ok",lambda *_: True)
    monkeypatch.setattr(r,"get_suppression_state_strict",lambda *_: False)
    monkeypatch.setattr(r,"find_feature_by_name",lambda *_: None)
    assert r.fillet_attempt(model,"unit",{},3.,{},[]) == "rolled_back"
    model.EditDelete.assert_called_once()
    assert model.FeatureManager.FeatureFillet3.call_args.args[0] == 195


def test_render_copy_and_preferences(tmp_path, monkeypatch):
    state = {k:False for k in (198,6,131,485,814)}
    app = Mock()
    model = Mock(GetTitle="copy")
    model.GetUserPreferenceToggle.side_effect = state.__getitem__
    model.SetUserPreferenceToggle.side_effect = state.__setitem__
    src = tmp_path/"copy.part"
    src.write_bytes(b"original")
    paths = []
    def open_copy(app,path):
        paths.append(path)
        path.write_bytes(b"paint")
        return model
    monkeypatch.setattr(g,"open_checked",open_copy)
    monkeypatch.setattr(r,"configure_opaque_view",Mock(side_effect=RuntimeError("render")))
    with pytest.raises(RuntimeError,match="render"):
        r.render_copy(app,src,tmp_path,"before","+X",{})
    assert not any(state.values()) and not paths[0].exists() and src.read_bytes()==b"original"
    app.GetUserPreferenceToggle.assert_not_called()
    app.SetUserPreferenceToggle.assert_not_called()
    model.SetUserPreferenceToggle.assert_any_call(198, True)
    assert {call.args[0] for call in model.SetUserPreferenceToggle.call_args_list} == set(state)
    app.CloseDoc.assert_called_once()


def test_direction_and_permission():
    data = dict(face_to_feature_map=[dict(feature_name="cut",accessible_dirs=["-Y"]),
                                     dict(feature_name="rim",accessible_dirs=["+X"])])
    a = dict(feature_name="cut", status="resized")
    b = dict(feature_name="rim", status="suppressed")
    assert r.choose_direction(data,[a],[],[b]) == "-Y"
    assert r.choose_direction(data,[dict(a,status="rolled_back")],[],[b]) == "+X"
    assert "ONLY to ALLOW_SUPPRESS" in r.semantic.SYSTEM
    assert "MUST NOT prohibit independently authorized ALLOW_CORNER_RELIEF" in r.semantic.SYSTEM


@pytest.mark.parametrize("remaining", [False, True])
def test_render_material_dispatch(monkeypatch, remaining):
    model = Mock()
    model.ConfigurationManager.ActiveConfiguration.GetScene = NS()
    ext = model.Extension
    ext.DeleteDisplayStateSpecificRenderMaterial = False
    ext._oleobj_.GetIDsOfNames.return_value = 211
    ext._oleobj_.InvokeTypes.return_value = True
    def material(a, b):
        def fill(x, y):
            x.value, y.value = a, b
        return NS(GetMaterialIds=fill)
    materials = (material(10, 11), material(20, 21))
    ext.GetRenderMaterials2.side_effect = [materials, materials if remaining else ()]
    body, face = Mock(spec=["RemoveMaterialProperty", "GetFaces"]), Mock()
    body.GetFaces = (face,)
    model.GetBodies2.return_value = (body,)
    monkeypatch.setattr(r, "iter_feature_tree_strict", lambda _: ())
    if remaining:
        with pytest.raises(RuntimeError, match="material removal"):
            r.configure_opaque_view(model, Mock())
    else:
        r.configure_opaque_view(model, Mock())
        body.RemoveMaterialProperty.assert_called_once_with(1, None)
        face.RemoveMaterialProperty2.assert_called_once_with(1, None)
        assert model.MaterialPropertyValues.value[7] == 0
    args = ext._oleobj_.InvokeTypes.call_args.args
    assert args[:3] == (211, 0, r.pythoncom.DISPATCH_METHOD)
    assert [tuple(v.value) for v in args[-2:]] == [(10, 20), (11, 21)]
