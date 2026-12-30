"""STEP dimensions in mm. Engagement is an axial extent screen, not tooth contact."""
from io import BytesIO
from math import isfinite
from pathlib import Path

from OCP.Bnd import Bnd_Box
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf

from .plan_linter import axis_vector, interface_fields, lint_plan, violation

DIST_TOL = 1e-3
VOL_TOL = 1e-3


def _solids(step_path):
    reader = STEPControl_Reader()
    data = BytesIO(Path(step_path).read_bytes())
    if reader.ReadStream("assembly.step", data) != IFSelect_RetDone or not reader.TransferRoots():
        raise ValueError("STEP transfer failed")
    explorer = TopExp_Explorer(reader.OneShape(), TopAbs_SOLID)
    solids = []
    while explorer.More():
        solid = explorer.Current()
        if not BRepCheck_Analyzer(solid).IsValid():
            raise ValueError("Invalid solid")
        solids.append(solid)
        explorer.Next()
    if not solids:
        raise ValueError("No solids")
    return solids


def _measure(first, second):
    distance = BRepExtrema_DistShapeShape(first, second)
    if not distance.IsDone() or not distance.NbSolution():
        raise ValueError("Distance unavailable")
    common = BRepAlgoAPI_Common(first, second)
    if not common.IsDone() or common.Shape().IsNull():
        raise ValueError("Boolean failed")
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(common.Shape(), props)
    gap, volume = distance.Value(), abs(props.Mass())
    if not isfinite(gap) or not isfinite(volume) or gap < 0:
        raise ValueError("Invalid measurement")
    return gap, volume


def _engagement(first, second, axis):
    # Transform actual geometry before computing tight bounds in the axial frame.
    trsf = gp_Trsf()
    trsf.SetTransformation(gp_Ax3(gp_Pnt(), gp_Dir(*axis_vector(axis))))

    def bounds(shape):
        box = Bnd_Box()
        local = BRepBuilderAPI_Transform(shape, trsf, False).Shape()
        BRepBndLib.AddOptimal_s(local, box, False, False)
        return box.Get()

    a, b = bounds(first), bounds(second)
    overlaps = [min(a[k+3], b[k+3]) - max(a[k], b[k]) for k in range(3)]
    if not all(map(isfinite, overlaps)):
        raise ValueError("Invalid extent")
    return max(0.0, overlaps[2]) if min(overlaps[:2]) >= 0 else 0.0


def _check(item, row):
    kind = row["type"]
    gap, volume = row["min_dist_mm"], row["interference_vol_mm3"]
    if kind != "ENGAGE" and volume > VOL_TOL:
        yield kind + "_INTERFERENCE", "Common volume exceeds tolerance"
    if kind == "CLEAR":
        if gap <= DIST_TOL:
            yield "CLEAR_ZERO_GAP", "Clearance at or below contact tolerance"
        elif gap < item["min_gap_mm"] - DIST_TOL:
            yield "CLEAR_GAP_TOO_SMALL", "Insufficient clearance"
    elif kind == "MATE" and gap > item.get("max_gap_mm", 0.05):
        yield "MATE_GAP_TOO_LARGE", "Mating surfaces too far apart"
    elif kind == "ENGAGE" and row["engagement_depth_mm"] < item["min_engagement_mm"] - DIST_TOL:
        yield "ENGAGEMENT_TOO_SHORT", "Insufficient axial overlap"


def probe_assembly_interfaces(step_path, plan: dict) -> dict:
    rows, solids = [], []
    # Keep mechanical declaration errors in the lint report only.
    errors = [e for e in lint_plan(plan)["violations"]
              if e["interface"] is not None or e["code"] in {
                  "INVALID_PARTS", "INVALID_PART", "DUPLICATE_PART", "INVALID_SOLID_INDEX",
                  "INVALID_INTERFACES", "INVALID_INTERFACE_ID", "MISSING_INTERFACE"}]

    def result():
        return dict(passed=not errors, violations=errors, solid_count=len(solids),
                    interfaces=rows, summary=dict(solid_count=len(solids),
                    interface_count=len(rows), violation_count=len(errors)))

    try:
        solids = _solids(step_path)
    except Exception:
        errors.append(violation("STEP_READ_FAILED", "Cannot transfer valid STEP solids"))
        return result()
    if errors:
        return result()
    mapping = {part["id"]: part["solid_index"] for part in plan["parts"]}
    if set(mapping.values()) != set(range(len(solids))):
        errors.append(violation("SOLID_MAPPING", "Map each STEP solid exactly once"))
        return result()
    for i, item in enumerate(plan["interfaces"]):
        row = interface_fields(item, i)
        row.update(min_dist_mm=None, interference_vol_mm3=None, engagement_depth_mm=None)
        rows.append(row)
        start = len(errors)
        try:
            first, second = (solids[mapping[row[key]]] for key in ("a", "b"))
            row["min_dist_mm"], row["interference_vol_mm3"] = _measure(first, second)
            if row["type"] == "ENGAGE":
                row["engagement_depth_mm"] = _engagement(first, second, item.get("axis", "Z"))
            for code, message in _check(item, row):
                errors.append(violation(code, message, interface=row["id"]))
        except Exception:
            errors.append(violation("MEASUREMENT_FAILED", "OCCT probe failed", interface=row["id"]))
        row["passed"] = len(errors) == start
    return result()
