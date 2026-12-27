import ast
from io import BytesIO
import json
from pathlib import Path
import re
from unittest.mock import Mock

import pytest
import eco_semantic_denoiser as e

alert = dict(feature_name="unit", feature_type="Cut", rule_id="A",
             measured_value="a", children_count=0, accessible_dirs=["+X"])
row = dict(feature_name="unit", decision="ALLOW_SUPPRESS", reason="Optional.")
group = e.aggregate_alerts([alert])


def test_group():
    rows = e.aggregate_alerts([alert, alert, dict(alert, rule_id="B", measured_value="b",
                                                 accessible_dirs=["+X", "-Z"]),
                               dict(alert, feature_name="second")])
    assert len(rows) == 2
    assert rows[0] == dict(feature_name="unit", feature_type="Cut", children_count=0,
                           accessible_dirs=["+X", "-Z"], measured_values=["a","b"], rules=["A","B"])
    with pytest.raises(ValueError):
        e.aggregate_alerts([alert, dict(alert, children_count=1)])


@pytest.mark.parametrize("choice", e.CHOICES)
def test_valid(choice):
    item = dict(row, decision=choice)
    assert e.validate_decisions(group, dict(decisions=[item])) == [{**group[0], **item}]


@pytest.mark.parametrize("items", [[], [row,row], [row,dict(row, feature_name="extra")],
                                  [dict(row, decision="UNKNOWN")], [dict(row, reason=" ")],
                                  [dict(row, reason=None)], [dict(row, children_count=0)],
                                  [dict(row, reason="x"*241)], None])
def test_invalid(items):
    with pytest.raises(ValueError):
        e.validate_decisions(group, dict(decisions=items))


@pytest.fixture
def client(monkeypatch):
    opener = Mock()
    monkeypatch.setattr(e, "build_opener", lambda proxy, redirect: opener)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "offline")
    return opener.open


def reply(**kwargs):
    return BytesIO(json.dumps(kwargs).encode())


def account(amount):
    return reply(balance_infos=[dict(currency="CNY",total_balance=amount)])


def test_cli(tmp_path, client):
    probe, eco, out = (tmp_path/n for n in ("input.json","eco.txt","plan.json"))
    probe.write_text(json.dumps(dict(parts=[dict(part_id="first"),
        dict(part_id="target",measurement_valid=True,source_sha256="a"*64,raw_dfm_alerts=[alert,alert])])))
    eco.write_text("instruction")
    client.side_effect = [account("1.10"), reply(model="snapshot", usage={"total_tokens":42},
        choices=[dict(message=dict(content=json.dumps(dict(decisions=[row]))))]),account("1.07")]
    e.main(["--probe",str(probe),"--part-id","target","--eco-file",str(eco),"--out",str(out)])
    reqs = [c.args[0] for c in client.call_args_list]
    assert [r.full_url for r in reqs] == [e.BASE+p for p in
        ("/user/balance","/chat/completions","/user/balance")]
    body = json.loads(reqs[1].data)
    assert body["model"] == "deepseek-flash" and body["temperature"] == 0
    assert body["response_format"] == {"type":"json_object"}
    expected = dict(group[0], hole_summary=dict(hole_count=0, diameters_mm=[],
                    depths_mm=[], is_pure_hole_feature=False))
    assert json.loads(body["messages"][1]["content"]) == dict(eco="instruction",features=[expected])
    plan = json.loads(out.read_text())
    assert plan["source_sha256"] == "a"*64
    assert plan["cost_cny"] == .03 and plan["model"] == "snapshot"
    assert plan["part_id"] == "target" and plan["usage"]["total_tokens"] == 42
    assert plan["decisions"] == [{**expected, **row}]


def test_no_retry(client):
    client.side_effect = [account("2"),TimeoutError()]
    with pytest.raises(TimeoutError):
        e.generate(dict(raw_dfm_alerts=[alert],measurement_valid=True,source_sha256="a"*64),"test","model")
    assert client.call_count == 2


def test_no_identifiers():
    tree = ast.parse(Path(e.__file__).read_text("utf8"))
    for node in ast.walk(tree):
        if isinstance(node,ast.Constant) and isinstance(node.value,str):
            assert not re.search(r"P[456]|M(?:10|3)|[\u4e00-\u9fff]", node.value)



def test_spatial_payload(client):
    meta = dict(operation_role="cut", face_count=5, face_type_counts={"plane":5},
                total_area_mm2=456.78)
    part = dict(part_id="trial",measurement_valid=True,source_sha256="a"*64, raw_dfm_alerts=[alert, alert],
                hole_candidates=[dict(feature_name="unit", d_mm=2, depth_mm=9)],
                geometry_overview=dict(part_bbox_mm=[-10,0,20,10,30,60]),
                face_to_feature_map=[dict(feature_name="unit", **meta,
                                          bbox_mm=[-12,10,30,5.001,20,61])],
                feature_graph=[dict(name="other", driving_linear_dimensions=[dict(value_mm=99)]),
                               dict(name="unit", driving_linear_dimensions=[
                                   dict(full_name="unused", value_mm=1.), dict(value_mm=4.)])])
    client.side_effect = [account("2"), reply(model="snapshot", usage={},
        choices=[dict(message=dict(content=json.dumps(dict(decisions=[row]))))]), account("2")]
    e.generate(part, "instruction", "model")
    assert client.call_count == 3
    payload = json.loads(client.call_args_list[1].args[0].data)
    assert json.loads(payload["messages"][1]["content"])["features"] == [
        dict(**group[0], **meta, hole_summary=dict(hole_count=1, diameters_mm=[2],
             depths_mm=[9], is_pure_hole_feature=False), extents_mm=[17.,10.,31.],
             normalized_bbox=[0.,.75,.333,.667,.25,1.], driving_linear_dimensions_mm=[1.,4.])]


def test_only_semantic_permissions():
    assert set(e.CHOICES) == {"KEEP_PROTECTED", "ALLOW_SUPPRESS", "ALLOW_CORNER_RELIEF"}
    for old in ("ALLOW_RESIZE", "ALLOW_ADD_FILLET"):
        with pytest.raises(ValueError):
            e.validate_decisions(group, dict(decisions=[dict(row, decision=old)]))

def test_pure_holes():
    face = dict(feature_name="unit", face_type_counts=dict(cylinder=2, cone=1, plane=0))
    part = dict(raw_dfm_alerts=[alert], face_to_feature_map=[face],
                hole_candidates=[dict(feature_name=n, d_mm=i, depth_mm=i+2)
                                 for i,n in enumerate(["other","unit","unit"])])
    assert e.spatial_alerts(part)[0]["hole_summary"] == dict(
        hole_count=2, diameters_mm=[1,2], depths_mm=[3,4], is_pure_hole_feature=True)
    part["hole_candidates"] = []
    assert not e.spatial_alerts(part)[0]["hole_summary"]["is_pure_hole_feature"]
    face["operation_role"] = "hole"
    assert e.spatial_alerts(part)[0]["hole_summary"]["is_pure_hole_feature"]

def test_stale_probe_never_billed(client):
    for probe in ({}, {"measurement_valid":True}, {"measurement_valid":False,"source_sha256":"a"*64}):
        with pytest.raises(ValueError,match="hash-bound"):
            e.generate(probe,"instruction","model")
    client.assert_not_called()
