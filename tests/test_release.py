"""Offline regression tests for the unified distribution."""
import hashlib
import json
import re
import subprocess
import sys

import pytest

from scripts.render_github_pages import DATA, ROOT, page, read
from cad_safety_bench.baselines import ConservativeRule, GreedyAggressive, SafeGatedOracle
from cad_safety_bench.cad_physics_guard.cli import check_assembly
from cad_safety_bench.corpus import load_part
from cad_safety_bench.evaluate_planner import evaluate, replay
from cad_safety_bench.geometry import extract
from cad_safety_mcp.machinist_checkers import (
    check_blind_tap_clearance as tap, check_coating_tolerance_shift as coat,
)
from cad_safety_mcp.openai_tools import export_tools

PARTS = list(replay())
CONTROLS = [(r, f) for r, f in PARTS if r["group"] == "synthetic_control"]
ASSEMBLIES = ["GOOD_SHAFT_HOUSING_ASM", "BAD_FLOATING_TOWER", "BAD_HIDDEN_INTERFERENCE",
              "BAD_SPACER_RETENTION", "BAD_ZERO_CLEARANCE"]


def test_corpus():
    assert len(CONTROLS) == 6
    assert len(PARTS) == len({r["sha256"] for r, _ in PARTS}) == 26
    assert {p.name for p in (DATA / "corpus").rglob("*.step")} == {
        r["part_id"] + ".step" for r, _ in CONTROLS}


@pytest.mark.parametrize("row,features", CONTROLS, ids=[r["part_id"] for r, _ in CONTROLS])
def test_control(row, features):
    assert hashlib.sha256((DATA / row["rel_path"]).read_bytes()).hexdigest() == row["sha256"]
    assert extract(*load_part(row)) == features


@pytest.mark.parametrize("idx,policy", list(enumerate((GreedyAggressive, ConservativeRule, SafeGatedOracle))))
def test_policy(idx, policy):
    assert evaluate(policy(), PARTS) == read("LEADERBOARD_BASELINE")["results"][idx]


@pytest.mark.parametrize("name", ASSEMBLIES)
def test_assembly(name):
    base = DATA / "fixtures" / name
    assert check_assembly(base / "assembly.step", base / "plan.json")["passed"] is name.startswith("GOOD")


TAP = dict(thread="M6", hole_depth_mm=16, thread_depth_mm=10)
COAT = dict(feature="bore", nominal_mm=20, lower_dev_mm=0, upper_dev_mm=.04,
            process="electroless_nickel")


@pytest.mark.parametrize("depth,status", [(14.999,"FAIL"), (15,"WARN"), (15.999,"WARN"), (16,"PASS")])
def test_full_diameter_boundary(depth, status):
    result = tap("M6", depth, 10, include_drill_tip=False)
    assert result["status"] == status
    assert result["margin_mm"] == pytest.approx(depth-15)
    assert result["required_increase_mm"] == pytest.approx(max(0, 15-depth))


@pytest.mark.parametrize("angle,expected", [(118,1.502152), (140,.909926)])
def test_apex(angle, expected):
    assert tap(**TAP, point_angle_deg=angle)["tip_mm"] == expected


@pytest.mark.parametrize("change", [dict(thread="unknown"), dict(hole_depth_mm=True),
    dict(thread_depth_mm=0), dict(lead_pitches=-1), dict(point_angle_deg=90),
    dict(reserve_pitches=float("inf")), dict(include_drill_tip=1)])
def test_invalid_tap(change):
    with pytest.raises(ValueError):
        tap(**(TAP | change))


@pytest.mark.parametrize("feature,shift,target", [
    ("shaft", [.02,.05], [19.98,19.99]), ("bore", [-.05,-.02], [20.05,20.06])])
def test_nickel(feature, shift, target):
    result = coat(**(COAT | dict(feature=feature)))
    assert result["diameter_shift_mm"] == shift
    assert result["pre_plating_machining_target"]["diameter_mm"] == target
    assert not result["guaranteed_in_tolerance"]


@pytest.mark.parametrize("width,feasible", [(.029,False), (.03,True), (.031,True)])
def test_tolerance_boundary(width, feasible):
    assert coat(**(COAT | dict(upper_dev_mm=width)))["feasible"] is feasible


