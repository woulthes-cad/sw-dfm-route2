"""Parametric OCCT part builders, mesh export, and geometric checks (100% offline)."""

from __future__ import annotations

import hashlib
import math
from typing import Any, Dict, List, Optional, Tuple

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape, TopTools_IndexedMapOfShape
from OCP.TopoDS import TopoDS, TopoDS_Shape
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface


PARAMETRIC_CASES = (
    "DEEP_POCKET_R1_HOUSING",
    "COSMETIC_EXT_FILLET_BRACKET",
    "COMBINED_COST_KILLER_PLATE",
    "UNSAFE_OVER_REPAIR_TRAP",
)


def default_params(case_id: str) -> Dict[str, Any]:
    if case_id == "DEEP_POCKET_R1_HOUSING":
        return {
            "length_mm": 80.0,
            "width_mm": 60.0,
            "height_mm": 28.0,
            "pocket_length_mm": 50.0,
            "pocket_width_mm": 36.0,
            "pocket_depth_mm": 20.0,
            "pocket_fillet_r_mm": 1.0,
            "hole_diameter_mm": 5.5,
            "hole_margin_mm": 7.0,
            "top_edge_style": "none",
            "top_edge_size_mm": 0.0,
        }
    if case_id == "COSMETIC_EXT_FILLET_BRACKET":
        return {
            "length_mm": 90.0,
            "width_mm": 50.0,
            "height_mm": 20.0,
            "pocket_length_mm": 0.0,
            "pocket_width_mm": 0.0,
            "pocket_depth_mm": 0.0,
            "pocket_fillet_r_mm": 0.0,
            "hole_diameter_mm": 6.0,
            "hole_margin_mm": 15.0,
            "top_edge_style": "fillet",
            "top_edge_size_mm": 3.0,
        }
    if case_id == "COMBINED_COST_KILLER_PLATE":
        return {
            "length_mm": 100.0,
            "width_mm": 70.0,
            "height_mm": 26.0,
            "pocket_length_mm": 60.0,
            "pocket_width_mm": 40.0,
            "pocket_depth_mm": 18.0,
            "pocket_fillet_r_mm": 1.0,
            "hole_diameter_mm": 5.5,
            "hole_margin_mm": 8.0,
            "top_edge_style": "fillet",
            "top_edge_size_mm": 3.0,
        }
    if case_id == "UNSAFE_OVER_REPAIR_TRAP":
        return {
            "length_mm": 80.0,
            "width_mm": 60.0,
            "height_mm": 28.0,
            "pocket_length_mm": 50.0,
            "pocket_width_mm": 36.0,
            "pocket_depth_mm": 20.0,
            "pocket_fillet_r_mm": 1.0,
            "hole_diameter_mm": 5.5,
            "hole_margin_mm": 7.0,
            "top_edge_style": "none",
            "top_edge_size_mm": 0.0,
            "keep_out_clearance_mm": 0.80,
            "keep_out_height_mm": 16.0,
        }
    raise ValueError(f"Unknown parametric case: {case_id}")


def _edge_endpoints(edge) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    curve = BRepAdaptor_Curve(edge)
    p1 = curve.Value(curve.FirstParameter())
    p2 = curve.Value(curve.LastParameter())
    return (p1.X(), p1.Y(), p1.Z()), (p2.X(), p2.Y(), p2.Z())


