"""Zero-hardcoding generic SolidWorks 2026 B-Rep & Feature Graph DFM probe.

Read-only scanner that copies each target .SLDPRT into a temporary directory,
opens it silently in SolidWorks via COM, extracts:
  1. Feature tree & parent/child dependency graph + driving linear dimensions
  2. Exact IFace2 -> Feature mapping & geometric attributes (concave cylinders, holes)
  3. Generic 6-axis (+/-X, +/-Y, +/-Z) machining direction attribution
  4. Raw rule-based DFM alerts (intentionally unfiltered)

No part-name branches, no feature-name matching, zero LLM calls.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import hashlib
from contextlib import contextmanager, ExitStack
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pythoncom
import win32com.client


# ---------------------------------------------------------------------------
# Generic SolidWorks feature type taxonomy (API GetTypeName2, NOT feature names)
# ---------------------------------------------------------------------------
NON_MODELING_TYPES = frozenset({
    "FavoriteFolder",
    "HistoryFolder",
    "SelectionSetFolder",
    "SensorFolder",
    "DocsFolder",
    "DetailCabinet",
    "NotesAreaFtrFolder",
    "AnnotationViewFeat",
    "FtrFolder",
    "InkMarkupFolder",
    "EnvFolder",
    "AmbientLight",
    "DirectionLight",
    "SolidBodyFolder",
    "SurfaceBodyFolder",
    "CommentsFolder",
    "EqnFolder",
    "MaterialFolder",
    "RefPlane",
    "OriginProfileFeature",
    "ConfigTableFolder",
    "NativeConfigurationTableFeature",
    "ProfileFeature",
    "3DProfileFeature",
    "CoordSys",
    "RefAxis",
    "RefPoint",
    "LiveSectionFolder",
    "BlockFolder",
    "SketchBlockDef",
    "FlatPattern",
    "SheetMetal",
    "Attribute",
    "CosmeticThread",
    "MateGroup",
})

# Generic SW GetTypeName2 identifiers for subtractive / hole / chamfer operations
HOLE_OR_CUT_TYPE_TOKENS = (
    "cut",
    "hole",
    "ice",       # Cut-Extrude internal type name in SolidWorks ("ICE")
    "cbore",
    "csink",
    "cavity",
    "indent",
)

CHAMFER_TYPE_TOKENS = ("chamfer",)
FILLET_TYPE_TOKENS = ("fillet", "round")

AXIS_LABELS = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")
ALL_DIR_LABELS = AXIS_LABELS + ("other",)


# ---------------------------------------------------------------------------
# Late-bound COM helpers
# ---------------------------------------------------------------------------
def com_get(obj: Any, attr: str) -> Any:
    val = getattr(obj, attr)
    return val() if callable(val) and not hasattr(val, "_oleobj_") else val


def byref_int(val: int = 0) -> Any:
    return win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, val)


def safe_tuple(val: Any) -> Tuple[Any, ...]:
    if val is None:
        return ()
    if isinstance(val, (tuple, list)):
        return tuple(val)
    return (val,)


def vec_norm(v: Sequence[float]) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def vec_dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vec_sub(a: Sequence[float], b: Sequence[float]) -> Tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def classify_vector_dirs(vec: Sequence[float], threshold: float = 0.7) -> List[str]:
    if not vec or len(vec) < 3:
        return ["other"]
    coords = [float(vec[0]), float(vec[1]), float(vec[2])]
    if not all(math.isfinite(c) for c in coords):
        return ["other"]
    n = vec_norm(coords)
    if n <= 1e-12:
        return ["other"]
    unit = [c / n for c in coords]
    hits = [
        ("+" if c > 0 else "-") + "XYZ"[idx]
        for idx, c in enumerate(unit)
        if abs(c) >= threshold
    ]
    return hits or ["other"]


def primary_axis_index(vec: Sequence[float], threshold: float = 0.85) -> Optional[int]:
    if not vec or len(vec) < 3:
        return None
    n = vec_norm(vec)
    if n <= 1e-12:
        return None
    unit = [abs(float(vec[i])) / n for i in range(3)]
    best_i = max(range(3), key=lambda i: unit[i])
    return best_i if unit[best_i] >= threshold else None


def detect_feature_operation_role(feat: Any, ftype: str) -> str:
    """Classify a modeling feature as 'boss', 'cut', 'hole', 'chamfer', 'fillet', or 'other'
    purely via SolidWorks API type & IExtrudeFeatureData2::IsBossFeature (zero name matching)."""
    low = (ftype or "").lower()
    if any(tok in low for tok in CHAMFER_TYPE_TOKENS):
        return "chamfer"
    if any(tok in low for tok in FILLET_TYPE_TOKENS):
        return "fillet"
    if any(tok in low for tok in ("hole", "cbore", "csink")):
        return "hole"
    if "cut" in low or "cavity" in low:
        return "cut"
    if low == "ice":
        # SolidWorks GetTypeName2 returns 'ICE' for both Cut-Extrude and subsequent Boss-Extrude;
        # distinguish via IExtrudeFeatureData2::IsBossFeature().
        defn = com_get(feat, "GetDefinition")
        if defn is not None:
            is_boss = bool(com_get(defn, "IsBossFeature"))
            return "boss" if is_boss else "cut"
        raise ValueError("Missing extrusion definition")
    if any(tok in low for tok in ("extrusion", "boss", "revolve", "revolution", "sweep", "loft", "blend", "rib")):
        return "boss"
    return "other"


def is_hole_or_cut_role(role: str) -> bool:
    return role in ("cut", "hole")


def is_subtractive_or_chamfer_role(role: str) -> bool:
    return role in ("cut", "hole", "chamfer")


def is_fillet_role(role: str) -> bool:
    return role == "fillet"


def sort_dirs(dirs: Sequence[str]) -> List[str]:
    rank = {d: i for i, d in enumerate(ALL_DIR_LABELS)}
    return sorted(set(dirs), key=lambda d: rank.get(d, len(rank)))


# ---------------------------------------------------------------------------
# Feature tree traversal & driving dimensions
# ---------------------------------------------------------------------------
def iter_feature_tree(model: Any):
    seen = set()

    def visit(feat: Any, is_sub: bool):
        while feat is not None:
            name = str(feat.Name)
            if name and name not in seen:
                seen.add(name)
                yield feat
                sub = com_get(feat, "GetFirstSubFeature")
                if sub is not None:
                    yield from visit(sub, True)
            feat = com_get(feat, "GetNextSubFeature" if is_sub else "GetNextFeature")

    first = com_get(model, "FirstFeature")
    if first is None:
        raise ValueError("Missing feature tree")
    yield from visit(first, False)


def get_suppression_state(feat: Any) -> bool:
    val = feat.IsSuppressed2(1, None)
    if isinstance(val, (tuple, list)):
        val = val[0] if val else None
    if not isinstance(val, (bool, int)):
        raise ValueError("IsSuppressed2 missing")
    return bool(val)


DIM_TYPES = {2: "linear", 5: "radial", 6: "diameter"}


def get_driving_linear_dimensions(feat: Any) -> List[Dict[str, Any]]:
    dims: List[Dict[str, Any]] = []
    seen = set()
    disp = com_get(feat, "GetFirstDisplayDimension")
    while disp is not None:
        d = disp.GetDimension2(0)
        if d is not None and not bool(d.ReadOnly) and int(d.DrivenState) == 2:
            # Display dimension type, not the underlying parameter type.
            dim_type = int(com_get(disp, "Type2"))
            if dim_type in DIM_TYPES:
                full_name = str(com_get(d, "FullName"))
                if full_name not in seen:
                    seen.add(full_name)
                    val_mm = round(float(d.SystemValue) * 1000.0, 6)
                    dims.append({
                        "full_name": full_name,
                        "value_mm": val_mm, "dim_type": DIM_TYPES[dim_type],
                    })
        disp = feat.GetNextDisplayDimension(disp)
    return dims


def extract_feature_graph(model: Any) -> Tuple[List[Dict[str, Any]], int]:
    all_nodes = 0
    modeling_feats: List[Dict[str, Any]] = []

    for feat in iter_feature_tree(model):
        all_nodes += 1
        ftype = str(com_get(feat, "GetTypeName2") or "")
        if ftype in NON_MODELING_TYPES:
            continue
        name = str(feat.Name)
        suppressed = get_suppression_state(feat)
        parents = [str(p.Name) for p in safe_tuple(com_get(feat, "GetParents")) if p is not None]
        children = [str(c.Name) for c in safe_tuple(com_get(feat, "GetChildren")) if c is not None]
        dims = [] if suppressed else get_driving_linear_dimensions(feat)
        op_role = detect_feature_operation_role(feat, ftype)

        modeling_feats.append({
            "name": name,
            "type": ftype,
            "operation_role": op_role,
            "suppressed": suppressed,
            "parents": parents,
            "children": children,
            "children_count": len(children),
            "driving_linear_dimensions": dims,
        })

    return modeling_feats, all_nodes


# ---------------------------------------------------------------------------
# B-Rep Face geometry helpers
# ---------------------------------------------------------------------------
def sample_face_boundary_points_m(face: Any) -> Tuple[List[Tuple[float, float, float]], bool]:
    """Sample 3D points (in meters) along all edges of a face, plus flag for closed circle edge."""
    pts: List[Tuple[float, float, float]] = []
    has_closed_circle = False

    for edge in safe_tuple(com_get(face, "GetEdges")):
        if edge is None:
            continue
        curve = None
        curve = com_get(edge, "GetCurve")

        # Check closed circle edge
        if curve is not None:
            if bool(com_get(curve, "IsCircle")):
                sv = com_get(edge, "GetStartVertex")
                ev = com_get(edge, "GetEndVertex")
                if sv is None and ev is None:
                    has_closed_circle = True
                elif sv is not None and ev is not None:
                    p0 = com_get(sv, "GetPoint")
                    p1 = com_get(ev, "GetPoint")
                    if p0 and p1 and vec_norm(vec_sub(p0, p1)) < 1e-7:
                        has_closed_circle = True

        # Sample along edge parameter range
        sampled = False
        cparams = com_get(edge, "GetCurveParams3")
        if cparams is not None:
            u0 = float(getattr(cparams, "UMinValue"))
            u1 = float(getattr(cparams, "UMaxValue"))
            if math.isfinite(u0) and math.isfinite(u1) and abs(u1 - u0) > 1e-12:
                steps = 8
                for i in range(steps + 1):
                    u = u0 + (u1 - u0) * (i / steps)
                    ev = edge.Evaluate(u)
                    if ev and len(ev) >= 3:
                        pts.append((float(ev[0]), float(ev[1]), float(ev[2])))
                        sampled = True

        if not sampled:
            for vattr in ("GetStartVertex", "GetEndVertex"):
                v = com_get(edge, vattr)
                if v is not None:
                    p = com_get(v, "GetPoint")
                    if p and len(p) >= 3:
                        pts.append((float(p[0]), float(p[1]), float(p[2])))
            if curve is not None:
                if bool(com_get(curve, "IsCircle")):
                    cp = com_get(curve, "CircleParams")
                    if cp and len(cp) >= 7:
                        pts.append((float(cp[0]), float(cp[1]), float(cp[2])))

    return pts, has_closed_circle


def sample_face_outward_normals(face: Any, surf: Any) -> List[Tuple[float, float, float]]:
    """Return outward unit normals for a face (planar or curved)."""
    if surf is not None:
        if bool(com_get(surf, "IsPlane")):
            n = com_get(face, "Normal")
            if n and len(n) >= 3 and vec_norm(n) > 1e-9:
                return [(float(n[0]), float(n[1]), float(n[2]))]

        uv = com_get(face, "GetUVBounds")
        if uv and len(uv) >= 4:
            u0, u1, v0, v1 = (float(uv[i]) for i in range(4))
            flip = -1.0 if bool(com_get(face, "FaceInSurfaceSense")) else 1.0
            vm = 0.5 * (v0 + v1)
            normals: List[Tuple[float, float, float]] = []
            for frac in (0.125, 0.375, 0.625, 0.875):
                um = u0 + frac * (u1 - u0)
                ev = surf.Evaluate(um, vm, 0, 0)
                if ev and len(ev) >= 6:
                    n = (float(ev[3]) * flip, float(ev[4]) * flip, float(ev[5]) * flip)
                    mag = vec_norm(n)
                    if mag > 1e-9:
                        normals.append((n[0] / mag, n[1] / mag, n[2] / mag))
            if normals:
                return normals

    n = com_get(face, "Normal")
    if n and len(n) >= 3 and vec_norm(n) > 1e-9:
        return [(float(n[0]), float(n[1]), float(n[2]))]
    return []


def analyze_cylinder_face(face: Any, surf: Any, area_mm2: float) -> Optional[Dict[str, Any]]:
    """Analyze a cylindrical IFace2 for concavity, radius, axial height, and sweep."""
    params = com_get(surf, "CylinderParams")
    if not params or len(params) < 7:
        return None

    origin = (float(params[0]), float(params[1]), float(params[2]))
    raw_axis = (float(params[3]), float(params[4]), float(params[5]))
    amag = vec_norm(raw_axis)
    if amag <= 1e-12:
        return None
    axis = (raw_axis[0] / amag, raw_axis[1] / amag, raw_axis[2] / amag)
    radius_m = float(params[6])
    if radius_m <= 1e-9:
        return None

    # Determine concavity via outward normal vs radial vector from cylinder axis
    is_concave = None
    uv = com_get(face, "GetUVBounds")
    flip = -1.0 if bool(com_get(face, "FaceInSurfaceSense")) else 1.0
    if uv and len(uv) >= 4:
        u0, u1, v0, v1 = (float(uv[i]) for i in range(4))
        votes = []
        for fu in (0.25, 0.5, 0.75):
            for fv in (0.25, 0.5, 0.75):
                ev = surf.Evaluate(u0 + fu * (u1 - u0), v0 + fv * (v1 - v0), 0, 0)
                if ev and len(ev) >= 6:
                    p = (float(ev[0]), float(ev[1]), float(ev[2]))
                    n_out = (float(ev[3]) * flip, float(ev[4]) * flip, float(ev[5]) * flip)
                    dp = vec_sub(p, origin)
                    proj = vec_dot(dp, axis)
                    radial = (
                        dp[0] - proj * axis[0],
                        dp[1] - proj * axis[1],
                        dp[2] - proj * axis[2],
                    )
                    if vec_norm(radial) > 1e-9 and vec_norm(n_out) > 1e-9:
                        votes.append(vec_dot(n_out, radial) < 0.0)
        if votes:
            is_concave = sum(1 for v in votes if v) > (len(votes) / 2.0)

    if is_concave is None:
        return None

    # Axial span from boundary edge samples (fallback to UV surface samples)
    pts_m, has_closed_circle = sample_face_boundary_points_m(face)
    if not pts_m:
        uv = com_get(face, "GetUVBounds")
        if uv and len(uv) >= 4:
            u0, u1, v0, v1 = (float(uv[i]) for i in range(4))
            for fu in (0.0, 0.5, 1.0):
                for fv in (0.0, 0.5, 1.0):
                    ev = surf.Evaluate(u0 + fu * (u1 - u0), v0 + fv * (v1 - v0), 0, 0)
                    if ev and len(ev) >= 3:
                        pts_m.append((float(ev[0]), float(ev[1]), float(ev[2])))

    if pts_m:
        ts = [vec_dot(vec_sub(p, origin), axis) for p in pts_m]
        t_min, t_max = min(ts), max(ts)
        h_mm = (t_max - t_min) * 1000.0
    else:
        t_min, t_max, h_mm = 0.0, 0.0, 0.0

    r_mm = radius_m * 1000.0
    equiv_sweep_deg = 0.0
    if r_mm > 1e-6 and h_mm > 1e-6 and area_mm2 > 0.0:
        equiv_sweep_deg = min(360.0, math.degrees(area_mm2 / (r_mm * h_mm)))

    return {
        "is_concave": bool(is_concave),
        "origin_mm": [round(origin[i] * 1000.0, 4) for i in range(3)],
        "axis": [round(axis[i], 6) for i in range(3)],
        "r_mm": round(r_mm, 4),
        "d_mm": round(2.0 * r_mm, 4),
        "h_mm": round(h_mm, 4),
        "t_min_mm": round(t_min * 1000.0, 4),
        "t_max_mm": round(t_max * 1000.0, 4),
        "area_mm2": round(area_mm2, 4),
        "equiv_sweep_deg": round(equiv_sweep_deg, 2),
        "has_closed_circle_edge": bool(has_closed_circle),
    }


def merge_coaxial_concave_cylinders(
    raw_items: List[Dict[str, Any]],
    part_bbox_mm: List[float],
) -> List[Dict[str, Any]]:
    """Merge split coaxial concave cylinder faces belonging to the same feature."""
    groups: List[Dict[str, Any]] = []

    for item in raw_items:
        ax = item["axis"]
        # Canonicalize axis sign so +ax and -ax group together
        sign = 1.0
        for c in ax:
            if abs(c) > 1e-4:
                sign = 1.0 if c > 0 else -1.0
                break
        cax = (ax[0] * sign, ax[1] * sign, ax[2] * sign)
        orig = item["origin_mm"]
        # Point on axis closest to world origin: O - (O.cax)*cax
        odot = vec_dot(orig, cax)
        anchor = (
            orig[0] - odot * cax[0],
            orig[1] - odot * cax[1],
            orig[2] - odot * cax[2],
        )
        # Project original t_min/t_max onto canonical axis
        # orig = anchor + odot * cax; p = orig + t * ax = anchor + (odot + t * sign) * cax
        ct0 = odot + item["t_min_mm"] * sign
        ct1 = odot + item["t_max_mm"] * sign
        ct_min, ct_max = min(ct0, ct1), max(ct0, ct1)

        matched = None
        for g in groups:
            if g["feature_name"] != item["feature_name"]:
                continue
            if abs(g["r_mm"] - item["r_mm"]) > 0.02:
                continue
            if abs(vec_dot(g["_cax"], cax)) < 0.999:
                continue
            if vec_norm(vec_sub(g["_anchor"], anchor)) > 0.05:
                continue
            matched = g
            break

        if matched is None:
            groups.append({
                "feature_name": item["feature_name"],
                "feature_type": item["feature_type"],
                "r_mm": item["r_mm"],
                "d_mm": item["d_mm"],
                "axis": [round(cax[i], 6) for i in range(3)],
                "anchor_mm": [round(anchor[i], 4) for i in range(3)],
                "face_count": 1,
                "total_area_mm2": item["area_mm2"],
                "has_closed_circle_edge": item["has_closed_circle_edge"],
                "_cax": cax,
                "_anchor": anchor,
                "_ct_min": ct_min,
                "_ct_max": ct_max,
                "_bboxes": [item["bbox_mm"]] if item.get("bbox_mm") else [],
            })
        else:
            matched["face_count"] += 1
            matched["total_area_mm2"] += item["area_mm2"]
            matched["has_closed_circle_edge"] = (
                matched["has_closed_circle_edge"] or item["has_closed_circle_edge"]
            )
            matched["_ct_min"] = min(matched["_ct_min"], ct_min)
            matched["_ct_max"] = max(matched["_ct_max"], ct_max)
            if item.get("bbox_mm"):
                matched["_bboxes"].append(item["bbox_mm"])

    merged: List[Dict[str, Any]] = []
    for g in groups:
        h_mm = max(0.0, g["_ct_max"] - g["_ct_min"])
        r_mm = g["r_mm"]
        d_mm = g["d_mm"]
        area = g["total_area_mm2"]
        sweep_deg = 0.0
        if r_mm > 1e-6 and h_mm > 1e-6 and area > 0.0:
            sweep_deg = min(360.0, math.degrees(area / (r_mm * h_mm)))

        # Primary axis direction label using part bbox proximity
        cax = g["_cax"]
        ax_idx = primary_axis_index(cax, threshold=0.85)
        if ax_idx is not None:
            axis_name = "XYZ"[ax_idx]
            pmin, pmax = part_bbox_mm[ax_idx], part_bbox_mm[ax_idx + 3]
            extent = max(1.0, pmax - pmin)
            tol = max(0.5, 0.015 * extent)
            if g["_bboxes"]:
                fmin = min(b[ax_idx] for b in g["_bboxes"])
                fmax = max(b[ax_idx + 3] for b in g["_bboxes"])
            else:
                fmin, fmax = g["_ct_min"], g["_ct_max"]
            near_pos = abs(fmax - pmax) <= tol
            near_neg = abs(fmin - pmin) <= tol
            if near_pos and near_neg:
                axis_dirs = [f"+{axis_name}", f"-{axis_name}"]
            elif near_pos:
                axis_dirs = [f"+{axis_name}"]
            elif near_neg:
                axis_dirs = [f"-{axis_name}"]
            else:
                # Internal cylinder: pick closer outer side
                axis_dirs = [f"+{axis_name}"] if abs(pmax - fmax) <= abs(fmin - pmin) else [f"-{axis_name}"]
        else:
            axis_name = "other"
            axis_dirs = ["other"]

        merged.append({
            "feature_name": g["feature_name"],
            "feature_type": g["feature_type"],
            "face_count": g["face_count"],
            "r_mm": round(r_mm, 4),
            "d_mm": round(d_mm, 4),
            "h_mm": round(h_mm, 4),
            "aspect_h_over_2r": round(h_mm / d_mm, 4) if d_mm > 1e-6 else 0.0,
            "equiv_sweep_deg": round(sweep_deg, 2),
            "has_closed_circle_edge": g["has_closed_circle_edge"],
            "axis": g["axis"],
            "axis_name": axis_name,
            "approach_directions": axis_dirs,
            "total_area_mm2": round(area, 4),
        })

    return merged


# ---------------------------------------------------------------------------
# Full B-Rep & 6-axis machining direction analysis
# ---------------------------------------------------------------------------
def merge_bbox(a: Optional[List[float]], b: List[float]) -> List[float]:
    if a is None:
        return list(b)
    return [
        min(a[0], b[0]), min(a[1], b[1]), min(a[2], b[2]),
        max(a[3], b[3]), max(a[4], b[4]), max(a[5], b[5]),
    ]


def bbox_boundary_dirs(feat_bbox: List[float], part_bbox: List[float]) -> List[str]:
    """Identify which outer sides of the part bounding box a feature touches."""
    hits: List[str] = []
    for idx, axis in enumerate("XYZ"):
        pmin, pmax = part_bbox[idx], part_bbox[idx + 3]
        tol = max(0.5, 0.015 * max(1.0, pmax - pmin))
        if abs(feat_bbox[idx + 3] - pmax) <= tol:
            hits.append(f"+{axis}")
        if abs(feat_bbox[idx] - pmin) <= tol:
            hits.append(f"-{axis}")
    return hits


def drill(c):
    return (c["equiv_sweep_deg"] >= 300 or c["has_closed_circle_edge"]
            or c["feature_type"].lower().startswith(("hole", "cbore", "csink")))


class Visibility:
    """Axis rays against all trimmed face triangles, in metres. Point access only."""
    def __init__(self, triangles):
        self.views = {}
        for i in range(3):
            a, b, c = np.roll(triangles, -i, axis=2).transpose(1, 0, 2)
            u, v = b-a, c-a
            det = u[:,1]*v[:,2] - u[:,2]*v[:,1]
            k = abs(det) > 1e-18
            self.views[i] = a[k], u[k], v[k], det[k]

    def open_dirs(self, point):
        result = set()
        for i, (a,u,v,det) in self.views.items():
            x,y,z = np.roll(point, -i)
            dy, dz = y-a[:,1], z-a[:,2]
            b = (dy*v[:,2]-dz*v[:,1])/det
            c = (dz*u[:,1]-dy*u[:,2])/det
            inside = (b >= -1e-9) & (c >= -1e-9) & (b+c <= 1+1e-9)
            delta = (a[:,0]+b*u[:,0]+c*v[:,0]-x)[inside]
            for sign, label in ((1,"+"),(-1,"-")):
                if not np.any(sign*delta > 1e-8):
                    result.add(label+"XYZ"[i])
        return result


def accessible(samples, scene, role):
    # Require a common clear approach across sampled faces. A floor constrains
    # entry by its outward normal; tangent travel along side walls is allowed.
    dirs = set(AXIS_LABELS)
    normals = set()
    holes = set()
    for tris, normal, cyl in samples:
        cross = np.cross(tris[:,1]-tris[:,0], tris[:,2]-tris[:,0])
        sizes = np.linalg.norm(cross, axis=1)
        if not sizes.max():
            continue
        allowed = set(AXIS_LABELS)
        if normal is not None:
            normals.update(classify_vector_dirs(normal, .95))
            for d in AXIS_LABELS:
                dot = normal["XYZ".index(d[1])] * (1 if d[0]=="+" else -1)
                if dot < (0.01 if role == "chamfer" else -1e-6):
                    allowed.discard(d)
        if cyl and cyl["is_concave"] and drill(cyl):
            holes.update(d for d in AXIS_LABELS if abs(cyl["axis"]["XYZ".index(d[1])]) > .85)
        for j in sizes.argsort()[-3:]:
            if sizes[j] <= 1e-18:
                continue
            p = tris[j].mean(axis=0)
            if normal is not None:
                p += np.array(normal)*1e-6
            elif cyl and cyl["is_concave"]:
                axis = np.array(cyl["axis"])
                radial = p - np.array(cyl["origin_mm"])*.001
                p -= .01*(radial - axis*axis.dot(radial))
            allowed &= scene.open_dirs(p)
        dirs &= allowed
    floors = {d for d in normals if d in AXIS_LABELS and
              ("-" if d[0]=="+" else "+")+d[1] not in normals}
    if holes:
        dirs &= holes
    if floors & dirs and role == "cut":
        dirs &= floors
    return sort_dirs(dirs)


def aligned(axis, directions):
    return any(abs(axis["XYZ".index(d[1])])/vec_norm(axis) > .85
               for d in directions if d in AXIS_LABELS)


def minimum_cover(groups):
    from itertools import combinations
    requirements = [set(g) for g in groups if g]
    for n in range(7):
        for subset in combinations(AXIS_LABELS, n):
            if all(g.intersection(subset) for g in requirements):
                return list(subset)
    raise ValueError("invalid axis labels")


def sharp_edge(edge, access):
    faces = safe_tuple(com_get(edge, "GetTwoAdjacentFaces2"))
    if len(faces) != 2 or any(f is None or not com_get(com_get(f, "GetSurface"), "IsPlane") for f in faces):
        return None
    if not com_get(com_get(edge, "GetCurve"), "IsLine"):
        return None
    a, b = (np.asarray(com_get(com_get(edge, k), "GetPoint")) for k in ("GetStartVertex", "GetEndVertex"))
    length = vec_norm(b-a)
    # Ignore shallow step edges in both EDM alerts and native fillet selection.
    if length * 1000 < 3.0:
        return None
    owners = [com_get(f, "GetFeature") for f in faces]
    names = sorted({str(o.Name) for o in owners if o is not None and access.get(str(o.Name))})
    if not names or not all(aligned(b-a, access[name]) for name in names):
        return None
    normals = [np.asarray(com_get(f, "Normal")) for f in faces]
    angle = np.degrees(np.arccos(np.clip(-np.dot(*normals), -1., 1.)))
    if not 60-1e-6 <= angle <= 135+1e-6:
        return None
    mid = (a+b)/2
    # Each trimmed wall extends into the other wall's outward half-space.
    for normal, neighbor in zip(normals, reversed(faces)):
        hit = neighbor.GetClosestPointOn(*(mid + normal*min(length*.01, 1e-6)))
        if np.dot(np.asarray(hit[:3])-mid, normal) <= 1e-10:
            return None
    return dict(feature_name=names[0], h_mm=length*1000, midpoint_mm=(mid*1000).tolist(),
                angle_deg=float(angle), edge_dir=((b-a)/length).tolist())


def sharp_edges(bodies, access):
    for body in bodies:
        for edge in safe_tuple(com_get(body, "GetEdges")):
            data = sharp_edge(edge, access)
            if data:
                yield edge, data



PROBE_REVISION = "geometry-1.1"


@contextmanager
def temporary_setting(obj, key, value):
    old = getattr(obj, key)
    try:
        setattr(obj, key, value)
        yield
    finally:
        setattr(obj, key, old)


@contextmanager
def quiet_model(model):
    with ExitStack() as stack:
        manager = getattr(model, "FeatureManager", None)
        if manager is not None:
            stack.enter_context(temporary_setting(manager, "EnableFeatureTree", False))
        view = getattr(model, "ActiveView", None)
        if view is not None:
            stack.enter_context(temporary_setting(view, "EnableGraphicsUpdate", False))
        yield


def line_key(edge):
    if not com_get(com_get(edge, "GetCurve"), "IsLine"):
        return None
    return tuple(sorted(tuple(np.round(com_get(com_get(edge, k), "GetPoint"), 9))
                        for k in ("GetStartVertex", "GetEndVertex")))


def hex_rings(walls):
    """Match six trimmed walls via common straight edges, independent of machining axis."""
    adjacent = defaultdict(list)
    for i, (_, _, edges) in enumerate(walls):
        for edge in edges:
            adjacent[edge].append(i)
    graph = defaultdict(list)
    for edge, pair in adjacent.items():
        if len(pair) != 2:
            continue
        a, b = pair
        dot = np.dot(walls[a][1], walls[b][1])
        if not .45399049 <= dot <= .54463904:
            continue
        graph[a].append((b, edge))
        graph[b].append((a, edge))

    def walk(path, edges, axis):
        for nxt, edge in graph[path[-1]]:
            if nxt < path[0] or edge in edges:
                continue
            v = np.subtract(*edge)
            if np.linalg.norm(v) < 1e-10:
                continue
            v /= np.linalg.norm(v)
            if axis is not None and abs(axis @ v) < .99999:
                continue
            if len(path) < 6:
                if nxt not in path:
                    yield from walk(path+[nxt], edges+[edge], v)
                continue
            if nxt != path[0] or path[1] > path[-1]:
                continue
            loop = edges+[edge]
            xyz = np.asarray(loop)
            z = xyz @ v
            if z.min(axis=1).max() >= z.max(axis=1).min():
                continue
            points = xyz.mean(axis=1)
            points -= np.outer(points @ v, v)
            widths = np.linalg.norm(points-np.roll(points, 1, axis=0), axis=1)
            normals = np.array([walls[i][1] for i in path])
            if (min(widths) > 0 and max(widths) <= 1.15*min(widths)
                    and all(normals[j] @ normals[j+3] <= -.9986295 for j in range(3))
                    and np.all(np.sum(normals*(points.mean(axis=0)-points), axis=1) > 1e-9)):
                yield {walls[i][0] for i in path}, loop
    for start in graph:
        yield from walk([start], [], None)


def lathe_surface(face, surf, kind, area, role, feature_type=''):
    if kind == "plane":
        return area, role, None, np.asarray(com_get(face, "Normal"))
    if kind == "other":
        if not com_get(surf, "IsTorus"):
            # An unclassified revolved transition contributes only to the denominator.
            # Analytic faces still undergo the same axis and end-plane checks.
            if feature_type.casefold() == "revcut":
                role = "revolved_transition"
            return area, role, None, None
        kind = "torus"
    params = com_get(surf, kind.title()+"Params")
    axis = np.asarray(params[3:6], float)
    return area, role, np.asarray(params[:3]), axis/np.linalg.norm(axis)


def lathe_scope(surfaces):
    total = sum(row[0] for row in surfaces)
    for _, _, origin, axis in surfaces:
        if origin is None:
            continue
        covered = 0
        for area, role, center, direction in surfaces:
            if (direction is not None and abs(axis @ direction) >= .999999
                    and (center is None or np.linalg.norm(np.cross(center-origin, axis)) <= 1e-6)):
                covered += area
            elif role in {"hole", "cut", "chamfer"} or direction is not None:
                # An off-axis bore, flat or slot vetoes even a large turned majority.
                break
        else:
            if total > 0 and covered >= .75*total:
                return True
    return False


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def open_checked(app, path, options=1):
    errors = byref_int(0)
    model = app.OpenDoc6(str(path), 1, options, "", errors, byref_int(0))
    if model is None or int(errors.value):
        raise RuntimeError(f"OpenDoc6 rejected document (code {errors.value})")
    actual = com_get(model, "GetPathName")
    if not actual or os.path.normcase(os.path.abspath(actual)) != os.path.normcase(os.path.abspath(path)):
        raise RuntimeError("OpenDoc6 document identity mismatch")
    return model


def probe_part(sw_app: Any, source_path: Path, part_id: str) -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="route2_brep_") as tmpdir:
        tmp_part = Path(tmpdir) / source_path.name
        shutil.copy2(source_path, tmp_part)
        digest = file_digest(tmp_part)
        if file_digest(source_path) != digest:
            raise RuntimeError("Source changed during scan")
        model = open_checked(sw_app, tmp_part, 3)
        try:
            try:
                with quiet_model(model):
                    data = measure_part(model, source_path, part_id)
            except Exception as exc:
                import traceback
                frames = traceback.extract_tb(exc.__traceback__)
                frame = next(f for f in reversed(frames) if f.filename == __file__)
                operation = next((key for key in ("GetChildren", "IsSuppressed2", "GetMassProperties",
                                                  "GetBox", "GetFeature", "GetArea", "accessible", "GetTessTriangles")
                                  if any(key in (f.line or "") for f in frames)), frame.name)
                data = dict(part_id=part_id, measurement_valid=False,
                            measurement_errors=[f"{operation}:{frame.lineno} {type(exc).__name__}"])
            data["source_sha256"] = digest
            return data
        finally:
            sw_app.CloseDoc(com_get(model, "GetTitle"))


def measure_part(model, source_path, part_id):
    # 1. Feature Graph
    modeling_features, total_tree_nodes = extract_feature_graph(model)
    feat_meta = {f["name"]: f for f in modeling_features}
    # Part overall bounding box (mm)
    raw_pbox = model.GetPartBox(True)
    if len(raw_pbox) != 6 or not all(map(math.isfinite, raw_pbox)):
        raise ValueError("Invalid part bounds")
    part_bbox_mm = [round(float(v) * 1000.0, 4) for v in raw_pbox[:6]]
    # 2. Traverse solid bodies & all IFace2
    bodies = safe_tuple(model.GetBodies2(0, False))
    body_count = len(bodies)
    total_volume_mm3 = 0.0
    for b in bodies:
        mp = b.GetMassProperties(1.0)
        if not mp or len(mp) < 4 or not math.isfinite(mp[3]) or mp[3] <= 0:
            raise ValueError("GetMassProperties invalid volume")
        total_volume_mm3 += float(mp[3]) * 1e9
    feat_faces_agg: Dict[str, Dict[str, Any]] = {}
    meshes = defaultdict(list)
    raw_concave_cyls: List[Dict[str, Any]] = []
    base = next((f["type"] for f in modeling_features
                 if not f["suppressed"] and f["operation_role"] == "boss"), "")
    turned = "revol" in base.lower()
    walls, surfaces = [], []
    total_faces = 0
    for body in bodies:
        faces = safe_tuple(com_get(body, "GetFaces"))
        if not faces:
            raise ValueError("Empty solid body")
        for face in faces:
            if face is None:
                raise ValueError("Missing face")
            total_faces += 1
            owner = com_get(face, "GetFeature")
            if owner is None or not owner.Name:
                raise ValueError("Missing face owner")
            owner_name = str(owner.Name)
            owner_type = str(com_get(owner, "GetTypeName2"))
            area_mm2 = float(com_get(face, "GetArea")) * 1e6
            fb = com_get(face, "GetBox")
            if not math.isfinite(area_mm2) or area_mm2 <= 0 or not fb or len(fb) != 6 or not all(map(math.isfinite, fb)):
                raise ValueError("Invalid face area or bounds")
            face_bbox_mm = [round(float(v)*1000, 4) for v in fb]
            surf = com_get(face, "GetSurface")
            stype = next((t for t in ("plane", "cylinder", "cone")
                          if com_get(surf, "Is"+t.title())), "other")
            agg = feat_faces_agg.setdefault(owner_name, {
                "feature_name": owner_name,
                "feature_type": feat_meta.get(owner_name, {}).get("type", owner_type),
                "operation_role": feat_meta.get(owner_name, {}).get("operation_role", "other"),
                "face_count": 0,
                "total_area_mm2": 0.0,
                "bbox_mm": None,
                "face_type_counts": {"plane": 0, "cylinder": 0, "cone": 0, "other": 0},
                "_plane_dirs": [],
                "_cyl_axis_dirs": [],
                "_concave_cyl_axis_dirs": [],
                "_other_dirs": [],
                "_dir_area": defaultdict(float),
            })
            if turned:
                surfaces.append(lathe_surface(face, surf, stype, area_mm2,
                                              agg["operation_role"], agg["feature_type"]))
            if stype == "plane" and body_count == 1:
                walls.append((owner_name, np.asarray(com_get(face, "Normal")), face))
            agg["face_count"] += 1
            agg["total_area_mm2"] += area_mm2
            agg["face_type_counts"][stype] += 1
            if face_bbox_mm is not None:
                agg["bbox_mm"] = merge_bbox(agg["bbox_mm"], face_bbox_mm)
            tris = np.asarray(face.GetTessTriangles(True), dtype=float).reshape(-1,3,3)
            if not len(tris) or not np.isfinite(tris).all():
                raise ValueError("missing face tessellation")
            meshes[owner_name].append([tris, None, None])
            # Direction attribution per face
            if stype == "plane":
                normals = sample_face_outward_normals(face, surf)
                if not normals:
                    raise ValueError("Missing planar normal")
                meshes[owner_name][-1][1] = normals[0]
                fdirs = []
                for n in normals:
                    fdirs.extend(classify_vector_dirs(n, threshold=0.7))
                fdirs = sort_dirs(fdirs) if fdirs else ["other"]
                agg["_plane_dirs"].extend(fdirs)
                for d in fdirs:
                    agg["_dir_area"][d] += area_mm2 / len(fdirs)
            elif stype == "cylinder" and surf is not None:
                cyl = analyze_cylinder_face(face, surf, area_mm2)
                if cyl is None:
                    raise ValueError("Invalid cylinder")
                ax_idx = primary_axis_index(cyl["axis"], threshold=0.85)
                cdirs: List[str] = []
                if ax_idx is not None:
                    ax_char = "XYZ"[ax_idx]
                    pmin, pmax = part_bbox_mm[ax_idx], part_bbox_mm[ax_idx + 3]
                    tol = max(0.5, 0.015 * max(1.0, pmax - pmin))
                    if face_bbox_mm is not None:
                        fmin, fmax = face_bbox_mm[ax_idx], face_bbox_mm[ax_idx + 3]
                        near_pos = abs(fmax - pmax) <= tol
                        near_neg = abs(fmin - pmin) <= tol
                        if near_pos and near_neg:
                            cdirs = [f"+{ax_char}", f"-{ax_char}"]
                        elif near_pos:
                            cdirs = [f"+{ax_char}"]
                        elif near_neg:
                            cdirs = [f"-{ax_char}"]
                        else:
                            cdirs = [f"+{ax_char}"] if abs(pmax - fmax) <= abs(fmin - pmin) else [f"-{ax_char}"]
                    else:
                        cdirs = [f"+{ax_char}", f"-{ax_char}"]
                else:
                    cdirs = ["other"]
                agg["_cyl_axis_dirs"].extend(cdirs)
                for d in cdirs:
                    agg["_dir_area"][d] += area_mm2 / len(cdirs)
                if cyl["is_concave"]:
                    agg["_concave_cyl_axis_dirs"].extend(cdirs)
                    cyl["feature_name"] = owner_name
                    cyl["feature_type"] = agg["feature_type"]
                    cyl["operation_role"] = agg["operation_role"]
                    cyl["bbox_mm"] = face_bbox_mm
                    raw_concave_cyls.append(cyl)
                    meshes[owner_name][-1][2] = cyl
            else:
                normals = sample_face_outward_normals(face, surf)
                fdirs = []
                for n in normals:
                    fdirs.extend(classify_vector_dirs(n, threshold=0.7))
                fdirs = sort_dirs(fdirs) if fdirs else ["other"]
                agg["_other_dirs"].extend(fdirs)
                for d in fdirs:
                    agg["_dir_area"][d] += area_mm2 / len(fdirs)
    # Merge coaxial concave cylinder segments per feature
    concave_cylinders = merge_coaxial_concave_cylinders(raw_concave_cyls, part_bbox_mm)
    scene = Visibility(np.concatenate([row[0] for faces in meshes.values() for row in faces]))
    access = {name: accessible(meshes[name], scene, a["operation_role"])
              for name,a in feat_faces_agg.items() if is_subtractive_or_chamfer_role(a["operation_role"])}
    hole_candidates: List[Dict[str, Any]] = []
    concave_fillet_candidates: List[Dict[str, Any]] = []
    for c in concave_cylinders:
        role = feat_meta.get(c["feature_name"], {}).get("operation_role", "other")
        is_hole = drill(c)
        c["accessible_dirs"] = access.get(c["feature_name"], [])
        if is_hole:
            hole_candidates.append({
                "feature_name": c["feature_name"],
                "feature_type": c["feature_type"],
                "d_mm": c["d_mm"],
                "depth_mm": c["h_mm"],
                "aspect_depth_over_d": c["aspect_h_over_2r"],
                "axis_name": c["axis_name"],
                "approach_directions": c["approach_directions"],
                "equiv_sweep_deg": c["equiv_sweep_deg"],
            })
        else:
            concave_fillet_candidates.append(c)
    # 3. Finalize per-feature face mapping & 6-axis machining direction attribution
    feature_face_map: List[Dict[str, Any]] = []
    dir_groups: Dict[str, Dict[str, Any]] = {
        d: {
            "direction": d,
            "feature_count": 0,
            "subtractive_or_chamfer_count": 0,
            "total_area_mm2": 0.0,
            "features": [],
            "subtractive_or_chamfer_features": [],
        }
        for d in ALL_DIR_LABELS
    }
    for fname, agg in feat_faces_agg.items():
        role = agg["operation_role"]
        plane_dirs = [d for d in agg["_plane_dirs"] if d != "other"]
        cyl_dirs = [d for d in agg["_cyl_axis_dirs"] if d != "other"]
        concave_cyl_dirs = [d for d in agg["_concave_cyl_axis_dirs"] if d != "other"]
        other_dirs = [d for d in agg["_other_dirs"] if d != "other"]
        all_raw_dirs = sort_dirs(plane_dirs + cyl_dirs + other_dirs) or ["other"]
        mach_dirs = access.get(fname, all_raw_dirs)
        entry = {
            "feature_name": fname,
            "feature_type": agg["feature_type"],
            "operation_role": role,
            "face_count": agg["face_count"],
            "total_area_mm2": round(agg["total_area_mm2"], 4),
            "bbox_mm": agg["bbox_mm"],
            "face_type_counts": agg["face_type_counts"],
            "machining_directions": mach_dirs,
            "accessible_dirs": access.get(fname, []),
            "all_face_directions": all_raw_dirs,
        }
        feature_face_map.append(entry)
        is_sub_ch = is_subtractive_or_chamfer_role(role)
        for d in mach_dirs:
            dg = dir_groups[d]
            dg["feature_count"] += 1
            dg["total_area_mm2"] += agg["_dir_area"].get(d, 0.0)
            dg["features"].append({
                "name": fname,
                "type": agg["feature_type"],
                "operation_role": role,
                "face_count": agg["face_count"],
            })
            if is_sub_ch:
                dg["subtractive_or_chamfer_count"] += 1
                dg["subtractive_or_chamfer_features"].append({
                    "name": fname,
                    "type": agg["feature_type"],
                    "operation_role": role,
                })
    # Identify primary setup direction(s) & potential extra setup directions
    # Primary setup directions are determined by subtractive/chamfer activity (falling back to total features)
    sub_counts = {d: dir_groups[d]["subtractive_or_chamfer_count"] for d in AXIS_LABELS}
    max_sub_count = max(sub_counts.values()) if sub_counts else 0
    primary_dirs = {max(sub_counts, key=sub_counts.get)} if max_sub_count else set()
    for c in concave_fillet_candidates:
        approach = c["accessible_dirs"] or primary_dirs
        c["reference_dirs"] = sort_dirs(approach)
        c["horizontal_fillet"] = not aligned(c["axis"], approach)
    uncovered = {name for name, dirs in access.items() if dirs and primary_dirs.isdisjoint(dirs)}
    features_with_faces_count = len(feature_face_map)
    direction_summary: Dict[str, Any] = {}
    isolated_setup_directions: List[str] = []
    for d in ALL_DIR_LABELS:
        dg = dir_groups[d]
        dg["total_area_mm2"] = round(dg["total_area_mm2"], 4)
        sub_cnt = dg["subtractive_or_chamfer_count"]
        # Potential extra setup: non-primary axis direction with 1..3 subtractive/chamfer features
        is_potential_extra = (
            d in AXIS_LABELS
            and d not in primary_dirs
            and 1 <= sum(d in access[n] for n in uncovered) <= 3
        )
        dg["is_primary_direction"] = d in primary_dirs
        dg["potential_extra_setup"] = is_potential_extra
        if is_potential_extra:
            isolated_setup_directions.append(d)
        direction_summary[d] = dg
    # 4. Raw rule-based DFM alerts (intentionally unfiltered)
    raw_alerts: List[Dict[str, Any]] = []
    def children_count_of(fname: str) -> int:
        return int(feat_meta.get(fname, {}).get("children_count", 0))
    # Rule 1: milling radii only
    for c in concave_fillet_candidates:
        if c["r_mm"] <= 2.0:
            raw_alerts.append({
                "rule_id": "SMALL_CONCAVE_RADIUS",
                "feature_name": c["feature_name"],
                "feature_type": c["feature_type"],
                "measured_value": f"r={c['r_mm']:.3f}mm (h={c['h_mm']:.2f}mm, sweep={c['equiv_sweep_deg']:.0f}deg)",
                "numeric_value": c["r_mm"],
                "children_count": children_count_of(c["feature_name"]),
                "details": c,
            })
    # Rule 2: HIGH_REACH_CORNER (concave internal fillet/corner with h / (2*r) > 4.0)
    for c in concave_fillet_candidates:
        if not c["horizontal_fillet"] and c["aspect_h_over_2r"] > 4.0:
            raw_alerts.append({
                "rule_id": "HIGH_REACH_CORNER",
                "feature_name": c["feature_name"],
                "feature_type": c["feature_type"],
                "measured_value": f"h/(2r)={c['aspect_h_over_2r']:.2f} (r={c['r_mm']:.3f}mm, h={c['h_mm']:.2f}mm)",
                "numeric_value": c["aspect_h_over_2r"],
                "children_count": children_count_of(c["feature_name"]),
                "details": c,
            })
    # Rule 3: DEEP_HOLE (hole candidate with depth / d > 4.0)
    for h in hole_candidates:
        if h["aspect_depth_over_d"] > 4.0:
            raw_alerts.append({
                "rule_id": "DEEP_HOLE",
                "feature_name": h["feature_name"],
                "feature_type": h["feature_type"],
                "measured_value": f"depth/d={h['aspect_depth_over_d']:.2f} (d={h['d_mm']:.3f}mm, depth={h['depth_mm']:.2f}mm, axis={h['axis_name']})",
                "numeric_value": h["aspect_depth_over_d"],
                "children_count": children_count_of(h["feature_name"]),
                "details": h,
            })
    # Rule 4: EXTRA_SETUP_CANDIDATE (isolated subtractive/chamfer features on low-share / non-primary directions)
    # Flag each subtractive/chamfer feature appearing on a potential_extra_setup direction
    # (or exclusively on non-primary directions).
    seen_extra: set = set()
    for d in isolated_setup_directions:
        dg = direction_summary[d]
        share = (
            dg["feature_count"] / features_with_faces_count
            if features_with_faces_count > 0 else 0.0
        )
        for item in dg["subtractive_or_chamfer_features"]:
            fname = item["name"]
            key = fname
            if fname not in uncovered:
                continue
            if key in seen_extra:
                continue
            seen_extra.add(key)
            raw_alerts.append({
                "rule_id": "EXTRA_SETUP_CANDIDATE",
                "feature_name": fname,
                "feature_type": item["type"],
                "measured_value": f"dir={d} (sub_feats={dg['subtractive_or_chamfer_count']}, total_dir_feats={dg['feature_count']}, share={share:.1%})",
                "numeric_value": dg["subtractive_or_chamfer_count"],
                "children_count": children_count_of(fname),
                "details": {
                    "direction": d,
                    "direction_subtractive_or_chamfer_count": dg["subtractive_or_chamfer_count"],
                    "direction_total_feature_count": dg["feature_count"],
                    "direction_area_mm2": dg["total_area_mm2"],
                },
            })
    cover = minimum_cover(access.values())
    hex_names, hex_edges = set(), set()
    # Reject planes without a possible 120-degree neighbour before COM edge reads.
    normals = np.array([normal for _, normal, _ in walls])
    candidates = []
    for name, normal, face in walls:
        dots = normals @ normal
        if np.any((dots >= .45399049) & (dots <= .54463904)):
            edges = {key for e in safe_tuple(com_get(face, "GetEdges")) if (key := line_key(e))}
            candidates.append((name, normal, edges))
    for names, ring in hex_rings(candidates):
        hex_names.update(names)
        hex_edges.update(ring)
    for node in modeling_features:
        node["is_hex_nut_pocket"] = node["name"] in hex_names
        if node["is_hex_nut_pocket"]:
            node["geometry_class"] = "FASTENER_HEX_POCKET"
    for entry in feature_face_map:
        entry["is_hex_nut_pocket"] = entry["feature_name"] in hex_names
    for edge, data in sharp_edges(bodies, access):
        if hex_edges and line_key(edge) in hex_edges:
            continue
        name = data["feature_name"]
        raw_alerts.append(dict(rule_id="SHARP_INTERNAL_CORNER", feature_name=name,
            feature_type=feat_faces_agg[name]["feature_type"],
            measured_value=f"sharp h={data['h_mm']:.3f}mm at {data['midpoint_mm']}",
            numeric_value=data["h_mm"], children_count=children_count_of(name), details=data))
    edm = any(not c["horizontal_fillet"] and c["r_mm"] <= 1.5 for c in concave_fillet_candidates)
    edm |= any(a["rule_id"] == "SHARP_INTERNAL_CORNER" for a in raw_alerts)
    for alert in raw_alerts:
        alert["accessible_dirs"] = access.get(alert["feature_name"], [])
    return {
        "part_id": part_id,
        "source_file": source_path.name,
        "measurement_valid": True, "measurement_errors": [],
        "probe_revision": PROBE_REVISION,
        "hex_pocket_features": sorted(hex_names),
        "scope": ("OUT_OF_SCOPE_MULTIBODY" if body_count != 1 else
                  "OUT_OF_SCOPE_LATHE" if turned and lathe_scope(surfaces) else "IN_SCOPE"),
        "geometry_overview": {
            "solid_body_count": body_count,
            "total_face_count": total_faces,
            "volume_mm3": round(total_volume_mm3, 3),
            "part_bbox_mm": part_bbox_mm,
            "part_extents_mm": [
                round(part_bbox_mm[3] - part_bbox_mm[0], 4),
                round(part_bbox_mm[4] - part_bbox_mm[1], 4),
                round(part_bbox_mm[5] - part_bbox_mm[2], 4),
            ],
        },
        "summary_counts": {
            "min_setup_dirs": cover, "min_setup_count": len(cover), "has_edm": edm,
            "total_tree_nodes": total_tree_nodes,
            "modeling_feature_count": len(modeling_features),
            "features_with_faces_count": features_with_faces_count,
            "concave_cylinder_count": len(concave_cylinders),
            "hole_candidate_count": len(hole_candidates),
            "raw_alert_count": len(raw_alerts),
            "primary_directions": sorted(primary_dirs),
            "isolated_setup_directions": isolated_setup_directions,
        },
        "feature_graph": modeling_features,
        "face_to_feature_map": feature_face_map,
        "concave_cylinders": concave_cylinders,
        "hole_candidates": hole_candidates,
        "direction_summary": direction_summary,
        "raw_dfm_alerts": raw_alerts,
    }
def count_sldworks_processes() -> int:
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq SLDWORKS.exe", "/NH"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return sum(1 for line in out.splitlines() if "SLDWORKS.exe" in line)
    except Exception:
        return -1


def shutdown_solidworks(sw_app: Any, timeout_sec: float = 20.0) -> int:
    if sw_app is not None:
        try:
            sw_app.CloseAllDocuments(True)
        except Exception as exc:
            print("CloseAllDocuments failed:", type(exc).__name__)
        try:
            sw_app.ExitApp()
        except Exception as exc:
            print("ExitApp failed:", type(exc).__name__)
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        cnt = count_sldworks_processes()
        if cnt == 0:
            return 0
        time.sleep(0.5)
    return count_sldworks_processes()


def print_summary(results: Dict[str, Any]) -> None:
    parts = results["parts"]
    print("\n================ GENERIC B-REP PROBE SUMMARY ================")
    print(f"{'Part':<30} {'ModelingFeats':>14} {'WithFaces':>10} {'RawAlerts':>10} {'IsoDirs'}")
    print("-" * 82)
    for p in parts:
        sc = p["summary_counts"]
        iso = ",".join(sc["isolated_setup_directions"]) or "-"
        print(
            f"{p['part_id']:<30} {sc['modeling_feature_count']:>14} "
            f"{sc['features_with_faces_count']:>10} {sc['raw_alert_count']:>10} {iso}"
        )

    # Expand the primary (first) part in detail
    target = parts[0] if parts else None
    if target is None:
        return

    print(f"\n================ DETAILED VIEW: {target['part_id']} ================")
    print("6-Axis Direction Attribution:")
    print(f"{'Dir':<6} {'TotalFeats':>11} {'Sub/Chamfer':>12} {'Area(mm2)':>12} {'Flag'}")
    print("-" * 62)
    for d in ALL_DIR_LABELS:
        dg = target["direction_summary"][d]
        flag = ""
        if dg.get("is_primary_direction"):
            flag = "PRIMARY"
        elif dg.get("potential_extra_setup"):
            flag = "EXTRA_SETUP_CANDIDATE"
        print(
            f"{d:<6} {dg['feature_count']:>11} {dg['subtractive_or_chamfer_count']:>12} "
            f"{dg['total_area_mm2']:>12.1f} {flag}"
        )

    print(f"\nRaw DFM Alerts ({len(target['raw_dfm_alerts'])} total), grouped by rule_id:")
    by_rule: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for a in target["raw_dfm_alerts"]:
        by_rule[a["rule_id"]].append(a)
    for rid in ("SMALL_CONCAVE_RADIUS", "HIGH_REACH_CORNER", "DEEP_HOLE", "EXTRA_SETUP_CANDIDATE"):
        items = by_rule.get(rid, [])
        print(f"\n  [{rid}] ({len(items)})")
        if not items:
            print("    (none)")
            continue
        for a in items:
            print(
                f"    - {a['feature_name']} ({a['feature_type']}) | "
                f"{a['measured_value']} | children_count={a['children_count']}"
            )


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    default_parts = []
    default_out = Path(__file__).with_name("probe.json")
    default_desktop = Path.home() / "Desktop/SEND_TO_GEMINI/route2_brep_probe.json"

    parser = argparse.ArgumentParser(description="Generic SolidWorks B-Rep DFM probe")
    parser.add_argument("parts", nargs="+", help="Paths to .SLDPRT files")
    parser.add_argument("--out", default=str(default_out), help="Output JSON path")
    parser.add_argument("--copy-to", default=str(default_desktop), help="Optional copy destination")
    args = parser.parse_args()

    part_paths = [Path(p).resolve() for p in args.parts] if args.parts else default_parts
    for p in part_paths:
        if not p.is_file():
            raise FileNotFoundError(f"Part not found: {p}")

    pre_sw = count_sldworks_processes()
    print(f"[pre-check] SLDWORKS processes = {pre_sw}")
    if pre_sw != 0:
        raise RuntimeError("Need an idle SolidWorks environment")

    pythoncom.CoInitialize()
    sw_app = None
    results: Dict[str, Any] = {
        "schema_version": "route2_generic_brep_probe_v2",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "parts": [],
    }
    try:
        sw_app = win32com.client.Dispatch("SldWorks.Application")
        sw_app.Visible = False
        sw_app.UserControl = False

        for p in part_paths:
            t0 = time.time()
            part_id = p.parent.name if p.stem.lower() == "initial" else p.stem
            print(f"[scan] {part_id} <- {p}")
            data = probe_part(sw_app, p, part_id)
            data["scan_elapsed_sec"] = round(time.time() - t0, 2)
            results["parts"].append(data)
            if not data["measurement_valid"]:
                print(data["measurement_errors"])
                continue
            print(
                f"[done] {part_id}: modeling_feats={data['summary_counts']['modeling_feature_count']}, "
                f"with_faces={data['summary_counts']['features_with_faces_count']}, "
                f"alerts={data['summary_counts']['raw_alert_count']} ({data['scan_elapsed_sec']}s)"
            )
    finally:
        sw_ref = sw_app
        sw_app = None
        rem = shutdown_solidworks(sw_ref)
        pythoncom.CoUninitialize()
        print(f"[post-check] SLDWORKS processes = {rem}")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[saved] {out_path}")

    if args.copy_to:
        dst = Path(args.copy_to)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out_path, dst)
        print(f"[copied] {dst}")

    if any(not p["measurement_valid"] for p in results["parts"]):
        return 1
    print_summary(results)
    return int(rem != 0)


if __name__ == "__main__":
    raise SystemExit(main())