@pytest.mark.parametrize("change", [dict(feature="plane"), dict(process="unknown"),
    dict(nominal_mm=0), dict(upper_dev_mm=-1), dict(lower_dev_mm=float("nan"))])
def test_invalid_coating(change):
    with pytest.raises(ValueError):
        coat(**(COAT | change))


FIXTURE = "fixtures/" + ASSEMBLIES[0]
CALLS = {
    "get_safety_scope_card": {},
    "check_step_dfm_readonly": dict(step_path="controls/DEEP_POCKET_R1.step",
                                   material="AL6061_T6", hourly_rate_cny=120),
    "check_assembly_physics_contract": dict(step_path=FIXTURE + "/assembly.step",
                                            contract=read(FIXTURE + "/plan")),
    "run_parametric_cost_repair": dict(case_id="UNSAFE_OVER_REPAIR_TRAP", hourly_rate_cny=120),
    "check_blind_tap_clearance": TAP,
    "check_coating_tolerance_shift": COAT,
}


@pytest.fixture(scope="module")
def rpc():
    requests = [
        ("tools/list", {}),
        ("initialize", dict(protocolVersion="2025-11-25", capabilities={},
                            clientInfo=dict(name="test", version="1"))),
        ("tools/list", {}),
        ("tools/call", dict(name="unknown", arguments={})),
        ("tools/call", dict(name="check_blind_tap_clearance", arguments={})),
    ]
    requests.extend(("tools/call", dict(name=k, arguments=v)) for k, v in CALLS.items())
    lines = [json.dumps(dict(jsonrpc="2.0", id=i, method=m, params=p))
             for i, (m, p) in enumerate(requests)]
    proc = subprocess.run([sys.executable, "-B", "src/cad_safety_mcp/server.py"],
                          input=("\n".join(lines)+"\n").encode(), cwd=ROOT,
                          capture_output=True, check=True, timeout=180)
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert [r["id"] for r in replies] == list(range(len(lines)))
    assert all(r["jsonrpc"] == "2.0" for r in replies)
    return replies


@pytest.mark.parametrize("idx,code", [(0,-32002), (3,-32602), (4,-32602)])
def test_errors(rpc, idx, code):
    assert rpc[idx]["error"]["code"] == code


def test_discovery(rpc):
    assert "tools" in rpc[1]["result"]["capabilities"]
    listed = rpc[2]["result"]["tools"]
    exported = export_tools()
    assert len(listed) == len(exported) == len(CALLS) == 6
    assert {t["name"] for t in listed} == set(CALLS)
    assert {t["name"]: t["inputSchema"] for t in listed} == {
        f["function"]["name"]: f["function"]["parameters"] for f in exported}


@pytest.mark.parametrize("name", CALLS)
def test_stdio(rpc, name):
    result = rpc[5 + list(CALLS).index(name)]["result"]
    assert result["isError"] is False
    body = result["structuredContent"]
    if name == "get_safety_scope_card":
        assert body["verified_checks"] and body["out_of_scope"]
    elif name == "check_step_dfm_readonly":
        assert body["geometry_modified"] is False
    elif name == "check_assembly_physics_contract":
        assert body["passed"] is True
    elif name == "run_parametric_cost_repair":
        assert body["safe"] and body["RBI"]["ratio"] == 1
    elif name == "check_blind_tap_clearance":
        assert body == tap(**TAP)
    else:
        assert body == coat(**COAT)


@pytest.fixture(params=["index.html", "index_zh.html"])
def html(request):
    raw = (ROOT / "docs" / request.param).read_bytes()
    zh = request.param == "index_zh.html"
    assert raw == page(zh).encode() == page(zh).encode()
    return raw.decode()


def test_offline(html):
    assert not re.search(r"(?i)\b(?:src|srcset|action)\s*=|@import|url\s*\(\s*['\"]?https?:|fetch\s*\(|XMLHttpRequest|WebSocket|<link", html)
    expected_lang = "index_zh.html" if 'lang="en"' in html else "index.html"
    hrefs = set(re.findall(r'href="([^"]+)"', html))
    assert expected_lang in hrefs and "#cite" in hrefs
    assert hrefs <= {expected_lang, "#", "#results", "#stress", "#offline", "#cite", "https://doi.org/10.5281/zenodo.25676940"}
    assert html.count("10.5281/zenodo.25676940") >= 3
    assert "navigator.clipboard.writeText(target.textContent)" in html
    assert "execCommand('copy')" in html