def _is_vertical_pocket_corner(edge, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> bool:
    p1, p2 = _edge_endpoints(edge)
    if abs(p1[0] - p2[0]) > 1e-3 or abs(p1[1] - p2[1]) > 1e-3:
        return False
    z_lo, z_hi = min(p1[2], p2[2]), max(p1[2], p2[2])
    if abs(z_lo - z0) > 1e-2 or abs(z_hi - z1) > 1e-2:
        return False
    x_match = abs(p1[0] - x0) < 1e-2 or abs(p1[0] - x1) < 1e-2
    y_match = abs(p1[1] - y0) < 1e-2 or abs(p1[1] - y1) < 1e-2
    return x_match and y_match


def _is_top_outer_edge(edge, L: float, W: float, H: float) -> bool:
    p1, p2 = _edge_endpoints(edge)
    if abs(p1[2] - H) > 1e-2 or abs(p2[2] - H) > 1e-2:
        return False
    on_x_side = (abs(p1[0]) < 1e-2 and abs(p2[0]) < 1e-2) or (abs(p1[0] - L) < 1e-2 and abs(p2[0] - L) < 1e-2)
    on_y_side = (abs(p1[1]) < 1e-2 and abs(p2[1]) < 1e-2) or (abs(p1[1] - W) < 1e-2 and abs(p2[1] - W) < 1e-2)
    return on_x_side or on_y_side


def build_keep_out_shape(case_id: str, params: Dict[str, Any]) -> Optional[TopoDS_Shape]:
    if case_id != "UNSAFE_OVER_REPAIR_TRAP":
        return None
    L = float(params["length_mm"])
    W = float(params["width_mm"])
    H = float(params["height_mm"])
    pl = float(params["pocket_length_mm"])
    pw = float(params["pocket_width_mm"])
    pd = float(params["pocket_depth_mm"])
    gap = float(params["keep_out_clearance_mm"])
    kh = float(params["keep_out_height_mm"])
    x0 = (L - pl) * 0.5 + gap
    y0 = (W - pw) * 0.5 + gap
    z0 = (H - pd) + 2.0
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), pl - 2.0 * gap, pw - 2.0 * gap, kh).Shape()


def build_parametric_shape(case_id: str, params: Dict[str, Any]) -> TopoDS_Shape:
    L = float(params["length_mm"])
    W = float(params["width_mm"])
    H = float(params["height_mm"])
    if L <= 0 or W <= 0 or H <= 0:
        raise ValueError("Outer dimensions must be positive")
    shape: TopoDS_Shape = BRepPrimAPI_MakeBox(gp_Pnt(0.0, 0.0, 0.0), L, W, H).Shape()

    pl = float(params.get("pocket_length_mm", 0.0))
    pw = float(params.get("pocket_width_mm", 0.0))
    pd = float(params.get("pocket_depth_mm", 0.0))
    if pl > 0 and pw > 0 and pd > 0:
        x0 = (L - pl) * 0.5
        y0 = (W - pw) * 0.5
        z0 = H - pd
        pocket_box = BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), pl, pw, pd + 2.0).Shape()
        shape = BRepAlgoAPI_Cut(shape, pocket_box).Shape()

        r_pocket = float(params.get("pocket_fillet_r_mm", 0.0))
        if r_pocket > 0:
            fillet = BRepFilletAPI_MakeFillet(shape)
            edge_map = TopTools_IndexedMapOfShape()
            TopExp.MapShapes_s(shape, TopAbs_EDGE, edge_map)
            matched = 0
            for idx in range(1, edge_map.Extent() + 1):
                edge = TopoDS.Edge_s(edge_map.FindKey(idx))
                if _is_vertical_pocket_corner(edge, x0, x0 + pl, y0, y0 + pw, z0, H):
                    fillet.Add(r_pocket, edge)
                    matched += 1
            if matched != 4:
                raise RuntimeError(f"Expected 4 pocket corner edges, found {matched}")
            fillet.Build()
            if not fillet.IsDone():
                raise RuntimeError("Pocket fillet build failed")
            shape = fillet.Shape()

    # Mounting holes
    hd = float(params.get("hole_diameter_mm", 0.0))
    hm = float(params.get("hole_margin_mm", 7.0))
    if hd > 0:
        if case_id == "COSMETIC_EXT_FILLET_BRACKET":
            centers = [(hm, W * 0.5), (L - hm, W * 0.5)]
        else:
            centers = [(hm, hm), (L - hm, hm), (hm, W - hm), (L - hm, W - hm)]
        for cx, cy in centers:
            cyl = BRepPrimAPI_MakeCylinder(
                gp_Ax2(gp_Pnt(cx, cy, -1.0), gp_Dir(0.0, 0.0, 1.0)),
                hd * 0.5,
                H + 2.0,
            ).Shape()
            shape = BRepAlgoAPI_Cut(shape, cyl).Shape()

    # Optional top outer edge treatment
    top_style = str(params.get("top_edge_style", "none"))
    top_size = float(params.get("top_edge_size_mm", 0.0))
    if top_style != "none" and top_size > 0:
        edges = []
        edge_map = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_EDGE, edge_map)
        for idx in range(1, edge_map.Extent() + 1):
            edge = TopoDS.Edge_s(edge_map.FindKey(idx))
            if _is_top_outer_edge(edge, L, W, H):
                edges.append(edge)
        if len(edges) != 4:
            raise RuntimeError(f"Expected 4 top outer edges, found {len(edges)}")
        if top_style == "fillet":
            mk = BRepFilletAPI_MakeFillet(shape)
            for edge in edges:
                mk.Add(top_size, edge)
            mk.Build()
            if not mk.IsDone():
                raise RuntimeError("Top fillet build failed")
            shape = mk.Shape()
        elif top_style == "chamfer":
            edge_face_map = TopTools_IndexedDataMapOfShapeListOfShape()
            TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, edge_face_map)
            mk = BRepFilletAPI_MakeChamfer(shape)
            for edge in edges:
                faces = edge_face_map.FindFromKey(edge)
                face = TopoDS.Face_s(faces.First())
                mk.Add(top_size, top_size, edge, face)
            mk.Build()
            if not mk.IsDone():
                raise RuntimeError("Top chamfer build failed")
            shape = mk.Shape()
        else:
            raise ValueError(f"Unsupported top_edge_style: {top_style}")

    return shape


