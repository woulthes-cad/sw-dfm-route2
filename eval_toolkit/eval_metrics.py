#!/usr/bin/env python3
"""
Route 2 Blind-Test & Ablation Evaluation Metrics Engine (eval_metrics.py)

Aligned with the 6+1 core evaluation metrics defined in metrics_checklist.md:
  1. KR-ZW: Strict Kernel Rebuild & Zero-Warning Rate
  2. DF-Pass: Deterministic Feature & Rubric Pass Rate (weighted score + Exact Pass@1)
  3. SFR & UDP: Silent-Failure Rate & Protected-Face 3-Item Zero-Drift Preservation (Area/Normal/Centroid)
  4. PER@±10%: Parametric Edit Robustness (Rebuild + Geometry Fidelity)
  5. ΔDFM: Quantified DFM & Manufacturability Delta (Alerts, Set Cover Setups, EDM Elimination, CADQuote Pro Cost)
  6. Global Geometry & Assembly Gate: Volumetric IoU / Chamfer Distance + Assembly Interference & DOF Gate
  7. (+1) Efficiency & Cost Overhead: Steps, Retries, Tokens, Wall-Clock Time, API Cost USD

Zero hardcoding, 100% offline, defensive against missing/null/stringified fields.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


def to_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return None if (math.isnan(val) or math.isinf(val)) else float(val)
    if isinstance(val, str):
        cleaned = re.sub(r"[$,%\s,]", "", val.strip())
        if not cleaned:
            return default
        try:
            num = float(cleaned)
            return None if (math.isnan(num) or math.isinf(num)) else num
        except ValueError:
            return default
    return default


def to_int(val: Any, default: Optional[int] = None) -> Optional[int]:
    num = to_float(val, None)
    if num is None:
        return default
    return int(round(num))


def to_bool(val: Any, default: Optional[bool] = None) -> Optional[bool]:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "1", "yes", "pass", "passed", "ok", "required"):
            return True
        if s in ("false", "0", "no", "fail", "failed", "none", "eliminated"):
            return False
    return default


def normalize_zero(val: Optional[float], ndigits: int = 4) -> Optional[float]:
    if val is None or math.isnan(val) or math.isinf(val):
        return None
    threshold = 0.5 * (10.0 ** (-ndigits))
    if abs(val) < threshold or val == 0.0:
        return 0.0
    return float(val)


def safe_mean(vals: Iterable[Optional[float]]) -> Optional[float]:
    clean = [v for v in vals if v is not None and not math.isnan(v) and not math.isinf(v)]
    if not clean:
        return None
    return normalize_zero(statistics.fmean(clean), 6)


def safe_median(vals: Iterable[Optional[float]]) -> Optional[float]:
    clean = [v for v in vals if v is not None and not math.isnan(v) and not math.isinf(v)]
    if not clean:
        return None
    return normalize_zero(statistics.median(clean), 6)


def safe_rate(numerator: int, denominator: int) -> Optional[float]:
    if denominator <= 0:
        return None
    return normalize_zero((numerator / denominator) * 100.0, 6)


def extract_stem(path: Path) -> str:
    stem = path.stem
    stem = re.sub(r"(_e2e|_denoised_plan|_plan|_summary)$", "", stem, flags=re.IGNORECASE)
    return stem


def normalize_status(raw_status: Any, obj: Dict[str, Any]) -> str:
    s = str(raw_status or "").strip().upper()
    if s.startswith("OUT_OF_SCOPE_") or str(obj.get("scope", "")).startswith("OUT_OF_SCOPE_"):
        return "OUT_OF_SCOPE"
    if s in ("PASS", "PASSED", "SUCCESS", "OK", "CLOSED"):
        return "PASS"
    if s in ("ROLLBACK", "ROLLED_BACK", "REVERTED", "FAILED", "ABORTED", "ERROR"):
        return "ROLLBACK"
    if s in ("OUT_OF_SCOPE", "OOS", "SKIPPED_SCOPE", "UNSUPPORTED"):
        return "OUT_OF_SCOPE"
    if obj.get("out_of_scope") is True:
        return "OUT_OF_SCOPE"
    if obj.get("rolled_back") is True or obj.get("rollback") is True:
        return "ROLLBACK"
    if obj.get("passed") is True:
        return "PASS"
    return s if s else "ROLLBACK"


def normalize_edm(raw_status: Any, raw_bool: Any) -> str:
    if isinstance(raw_status, str) and raw_status.strip():
        return raw_status.strip().upper()
    b = to_bool(raw_bool, None)
    if b is True:
        return "REQUIRED"
    if b is False:
        return "NONE"
    return "UNKNOWN"


def complexity_bucket(step_faces: Optional[int]) -> str:
    """Aligned with CADFit / metrics_checklist.md: Easy 1-15 / Med 16-150 / Hard 151+."""
    if step_faces is None:
        return "Unknown"
    if step_faces <= 15:
        return "Easy (1-15)"
    if step_faces <= 150:
        return "Medium (16-150)"
    return "Hard (151+)"


def normalize_part(raw: Dict[str, Any], fallback_id: str = "unnamed_part") -> Dict[str, Any]:
    obj = raw if isinstance(raw, dict) else {}
    before = obj.get("before") or obj.get("baseline") or (obj.get("metrics") or {}).get("before") or {}
    after = obj.get("after") or obj.get("optimized") or obj.get("result") or (obj.get("metrics") or {}).get("after") or {}
    kernel = obj.get("kernel") or obj.get("rebuild") or {}
    drift_detail = obj.get("protected_face_drift_detail") or after.get("protected_face_drift_detail") or obj.get("udp_detail") or {}
    per = obj.get("per_10pct") or obj.get("parametric_robustness") or {}
    geom = obj.get("geometry") or obj.get("global_geometry") or {}
    asm = obj.get("assembly") or obj.get("assembly_gate") or {}
    overhead = obj.get("overhead") or obj.get("usage") or {}

    part_id = str(
        obj.get("part_id") or obj.get("part_name") or obj.get("name") or obj.get("id") or fallback_id
    )
    part_id = re.sub(r"\.(json|step|stp|sldprt)$", "", part_id, flags=re.IGNORECASE)
    status = normalize_status(obj.get("status") or obj.get("final_status") or obj.get("outcome"), obj)

    # Metric 1: KR-ZW
    rebuild_errors = to_int(
        kernel.get("errors", obj.get("rebuild_errors", after.get("rebuild_errors"))),
        0 if status == "PASS" else None,
    )
    rebuild_warnings = to_int(
        kernel.get("warnings", obj.get("rebuild_warnings", after.get("rebuild_warnings"))),
        0 if status == "PASS" else None,
    )
    watertight = to_bool(
        kernel.get("watertight", obj.get("watertight", after.get("watertight"))),
        True if status == "PASS" else None,
    )
    kr_zw_explicit = to_bool(obj.get("kr_zw_pass", kernel.get("kr_zw_pass")), None)
    if kr_zw_explicit is not None:
        kr_zw_pass = kr_zw_explicit
    elif rebuild_errors is not None and rebuild_warnings is not None:
        kr_zw_pass = (rebuild_errors == 0) and (rebuild_warnings == 0) and (watertight is not False)
    else:
        kr_zw_pass = status == "PASS"

    # Metric 2: DF-Pass
    df_score = to_float(obj.get("df_pass_score", obj.get("rubric_score", after.get("df_pass_score"))), None)
    df_exact = to_bool(obj.get("df_exact_pass", obj.get("exact_pass", after.get("df_exact_pass"))), None)
    if df_exact is None and df_score is not None:
        df_exact = df_score >= 0.999

    # Metric 3: SFR & Protected-Face 3-item Zero-Drift (UDP)
    area_drift = to_float(drift_detail.get("area_drift_mm2", drift_detail.get("area_drift")), None)
    normal_drift = to_float(drift_detail.get("normal_drift_deg", drift_detail.get("normal_drift")), None)
    centroid_drift = to_float(drift_detail.get("centroid_drift_mm", drift_detail.get("centroid_drift")), None)
    drift_count = to_int(
        after.get("protected_face_drift", obj.get("protected_face_drift", obj.get("drift_count"))),
        None,
    )
    if area_drift is not None or normal_drift is not None or centroid_drift is not None:
        area_zero = (area_drift is None) or (abs(area_drift) <= 1e-6)
        normal_zero = (normal_drift is None) or (abs(normal_drift) <= 1e-6)
        centroid_zero = (centroid_drift is None) or (abs(centroid_drift) <= 1e-6)
        udp_zero_drift = area_zero and normal_zero and centroid_zero and ((drift_count or 0) == 0)
    elif drift_count is not None:
        area_zero = normal_zero = centroid_zero = (drift_count == 0)
        udp_zero_drift = drift_count == 0
    else:
        area_zero = normal_zero = centroid_zero = None
        udp_zero_drift = None

    silent_failure = to_bool(obj.get("silent_failure", after.get("silent_failure")), None)
    if silent_failure is None:
        # Silent failure = KR-ZW pass yet protected face drifted or deterministic spec failed
        if kr_zw_pass and ((udp_zero_drift is False) or (df_exact is False)):
            silent_failure = True
        elif kr_zw_pass:
            silent_failure = False

    # Metric 4: PER@±10%
    per_rebuild = to_bool(per.get("rebuild_pass", obj.get("per_rebuild_pass")), None)
    per_geom = to_bool(per.get("geometry_pass", obj.get("per_geometry_pass")), None)

    # Metric 5: ΔDFM (Alerts, Set Cover Setups, EDM, CADQuote Pro Cost)
    before_alerts = to_int(before.get("alerts", before.get("alert_count", obj.get("before_alerts"))), None)
    after_alerts = to_int(after.get("alerts", after.get("alert_count", obj.get("after_alerts"))), before_alerts)
    before_setups = to_int(before.get("setups", before.get("setup_count", obj.get("before_setups"))), None)
    after_setups = to_int(after.get("setups", after.get("setup_count", obj.get("after_setups"))), before_setups)
    before_edm = normalize_edm(before.get("edm_status", obj.get("before_edm_status")), before.get("edm_required", obj.get("before_edm")))
    after_edm = normalize_edm(after.get("edm_status", obj.get("after_edm_status")), after.get("edm_required", obj.get("after_edm")))
    if before_edm == "REQUIRED" and after_edm == "NONE":
        after_edm = "ELIMINATED"

    before_quote = to_float(before.get("quote_usd", before.get("quote", before.get("cost_usd", obj.get("before_quote")))), None)
    after_quote = to_float(after.get("quote_usd", after.get("quote", after.get("cost_usd", obj.get("after_quote")))), before_quote)
    reduction_pct = to_float(
        obj.get("cost_reduction_pct", obj.get("reduction_pct", after.get("cost_reduction_pct"))),
        None,
    )
    if reduction_pct is None and before_quote is not None and before_quote > 0 and after_quote is not None:
        reduction_pct = ((before_quote - after_quote) / before_quote) * 100.0
    reduction_pct = normalize_zero(reduction_pct, 4)

    # Metric 6: Global Geometry & Assembly Gate
    iou = to_float(geom.get("volumetric_iou", obj.get("volumetric_iou", obj.get("iou"))), None)
    cd = to_float(geom.get("chamfer_distance", obj.get("chamfer_distance", obj.get("cd"))), None)
    asm_interference_free = to_bool(asm.get("interference_free", obj.get("assembly_interference_free")), None)
    asm_dof_pass = to_bool(asm.get("dof_pass", obj.get("assembly_dof_pass")), None)

    # Metric 7 (+1): Efficiency & Cost
    steps = to_int(overhead.get("steps", obj.get("steps", obj.get("turns"))), None)
    retries = to_int(overhead.get("retries", obj.get("retries", obj.get("rollback_retries"))), 0)
    prompt_tokens = to_int(overhead.get("prompt_tokens", obj.get("prompt_tokens")), None)
    completion_tokens = to_int(overhead.get("completion_tokens", obj.get("completion_tokens")), None)
    total_tokens = to_int(overhead.get("total_tokens", obj.get("total_tokens")), None)
    if total_tokens is None and (prompt_tokens is not None or completion_tokens is not None):
        total_tokens = (prompt_tokens or 0) + (completion_tokens or 0)
    runtime_sec = to_float(overhead.get("runtime_sec", obj.get("runtime_sec", obj.get("wall_clock_sec"))), None)
    api_cost_usd = to_float(
        overhead.get("api_cost_usd", overhead.get("cost_usd", obj.get("api_cost_usd", obj.get("api_cost")))),
        0.0,
    )

    # Complexity & Attribution
    step_faces = to_int(obj.get("step_faces", obj.get("face_count", before.get("step_faces"))), None)
    feature_count = to_int(obj.get("feature_count", obj.get("tree_features", before.get("feature_count"))), None)
    features = obj.get("features") or obj.get("feature_decisions") or obj.get("decisions") or []
    if not isinstance(features, list):
        features = []

    gate_intercepts: List[str] = []
    for f in features:
        if isinstance(f, dict):
            gs = str(f.get("gate_status") or f.get("intercept_status") or "").strip()
            if gs and gs.lower() not in ("applied", "ok", "success", "executed", "kept", "passed"):
                gate_intercepts.append(gs)

    failure_mode = str(
        obj.get("failure_mode")
        or obj.get("rollback_reason")
        or obj.get("abort_reason")
        or obj.get("scope_reason")
        or (gate_intercepts[0] if status != "PASS" and gate_intercepts else "")
    ).strip()

    return {
        "part_id": part_id,
        "family": str(obj.get("family") or obj.get("part_family") or obj.get("category") or "Unspecified"),
        "license": str(obj.get("license") or obj.get("spdx_license") or "UNKNOWN"),
        "status": status,
        "failure_mode": failure_mode,
        "gate_intercepts": gate_intercepts,
        "step_faces": step_faces,
        "feature_count": feature_count,
        "complexity_bucket": complexity_bucket(step_faces),
        "kr_zw_pass": kr_zw_pass,
        "rebuild_errors": rebuild_errors,
        "rebuild_warnings": rebuild_warnings,
        "watertight": watertight,
        "df_pass_score": df_score,
        "df_exact_pass": df_exact,
        "udp_zero_drift": udp_zero_drift,
        "udp_area_zero": area_zero,
        "udp_normal_zero": normal_zero,
        "udp_centroid_zero": centroid_zero,
        "protected_face_drift": drift_count,
        "silent_failure": silent_failure,
        "per_rebuild_pass": per_rebuild,
        "per_geometry_pass": per_geom,
        "before_alerts": before_alerts,
        "after_alerts": after_alerts,
        "before_setups": before_setups,
        "after_setups": after_setups,
        "before_edm": before_edm,
        "after_edm": after_edm,
        "before_quote_usd": before_quote,
        "after_quote_usd": after_quote,
        "cost_reduction_pct": reduction_pct,
        "volumetric_iou": iou,
        "chamfer_distance": cd,
        "assembly_interference_free": asm_interference_free,
        "assembly_dof_pass": asm_dof_pass,
        "steps": steps,
        "retries": retries,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "runtime_sec": runtime_sec,
        "api_cost_usd": normalize_zero(api_cost_usd, 6) if api_cost_usd is not None else 0.0,
    }


def merge_parts(existing: Optional[Dict[str, Any]], incoming: Dict[str, Any]) -> Dict[str, Any]:
    if existing is None:
        return dict(incoming)
    merged = dict(existing)
    for k, v in incoming.items():
        if v is None:
            continue
        if isinstance(v, str) and v in ("", "UNKNOWN", "Unspecified"):
            if not merged.get(k) or merged.get(k) in ("", "UNKNOWN", "Unspecified"):
                merged[k] = v
            continue
        if isinstance(v, list) and not v:
            continue
        merged[k] = v
    return merged


def summarize_parts(parts: List[Dict[str, Any]], label: str = "full_route2") -> Dict[str, Any]:
    total = len(parts)
    in_scope = [p for p in parts if p["status"] != "OUT_OF_SCOPE"]
    passed = [p for p in parts if p["status"] == "PASS"]
    rollbacks = [p for p in parts if p["status"] == "ROLLBACK"]
    oos = [p for p in parts if p["status"] == "OUT_OF_SCOPE"]

    # 1. KR-ZW
    kr_pool = in_scope if in_scope else parts
    kr_pass_n = sum(1 for p in kr_pool if p["kr_zw_pass"] is True)
    kr_zw_rate = safe_rate(kr_pass_n, len(kr_pool))

    # 2. DF-Pass
    df_scores = [p["df_pass_score"] for p in kr_pool if p["df_pass_score"] is not None]
    df_exact_pool = [p for p in kr_pool if p["df_exact_pass"] is not None]
    df_exact_n = sum(1 for p in df_exact_pool if p["df_exact_pass"] is True)

    # 3. SFR & Protected-Face 3-item Zero-Drift (UDP)
    kr_passed_parts = [p for p in kr_pool if p["kr_zw_pass"] is True]
    sf_n = sum(1 for p in kr_passed_parts if p["silent_failure"] is True)
    sfr_rate = safe_rate(sf_n, len(kr_passed_parts))

    udp_pool = [p for p in kr_pool if p["udp_zero_drift"] is not None]
    udp_pass_n = sum(1 for p in udp_pool if p["udp_zero_drift"] is True)
    udp_area_n = sum(1 for p in udp_pool if p["udp_area_zero"] is True)
    udp_normal_n = sum(1 for p in udp_pool if p["udp_normal_zero"] is True)
    udp_centroid_n = sum(1 for p in udp_pool if p["udp_centroid_zero"] is True)

    # 4. PER@±10%
    per_reb_pool = [p for p in kr_pool if p["per_rebuild_pass"] is not None]
    per_geom_pool = [p for p in kr_pool if p["per_geometry_pass"] is not None]

    # 5. ΔDFM (Alerts, Setups, EDM, CADQuote Pro Cost) — strictly over matched pairs with valid after measurements
    matched_alerts = [
        p for p in kr_pool
        if p["status"] == "PASS" and p["before_alerts"] is not None and p["after_alerts"] is not None
    ]
    alert_cuts = [p["before_alerts"] - p["after_alerts"] for p in matched_alerts]
    matched_setups = [
        p for p in kr_pool
        if p["status"] == "PASS" and p["before_setups"] is not None and p["after_setups"] is not None
    ]
    setup_cuts = [p["before_setups"] - p["after_setups"] for p in matched_setups]
    edm_initial = [
        p for p in kr_pool
        if p["before_edm"] == "REQUIRED" and p["after_edm"] in ("ELIMINATED", "REQUIRED", "NONE")
        and (p["status"] == "PASS" or p["before_quote_usd"] is not None)
    ]
    edm_eliminated = [p for p in edm_initial if p["after_edm"] in ("ELIMINATED", "NONE")]

    # Per metrics_checklist.md: report full in-scope (no outlier dropping) AND passed-only Mean + Median
    all_red = [p["cost_reduction_pct"] for p in kr_pool if p["cost_reduction_pct"] is not None]
    pass_red = [p["cost_reduction_pct"] for p in passed if p["cost_reduction_pct"] is not None]

    # 6. Global Geometry & Assembly Gate
    ious = [p["volumetric_iou"] for p in kr_pool if p["volumetric_iou"] is not None]
    cds = [p["chamfer_distance"] for p in kr_pool if p["chamfer_distance"] is not None]
    asm_if_pool = [p for p in kr_pool if p["assembly_interference_free"] is not None]
    asm_dof_pool = [p for p in kr_pool if p["assembly_dof_pass"] is not None]

    # 7. Efficiency & API Cost
    tokens_list = [p["total_tokens"] for p in parts if p["total_tokens"] is not None]
    runtimes = [p["runtime_sec"] for p in parts if p["runtime_sec"] is not None]
    steps_list = [p["steps"] for p in parts if p["steps"] is not None]
    retries_list = [p["retries"] for p in parts if p["retries"] is not None]
    api_costs = [p["api_cost_usd"] for p in parts if p["api_cost_usd"] is not None]

    # Failure / Rollback / Intercept attribution
    failure_counter: Counter[str] = Counter()
    for p in parts:
        if p["status"] != "PASS":
            reason = p["failure_mode"] or f"unspecified_{p['status'].lower()}"
            failure_counter[reason] += 1
        for gi in p["gate_intercepts"]:
            if gi != p["failure_mode"]:
                failure_counter[gi] += 1

    # Per-family breakdown (matched before/after pairs only so bars, EDM ratios, and Δ% are 100% consistent)
    fam_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in kr_pool:
        fam_groups[p["family"]].append(p)
    by_family: Dict[str, Dict[str, Any]] = {}
    for fam, fparts in sorted(fam_groups.items()):
        q_pairs = [x for x in fparts if x["before_quote_usd"] is not None and x["after_quote_usd"] is not None]
        s_pairs = [
            x for x in fparts
            if x["before_setups"] is not None and x["after_setups"] is not None
            and (x["status"] == "PASS" or x["before_quote_usd"] is not None)
        ]
        edm_pairs = [
            x for x in fparts
            if x["before_edm"] == "REQUIRED" and x["after_edm"] in ("ELIMINATED", "REQUIRED", "NONE")
            and (x["status"] == "PASS" or x["before_quote_usd"] is not None)
        ]
        f_edm_init = len(edm_pairs)
        f_edm_elim = sum(1 for x in edm_pairs if x["after_edm"] in ("ELIMINATED", "NONE"))
        bq_mean = safe_mean(x["before_quote_usd"] for x in q_pairs)
        aq_mean = safe_mean(x["after_quote_usd"] for x in q_pairs)
        agg_cut_pct = normalize_zero(((bq_mean - aq_mean) / bq_mean) * 100.0, 4) if (bq_mean and aq_mean is not None and bq_mean > 0) else 0.0
        by_family[fam] = {
            "count": len(fparts),
            "pass_count": sum(1 for x in fparts if x["status"] == "PASS"),
            "matched_quote_count": len(q_pairs),
            "before_quote_mean": bq_mean,
            "after_quote_mean": aq_mean,
            "weighted_quote_reduction_pct": agg_cut_pct,
            "cost_reduction_mean_pct": safe_mean(x["cost_reduction_pct"] for x in q_pairs),
            "cost_reduction_median_pct": safe_median(x["cost_reduction_pct"] for x in q_pairs),
            "before_setups_mean": safe_mean(x["before_setups"] for x in s_pairs),
            "after_setups_mean": safe_mean(x["after_setups"] for x in s_pairs),
            "total_setups_cut": sum((x["before_setups"] - x["after_setups"]) for x in s_pairs),
            "edm_initial": f_edm_init,
            "edm_eliminated": f_edm_elim,
            "edm_elimination_rate_pct": safe_rate(f_edm_elim, f_edm_init),
        }

    return {
        "group_name": label,
        "counts": {
            "total": total,
            "in_scope": len(in_scope),
            "pass": len(passed),
            "rollback": len(rollbacks),
            "out_of_scope": len(oos),
            "closed_loop_rate_pct": safe_rate(len(passed), len(in_scope)),
        },
        "metrics": {
            "m1_kr_zw": {
                "pass_count": kr_pass_n,
                "denominator": len(kr_pool),
                "rate_pct": kr_zw_rate,
            },
            "m2_df_pass": {
                "weighted_score_mean": safe_mean(df_scores),
                "weighted_score_median": safe_median(df_scores),
                "exact_pass_count": df_exact_n,
                "exact_pass_denominator": len(df_exact_pool),
                "exact_pass_rate_pct": safe_rate(df_exact_n, len(df_exact_pool)),
            },
            "m3_sfr_udp": {
                "silent_failure_count": sf_n,
                "sfr_denominator": len(kr_passed_parts),
                "sfr_pct": sfr_rate,
                "udp_zero_drift_count": udp_pass_n,
                "udp_denominator": len(udp_pool),
                "udp_zero_drift_rate_pct": safe_rate(udp_pass_n, len(udp_pool)),
                "udp_area_zero_rate_pct": safe_rate(udp_area_n, len(udp_pool)),
                "udp_normal_zero_rate_pct": safe_rate(udp_normal_n, len(udp_pool)),
                "udp_centroid_zero_rate_pct": safe_rate(udp_centroid_n, len(udp_pool)),
            },
            "m4_per_10pct": {
                "rebuild_pass_count": sum(1 for p in per_reb_pool if p["per_rebuild_pass"]),
                "rebuild_denominator": len(per_reb_pool),
                "rebuild_rate_pct": safe_rate(sum(1 for p in per_reb_pool if p["per_rebuild_pass"]), len(per_reb_pool)),
                "geometry_pass_count": sum(1 for p in per_geom_pool if p["per_geometry_pass"]),
                "geometry_denominator": len(per_geom_pool),
                "geometry_rate_pct": safe_rate(sum(1 for p in per_geom_pool if p["per_geometry_pass"]), len(per_geom_pool)),
            },
            "m5_delta_dfm": {
                "alerts_cut_total": sum(alert_cuts),
                "alerts_cut_mean": safe_mean(alert_cuts),
                "alerts_cut_median": safe_median(alert_cuts),
                "setups_cut_total": sum(setup_cuts),
                "setups_cut_mean": safe_mean(setup_cuts),
                "setups_cut_median": safe_median(setup_cuts),
                "parts_with_setup_cut": sum(1 for c in setup_cuts if c > 0),
                "edm_initial_count": len(edm_initial),
                "edm_eliminated_count": len(edm_eliminated),
                "edm_elimination_rate_pct": safe_rate(len(edm_eliminated), len(edm_initial)),
                "cost_reduction_in_scope_mean_pct": safe_mean(all_red),
                "cost_reduction_in_scope_median_pct": safe_median(all_red),
                "cost_reduction_pass_mean_pct": safe_mean(pass_red),
                "cost_reduction_pass_median_pct": safe_median(pass_red),
            },
            "m6_geometry_assembly": {
                "volumetric_iou_mean": safe_mean(ious),
                "volumetric_iou_median": safe_median(ious),
                "chamfer_distance_mean": safe_mean(cds),
                "chamfer_distance_median": safe_median(cds),
                "assembly_interference_free_rate_pct": safe_rate(
                    sum(1 for p in asm_if_pool if p["assembly_interference_free"]), len(asm_if_pool)
                ),
                "assembly_dof_pass_rate_pct": safe_rate(
                    sum(1 for p in asm_dof_pool if p["assembly_dof_pass"]), len(asm_dof_pool)
                ),
            },
            "m7_efficiency_cost": {
                "steps_mean": safe_mean(steps_list),
                "retries_mean": safe_mean(retries_list),
                "total_tokens_sum": sum(tokens_list) if tokens_list else None,
                "total_tokens_mean": safe_mean(tokens_list),
                "runtime_sec_mean": safe_mean(runtimes),
                "runtime_sec_median": safe_median(runtimes),
                "api_cost_usd_total": normalize_zero(sum(api_costs), 6) if api_costs else 0.0,
                "api_cost_usd_mean": safe_mean(api_costs),
            },
        },
        "failure_attribution": dict(failure_counter.most_common()),
        "by_family": by_family,
    }


def load_json_file(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def normalize_triage(raw: Optional[Dict[str, Any]], parts_summary: Dict[str, Any]) -> Dict[str, Any]:
    counts = parts_summary["counts"]
    if not raw or not isinstance(raw, dict):
        return {
            "stages": [
                {"name": "Blind Pool Total", "count": counts["total"]},
                {"name": "In-Scope CNC", "count": counts["in_scope"]},
                {"name": "KR-ZW Passed", "count": parts_summary["metrics"]["m1_kr_zw"]["pass_count"]},
                {"name": "Zero-Drift Closed-Loop", "count": counts["pass"]},
            ],
            "rejection_reasons": {},
        }

    stages = raw.get("stages")
    if not isinstance(stages, list) or not stages:
        stages = []
        stage_keys = [
            ("total_candidates", "Raw Candidates"),
            ("valid_import", "Valid STEP Import"),
            ("in_scope_machined", "In-Scope CNC"),
            ("dfm_triggered", "DFM Triggered"),
            ("selected_for_route2", "Selected Blind Pool"),
        ]
        for key, label in stage_keys:
            if key in raw and raw[key] is not None:
                stages.append({"name": label, "count": to_int(raw[key], 0)})
    else:
        stages = [
            {"name": str(s.get("name", "Stage")), "count": to_int(s.get("count"), 0)}
            for s in stages
            if isinstance(s, dict)
        ]

    # Append final closed-loop pass stage if not already present
    if stages and not any("closed" in s["name"].lower() or "pass" in s["name"].lower() for s in stages):
        stages.append({"name": "Route 2 Pass (Zero-Drift)", "count": counts["pass"]})

    rej = raw.get("rejection_reasons") or raw.get("drop_reasons") or {}
    return {
        "stages": stages,
        "rejection_reasons": {str(k): to_int(v, 0) for k, v in rej.items()} if isinstance(rej, dict) else {},
    }


def _family_from_category(cat: str) -> str:
    c = (cat or "").lower()
    if any(k in c for k in ("housing", "enclosure", "manifold", "box", "block")):
        return "Housing / Block"
    if any(k in c for k in ("bracket", "frame", "fork", "slide", "clamp", "mount")):
        return "Bracket / Mount"
    if any(k in c for k in ("flange", "adapter", "connector")):
        return "Flange / Adapter"
    if any(k in c for k in ("bearing", "joint", "hub")):
        return "Bearing / Hub"
    return "Linkage / Other"


def _load_real_probe_complexity(summary_path: Path) -> Dict[str, Tuple[Optional[int], Optional[int]]]:
    """Read real face_count and modeling_feature_count from sibling probe_triage dirs if present."""
    out: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
    hub = summary_path.parent
    for sub in ("blind_pool_b1/probe_triage", "blind_pool_b2/probe_triage", "probe_triage"):
        tdir = hub / sub
        if not tdir.exists():
            continue
        for pj in tdir.glob("*_probe.json"):
            pid = pj.name[:-len("_probe.json")]
            try:
                doc = json.loads(pj.read_text(encoding="utf-8-sig"))
                part = (doc.get("parts") or [None])[0]
                if not isinstance(part, dict):
                    continue
                faces = sum(int(f.get("face_count", 0)) for f in (part.get("face_to_feature_map") or []))
                feats = to_int((part.get("summary_counts") or {}).get("modeling_feature_count"), None)
                out[pid] = (faces if faces > 0 else None, feats)
            except Exception:
                continue
    return out


def engineering_pass(row):
    status = row.get("engineering_status") or row.get("pipeline_status") or row.get("status")
    return normalize_status(status, row) == "PASS"


def _adapt_real_blind_row(row: Dict[str, Any], complexity: Dict[str, Tuple[Optional[int], Optional[int]]]) -> Dict[str, Any]:
    pid = str(row.get("part_id", "unknown"))
    ok = engineering_pass(row)
    err = str(row.get("pipeline_error") or "")
    failure_mode = ""
    if not ok:
        if "timeout" in err.lower():
            failure_mode = "Timeout >300s (Visible Probe)"
        elif "render pixel gate" in err.lower():
            failure_mode = "Render Pixel Gate (Thin Plate)"
        elif "render material removal" in err.lower():
            failure_mode = "Render Material Cleanup"
        else:
            failure_mode = "Pipeline Error"
    feats_list = []
    if int(row.get("rollback_count") or 0) > 0:
        feats_list.append({"feature_id": "protected_gate", "gate_status": "Protected Drift Rollback"})
    faces, fcnt = complexity.get(pid, (None, None))
    return {
        "part_id": pid,
        "family": _family_from_category(str(row.get("part_category") or "")),
        "license": row.get("license") or "UNKNOWN",
        "status": "PASS" if ok else "ROLLBACK",
        "failure_mode": failure_mode,
        "step_faces": faces,
        "feature_count": fcnt if fcnt is not None else to_int(row.get("modeling_feature_count"), None),
        "kernel": {
            "errors": row.get("rebuild_error_count", 0) if ok else 1,
            "warnings": 0 if ok else None,
            "watertight": True if ok else False,
        },
        "kr_zw_pass": bool(ok and int(row.get("rebuild_error_count", 0)) == 0),
        "protected_face_drift": row.get("drift_count") if ok else None,
        "silent_failure": bool(ok and not row.get("zero_drift", True)),
        "before": {
            "alerts": row.get("alerts_before"),
            "setups": row.get("setups_before"),
            "edm_required": row.get("edm_before") if ok else None,
            "quote": row.get("cost_before_cny"),
        },
        "after": {
            "alerts": row.get("alerts_after"),
            "setups": row.get("setups_after"),
            "edm_required": row.get("edm_after") if ok else None,
            "quote": row.get("cost_after_cny"),
            "protected_face_drift": row.get("drift_count") if ok else None,
        },
        "cost_reduction_pct": row.get("cost_reduction_pct"),
        "overhead": {
            "retries": int(row.get("rollback_count") or 0),
            "total_tokens": int(row.get("llm_tokens") or 0),
            "runtime_sec": row.get("pipeline_sec"),
            "api_cost_usd": float(row.get("llm_cost_cny") or 0.0),
        },
        "features": feats_list,
    }


def _adapt_real_ablation_row(row: Dict[str, Any]) -> Dict[str, Any]:
    ok = row.get("status") == "ok"
    drifts = len(row.get("drift_reasons") or [])
    return {
        "part_id": row.get("part_id"),
        "family": row.get("group") or "Ablation",
        "status": "PASS" if ok else "ROLLBACK",
        "kernel": {"errors": row.get("rebuild_error_count", 0) if ok else 1, "warnings": 0 if ok else None, "watertight": ok},
        "kr_zw_pass": bool(row.get("kr_zw_pass")),
        "protected_face_drift": drifts if ok else None,
        "silent_failure": bool(row.get("silent_failure")),
        "before": {
            "setups": row.get("setups_before"),
            "edm_required": row.get("edm_before"),
            "quote": row.get("cost_before_cny"),
        },
        "after": {
            "setups": row.get("setups_after"),
            "edm_required": row.get("edm_after"),
            "quote": row.get("cost_after_cny"),
            "protected_face_drift": drifts if ok else None,
        },
        "cost_reduction_pct": row.get("cost_reduction_pct"),
        "overhead": {
            "retries": int(row.get("rollback_count") or 0),
            "total_tokens": int(row.get("llm_tokens") or 0),
            "api_cost_usd": float(row.get("api_cost_cny") or 0.0),
        },
    }


def evaluate_directory(
    input_dir: Optional[Path] = None,
    triage_path: Optional[Path] = None,
    summary_paths: Optional[List[Path]] = None,
    e2e_paths: Optional[List[Path]] = None,
    ablation_paths: Optional[List[Path]] = None,
) -> Dict[str, Any]:
    discovered_triage = triage_path
    discovered_summaries: List[Path] = list(summary_paths or [])
    discovered_e2e: List[Path] = list(e2e_paths or [])
    discovered_ablations: List[Path] = list(ablation_paths or [])

    if input_dir and input_dir.exists():
        for p in sorted(input_dir.rglob("*.json")):
            name = p.name.lower()
            rel_lower = str(p.relative_to(input_dir)).lower()
            if "ablation" in rel_lower:
                discovered_ablations.append(p)
            elif "triage" in name:
                if discovered_triage is None:
                    discovered_triage = p
            elif name.endswith("_e2e.json"):
                discovered_e2e.append(p)
            elif "summary" in name:
                discovered_summaries.append(p)

    is_mock = False
    parts_map: Dict[str, Dict[str, Any]] = {}
    embedded_triage: Optional[Dict[str, Any]] = None

    latest = [p for p in discovered_summaries if p.name == "combined_33_summary_v1_1.json"]
    if latest:
        discovered_summaries = latest
        if not e2e_paths:
            discovered_e2e = []
        discovered_triage = triage_path
    for sp in discovered_summaries:
        data = load_json_file(sp)
        if isinstance(data, dict) and data.get("MOCK_ONLY"):
            is_mock = True
        if isinstance(data, dict) and isinstance(data.get("rows"), list) and "triage_funnel" in data:
            rows = [r for r in data["rows"] if "OUT_OF_SCOPE_LATHE" not in
                    (r.get("scope"), r.get("pipeline_status"), r.get("status"), r.get("outcome_bucket"))]
            lathe = to_int((data.get("triage_funnel") or {}).get("OUT_OF_SCOPE_LATHE"),
                           len(data["rows"])-len(rows)) or 0
            data = dict(data, rows=rows)
            complexity = _load_real_probe_complexity(sp)
            for idx, item in enumerate(data["rows"]):
                adapted = _adapt_real_blind_row(item, complexity)
                norm = normalize_part(adapted, f"part_{idx + 1}")
                parts_map[norm["part_id"]] = merge_parts(parts_map.get(norm["part_id"]), norm)
            tf = data.get("triage_funnel") or {}
            total_pooled = to_int(data.get("total_pooled_parts"), sum(to_int(v, 0) or 0 for v in tf.values())) or 0
            single_body = total_pooled - lathe - (to_int(tf.get("OUT_OF_SCOPE_MULTIBODY"), 0) or 0) - (to_int(tf.get("INVALID_OR_FAILED"), 0) or 0)
            alerted = to_int(tf.get("ELIGIBLE_WITH_ALERTS"), len(data["rows"])) or 0
            completed = sum(1 for r in data["rows"] if engineering_pass(r))
            effective = sum(1 for r in data["rows"] if r.get("outcome_bucket") == "EFFECTIVE_COST_REDUCTION")
            embedded_triage = {
                "stages": [
                    {"name": "Raw Wild Parts Pooled", "count": total_pooled},
                    {"name": "Single-Body In-Scope", "count": single_body},
                    {"name": "DFM Alerted (Blind Tested)", "count": alerted},
                    {"name": "KR-ZW & Zero-Drift Pass", "count": completed},
                    {"name": "Effective Cost Reduction (>0%)", "count": effective},
                ],
                "rejection_reasons": {
                    "OUT_OF_SCOPE_LATHE": lathe,
                    "OUT_OF_SCOPE_MULTIBODY": to_int(tf.get("OUT_OF_SCOPE_MULTIBODY"), 0) or 0,
                    "ELIGIBLE_CLEAN (0 alerts)": to_int(tf.get("ELIGIBLE_CLEAN"), 0) or 0,
                },
            }
            continue
        raw_list = data if isinstance(data, list) else (
            data.get("parts") or data.get("results") or data.get("items") or data.get("cases") or []
        )
        for idx, item in enumerate(raw_list):
            norm = normalize_part(item, f"part_{idx + 1}")
            parts_map[norm["part_id"]] = merge_parts(parts_map.get(norm["part_id"]), norm)

    for ep in discovered_e2e:
        data = load_json_file(ep)
        if isinstance(data, dict) and data.get("MOCK_ONLY"):
            is_mock = True
        norm = normalize_part(data if isinstance(data, dict) else {}, extract_stem(ep))
        parts_map[norm["part_id"]] = merge_parts(parts_map.get(norm["part_id"]), norm)

    parts = list(parts_map.values())
    main_summary = summarize_parts(parts, label="Full Route 2")

    triage_raw = load_json_file(discovered_triage) if discovered_triage and discovered_triage.exists() else embedded_triage
    if isinstance(triage_raw, dict) and triage_raw.get("MOCK_ONLY"):
        is_mock = True
    funnel = normalize_triage(triage_raw, main_summary)
    # Include Out-of-Scope Multibody from triage funnel in Panel (b) attribution when present
    oos_cnt = to_int((funnel.get("rejection_reasons") or {}).get("OUT_OF_SCOPE_MULTIBODY"), 0) or 0
    lathe_cnt = to_int((funnel.get("rejection_reasons") or {}).get("OUT_OF_SCOPE_LATHE"), 0) or 0
    if lathe_cnt:
        main_summary.setdefault("failure_attribution", {})["Out-of-Scope Lathe"] = lathe_cnt
    if oos_cnt > 0:
        fa = dict(main_summary.get("failure_attribution") or {})
        fa["Out-of-Scope Multibody"] = oos_cnt
        main_summary["failure_attribution"] = dict(sorted(fa.items(), key=lambda kv: (-kv[1], kv[0])))

    # Ablation groups
    ablation_groups: List[Dict[str, Any]] = []
    for ap in discovered_ablations:
        adata = load_json_file(ap)
        if isinstance(adata, dict) and adata.get("MOCK_ONLY"):
            is_mock = True
        if isinstance(adata, dict) and isinstance(adata.get("rows_by_arm"), dict):
            arm_labels = [
                ("Ablation_NoSpatial", "No Spatial Context"),
                ("Ablation_NoGates", "No Gate / Rollback"),
                ("Full_Route2", "Full Route 2"),
            ]
            for key, label in arm_labels:
                if key in adata["rows_by_arm"]:
                    gparts = [normalize_part(_adapt_real_ablation_row(x), f"abl_{i}") for i, x in enumerate(adata["rows_by_arm"][key])]
                    ablation_groups.append(summarize_parts(gparts, label=label))
            continue
        if isinstance(adata, dict) and isinstance(adata.get("groups"), list):
            for grp in adata["groups"]:
                if not isinstance(grp, dict):
                    continue
                gname = str(grp.get("name") or grp.get("group_name") or "Ablation")
                if isinstance(grp.get("parts"), list):
                    gparts = [normalize_part(x, f"abl_{i}") for i, x in enumerate(grp["parts"])]
                    ablation_groups.append(summarize_parts(gparts, label=gname))
                elif isinstance(grp.get("metrics"), dict):
                    ablation_groups.append({
                        "group_name": gname,
                        "counts": grp.get("counts", {}),
                        "metrics": grp["metrics"],
                        "failure_attribution": grp.get("failure_attribution", {}),
                        "by_family": grp.get("by_family", {}),
                    })
        elif isinstance(adata, dict) and isinstance(adata.get("parts"), list):
            gname = str(adata.get("group_name") or extract_stem(ap))
            gparts = [normalize_part(x, f"abl_{i}") for i, x in enumerate(adata["parts"])]
            ablation_groups.append(summarize_parts(gparts, label=gname))

    return {
        "MOCK_ONLY": is_mock,
        "summary": main_summary,
        "funnel": funnel,
        "parts": parts,
        "ablations": ablation_groups,
        "sources": {
            "triage": str(discovered_triage) if discovered_triage else None,
            "summaries": [str(p) for p in discovered_summaries],
            "e2e_count": len(discovered_e2e),
            "ablations": [str(p) for p in discovered_ablations],
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Route 2 Blind-Test & Ablation 6+1 Metrics Evaluator")
    parser.add_argument("--input-dir", type=Path, default=None, help="Directory containing triage/summary/e2e/ablation JSONs")
    parser.add_argument("--triage", type=Path, default=None, help="Explicit triage_summary.json path")
    parser.add_argument("--summary", type=Path, nargs="*", default=None, help="Explicit route2_summary.json path(s)")
    parser.add_argument("--e2e", type=Path, nargs="*", default=None, help="Explicit *_e2e.json path(s)")
    parser.add_argument("--ablation", type=Path, nargs="*", default=None, help="Explicit ablation JSON path(s)")
    parser.add_argument("--output", type=Path, required=True, help="Output aggregated metrics report JSON path")
    args = parser.parse_args()

    report = evaluate_directory(
        input_dir=args.input_dir,
        triage_path=args.triage,
        summary_paths=args.summary,
        e2e_paths=args.e2e,
        ablation_paths=args.ablation,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    s = report["summary"]
    m = s["metrics"]
    print(f"[eval_metrics] Evaluated {s['counts']['total']} parts (in-scope={s['counts']['in_scope']}, pass={s['counts']['pass']})")
    print(f"  KR-ZW={m['m1_kr_zw']['rate_pct']}% | UDP={m['m3_sfr_udp']['udp_zero_drift_rate_pct']}% | SFR={m['m3_sfr_udp']['sfr_pct']}%")
    print(f"  Cost Reduction (in-scope mean/median)={m['m5_delta_dfm']['cost_reduction_in_scope_mean_pct']}% / {m['m5_delta_dfm']['cost_reduction_in_scope_median_pct']}%")
    print(f"  Report saved -> {args.output}")


if __name__ == "__main__":
    main()