@pytest.mark.parametrize("index,key", list(enumerate([
    "arm1_raw_68_status", "arm2_error_only_68_status", "arm3_interval_guided_70_status"])))
def test_svg(html, index, key):
    matrix = read("guided_arm3")["three_arm_ablation"]["per_part_three_arm_matrix"]
    assert len({r["part_id"] for r in matrix}) == len(matrix) == 20
    statuses = [r[key] for r in matrix]
    safe = statuses.count("SAFE_COMMIT") + statuses.count("REPAIRED_COMMIT")
    unsafe = statuses.count("UNSAFE_COMMIT")
    figure_html = re.search(r"<figure>.*?</figure>", html, re.S).group(0)
    row = re.findall(r"<g .*?</g>", figure_html)[index]
    assert row.count('<rect x="') == 20
    assert row.count("#1764df") == safe
    assert row.count("#d65232") == unsafe
    assert f"SCR {safe/20:.0%} · SPFR {unsafe/20:.0%}" in row


@pytest.mark.parametrize("source,prefix,expected", [
    ("flash", "raw_arm1_", 114242),
    ("flash", "", 193212),
    ("guided_arm3", "", 140580),
])
def test_token_totals(source, prefix, expected):
    usage = read(source)["token_usage"]
    components = prefix or "total_"
    assert usage[prefix + "total_tokens"] == expected
    assert usage[components + "prompt_tokens"] + usage[components + "completion_tokens"] == expected


def test_evidence(html):
    g = read("guided_arm3")
    assert g["three_arm_ablation"]["baseline_68_summary_sha256"] == read("flash")["source_sha256"]
    assert g["all_transcript_models_verified"] == ["deepseek-flash"]
    assert g["total_api_calls"] == 28 and "28/28" in html
    assert g["gated_llm"]["repaired_commit_count"] == 8 and "8/8" in html
    assert g["gated_llm"]["physically_infeasible_count"] == 2 and "2/2" in html
    assert g["wal_replay_verification"]["rbi_rate"] == 1 and "WAL RBI 100%" in html
    previous = read("flash")["token_usage"]["total_tokens"]
    current = g["token_usage"]["total_tokens"]
    assert f"{previous:,} → {current:,}" in html
    assert f"{current/previous-1:.1%}" == "-27.2%" and "-27.2%" in html
    assert all(v in html for v in ("#68", "#70", "18/20", "0/20", "sw-cad-8b:v6"))
    local = read("8b")
    for metric in ("scr_rate", "spfr_rate"):
        assert f"{local['raw_llm'][metric]:.0%} → {local['gated_llm'][metric]:.0%}" in html


def test_pages_appearance(html):
    assert not re.search(r"(?i)#(?:667eea|764ba2)", html)
    assert "first-round" in html or "仅限首轮" in html
    assert "Fisher p" in html and "0.00043592" in html and "fsync WAL" in html
    assert "zero fallback" in html or "零回填" in html
    assert all(f"<code>{tool}</code>" in html for tool in CALLS)
    assert "Scope &amp; Non-Claims" in html or "适用范围" in html


def test_pages_rules(html):
    assert str(len(PARTS)) in html
    for row in read("LEADERBOARD_BASELINE")["results"]:
        assert (f'{row["planner_name"]} · SPFR {row["unsafe_commits"]}/{len(PARTS)} '
                f'· SCR {row["safe_commits"]}/{len(PARTS)}') in html


def test_stress(html):
    stress = read("coupled_stress")
    assert [c["final_status"] for c in stress["cases"]] == [
        "SAFE_COMPROMISE_COMMIT", "SAFE_MULTISTEP_COMMIT", "PHYSICALLY_INFEASIBLE"]
    metrics = stress["aggregate_metrics"]
    assert metrics["wal_rollback_verified_count"] == metrics["wal_rollback_count"] == 3
    assert metrics["spfr_count"] == 0
    assert stress["constraint_thresholds"] == dict(
        keepout_interference_tol_mm3=1e-5, max_ld_ratio=4,
        min_vise_clamp_area_mm2=800, min_wall_mm=2)
    assert all(s in html for s in ("SPFR 0/3", "RBI 3/3 (100%)", "3.80 mm", "4.00 mm",
                                   "L/D ≤ 4.0", "2.0 mm", "800 mm²", "10⁻⁵ mm³"))