def measure_shape(shape: TopoDS_Shape) -> Dict[str, Any]:
    valid = bool(BRepCheck_Analyzer(shape).IsValid())
    vprops = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, vprops)
    sprops = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, sprops)
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    face_count = 0
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face_count += 1
        exp.Next()
    return {
        "brep_valid": valid,
        "volume_mm3": round(float(vprops.Mass()), 6),
        "area_mm2": round(float(sprops.Mass()), 6),
        "bbox_mm": [round(xmax - xmin, 6), round(ymax - ymin, 6), round(zmax - zmin, 6)],
        "face_count": face_count,
    }


def serialize_brep_bytes(shape: TopoDS_Shape) -> bytes:
    """Deterministic B-Rep serialization via BRepTools string stream."""
    import io

    # Use canonical text written to a temporary buffer via BRepTools.Write_s
    # Note: OCP supports BRepTools.Write_s(shape, filename) or string stream;
    # keep pure in-memory via a deterministic summary + STEP/BRep bytes when needed.
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "part.brep"
        BRepTools.Write_s(shape, str(p))
        return p.read_bytes()


def shape_sha256(shape: TopoDS_Shape) -> str:
    return hashlib.sha256(serialize_brep_bytes(shape)).hexdigest()


def measure_keep_out_interference(part: TopoDS_Shape, keep_out: Optional[TopoDS_Shape]) -> Dict[str, float]:
    if keep_out is None:
        return {"interference_vol_mm3": 0.0, "min_clearance_mm": 999.0}
    common = BRepAlgoAPI_Common(part, keep_out)
    common.Build()
    vol = 0.0
    if common.IsDone():
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(common.Shape(), props)
        vol = max(0.0, float(props.Mass()))
    dist = BRepExtrema_DistShapeShape(part, keep_out)
    dist.Perform()
    min_d = float(dist.Value()) if dist.IsDone() and dist.NbSolution() > 0 else 0.0
    return {
        "interference_vol_mm3": round(vol, 6),
        "min_clearance_mm": round(min_d, 6),
    }


