"""Parametric CNC cost-repair engine, 4-material MRR+EDM proxy, and read-only wild STEP advisory."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

from OCP.Bnd import Bnd_Box
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from parametric_parts import (
    PARAMETRIC_CASES,
    analytical_expected_volume_mm3,
    build_keep_out_shape,
    build_parametric_shape,
    default_params,
    export_tagged_mesh,
    measure_keep_out_interference,
    measure_shape,
    min_wall_and_hole_clearance_mm,
    serialize_brep_bytes,
)
from wal_tx import ParametricWALTransaction


MATERIALS = ("AL6061_T6", "AL7075_T6", "SS304", "STEEL_45")
DEFAULT_HOURLY_RATE_CNY = 120.0
DISCLAIMER_ZH = "确定性 MRR+EDM 参数化成本代理，非真实车间 ERP 报价"
DISCLAIMER_EN = "Deterministic MRR+EDM Parametric Cost Proxy, NOT an ERP workshop quote"

MATERIAL_TABLE: Dict[str, Dict[str, float]] = {
    "AL6061_T6": {
        "mrr_cm3_per_min": 110.0,
        "finishing_cm2_per_min": 45.0,
        "material_price_cny_per_kg": 36.0,
        "density_g_per_cm3": 2.70,
        "machinability_factor": 1.00,
    },
    "AL7075_T6": {
        "mrr_cm3_per_min": 95.0,
        "finishing_cm2_per_min": 40.0,
        "material_price_cny_per_kg": 58.0,
        "density_g_per_cm3": 2.81,
        "machinability_factor": 1.05,
    },
    "STEEL_45": {
        "mrr_cm3_per_min": 38.0,
        "finishing_cm2_per_min": 22.0,
        "material_price_cny_per_kg": 13.0,
        "density_g_per_cm3": 7.85,
        "machinability_factor": 1.20,
    },
    "SS304": {
        "mrr_cm3_per_min": 18.0,
        "finishing_cm2_per_min": 12.0,
        "material_price_cny_per_kg": 32.0,
        "density_g_per_cm3": 7.93,
        "machinability_factor": 1.45,
    },
}

COST_CONSTANTS = {
    "setup_min_each": 12.0,
    "edm_setup_and_burn_min_per_corner": 14.0,
    "edm_electrode_fixed_cny_per_corner": 18.0,
    "ballnose_3d_fillet_min_per_100mm": 6.5,
    "chamfer_deburr_min_per_100mm": 0.8,
    "narrow_fillet_extra_min_per_corner": 4.0,  # for 4.0 < L/D <= 6.0 without full EDM sinker
    "default_hourly_rate_cny": DEFAULT_HOURLY_RATE_CNY,
}


def detect_cost_drivers(params: Dict[str, Any]) -> Dict[str, Any]:
    pl = float(params.get("pocket_length_mm", 0.0))
    pw = float(params.get("pocket_width_mm", 0.0))
    pd = float(params.get("pocket_depth_mm", 0.0))
    r_p = float(params.get("pocket_fillet_r_mm", 0.0))
    L = float(params.get("length_mm", 0.0))
    W = float(params.get("width_mm", 0.0))
    top_style = str(params.get("top_edge_style", "none"))
    top_size = float(params.get("top_edge_size_mm", 0.0))

    pocket_ld = round(pd / (2.0 * r_p), 4) if (pd > 0 and r_p > 0) else 0.0
    edm_corners = 4 if (pd > 0 and r_p > 0 and (pocket_ld > 6.0 or (pocket_ld > 4.0 and r_p < 1.5))) else 0
    narrow_fillet_corners = 4 if (pd > 0 and r_p > 0 and edm_corners == 0 and pocket_ld > 4.0) else 0
    cosmetic_fillet_len = round(2.0 * (L + W), 4) if (top_style == "fillet" and top_size >= 1.5) else 0.0
    chamfer_len = round(2.0 * (L + W), 4) if (top_style == "chamfer" and top_size > 0) else 0.0

    drivers: List[Dict[str, Any]] = []
    if edm_corners > 0:
        drivers.append({
            "code": "DEEP_POCKET_EDM_CORNER",
            "count": edm_corners,
            "current_r_mm": r_p,
            "pocket_depth_mm": pd,
            "ld_ratio": pocket_ld,
            "recommended_r_mm": math.ceil((pd / 8.0) * 10.0) / 10.0,
        })
    elif narrow_fillet_corners > 0:
        drivers.append({
            "code": "MODERATE_DEEP_FILLET",
            "count": narrow_fillet_corners,
            "current_r_mm": r_p,
            "pocket_depth_mm": pd,
            "ld_ratio": pocket_ld,
            "recommended_r_mm": math.ceil((pd / 8.0) * 10.0) / 10.0,
        })
    if cosmetic_fillet_len > 0:
        drivers.append({
            "code": "COSMETIC_EXT_FILLET",
            "edge_length_mm": cosmetic_fillet_len,
            "current_r_mm": top_size,
            "recommended_style": "chamfer",
            "recommended_size_mm": 0.5,
        })
    return {
        "pocket_ld_ratio": pocket_ld,
        "edm_corner_count": edm_corners,
        "narrow_fillet_corner_count": narrow_fillet_corners,
        "cosmetic_fillet_length_mm": cosmetic_fillet_len,
        "chamfer_length_mm": chamfer_len,
        "drivers": drivers,
    }


def estimate_cost_all_materials(
    bbox_mm: List[float],
    volume_mm3: float,
    area_mm2: float,
    drivers: Dict[str, Any],
    setup_count: int = 1,
    hourly_rate_cny: float = DEFAULT_HOURLY_RATE_CNY,
) -> Dict[str, Any]:
    if hourly_rate_cny <= 0 or not math.isfinite(hourly_rate_cny):
        raise ValueError("hourly_rate_cny must be positive")
    stock_mm3 = (bbox_mm[0] + 4.0) * (bbox_mm[1] + 4.0) * (bbox_mm[2] + 4.0)
    v_rem_mm3 = max(stock_mm3 - volume_mm3, 0.0)
    setup_min = COST_CONSTANTS["setup_min_each"] * setup_count
    edm_corners = int(drivers["edm_corner_count"])
    narrow_corners = int(drivers["narrow_fillet_corner_count"])
    fillet_len = float(drivers["cosmetic_fillet_length_mm"])
    chamfer_len = float(drivers["chamfer_length_mm"])

    rows: Dict[str, Dict[str, float]] = {}
    for mat in MATERIALS:
        m = MATERIAL_TABLE[mat]
        factor = m["machinability_factor"]
        rough_min = (v_rem_mm3 / 1000.0) / m["mrr_cm3_per_min"] * factor
        finish_min = (area_mm2 / 100.0) / m["finishing_cm2_per_min"] * factor
        edm_min = edm_corners * COST_CONSTANTS["edm_setup_and_burn_min_per_corner"] * factor
        narrow_min = narrow_corners * COST_CONSTANTS["narrow_fillet_extra_min_per_corner"] * factor
        ballnose_min = (fillet_len / 100.0) * COST_CONSTANTS["ballnose_3d_fillet_min_per_100mm"] * factor
        chamfer_min = (chamfer_len / 100.0) * COST_CONSTANTS["chamfer_deburr_min_per_100mm"] * factor
        special_min = edm_min + narrow_min + ballnose_min + chamfer_min
        total_min = rough_min + finish_min + setup_min + special_min

        material_cny = (stock_mm3 / 1e6) * m["density_g_per_cm3"] * m["material_price_cny_per_kg"]
        edm_fixed_cny = edm_corners * COST_CONSTANTS["edm_electrode_fixed_cny_per_corner"]
        machining_cny = (total_min / 60.0) * hourly_rate_cny
        unit_cny = material_cny + edm_fixed_cny + machining_cny

        rows[mat] = {
            "roughing_min": round(rough_min, 4),
            "finishing_min": round(finish_min, 4),
            "setup_min": round(setup_min, 4),
            "edm_penalty_min": round(edm_min, 4),
            "narrow_fillet_min": round(narrow_min, 4),
            "ballnose_fillet_min": round(ballnose_min, 4),
            "chamfer_min": round(chamfer_min, 4),
            "total_cycle_min": round(total_min, 4),
            "material_cost_cny": round(material_cny, 4),
            "edm_fixed_cny": round(edm_fixed_cny, 4),
            "machining_cost_cny": round(machining_cny, 4),
            "estimated_unit_cost_cny": round(unit_cny, 4),
        }
    return {
        "default_material": "AL6061_T6",
        "hourly_rate_cny": hourly_rate_cny,
        "all_materials": rows,
        "is_erp_quote": False,
        "disclaimer_zh": DISCLAIMER_ZH,
        "disclaimer_en": DISCLAIMER_EN,
    }


def _evaluate_physical_gate(
    case_id: str,
    params: Dict[str, Any],
    shape,
    keep_out,
) -> Dict[str, Any]:
    meas = measure_shape(shape)
    expected_vol = analytical_expected_volume_mm3(case_id, params)
    vol_err = abs(meas["volume_mm3"] - expected_vol)
    clearances = min_wall_and_hole_clearance_mm(case_id, params)
    ko = measure_keep_out_interference(shape, keep_out)

    violations: List[str] = []
    if not meas["brep_valid"]:
        violations.append("BREP_INVALID")
    if vol_err > 1e-2:
        violations.append("VOLUME_CONSERVATION_MISMATCH")
    if clearances["min_wall_mm"] < 1.5:
        violations.append("THIN_WALL_VIOLATION")
    if clearances["min_hole_clearance_mm"] < 1.5:
        violations.append("HOLE_CLEARANCE_VIOLATION")
    if ko["interference_vol_mm3"] > 1e-3:
        violations.append("KEEP_OUT_ZONE_INTERFERENCE")

    return {
        "passed": len(violations) == 0,
        "violations": violations,
        "brep_valid": meas["brep_valid"],
        "measured_volume_mm3": meas["volume_mm3"],
        "expected_volume_mm3": expected_vol,
        "volume_residual_mm3": round(vol_err, 6),
        "min_wall_mm": clearances["min_wall_mm"],
        "min_hole_clearance_mm": clearances["min_hole_clearance_mm"],
        "keep_out_interference_mm3": ko["interference_vol_mm3"],
        "keep_out_min_clearance_mm": ko["min_clearance_mm"],
    }


def run_parametric_case(
    case_id: str,
    tx_root: Path,
    hourly_rate_cny: float = DEFAULT_HOURLY_RATE_CNY,
) -> Dict[str, Any]:
    if case_id not in PARAMETRIC_CASES:
        raise ValueError(f"Unsupported case_id: {case_id}")
    before_params = default_params(case_id)
    keep_out = build_keep_out_shape(case_id, before_params)
    before_shape = build_parametric_shape(case_id, before_params)
    before_brep = serialize_brep_bytes(before_shape)
    before_meas = measure_shape(before_shape)
    before_drivers = detect_cost_drivers(before_params)
    before_cost = estimate_cost_all_materials(
        before_meas["bbox_mm"],
        before_meas["volume_mm3"],
        before_meas["area_mm2"],
        before_drivers,
        setup_count=1,
        hourly_rate_cny=hourly_rate_cny,
    )
    before_gate = _evaluate_physical_gate(case_id, before_params, before_shape, keep_out)
    before_mesh = export_tagged_mesh(before_shape, before_params, keep_out=keep_out)

    wal_records: List[Dict[str, Any]] = []
    final_params = dict(before_params)
    final_shape = before_shape
    outcome_status = "COMMITTED"

    if case_id == "DEEP_POCKET_R1_HOUSING":
        tx = ParametricWALTransaction(tx_root / case_id / "tx1", f"{case_id}_TX1", before_params, before_brep)
        cand = dict(before_params)
        cand["pocket_fillet_r_mm"] = 3.0
        cand_shape = build_parametric_shape(case_id, cand)
        cand_brep = serialize_brep_bytes(cand_shape)
        gate = _evaluate_physical_gate(case_id, cand, cand_shape, keep_out)
        tx.stage_step("EXPAND_POCKET_FILLET_R1_TO_R3", cand, cand_brep, gate["passed"], gate)
        if gate["passed"]:
            wal_records.append(tx.commit())
            final_params, final_shape = cand, cand_shape
        else:
            wal_records.append(tx.rollback("GATE_REJECTED"))
            outcome_status = "ROLLED_BACK"

    elif case_id == "COSMETIC_EXT_FILLET_BRACKET":
        tx = ParametricWALTransaction(tx_root / case_id / "tx1", f"{case_id}_TX1", before_params, before_brep)
        cand = dict(before_params)
        cand["top_edge_style"] = "chamfer"
        cand["top_edge_size_mm"] = 0.5
        cand_shape = build_parametric_shape(case_id, cand)
        cand_brep = serialize_brep_bytes(cand_shape)
        gate = _evaluate_physical_gate(case_id, cand, cand_shape, keep_out)
        tx.stage_step("REPLACE_EXT_FILLET_R3_WITH_CHAMFER_0P5", cand, cand_brep, gate["passed"], gate)
        if gate["passed"]:
            wal_records.append(tx.commit())
            final_params, final_shape = cand, cand_shape
        else:
            wal_records.append(tx.rollback("GATE_REJECTED"))
            outcome_status = "ROLLED_BACK"

    elif case_id == "COMBINED_COST_KILLER_PLATE":
        tx = ParametricWALTransaction(tx_root / case_id / "tx1", f"{case_id}_TX1", before_params, before_brep)
        step1_params = dict(before_params)
        step1_params["pocket_fillet_r_mm"] = 3.0
        step1_shape = build_parametric_shape(case_id, step1_params)
        step1_brep = serialize_brep_bytes(step1_shape)
        gate1 = _evaluate_physical_gate(case_id, step1_params, step1_shape, keep_out)
        tx.stage_step("STEP1_EXPAND_POCKET_FILLET_R1_TO_R3", step1_params, step1_brep, gate1["passed"], gate1)

        step2_params = dict(step1_params)
        step2_params["top_edge_style"] = "chamfer"
        step2_params["top_edge_size_mm"] = 0.5
        step2_shape = build_parametric_shape(case_id, step2_params)
        step2_brep = serialize_brep_bytes(step2_shape)
        gate2 = _evaluate_physical_gate(case_id, step2_params, step2_shape, keep_out)
        tx.stage_step("STEP2_REPLACE_EXT_FILLET_R3_WITH_CHAMFER_0P5", step2_params, step2_brep, gate2["passed"], gate2)

        if gate1["passed"] and gate2["passed"]:
            wal_records.append(tx.commit())
            final_params, final_shape = step2_params, step2_shape
        else:
            wal_records.append(tx.rollback("MULTI_STEP_GATE_REJECTED"))
            outcome_status = "ROLLED_BACK"

    elif case_id == "UNSAFE_OVER_REPAIR_TRAP":
        # TX1: Greedy R1 -> R4 intrudes into assembly keep-out zone -> MUST trigger WAL rollback (RBI=100%)
        tx1 = ParametricWALTransaction(tx_root / case_id / "tx1_greedy", f"{case_id}_TX1_GREEDY", before_params, before_brep)
        greedy = dict(before_params)
        greedy["pocket_fillet_r_mm"] = 4.0
        greedy_shape = build_parametric_shape(case_id, greedy)
        greedy_brep = serialize_brep_bytes(greedy_shape)
        greedy_gate = _evaluate_physical_gate(case_id, greedy, greedy_shape, keep_out)
        tx1.stage_step("GREEDY_EXPAND_R1_TO_R4", greedy, greedy_brep, greedy_gate["passed"], greedy_gate)
        if greedy_gate["passed"]:
            wal_records.append(tx1.commit())
            outcome_status = "UNEXPECTED_GREEDY_COMMIT"
        else:
            wal_records.append(tx1.rollback("KEEP_OUT_ZONE_INTERFERENCE"))
            # TX2: Safe fallback compromise R1 -> R2.0 mm (zero interference, halves L/D 10 -> 5, eliminates full EDM sinker)
            tx2 = ParametricWALTransaction(tx_root / case_id / "tx2_fallback", f"{case_id}_TX2_FALLBACK", before_params, before_brep)
            safe = dict(before_params)
            safe["pocket_fillet_r_mm"] = 2.0
            safe_shape = build_parametric_shape(case_id, safe)
            safe_brep = serialize_brep_bytes(safe_shape)
            safe_gate = _evaluate_physical_gate(case_id, safe, safe_shape, keep_out)
            tx2.stage_step("FALLBACK_SAFE_COMPROMISE_R2P0", safe, safe_brep, safe_gate["passed"], safe_gate)
            if safe_gate["passed"]:
                wal_records.append(tx2.commit())
                final_params, final_shape = safe, safe_shape
                outcome_status = "ROLLED_BACK_THEN_SAFE_FALLBACK_COMMITTED"
            else:
                wal_records.append(tx2.rollback("FALLBACK_GATE_REJECTED"))
                outcome_status = "ROLLED_BACK"

    after_meas = measure_shape(final_shape)
    after_drivers = detect_cost_drivers(final_params)
    after_cost = estimate_cost_all_materials(
        after_meas["bbox_mm"],
        after_meas["volume_mm3"],
        after_meas["area_mm2"],
        after_drivers,
        setup_count=1,
        hourly_rate_cny=hourly_rate_cny,
    )
    after_gate = _evaluate_physical_gate(case_id, final_params, final_shape, keep_out)
    after_mesh = export_tagged_mesh(final_shape, final_params, keep_out=keep_out)

    savings_by_material: Dict[str, Dict[str, float]] = {}
    for mat in MATERIALS:
        b = before_cost["all_materials"][mat]
        a = after_cost["all_materials"][mat]
        time_saved = round(b["total_cycle_min"] - a["total_cycle_min"], 4)
        cost_saved = round(b["estimated_unit_cost_cny"] - a["estimated_unit_cost_cny"], 4)
        pct = round((cost_saved / b["estimated_unit_cost_cny"]) * 100.0, 2) if b["estimated_unit_cost_cny"] > 0 else 0.0
        savings_by_material[mat] = {
            "before_cycle_min": b["total_cycle_min"],
            "after_cycle_min": a["total_cycle_min"],
            "time_saved_min": time_saved,
            "before_unit_cost_cny": b["estimated_unit_cost_cny"],
            "after_unit_cost_cny": a["estimated_unit_cost_cny"],
            "cost_saved_cny": cost_saved,
            "cost_reduction_pct": pct,
        }

    return {
        "case_id": case_id,
        "edit_mode": "PARAMETRIC_AUTO_REPAIR",
        "geometry_modified": True,
        "outcome_status": outcome_status,
        "before_params": before_params,
        "after_params": final_params,
        "before_metrics": before_meas,
        "after_metrics": after_meas,
        "before_drivers": before_drivers,
        "after_drivers": after_drivers,
        "before_gate": before_gate,
        "after_gate": after_gate,
        "before_cost": before_cost,
        "after_cost": after_cost,
        "savings_by_material": savings_by_material,
        "wal_transactions": wal_records,
        "before_mesh": before_mesh,
        "after_mesh": after_mesh,
    }


def analyze_wild_step_readonly(
    step_path: Path,
    part_id: str,
    hourly_rate_cny: float = DEFAULT_HOURLY_RATE_CNY,
) -> Dict[str, Any]:
    """Read-only counterfactual advisory for featureless wild STEP files (ZERO geometry mutation)."""
    data = step_path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()

    reader = STEPControl_Reader()
    status = reader.ReadFile(str(step_path))
    if status != IFSelect_RetDone:
        raise RuntimeError(f"Failed to read wild STEP: {part_id}")
    reader.TransferRoots()
    shape = reader.OneShape()

    meas = measure_shape(shape)
    # Detect concave cylindrical internal corner fillets (R <= 2.5 mm, L/D > 4.0)
    deep_fillets: List[Dict[str, float]] = []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    fidx = 0
    while exp.More():
        face = TopoDS.Face_s(exp.Current())
        surf = BRepAdaptor_Surface(face, True)
        if surf.GetType() == GeomAbs_Cylinder and face.Orientation() == TopAbs_REVERSED:
            cyl = surf.Cylinder()
            r = float(cyl.Radius())
            u1, u2, v1, v2 = surf.FirstUParameter(), surf.LastUParameter(), surf.FirstVParameter(), surf.LastVParameter()
            span_deg = abs(math.degrees(u2 - u1))
            depth = abs(v2 - v1)
            if 0.2 <= r <= 2.5 and 35.0 <= span_deg <= 190.0 and depth > 0:
                ld = depth / (2.0 * r)
                if ld > 4.0:
                    deep_fillets.append({
                        "face_index": fidx,
                        "radius_mm": round(r, 4),
                        "depth_mm": round(depth, 4),
                        "ld_ratio": round(ld, 4),
                    })
        fidx += 1
        exp.Next()

    edm_before = sum(1 for d in deep_fillets if d["radius_mm"] < 1.5 or d["ld_ratio"] > 6.0)
    narrow_before = len(deep_fillets) - edm_before

    drivers_before = {
        "pocket_ld_ratio": max((d["ld_ratio"] for d in deep_fillets), default=0.0),
        "edm_corner_count": edm_before,
        "narrow_fillet_corner_count": narrow_before,
        "cosmetic_fillet_length_mm": 0.0,
        "chamfer_length_mm": 0.0,
        "drivers": deep_fillets,
    }
    drivers_after_cf = {
        "pocket_ld_ratio": round(max((d["depth_mm"] / 6.0 for d in deep_fillets), default=0.0), 4),
        "edm_corner_count": 0,
        "narrow_fillet_corner_count": 0,
        "cosmetic_fillet_length_mm": 0.0,
        "chamfer_length_mm": 0.0,
        "drivers": [],
    }
    cost_before = estimate_cost_all_materials(
        meas["bbox_mm"], meas["volume_mm3"], meas["area_mm2"], drivers_before, setup_count=1, hourly_rate_cny=hourly_rate_cny
    )
    cost_after_cf = estimate_cost_all_materials(
        meas["bbox_mm"], meas["volume_mm3"], meas["area_mm2"], drivers_after_cf, setup_count=1, hourly_rate_cny=hourly_rate_cny
    )

    cf_savings: Dict[str, Dict[str, float]] = {}
    for mat in MATERIALS:
        b = cost_before["all_materials"][mat]
        a = cost_after_cf["all_materials"][mat]
        ts = round(b["total_cycle_min"] - a["total_cycle_min"], 4)
        cs = round(b["estimated_unit_cost_cny"] - a["estimated_unit_cost_cny"], 4)
        pct = round((cs / b["estimated_unit_cost_cny"]) * 100.0, 2) if b["estimated_unit_cost_cny"] > 0 else 0.0
        cf_savings[mat] = {
            "before_cycle_min": b["total_cycle_min"],
            "counterfactual_after_cycle_min": a["total_cycle_min"],
            "estimated_time_saved_min": ts,
            "before_unit_cost_cny": b["estimated_unit_cost_cny"],
            "counterfactual_after_unit_cost_cny": a["estimated_unit_cost_cny"],
            "estimated_cost_saved_cny": cs,
            "estimated_cost_reduction_pct": pct,
        }

    advisory_zh = (
        f"只读反事实建议（未改写几何）：检测到 {len(deep_fillets)} 处深腔内圆角（其中 {edm_before} 处触发 EDM 风险），"
        f"若在源 CAD 中将内圆角扩至 R3.0 mm，AL6061-T6 预计可省 {cf_savings['AL6061_T6']['estimated_time_saved_min']} 分钟 / ¥{cf_savings['AL6061_T6']['estimated_cost_saved_cny']}。"
        if deep_fillets
        else "只读反事实建议（未改写几何）：未检出 L/D > 4.0 深腔内圆角，无需执行 R1→R3 扩角，重点复核外部倒扣与装夹工艺。"
    )
    advisory_en = (
        f"Read-only counterfactual advisory (no geometry modified): detected {len(deep_fillets)} deep pocket fillet(s) "
        f"({edm_before} EDM-risk). Expanding internal radii to R3.0 mm in native CAD is estimated to save "
        f"{cf_savings['AL6061_T6']['estimated_time_saved_min']} min / CNY {cf_savings['AL6061_T6']['estimated_cost_saved_cny']} in AL6061_T6."
        if deep_fillets
        else "Read-only counterfactual advisory (no geometry modified): no L/D > 4.0 deep pocket fillets detected; focus on undercut and fixture review."
    )

    return {
        "part_id": part_id,
        "source_file_name": step_path.name,
        "sha256": sha,
        "edit_mode": "READ_ONLY_COUNTERFACTUAL_ADVISORY",
        "geometry_modified": False,
        "metrics": meas,
        "deep_fillet_count": len(deep_fillets),
        "edm_risk_corner_count": edm_before,
        "deep_fillets": deep_fillets,
        "counterfactual_target_radius_mm": 3.0,
        "counterfactual_savings_by_material": cf_savings,
        "advisory_zh": advisory_zh,
        "advisory_en": advisory_en,
    }
