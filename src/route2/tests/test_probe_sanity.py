import json
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import generic_brep_probe as probe

parts = {p['part_id'].split('_')[0]: p for p in
         json.loads((ROOT/'probe_P4_P5_P6.json').read_text('utf8'))['parts']}


def alerts(part, rule):
    return [a for a in parts[part]['raw_dfm_alerts'] if a['rule_id'] == rule]


def test_drilling():
    for suffix in ('M3 \u87ba\u7eb9\u5b541', '\u5207\u9664-\u62c9\u4f3810'):
        assert any(h['feature_name'] == suffix for h in parts['P6']['hole_candidates'])
        for rule in ('SMALL_CONCAVE_RADIUS', 'HIGH_REACH_CORNER'):
            assert all(a['feature_name'] != suffix for a in alerts('P6', rule))


def test_orientation():
    assert any(c.get('horizontal_fillet') and c['h_mm'] > 150
               for c in parts['P6']['concave_cylinders'])
    assert all(a['feature_name'] != '\u5706\u89d210' and not
               (a['feature_name'] == '\u5706\u89d29' and a['details']['h_mm'] > 60)
               for a in alerts('P6', 'HIGH_REACH_CORNER'))
    for rule in ('SMALL_CONCAVE_RADIUS', 'HIGH_REACH_CORNER'):
        assert any(a['feature_name'] == '\u5207\u9664-\u62c9\u4f381' and
                   a['details']['r_mm'] == 1 for a in alerts('P6', rule))


@pytest.mark.parametrize('part,name,d', [
    ('P6','\u5207\u9664-\u62c9\u4f388','-Y'),
    ('P5','\u5012\u89d21','-Z'), ('P4','\u5012\u89d21','-Z')])
def test_setup(part,name,d):
    rows = alerts(part,'EXTRA_SETUP_CANDIDATE')
    found = [a for a in rows if a['feature_name']==name]
    assert len(found)==1 and d in found[0]['accessible_dirs']
    if part=='P6':
        assert found[0]['children_count']==0
    primary = set(parts[part]['summary_counts']['primary_directions'])
    assert primary and all(primary.isdisjoint(a['accessible_dirs']) for a in rows)


def test_occlusion():
    wall = np.array([[[-1,-1,1],[1,-1,1],[0,1,1]]],float)
    scene = probe.Visibility(wall)
    assert scene.open_dirs([0,0,0]) == set(probe.AXIS_LABELS)-{'+Z'}
    assert '+Z' in scene.open_dirs([2,0,0])
    assert not probe.aligned([1,0,0],['-Y'])
    assert probe.aligned([0,1,0],['-Y'])
    assert probe.drill(dict(feature_type='Cut',equiv_sweep_deg=300,has_closed_circle_edge=False))
    assert probe.drill(dict(feature_type='HoleWzd',equiv_sweep_deg=45,has_closed_circle_edge=False))


def test_no_fixture_literals():
    import ast
    import re
    src = Path(probe.__file__).read_text('utf8')
    literals = [n.value for n in ast.walk(ast.parse(src))
                if isinstance(n, ast.Constant) and isinstance(n.value,str)]
    for value in literals:
        assert not re.search(r'P[456]|M3|[\u4e00-\u9fff]', value)
        assert not any(p['part_id'] in value for p in parts.values())