def analytical_expected_volume_mm3(case_id: str, params: Dict[str, Any]) -> float:
    L = float(params["length_mm"])
    W = float(params["width_mm"])
    H = float(params["height_mm"])
    vol = L * W * H

    pl = float(params.get("pocket_length_mm", 0.0))
    pw = float(params.get("pocket_width_mm", 0.0))
    pd = float(params.get("pocket_depth_mm", 0.0))
    if pl > 0 and pw > 0 and pd > 0:
        vol -= pl * pw * pd
        r = float(params.get("pocket_fillet_r_mm", 0.0))
        if r > 0:
            vol += 4.0 * (1.0 - math.pi * 0.25) * (r * r) * pd

    hd = float(params.get("hole_diameter_mm", 0.0))
    if hd > 0:
        nholes = 2 if case_id == "COSMETIC_EXT_FILLET_BRACKET" else 4
        vol -= nholes * math.pi * ((hd * 0.5) ** 2) * H

    top_style = str(params.get("top_edge_style", "none"))
    s = float(params.get("top_edge_size_mm", 0.0))
    if top_style != "none" and s > 0:
        perim_len = 2.0 * (L - 2.0 * s) + 2.0 * (W - 2.0 * s)
        if top_style == "fillet":
            # 4 straight strips + 4 corner blends (exact solid of revolution around square corner)
            strip_vol = (1.0 - math.pi * 0.25) * (s * s) * perim_len
            # Corner region of box top edge fillet: 4 * (s^3 - (2/3)*s^3 - ...)
            # Exact volume removed at 4 90-deg corners where two radius-s fillets meet:
            # 4 * s^3 * (1 - pi/4) * 2 - 4 * (1 - pi/4) overlap => exact analytical integral:
            # A_removed_corner = s^3 * (2 - pi/2 - 1/3) ... wait:
            # Better: compute exact corner via integral: int_0^s (s - sqrt(s^2 - z^2)) * (2*s - (s - sqrt(s^2-z^2))) dz
            # = int_0^s (s^2 - (s^2 - z^2)) dz = int_0^s z^2 dz = s^3 / 3? Let's derive carefully:
            # In quadrant x,y in [0,s], z in [0,s]: material kept satisfies x>=r(z) and y>=r(z) where r(z)=s-sqrt(s^2-z^2)
            # Removed area at height z is s^2 - (s - r(z))^2 = s^2 - (s^2 - z^2) = z^2!
            # Integrating z^2 from 0 to s gives EXACTLY s^3 / 3 per corner!
            corner_vol = 4.0 * (s ** 3) / 3.0
            vol -= (strip_vol + corner_vol)
        elif top_style == "chamfer":
            # Straight strips: 0.5 * s^2 * perim_len; at height z in [0,s] removed corner area = s^2 - (s - z)^2 = 2sz - z^2
            # Integrating from 0 to s gives s^3 - s^3/3 = (2/3)*s^3 per corner!
            strip_vol = 0.5 * (s * s) * perim_len
            corner_vol = 4.0 * (2.0 / 3.0) * (s ** 3)
            vol -= (strip_vol + corner_vol)

    return round(vol, 6)


def min_wall_and_hole_clearance_mm(case_id: str, params: Dict[str, Any]) -> Dict[str, float]:
    L = float(params["length_mm"])
    W = float(params["width_mm"])
    H = float(params["height_mm"])
    pl = float(params.get("pocket_length_mm", 0.0))
    pw = float(params.get("pocket_width_mm", 0.0))
    pd = float(params.get("pocket_depth_mm", 0.0))
    hd = float(params.get("hole_diameter_mm", 0.0))
    hm = float(params.get("hole_margin_mm", 7.0))

    wall_candidates = [H]
    hole_clearance = hm - hd * 0.5
    if pl > 0 and pw > 0 and pd > 0:
        wall_x = (L - pl) * 0.5
        wall_y = (W - pw) * 0.5
        floor_z = H - pd
        wall_candidates.extend([wall_x, wall_y, floor_z])
        if hd > 0:
            hole_to_pocket_x = wall_x - hm - hd * 0.5
            hole_to_pocket_y = wall_y - hm - hd * 0.5
            hole_clearance = min(hole_clearance, hole_to_pocket_x, hole_to_pocket_y)
            wall_candidates.append(hole_clearance)
    return {
        "min_wall_mm": round(min(wall_candidates), 4),
        "min_hole_clearance_mm": round(hole_clearance, 4),
    }


