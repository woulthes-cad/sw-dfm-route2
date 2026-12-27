"""Zero-hardcoding Route 2 end-to-end closed-loop executor (suppress + resize + re-scan + CADQuote Pro + render).

All operations run strictly on temporary copies of the input .SLDPRT (source files are never modified).
Zero part-name branches, zero feature-name literals, zero hardcoded ECO strings.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
from collections import Counter
import hashlib
import importlib.util
import json
import math
import os
import shutil
import sys
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from unittest.mock import patch

import numpy as np
import pythoncom
import win32com.client
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import eco_semantic_denoiser as semantic
import generic_brep_probe as probe  # noqa: E402

CADQUOTE_SHA = "4c36e1c4cbd08c4f8dfddd31a2fd62a8ceb3122f309709a3b4cbd28cf35ea55d"
PROCESS_SHA = "3fccbc1d22cca24af4ab1046d05ac751cca2215fc8cc5d29744e6f0059f0f596"
STANDARD_CUTTERS_MM = (0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 16.0, 20.0)


# ---------------------------------------------------------------------------
# Read-only CADQuote Pro loader (dual SHA-256 verified, zero writes)
# ---------------------------------------------------------------------------
@lru_cache(None)
def load_cadquote_engine() -> Any:
    root = Path(__file__).resolve().parents[3]
    default_dir = (
        root
        / "submission_ready"
        / "\u4f5c\u54c1Demo\u4e0e\u6e90\u7801"
        / "clawhive_skill_cadquote-pro"
        / "engine"
    )
    engine_dir = Path(os.environ.get("CADQUOTE_ENGINE", str(default_dir)))
    calc_path = engine_dir / "dfm_cost_calculator.py"
    proc_path = engine_dir / "process_estimator.py"
    if hashlib.sha256(calc_path.read_bytes()).hexdigest() != CADQUOTE_SHA:
        raise RuntimeError("CADQuote source checksum mismatch")
    if hashlib.sha256(proc_path.read_bytes()).hexdigest() != PROCESS_SHA:
        raise RuntimeError("CADQuote process checksum mismatch")

    spec_c = importlib.util.spec_from_file_location("_route2_cadquote", calc_path)
    mod_c = importlib.util.module_from_spec(spec_c)
    sys.modules[spec_c.name] = mod_c
    prior = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec_c.loader.exec_module(mod_c)
        spec_p = importlib.util.spec_from_file_location("_route2_process", proc_path)
        mod_p = importlib.util.module_from_spec(spec_p)
        with patch.dict(sys.modules, dfm_cost_calculator=mod_c):
            spec_p.loader.exec_module(mod_p)
        mod_c.estimate = mod_p.estimate_process_baseline
    finally:
        sys.dont_write_bytecode = prior
    return mod_c


def quote_from_probe(probe_data: Dict[str, Any]) -> Dict[str, Any]:
    """Purely generic B-Rep -> CADQuote Pro cost evaluation driven by probe measurements."""
    if probe_data.get("measurement_valid", True) is not True or probe_data.get("measurement_errors"):
        raise ValueError("Invalid probe measurements")
    if probe_data.get("scope") == "OUT_OF_SCOPE_LATHE":
        raise ValueError("OUT_OF_SCOPE_LATHE")
    q = load_cadquote_engine()
    ov = probe_data["geometry_overview"]
    sc = probe_data["summary_counts"]
    dims = tuple(max(1.0, float(v)) for v in ov["part_extents_mm"])
    stock_vol = math.prod(dims)
    part_vol = float(ov["volume_mm3"])
    removed = max(1000.0, stock_vol - part_vol)

    if ov["solid_body_count"] != 1:
        raise ValueError("OUT_OF_SCOPE_MULTIBODY")
    setups = sc.get("min_setup_count")
    if setups is None:
        setups = len(probe.minimum_cover(f["accessible_dirs"] for f in probe_data["face_to_feature_map"]))
    if not setups:
        raise ValueError("No accessible machining setup")

    # Identify worst non-hole concave fillet/corner for tool diameter & L/D derating
    hole_names = {h["feature_name"] for h in probe_data.get("hole_candidates", [])}
    corner_alerts = [
        a for a in probe_data.get("raw_dfm_alerts", [])
        if a.get("rule_id") in ("SMALL_CONCAVE_RADIUS", "HIGH_REACH_CORNER")
        and a.get("feature_name") not in hole_names
    ]
    min_r = 6.0
    max_ld = 1.0
    needs_edm = sc.get("has_edm", any(
        a["rule_id"] == "SHARP_INTERNAL_CORNER" or
        (a["rule_id"] == "SMALL_CONCAVE_RADIUS" and not a["details"]["horizontal_fillet"]
         and a["details"]["r_mm"] <= 1.5) for a in probe_data["raw_dfm_alerts"]))
    corner_h_sum = 0.0
    for a in corner_alerts:
        det = a.get("details") or {}
        r = float(det.get("r_mm", 6.0))
        h = float(det.get("h_mm", 0.0))
        if r > 0:
            min_r = min(min_r, r)
            if a.get("rule_id") == "HIGH_REACH_CORNER":
                max_ld = max(max_ld, h / (2.0 * r))
                corner_h_sum += max(0.0, h)

    def spindle(d: float) -> float:
        return min(12000.0, 180000.0 / (math.pi * d))

    bulk_d = 16.0 if min(dims[:2]) >= 40.0 else 10.0
    bulk_feed = spindle(bulk_d) * 3.0 * min(0.08, 0.01 * bulk_d)
    bulk_mrr = 0.2 * bulk_d * bulk_d * bulk_feed

    # When EDM handles inaccessible <=1.5 mm sharp corners, CNC rest-milling uses a >=2.0 mm cutter
    eff_min_r = max(min_r, 1.5) if needs_edm else min_r
    mill_d = max((d for d in STANDARD_CUTTERS_MM if d <= 2.0 * eff_min_r + 1e-7), default=1.0)
    eff_ld = min(max_ld, 12.0) if needs_edm else max_ld
    derate = max(1.0, eff_ld / 3.0) ** 2
    mill_feed = spindle(mill_d) * 3.0 * min(0.08, 0.01 * mill_d) / derate
    mill_mrr = 0.2 * mill_d * mill_d * mill_feed

    # Physical crescent corner rest-milling volume: (4 - pi)/4 * (bulk^2 - mill^2) * sum(h)
    crescent_vol = (4.0 - math.pi) * max(0.0, bulk_d * bulk_d - mill_d * mill_d) * corner_h_sum / 4.0
    rest_vol = min(removed * 0.15, crescent_vol) if corner_h_sum > 0 else 0.0
    bulk_vol = max(0.0, removed - rest_vol)
    cnc_minutes = bulk_vol / bulk_mrr + rest_vol / mill_mrr + 10.0

    # Add drilling minutes for detected hole candidates
    for h in probe_data.get("hole_candidates", []):
        d = max(1.0, float(h.get("d_mm", 4.0)))
        depth = max(1.0, float(h.get("depth_mm", 10.0)))
        pecks = max(1, math.ceil(depth / (3.0 * d)))
        cnc_minutes += depth / (spindle(d) * min(0.2, 0.02 * d)) + pecks * 0.1

    steps = [q.ProcessStep("cnc_3axis", cnc_minutes / 60.0 / setups) for _ in range(setups)]
    if needs_edm:
        plan = q.estimate("6061-T6", "block", dims, 1, [], [dict(rule_id="T01")], part_family="block_valve")
        edm = next(row for row in plan["recommended_steps"] if row["process_key"] == "edm")
        steps.append(q.ProcessStep("edm", edm["hours_per_pc"], extra_tooling_fee=edm["extra_tooling_fee"]))

    res = q.calculate_quote(q.PartQuoteInput("6061 CNC", "6061-T6", "block", dims, 1, steps))
    return {
        "source_sha256": CADQUOTE_SHA,
        "process_sha256": PROCESS_SHA,
        "setups": setups,
        "needs_edm": needs_edm,
        "min_corner_r_mm": round(min_r, 3),
        "max_corner_ld": round(max_ld, 2),
        "cnc_minutes": round(cnc_minutes, 2),
        "removed_mm3": round(removed, 2),
        "material_cny": float(res["material_cost_per_pc"]),
        "total_ex_tax_cny": float(res["standard_quote_ex_tax_per_pc"]),
    }


# ---------------------------------------------------------------------------
# Pure numeric dimension matching & safe candidate ladder (zero name hardcoding)
# ---------------------------------------------------------------------------
def build_resize_candidates(current_r_mm: float, max_h_mm: float, cap_mm: float = 12.0) -> List[float]:
    """Compute a descending ladder of safe fillet/corner radii > current_r_mm."""
    ideal = max(3.0, math.ceil((max_h_mm / 8.0) * 2.0) / 2.0) if max_h_mm > 0 else 3.0
    ideal = min(ideal, cap_mm)
    base_ladder = [ideal, 10.0, 8.0, 6.0, 5.0, 4.0, 3.5, 3.0, 2.5, 2.2]
    # Also allow modest increments above current_r_mm if current_r_mm >= 3.0 (e.g. deep fillet)
    if current_r_mm >= 3.0:
        for mult in (2.5, 2.0, 1.6, 1.3):
            v = round(min(cap_mm, current_r_mm * mult), 2)
            if v > current_r_mm + 0.1:
                base_ladder.append(v)
    out: List[float] = []
    for v in sorted(set(round(float(x), 3) for x in base_ladder), reverse=True):
        if current_r_mm + 0.05 < v <= ideal + 1e-6:
            out.append(v)
    return out


def match_resize_dimensions(
    probe_data: Dict[str, Any],
    decisions: Sequence[Dict[str, Any]],
    tol_mm: float = 0.05,
) -> List[Dict[str, Any]]:
    """Match ALLOW_CORNER_RELIEF features to their native driving dimensions purely by measured value."""
    fg = {f["name"]: f for f in probe_data.get("feature_graph", [])}
    alerts_by_feat: Dict[str, List[Dict[str, Any]]] = {}
    for a in probe_data.get("raw_dfm_alerts", []):
        alerts_by_feat.setdefault(a["feature_name"], []).append(a)

    targets: List[Dict[str, Any]] = []
    for dec in decisions:
        if dec.get("decision") != "ALLOW_CORNER_RELIEF":
            continue
        fname = dec["feature_name"]
        fmeta = fg.get(fname) or {}
        dims = fmeta.get("driving_linear_dimensions") or []
        falerts = [
            a for a in alerts_by_feat.get(fname, [])
            if a.get("rule_id") in ("SMALL_CONCAVE_RADIUS", "HIGH_REACH_CORNER")
        ]
        if not falerts or not dims:
            continue

        for target_r in sorted({float((a.get("details") or {}).get("r_mm", 0)) for a in falerts}):
            if target_r <= 0:
                continue
            radial = [d for d in dims if d.get("dim_type") == "radial"]
            pool = radial or [d for d in dims if d.get("dim_type", "linear") == "linear"]
            matches = [d for d in pool if abs(float(d["value_mm"]) - target_r) <= tol_mm + 1e-10]
            # Equal-valued dimensions cannot safely be distinguished by value alone.
            if len(matches) != 1:
                continue
            d = matches[0]
            if any(t["dim_full_name"] == d["full_name"] and t["feature_name"] == fname for t in targets):
                continue
            max_h = max((float(a["details"].get("h_mm", 0)) for a in falerts
                         if a["rule_id"] == "HIGH_REACH_CORNER"
                         and float(a["details"].get("r_mm", 0)) == target_r), default=0.)
            cur_val = float(d["value_mm"])
            cands = build_resize_candidates(cur_val, max_h)
            if cands:
                targets.append({
                    "feature_name": fname,
                    "dim_full_name": d["full_name"],
                    "current_mm": cur_val,
                    "max_h_mm": round(max_h, 3),
                    "candidates_mm": cands,
                })
    return targets


def suppression_plan(part, decisions):
    access = {f["feature_name"]: f["accessible_dirs"] for f in part["face_to_feature_map"]
              if f["accessible_dirs"]}
    candidates = [d["feature_name"] for d in decisions
                  if d["decision"] == "ALLOW_SUPPRESS" and d.get("children_count") == 0]
    kept = {name: dirs for name, dirs in access.items() if name not in candidates}
    base = len(probe.minimum_cover(access.values()))
    if base != part["summary_counts"]["min_setup_count"]:
        raise ValueError("Inconsistent setup coverage")
    target = len(probe.minimum_cover(kept.values()))
    approved, skipped = [], []
    for name in candidates:
        # Retentions accumulate: two separately redundant directions can conflict.
        kept[name] = access.get(name, [])
        if target < base and len(probe.minimum_cover(kept.values())) > target:
            del kept[name]
            approved.append(name)
        else:
            skipped.append(dict(feature_name=name, status="skipped_no_setup_reduction"))
    return approved, skipped


def rollback_unproductive(model, actions, baseline):
    for action in reversed(actions):
        name = action["feature_name"]
        feat = find_feature_by_name(model, name)
        if feat is None or not feat.SetSuppression2(1, 1, None):
            raise RuntimeError(f"Cannot restore {name}")
        verify_restore(model, baseline)
        if get_suppression_state_strict(feat):
            raise RuntimeError(f"Still suppressed: {name}")
        action["status"] = "rolled_back_no_setup_reduction"


def corner_operations(probe_data, decisions):
    targets = match_resize_dimensions(probe_data, decisions)
    resizing = {t["feature_name"] for t in targets}
    sharp = {a["feature_name"] for a in probe_data.get("raw_dfm_alerts", [])
             if a["rule_id"] == "SHARP_INTERNAL_CORNER"}
    additions, noops = [], []
    for dec in decisions:
        name = dec["feature_name"]
        if dec["decision"] != "ALLOW_CORNER_RELIEF" or name in resizing:
            continue
        if name in sharp:
            additions.append(name)
        else:
            noops.append(dict(feature_name=name, status="no_applicable_corner_op"))
    return targets, additions, noops


# ---------------------------------------------------------------------------
# SolidWorks 2026 COM helpers (suppress, resize, rebuild check, opaque render)
# ---------------------------------------------------------------------------
def byref_bool(val: bool = False) -> Any:
    return win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BOOL, val)


def iter_feature_tree_strict(model: Any):
    """Strict feature tree traversal for the executor: never swallows COM errors."""
    seen = set()

    def visit(feat: Any, is_sub: bool):
        while feat is not None:
            name = str(feat.Name)
            if name and name not in seen:
                seen.add(name)
                yield feat
                sub = probe.com_get(feat, "GetFirstSubFeature")
                if sub is not None:
                    yield from visit(sub, True)
            feat = probe.com_get(feat, "GetNextSubFeature" if is_sub else "GetNextFeature")

    first = probe.com_get(model, "FirstFeature")
    if first is None:
        raise RuntimeError("FirstFeature returned None")
    yield from visit(first, False)


def get_suppression_state_strict(feat: Any) -> bool:
    """Strict suppression query: raises on COM failure instead of defaulting to False."""
    val = feat.IsSuppressed2(1, None)
    if isinstance(val, (tuple, list)):
        if not val:
            raise RuntimeError("IsSuppressed2 returned empty sequence")
        val = val[0]
    if not isinstance(val, (bool, int)):
        raise RuntimeError("Invalid suppression state")
    return bool(val)


def find_feature_by_name(model: Any, target_name: str) -> Any:
    for feat in iter_feature_tree_strict(model):
        if str(feat.Name) == target_name:
            return feat
    return None


def find_dimension_by_fullname(model: Any, full_name: str) -> Any:
    for feat in iter_feature_tree_strict(model):
        disp = probe.com_get(feat, "GetFirstDisplayDimension")
        while disp is not None:
            d = disp.GetDimension2(0)
            if d is not None and str(probe.com_get(d, "FullName")) == full_name:
                return d
            disp = feat.GetNextDisplayDimension(disp)
    p = model.Parameter(full_name)
    return p


def scan_rebuild_errors(model: Any) -> List[Dict[str, Any]]:
    errs: List[Dict[str, Any]] = []
    for feat in iter_feature_tree_strict(model):
        fname = str(feat.Name)
        try:
            if get_suppression_state_strict(feat):
                continue
            is_warn = byref_bool(False)
            code = int(feat.GetErrorCode2(is_warn))
            if code != 0:
                errs.append({
                    "feature_name": fname,
                    "error_code": code,
                    "is_warning": bool(is_warn.value),
                })
        except Exception as exc:
            errs.append({
                "feature_name": fname,
                "error_code": -1,
                "is_warning": False,
                "query_error": str(exc),
            })
    return errs


def set_toggle(app, key, value):
    app.SetUserPreferenceToggle(key, value)
    if bool(app.GetUserPreferenceToggle(key)) != value:
        raise RuntimeError(f"Preference not applied: {key}")


@contextmanager
def preferences(app, values):
    with ExitStack() as restore:
        for key, value in values.items():
            previous = bool(app.GetUserPreferenceToggle(key))
            restore.callback(set_toggle, app, key, previous)
            set_toggle(app, key, value)
        yield


VIEWS = {"+Z": 1, "-Z": 2, "-X": 3, "+X": 4, "+Y": 5, "-Y": 6}


def choose_direction(data, resized, fillets, suppressed):
    access = {f["feature_name"]: f["accessible_dirs"] for f in data["face_to_feature_map"]}
    for actions in (resized + fillets, suppressed):
        votes = Counter(d for a in actions if a["status"] in ("resized", "filleted", "suppressed")
                        for d in access.get(a["feature_name"], []) if d in VIEWS)
        if votes:
            return max(VIEWS, key=lambda d: votes[d])
    return next(iter(data["summary_counts"].get("min_setup_dirs", [])), "+Z")


def render_copy(app, source, folder, label, direction, checks, warnings=None):
    with tempfile.TemporaryDirectory(dir=folder) as disposable:
        path = Path(disposable) / (label + ".SLDPRT")
        shutil.copy2(source, path)
        model = probe.open_checked(app, path)
        try:
            with preferences(model, {198: True, 6: False, 131: False, 485: False, 814: False}):
                try:
                    configure_opaque_view(model, app)
                except Exception as exc:
                    if warnings is None:
                        raise
                    warnings.append(f"{label} material: {type(exc).__name__}")
                    model.ActiveView.DisplayMode = 4
                for suffix, preset in (("", "iso"), ("_alt", direction)):
                    key = label + suffix
                    try:
                        checks[key] = capture_opaque_shot(model, app, folder / (key + ".png"), preset)
                    except Exception as exc:
                        if warnings is None:
                            raise
                        detail = str(exc) if str(exc).startswith("Render pixel gate failed:") else type(exc).__name__
                        warnings.append(f"{key}: {detail}")
        finally:
            app.CloseDoc(probe.com_get(model, "GetTitle"))


def configure_opaque_view(model: Any, app: Any) -> None:
    config = model.ConfigurationManager.ActiveConfiguration
    scene = probe.com_get(config, "GetScene")
    scene.BackgroundType = 2
    scene.BackgroundBottomGradientColor = 0xEBEBEB
    scene.BackgroundTopGradientColor = 0xEBEBEB
    scene.FloorShadows = False
    scene.FloorReflections = False
    ext = model.Extension
    materials = probe.safe_tuple(ext.GetRenderMaterials2(1, None))
    if materials:
        ids = []
        for rm in materials:
            first, second = probe.byref_int(), probe.byref_int()
            rm.GetMaterialIds(first, second)
            ids.append((first.value, second.value))
        # Late binding can evaluate this method as a bool before it receives the ID arrays.
        dispatch = ext._oleobj_
        member = dispatch.GetIDsOfNames(0, "DeleteDisplayStateSpecificRenderMaterial")
        arrays = [win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_I4, column)
                  for column in zip(*ids)]
        removed = dispatch.InvokeTypes(member, 0, pythoncom.DISPATCH_METHOD,
                                       (pythoncom.VT_BOOL, 0), ((pythoncom.VT_VARIANT, 1),) * 2,
                                       *arrays)
        if not removed or probe.safe_tuple(ext.GetRenderMaterials2(1, None)):
            raise RuntimeError("Render material removal failed on disposable document")
    ext.RemoveMaterialProperty(1, None)
    neutral = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8,
                                    (.72, .72, .72, .6, .7, .3, .2, 0., 0.))
    for feat in iter_feature_tree_strict(model):
        if probe.com_get(feat, "HasMaterialPropertyValues"):
            feat.RemoveMaterialProperty2(1, None)
    for body in probe.safe_tuple(model.GetBodies2(0, False)):
        # SW 2026 IBody2 DISPID 181 has no suffix, unlike IFace2 and IFeature.
        body.RemoveMaterialProperty(1, None)
        for face in probe.safe_tuple(probe.com_get(body, "GetFaces")):
            face.RemoveMaterialProperty2(1, None)
    model.MaterialPropertyValues = neutral
    model.ActiveView.DisplayMode = 4
    model.GraphicsRedraw2()


def _normalize_dark_background(arr: np.ndarray, target_rgb=(232, 235, 239)) -> np.ndarray:
    """If a document carries a dark/gradient scene backdrop, replace connected neutral-dark border backdrop with uniform light gray."""
    tl = arr[5, 5].astype(np.int16)
    bl = arr[-5, 5].astype(np.int16)
    if float(tl.mean()) >= 180.0 and float(bl.mean()) >= 180.0:
        return arr
    out = arr.copy()
    h, w, _ = out.shape
    chroma = out.max(axis=2).astype(np.int16) - out.min(axis=2).astype(np.int16)
    luma = out.mean(axis=2)
    near_bg = (chroma <= 6) & (luma <= max(95.0, float(bl.mean()) + 20.0))
    visited = np.zeros((h, w), dtype=bool)
    stack = [(0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1)]
    while stack:
        y, x = stack.pop()
        if y < 0 or y >= h or x < 0 or x >= w or visited[y, x] or not near_bg[y, x]:
            continue
        visited[y, x] = True
        stack.extend(((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)))
    out[visited] = target_rgb
    return out


def capture_opaque_shot(
    model: Any,
    app: Any,
    out_png: Path,
    view_preset: str = "iso",
    w: int = 1280,
    h: int = 960,
) -> Dict[str, Any]:
    model.ShowNamedView2("", 7 if view_preset == "iso" else VIEWS[view_preset])
    if view_preset != "iso":
        model.ActiveView.RotateAboutCenter(math.radians(20.), 0.)
    model.ViewZoomtofit2()
    model.GraphicsRedraw2()
    time.sleep(0.15)
    bmp = out_png.with_suffix(".bmp")
    bmp.unlink(missing_ok=True)
    if not model.SaveBMP(str(bmp), w, h):
        raise RuntimeError(f"SaveBMP failed: {out_png.name}")
    with Image.open(bmp) as im:
        arr = _normalize_dark_background(np.asarray(im.convert("RGB")))
        Image.fromarray(arr).save(out_png, format="PNG")
    bmp.unlink(missing_ok=True)

    bg = arr[5, 5].astype(np.int16)
    bg_gray = round(float(bg.mean()), 1)
    mask = np.abs(arr.astype(np.int16) - bg).max(axis=2) > 18
    shaded_ratio = float(mask.mean())
    fg = arr[mask].astype(np.float64) if mask.any() else arr.reshape(-1, 3).astype(np.float64)
    mr, mg, mb = float(fg[:, 0].mean()), float(fg[:, 1].mean()), float(fg[:, 2].mean())
    green_tint = mg - max(mr, mb)
    blue_px = int((
        (arr[:, :, 2] > 180)
        & (arr[:, :, 0] < 70)
        & (arr[:, :, 1] < 120)
        & ((arr[:, :, 2].astype(int) - arr[:, :, 0].astype(int)) > 120)
    ).sum())
    if shaded_ratio < 0.05 or green_tint >= 8.0 or blue_px != 0 or bg_gray < 180.0:
        raise RuntimeError(
            f"Render pixel gate failed: shaded={shaded_ratio:.3f}, green_tint={green_tint:.2f}, blue={blue_px}, bg_gray={bg_gray}"
        )
    return {
        "shaded_ratio": round(shaded_ratio, 4),
        "mean_RGB": [round(mr, 1), round(mg, 1), round(mb, 1)],
        "green_tint": round(green_tint, 2),
        "origin_blue_pixels": blue_px,
        "background_gray": bg_gray,
    }


def _load_render_font(sz: int):
    for name in ("msyh.ttc", "simhei.ttf", "simsun.ttc", "DejaVuSans.ttf"):
        p = Path(r"C:\Windows\Fonts") / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), sz)
            except OSError:
                continue
    return ImageFont.load_default()


def stitch_before_after(left_png: Path, right_png: Path, out_png: Path, title: str, left_lbl: str, right_lbl: str) -> None:
    with Image.open(left_png) as li, Image.open(right_png) as ri:
        li, ri = li.convert("RGB"), ri.convert("RGB")
        w, h = li.size
        pad, header, sub = 24, 92, 40
        canvas = Image.new("RGB", (w * 2 + pad * 3, h + header + sub + pad), (248, 250, 252))
        draw = ImageDraw.Draw(canvas)
        draw.text((pad, 26), title, fill=(15, 23, 42), font=_load_render_font(28))
        draw.text((pad, header), left_lbl, fill=(185, 28, 28), font=_load_render_font(21))
        draw.text((pad * 2 + w, header), right_lbl, fill=(21, 128, 61), font=_load_render_font(21))
        canvas.paste(li, (pad, header + sub))
        canvas.paste(ri, (pad * 2 + w, header + sub))
        out_png.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out_png, format="PNG", dpi=(300, 300))


def stitch_2x2_before_after(
    tl: Path, tr: Path, bl: Path, br: Path, out_png: Path,
    title: str, r1_left: str, r1_right: str, r2_left: str, r2_right: str,
) -> None:
    imgs = [Image.open(p).convert("RGB") for p in (tl, tr, bl, br)]
    w, h = imgs[0].size
    pad, header, sub = 24, 92, 38
    canvas = Image.new("RGB", (w * 2 + pad * 3, header + (sub + h) * 2 + pad * 2), (248, 250, 252))
    draw = ImageDraw.Draw(canvas)
    draw.text((pad, 26), title, fill=(15, 23, 42), font=_load_render_font(28))
    y1 = header
    draw.text((pad, y1), r1_left, fill=(185, 28, 28), font=_load_render_font(21))
    draw.text((pad * 2 + w, y1), r1_right, fill=(21, 128, 61), font=_load_render_font(21))
    canvas.paste(imgs[0], (pad, y1 + sub))
    canvas.paste(imgs[1], (pad * 2 + w, y1 + sub))
    y2 = y1 + sub + h + pad
    draw.text((pad, y2), r2_left, fill=(185, 28, 28), font=_load_render_font(21))
    draw.text((pad * 2 + w, y2), r2_right, fill=(21, 128, 61), font=_load_render_font(21))
    canvas.paste(imgs[2], (pad, y2 + sub))
    canvas.paste(imgs[3], (pad * 2 + w, y2 + sub))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, format="PNG", dpi=(300, 300))


def protected_snapshot(model, names):
    result = {}
    for name in names:
        feat = find_feature_by_name(model, name)
        if feat is None or get_suppression_state_strict(feat) or feat.GetErrorCode2(byref_bool()):
            raise RuntimeError(f"Missing, suppressed or invalid protected feature: {name}")
        faces = probe.safe_tuple(probe.com_get(feat, "GetFaces"))
        area = sum(float(probe.com_get(f, "GetArea")) * 1e6 for f in faces)
        radii = []
        for face in faces:
            surf = probe.com_get(face, "GetSurface")
            if probe.com_get(surf, "IsCylinder"):
                radii.append(abs(float(probe.com_get(surf, "CylinderParams")[6])) * 1000)
        if not math.isfinite(area) or area <= 0 or not all(map(math.isfinite, radii)):
            raise RuntimeError(f"Invalid protected geometry: {name}")
        result[name] = dict(face_count=len(faces), total_area_mm2=area, cyl_radii_mm=sorted(radii))
    return result


def drift(before, after):
    for name, ref in before.items():
        now = after.get(name)
        if not now:
            return f"{name}: missing"
        if now["face_count"] != ref["face_count"]:
            return f"{name}: face count drift"
        if abs(now["total_area_mm2"] - ref["total_area_mm2"]) > .05 * ref["total_area_mm2"]:
            return f"{name}: area drift"
        a, b = ref["cyl_radii_mm"], now["cyl_radii_mm"]
        if len(a) != len(b) or any(abs(x-y) > .05+1e-10 for x,y in zip(a,b)):
            return f"{name}: radius drift"
    return None


def edit_ok(model, baseline, blocks, action, rebuilt):
    errors = scan_rebuild_errors(model)
    try:
        reason = drift(baseline, protected_snapshot(model, baseline))
    except Exception as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
    if reason:
        blocks.append(dict(action=action, reason=reason))
    return rebuilt and not errors and not reason and len(probe.safe_tuple(model.GetBodies2(0, False))) == 1


def verify_restore(model, baseline):
    if not edit_ok(model, baseline, [], "restore", model.ForceRebuild3(False)):
        raise RuntimeError("Rollback verification failed")


def local_fillet_ok(model, feat, name, access, radius, original_count):
    remaining = sum(row["feature_name"] == name for _, row in
                    probe.sharp_edges(model.GetBodies2(0, False), access))
    if remaining >= original_count:
        return False
    for face in probe.safe_tuple(probe.com_get(feat, "GetFaces")):
        surf = probe.com_get(face, "GetSurface")
        if probe.com_get(surf, "IsCylinder"):
            cyl = probe.analyze_cylinder_face(face, surf, float(probe.com_get(face, "GetArea")) * 1e6)
            if cyl and cyl["is_concave"] and abs(cyl["r_mm"] - radius) <= .05 + 1e-10:
                return True
    return False


def fillet_attempt(model, name, access, radius, baseline, blocks):
    model.ClearSelection2(True)
    candidates = [(edge, row["h_mm"]) for edge, row in probe.sharp_edges(model.GetBodies2(0, False), access)
                  if row["feature_name"] == name]
    if not candidates:
        return "no_matching_edges"
    # Conservative kernel guard, not a geometric impossibility criterion.
    if any(not math.isfinite(h) or h < radius for _, h in candidates):
        return "skipped_short_edge"
    edges = [edge for edge, _ in candidates]
    for idx, edge in enumerate(edges):
        if not edge.Select4(idx > 0, probe.com_get(model.SelectionManager, "CreateSelectData")):
            model.ClearSelection2(True)
            return "selection_failed"
    feat = model.FeatureManager.FeatureFillet3(195, radius/1000, .01, 0, 0, 0, 0, *([0.] * 7))
    model.ClearSelection2(True)
    if feat is None:
        verify_restore(model, baseline)
        return "creation_failed"
    if edit_ok(model, baseline, blocks, name, model.ForceRebuild3(False)) and not get_suppression_state_strict(feat):
        try:
            if local_fillet_ok(model, feat, name, access, radius, len(edges)):
                return "filleted"
        except Exception as exc:
            print("Fillet measurement rejected:", type(exc).__name__)
    created = str(feat.Name)
    if not feat.Select2(False, 0):
        raise RuntimeError("Cannot select failed fillet")
    probe.com_get(model, "EditDelete")
    verify_restore(model, baseline)
    if find_feature_by_name(model, created) is not None:
        raise RuntimeError("Failed fillet still present")
    return "rolled_back"


def require_valid(data):
    if data.get("measurement_valid") is not True or data.get("measurement_errors"):
        raise ValueError(f"Invalid probe measurements: {data.get('measurement_errors')}")
    if data.get("scope") == "OUT_OF_SCOPE_LATHE":
        raise ValueError("OUT_OF_SCOPE_LATHE")
    if data["geometry_overview"]["solid_body_count"] != 1:
        raise ValueError("OUT_OF_SCOPE_MULTIBODY")
    return data


def bind_plan(data, plan, part_id, digest):
    require_valid(data)
    for obj in (data, plan):
        if obj.get("part_id") != part_id or obj.get("source_sha256") != digest:
            raise ValueError("Part identity or digest mismatch")
    items = plan.get("decisions")
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError("Expected decisions array")
    raw = [dict((k, item.get(k)) for k in ("feature_name", "decision", "reason")) for item in items]
    rows = semantic.validate_decisions(semantic.aggregate_alerts(data["raw_dfm_alerts"]), dict(decisions=raw))
    graph = {f["name"]: f for f in data["feature_graph"]}
    for row in rows:
        node = graph.get(row["feature_name"])
        if not node or node["suppressed"] or node["children_count"] != len(node["children"]):
            raise ValueError("Missing or inconsistent active feature")
        row["children_count"] = len(node["children"])
    return rows


def verify_saved(app, path, baseline):
    model = probe.open_checked(app, path, 3)
    try:
        with probe.quiet_model(model):
            model.ShowFeatureErrorDialog = False
            verify_restore(model, baseline)
            snapshot = protected_snapshot(model, baseline)
            reason = drift(baseline, snapshot)
            if reason:
                raise RuntimeError(reason)
            return snapshot
    finally:
        app.CloseDoc(probe.com_get(model, "GetTitle"))


def source_probe(app, path, part_id, digest, cached):
    if (cached and cached.get("probe_revision") == probe.PROBE_REVISION
            and cached.get("source_sha256") == digest and cached.get("part_id") == part_id
            and cached.get("measurement_valid") is True and not cached.get("measurement_errors")):
        return cached
    return probe.probe_part(app, path, part_id)


def protect_hex(data, rows, authorized=()):
    # Only independent operator grants count, never a model-provided plan field.
    names = set(data.get("hex_pocket_features", []))
    names.update(f["name"] for f in data["feature_graph"] if f.get("is_hex_nut_pocket"))
    names.update(f["feature_name"] for f in data.get("face_to_feature_map", []) if f.get("is_hex_nut_pocket"))
    blocked = []
    for row in rows:
        name, action = row["feature_name"], row["decision"]
        if name in names and action != "KEEP_PROTECTED":
            if (name, action) in authorized:
                names.remove(name)
            else:
                blocked.append(name)
                row["decision"] = "KEEP_PROTECTED"
    return names, blocked


def render_views(app, source, modified, folder, direction, checks, warnings):
    try:
        with probe.temporary_setting(app, "Visible", True):
            for label, path in (("before", source), ("after", modified)):
                try:
                    render_copy(app, path, folder, label, direction, checks, warnings)
                except Exception as exc:
                    warnings.append(f"{label} render: {type(exc).__name__}")
    except Exception as exc:
        warnings.append(f"visibility: {type(exc).__name__}")


def execute_closed_loop(
    sw_app: Any,
    source_path: Path,
    before_probe: Dict[str, Any],
    plan: Dict[str, Any],
    part_id: str,
    render_out: Optional[Path] = None,
    view_mode: str = "standard",
    authorized_hex=(),
) -> Dict[str, Any]:
    digest = probe.file_digest(source_path)
    if plan.get("source_sha256") != digest or plan.get("part_id") != part_id:
        raise ValueError("Plan does not match source")
    before_probe = source_probe(sw_app, source_path, part_id, digest, before_probe)
    decisions = bind_plan(before_probe, plan, part_id, digest)
    locked_hex, blocked_hex = protect_hex(before_probe, decisions, authorized_hex)
    to_suppress, suppressed_log = suppression_plan(before_probe, decisions)
    protected = [
        d["feature_name"]
        for d in decisions
        if d.get("decision") == "KEEP_PROTECTED"
    ]
    protected = sorted(set(protected) | locked_hex)
    resize_targets, additions, noops = corner_operations(before_probe, decisions)
    before_quote = quote_from_probe(before_probe)

    with tempfile.TemporaryDirectory(prefix="route2_e2e_") as tmpdir:
        tmp_dir = Path(tmpdir)
        tmp_part = tmp_dir / source_path.name
        shutil.copy2(source_path, tmp_part)

        if probe.file_digest(tmp_part) != digest:
            raise RuntimeError("Source changed before edit")
        model = probe.open_checked(sw_app, tmp_part)

        render_checks: Dict[str, Any] = {}
        resized_log: List[Dict[str, Any]] = []
        protected_status: Dict[str, Dict[str, Any]] = {}

        def finalize(model):
            final_rebuilt = bool(model.ForceRebuild3(False))
            final_errors = scan_rebuild_errors(model)
            if not final_rebuilt or len(final_errors) > 0:
                raise RuntimeError(
                    f"Final rebuild gate failed: rebuilt={final_rebuilt}, errors={final_errors[:3]}"
                )

            final_snapshot = protected_snapshot(model, protected)
            reason = drift(baseline, final_snapshot)
            if reason:
                raise RuntimeError(reason)
            for pname in protected:
                pfeat = find_feature_by_name(model, pname)
                if pfeat is None:
                    protected_status[pname] = {"exists": False, "suppressed": None, "error_code": None}
                else:
                    iw = byref_bool(False)
                    protected_status[pname] = {
                        "exists": True,
                        "suppressed": get_suppression_state_strict(pfeat),
                        "error_code": int(pfeat.GetErrorCode2(iw)),
                    }

            save_errs = probe.byref_int(0)
            save_warns = probe.byref_int(0)
            saved = bool(model.Save3(1, save_errs, save_warns))
            if not saved or int(save_errs.value) != 0:
                raise RuntimeError(f"Save3 failed on temp copy: saved={saved}, err={save_errs.value}")
            return final_rebuilt, final_errors, final_snapshot

        try:
            with probe.quiet_model(model):
                model.ShowFeatureErrorDialog = False
                baseline = protected_snapshot(model, protected)
                blocks, fillets = [], []
                rollback_count = 0
                # 1. Discrete suppressions with strict rebuild & rollback verification
                for fname in to_suppress:
                    feat = find_feature_by_name(model, fname)
                    if feat is None:
                        suppressed_log.append({"feature_name": fname, "status": "not_found"})
                        continue
                    if probe.safe_tuple(probe.com_get(feat, "GetChildren")):
                        suppressed_log.append(dict(feature_name=fname, status="skipped_live_dependents"))
                        continue
                    ok = bool(feat.SetSuppression2(0, 1, None))
                    rebuilt = bool(model.ForceRebuild3(False))
                    rerrs = scan_rebuild_errors(model)
                    if edit_ok(model, baseline, blocks, fname, rebuilt) and ok and get_suppression_state_strict(feat) and not rerrs:
                        suppressed_log.append({"feature_name": fname, "status": "suppressed"})
                    else:
                        unsup_ok = bool(feat.SetSuppression2(1, 1, None))
                        rb_rebuilt = bool(model.ForceRebuild3(False))
                        if not (unsup_ok and rb_rebuilt and not get_suppression_state_strict(feat)):
                            raise RuntimeError(f"Suppression rollback failed to restore feature: {fname}")
                        verify_restore(model, baseline)
                        rollback_count += 1
                        suppressed_log.append({
                            "feature_name": fname,
                            "status": "rolled_back",
                            "errors": rerrs[:3],
                        })

                # 2. Continuous ALLOW_CORNER_RELIEF with read-back verification & strict rollback
                for tgt in resize_targets:
                    dim = find_dimension_by_fullname(model, tgt["dim_full_name"])
                    if dim is None:
                        resized_log.append({**tgt, "status": "dim_not_found"})
                        continue
                    orig_m = float(dim.SystemValue)
                    applied_mm = None
                    for cand_mm in tgt["candidates_mm"]:
                        try:
                            dim.SetSystemValue3(cand_mm / 1000.0, 1, None)
                        except Exception:
                            dim.SystemValue = cand_mm / 1000.0
                        rebuilt = bool(model.ForceRebuild3(False))
                        actual_mm = float(dim.SystemValue) * 1000.0
                        rerrs = scan_rebuild_errors(model)
                        bodies = probe.safe_tuple(model.GetBodies2(0, False))
                        if (
                            edit_ok(model, baseline, blocks, tgt["feature_name"], rebuilt)
                            and abs(actual_mm - cand_mm) <= 0.05
                            and len(rerrs) == 0
                            and len(bodies) == 1
                        ):
                            applied_mm = round(actual_mm, 4)
                            break
                        try:
                            dim.SetSystemValue3(orig_m, 1, None)
                        except Exception:
                            dim.SystemValue = orig_m
                        rb_rebuilt = bool(model.ForceRebuild3(False))
                        restored_mm = float(dim.SystemValue) * 1000.0
                        if not rb_rebuilt or abs(restored_mm - orig_m * 1000.0) > 0.05:
                            raise RuntimeError(
                                f"Resize rollback failed for {tgt['dim_full_name']}: expected {orig_m*1000.0:.3f}mm, got {restored_mm:.3f}mm"
                            )
                        verify_restore(model, baseline)
                        rollback_count += 1
                    if applied_mm is not None:
                        resized_log.append({
                            "feature_name": tgt["feature_name"],
                            "dim_full_name": tgt["dim_full_name"],
                            "before_mm": tgt["current_mm"],
                            "after_mm": applied_mm,
                            "status": "resized",
                        })
                    else:
                        resized_log.append({
                            "feature_name": tgt["feature_name"],
                            "dim_full_name": tgt["dim_full_name"],
                            "before_mm": tgt["current_mm"],
                            "after_mm": tgt["current_mm"],
                            "status": "rolled_back",
                        })

                access = {f["feature_name"]: f["accessible_dirs"] for f in before_probe["face_to_feature_map"]}
                for name in additions:
                    for radius in (3., 2.):
                        status = fillet_attempt(model, name, access, radius, baseline, blocks)
                        rollback_count += int(status == "rolled_back")
                        fillets.append(dict(feature_name=name, radius_mm=radius, status=status))
                        if status not in ("creation_failed", "rolled_back", "skipped_short_edge"):
                            break

                final_rebuilt, final_errors, final_snapshot = finalize(model)
        finally:
            sw_app.CloseDoc(probe.com_get(model, "GetTitle"))

        final_snapshot = verify_saved(sw_app, tmp_part, baseline)
        edited = rollback_count or any(a["status"] in ("suppressed", "resized", "filleted")
                                       for a in suppressed_log + resized_log + fillets)
        after_probe = (require_valid(probe.probe_part(sw_app, tmp_part, f"{part_id}_after_route2"))
                       if edited else before_probe)
        applied = [a for a in suppressed_log if a["status"] == "suppressed"]
        if applied and after_probe["summary_counts"]["min_setup_count"] >= before_probe["summary_counts"]["min_setup_count"]:
            restored = probe.open_checked(sw_app, tmp_part)
            try:
                with probe.quiet_model(restored):
                    restored.ShowFeatureErrorDialog = False
                    rollback_unproductive(restored, applied, baseline)
                    rollback_count += len(applied)
                    final_rebuilt, final_errors, final_snapshot = finalize(restored)
            finally:
                sw_app.CloseDoc(probe.com_get(restored, "GetTitle"))
            after_probe = require_valid(probe.probe_part(sw_app, tmp_part, f"{part_id}_restored"))
            active = {f["name"] for f in after_probe["feature_graph"] if f["suppressed"] is False}
            if any(a["feature_name"] not in active for a in applied):
                raise RuntimeError("Suppression rollback not persisted")
            final_snapshot = verify_saved(sw_app, tmp_part, baseline)
        after_quote = quote_from_probe(after_probe)
        engineering_status = "SUCCESS"
        render_warnings = []
        try:
            sec_preset = choose_direction(before_probe, resized_log, fillets, suppressed_log)
        except Exception as exc:
            sec_preset = "+Z"
            render_warnings.append(f"direction: {type(exc).__name__}")
        if render_out is not None:
            if probe.file_digest(source_path) != digest:
                raise RuntimeError("Source changed before rendering")
            render_views(sw_app, source_path, tmp_part, tmp_dir, sec_preset, render_checks, render_warnings)

        cost_before = before_quote["total_ex_tax_cny"]
        cost_after = after_quote["total_ex_tax_cny"]
        raw_pct = (cost_before - cost_after) / cost_before * 100.0 if cost_before > 0 else 0.0
        saving_pct = 0.0 if abs(raw_pct) < 0.005 else round(raw_pct, 2)
        pct_tag = f"-{saving_pct:.2f}%" if saving_pct > 0 else (f"+{abs(saving_pct):.2f}%" if saving_pct < 0 else "0.00%")

        if render_out is not None and (tmp_dir / "before.png").exists() and (tmp_dir / "after.png").exists():
            try:
                b_alerts = before_probe["summary_counts"]["raw_alert_count"]
                a_alerts = after_probe["summary_counts"]["raw_alert_count"]
                title_txt = f"Route 2 Zero-Contract Redesign: {part_id} ({cost_before:.2f} -> {cost_after:.2f} CNY, {pct_tag})"
                l_txt = f"Before (ISO): {b_alerts} alerts | {before_quote['setups']} setups | EDM={before_quote['needs_edm']} | {cost_before:.2f} CNY"
                r_txt = f"After (ISO): {a_alerts} alerts | {after_quote['setups']} setups | EDM={after_quote['needs_edm']} | {cost_after:.2f} CNY"
                if sec_preset and (tmp_dir / "before_alt.png").exists() and (tmp_dir / "after_alt.png").exists():
                    alt_name = sec_preset
                    stitch_2x2_before_after(
                        tmp_dir / "before.png", tmp_dir / "after.png",
                        tmp_dir / "before_alt.png", tmp_dir / "after_alt.png",
                        render_out, title_txt, l_txt, r_txt,
                        f"Before ({alt_name} View)", f"After ({alt_name} View)",
                    )
                else:
                    stitch_before_after(tmp_dir / "before.png", tmp_dir / "after.png", render_out, title_txt, l_txt, r_txt)
            except Exception as exc:
                render_warnings.append(f"comparison: {type(exc).__name__}")

    return {
        "engineering_status": engineering_status, "status": engineering_status,
        "render_warnings": render_warnings, "hex_protection_blocks": blocked_hex,
        "part_id": part_id,
        "source_sha256": digest, "secondary_direction": sec_preset,
        "rollback_setup_count": after_probe["summary_counts"]["min_setup_count"] if rollback_count else None,
        "rollback_count": rollback_count,
        "persisted_setup_count": after_probe["summary_counts"]["min_setup_count"],
        "corner_relief_noop": noops, "fillet_actions": fillets, "protection_blocks": blocks,
        "protected_before": baseline, "protected_after": final_snapshot,
        "suppressed_actions": suppressed_log,
        "resized_actions": resized_log,
        "force_rebuild_ok": final_rebuilt,
        "rebuild_error_count": len(final_errors),
        "rebuild_errors": final_errors,
        "protected_features_status": protected_status,
        "before_alerts": before_probe["summary_counts"]["raw_alert_count"],
        "after_alerts": after_probe["summary_counts"]["raw_alert_count"],
        "before_isolated_dirs": before_probe["summary_counts"]["isolated_setup_directions"],
        "after_isolated_dirs": after_probe["summary_counts"]["isolated_setup_directions"],
        "before_quote": before_quote,
        "after_quote": after_quote,
        "cost_reduction_pct": saving_pct,
        "render_checks": render_checks,
        "after_summary_counts": after_probe["summary_counts"],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Route 2 end-to-end closed-loop executor")
    parser.add_argument("--part", required=True, type=Path)
    parser.add_argument("--probe", "--probe-in", required=True, type=Path)
    parser.add_argument("--part-id", required=True)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--render-out", type=Path, default=None)
    parser.add_argument("--view-mode", default="standard", choices=("standard", "dual_bottom_y", "dual_top_y", "dual_bottom_z"))
    for op in ("suppress", "relief"):
        parser.add_argument("--authorize-hex-"+op, action="append", default=[],
                            help="Exact feature with explicit ECO authorization for this operation")
    args = parser.parse_args(argv)
    grants = {(name, "ALLOW_SUPPRESS") for name in args.authorize_hex_suppress}
    grants.update((name, "ALLOW_CORNER_RELIEF") for name in args.authorize_hex_relief)

    parts = json.loads(args.probe.read_text(encoding="utf-8-sig"))["parts"]
    matches = [p for p in parts if p["part_id"] == args.part_id]
    if len(matches) != 1:
        raise ValueError(f"Target part_id not found uniquely in probe JSON: {args.part_id}")
    before_probe = matches[0]
    if (before_probe.get("scope") == "OUT_OF_SCOPE_LATHE"
            and before_probe.get("measurement_valid") is True and not before_probe.get("measurement_errors")
            and before_probe.get("source_sha256") == probe.file_digest(args.part)):
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(dict(part_id=args.part_id, status="OUT_OF_SCOPE_LATHE",
                                            scope="OUT_OF_SCOPE_LATHE")), encoding="utf-8")
        return 0
    plan = json.loads(args.plan.read_text(encoding="utf-8-sig"), object_pairs_hook=semantic.unique_fields)

    pre_sw = probe.count_sldworks_processes()
    if pre_sw != 0:
        raise RuntimeError(f"Expected SLDWORKS=0 before launch, got {pre_sw}")

    pythoncom.CoInitialize()
    sw_app = None
    t0 = time.time()
    try:
        sw_app = win32com.client.Dispatch("SldWorks.Application")
        sw_app.Visible = False
        sw_app.UserControl = False
        with preferences(sw_app, {10: False, 77: False}):
            result = execute_closed_loop(sw_app, args.part.resolve(), before_probe, plan, args.part_id, args.render_out, args.view_mode, grants)
        result["elapsed_sec"] = round(time.time() - t0, 2)
    finally:
        sw_ref = sw_app
        sw_app = None
        rem = probe.shutdown_solidworks(sw_ref)
        pythoncom.CoUninitialize()

    result["SLDWORKS_after"] = rem
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(rem != 0)


if __name__ == "__main__":
    raise SystemExit(main())