def export_tagged_mesh(
    shape: TopoDS_Shape,
    params: Dict[str, Any],
    keep_out: Optional[TopoDS_Shape] = None,
    deflection: float = 0.25,
) -> Dict[str, Any]:
    """Export lightweight deterministic per-face triangulated mesh with semantic tags."""
    BRepMesh_IncrementalMesh(shape, deflection, False, 0.5, False).Perform()
    L = float(params.get("length_mm", 0.0))
    W = float(params.get("width_mm", 0.0))
    H = float(params.get("height_mm", 0.0))
    pl = float(params.get("pocket_length_mm", 0.0))
    pw = float(params.get("pocket_width_mm", 0.0))
    pd = float(params.get("pocket_depth_mm", 0.0))
    r_pocket = float(params.get("pocket_fillet_r_mm", 0.0))
    top_style = str(params.get("top_edge_style", "none"))
    top_size = float(params.get("top_edge_size_mm", 0.0))

    vertices: List[List[float]] = []
    indices: List[List[int]] = []
    tri_face_indices: List[int] = []
    face_tags: List[str] = []

    exp = TopExp_Explorer(shape, TopAbs_FACE)
    fidx = 0
    while exp.More():
        face = TopoDS.Face_s(exp.Current())
        surf = BRepAdaptor_Surface(face, True)
        tag = "NORMAL"
        if surf.GetType() == GeomAbs_Cylinder:
            cyl = surf.Cylinder()
            r = float(cyl.Radius())
            az = abs(float(cyl.Axis().Direction().Z()))
            # Vertical internal pocket corner fillet
            if az > 0.99 and r_pocket > 0 and abs(r - r_pocket) < 0.05 and pd > 0:
                ld = pd / (2.0 * r)
                tag = "DEEP_FILLET" if ld > 4.0 else "REPAIRED_FILLET"
            # Horizontal top cosmetic external fillet
            elif az < 0.1 and top_style == "fillet" and top_size > 0 and abs(r - top_size) < 0.05:
                tag = "COSMETIC_FILLET"
        elif surf.GetType() == GeomAbs_Plane and top_style == "chamfer" and top_size > 0:
            norm = surf.Plane().Axis().Direction()
            az = abs(float(norm.Z()))
            if 0.60 < az < 0.80:
                tag = "REPAIRED_CHAMFER"

        face_tags.append(tag)
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is not None:
            base = len(vertices)
            trsf = loc.Transformation()
            for i in range(1, tri.NbNodes() + 1):
                pt = tri.Node(i).Transformed(trsf)
                vertices.append([round(pt.X(), 4), round(pt.Y(), 4), round(pt.Z(), 4)])
            is_rev = face.Orientation() == TopAbs_REVERSED
            for i in range(1, tri.NbTriangles() + 1):
                n1, n2, n3 = tri.Triangle(i).Get()
                a, b, c = base + n1 - 1, base + n2 - 1, base + n3 - 1
                if is_rev:
                    indices.append([a, c, b])
                else:
                    indices.append([a, b, c])
                tri_face_indices.append(fidx)
        fidx += 1
        exp.Next()

    mesh_obj: Dict[str, Any] = {
        "vertices": vertices,
        "indices": indices,
        "triangle_face_indices": tri_face_indices,
        "face_tags": face_tags,
        "face_count": fidx,
        "triangle_count": len(indices),
    }

    if keep_out is not None:
        BRepMesh_IncrementalMesh(keep_out, deflection, False, 0.5, False).Perform()
        ko_v: List[List[float]] = []
        ko_i: List[List[int]] = []
        kexp = TopExp_Explorer(keep_out, TopAbs_FACE)
        while kexp.More():
            kface = TopoDS.Face_s(kexp.Current())
            kloc = TopLoc_Location()
            ktri = BRep_Tool.Triangulation_s(kface, kloc)
            if ktri is not None:
                base = len(ko_v)
                ktrsf = kloc.Transformation()
                for i in range(1, ktri.NbNodes() + 1):
                    pt = ktri.Node(i).Transformed(ktrsf)
                    ko_v.append([round(pt.X(), 4), round(pt.Y(), 4), round(pt.Z(), 4)])
                is_rev = kface.Orientation() == TopAbs_REVERSED
                for i in range(1, ktri.NbTriangles() + 1):
                    n1, n2, n3 = ktri.Triangle(i).Get()
                    a, b, c = base + n1 - 1, base + n2 - 1, base + n3 - 1
                    ko_i.append([a, c, b] if is_rev else [a, b, c])
            kexp.Next()
        mesh_obj["keep_out_mesh"] = {"vertices": ko_v, "indices": ko_i}

    return mesh_obj
