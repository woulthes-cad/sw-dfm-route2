"""One indexed approach to the lowest upward planar patch, in millimeters."""
from math import radians, sin, cos, sqrt
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.BRepIntCurveSurface import BRepIntCurveSurface_Inter
from OCP.Geom import Geom_Line
from OCP.GeomAbs import GeomAbs_Plane
from OCP.GeomAdaptor import GeomAdaptor_Curve
from OCP.TopAbs import TopAbs_SOLID
from OCP.gp import gp_Ax2, gp_Dir, gp_Vec
from .corpus import count
from .undercut_detector import analyze_undercuts, surfaces, samples
from .pocket_fillet_detector import analyze_pocket_fillets


def bounds(shape):
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    return box


def planar_screen(shape, faces):
    rays = BRepIntCurveSurface_Inter()
    rays.Load(shape, 1e-7)
    widths, targets = [], []
    for i, (face, surface) in enumerate(surfaces(shape)):
        if surface.GetType() != GeomAbs_Plane:
            continue
        pts = list(samples(face, surface))
        if not pts:
            continue
        p, n = pts[len(pts)//2]
        if n.Z() > .999999:
            targets.append((round(p.Z(), 6), -faces[i]['area_mm2'], i, p))
        elif abs(n.Z()) < 1e-6:
            for q, normal in pts:
                rays.Init(GeomAdaptor_Curve(Geom_Line(q, gp_Dir(normal.Reversed()))))
                while rays.More():
                    if rays.W() > 1e-5:
                        widths.append(rays.W())
                    rays.Next()
    return min(widths, default=None), min(targets)[3] if targets else None


def clear(shape, box, point, axis, rays):
    # Continuous axial withdrawal. Each translating cylinder sweeps a longer
    # cylinder; extend beyond the stock diagonal. Reject any solid overlap.
    direction = gp_Dir(*axis)
    travel = sqrt(box.SquareExtent()) + 50
    for start, radius, length in ((.5, .8, 9.5), (10., 8., 30.)):
        origin = point.Translated(gp_Vec(direction).Multiplied(start))
        swept = BRepPrimAPI_MakeCylinder(gp_Ax2(origin, direction), radius, travel+length).Shape()
        if box.IsOut(bounds(swept)):
            continue
        # A boundary strictly inside the swept volume proves interference.
        frame = gp_Ax2(origin, direction)
        for vec in (frame.XDirection(), frame.YDirection()):
            for fraction in (0., .95, -.95):
                q = origin.Translated(gp_Vec(vec).Multiplied(radius*fraction))
                rays.Init(GeomAdaptor_Curve(Geom_Line(q, direction)))
                while rays.More():
                    if 1e-5 < rays.W() < travel:
                        return False
                    rays.Next()
        op = BRepAlgoAPI_Common(shape, swept)
        if not op.IsDone() or op.Shape().IsNull() or count(op.Shape(), TopAbs_SOLID):
            return False
    return True


def extract(shape, counts):
    visibility = analyze_undercuts(shape)
    arcs = analyze_pocket_fillets(shape)
    width, point = planar_screen(shape, visibility['faces'])
    clearance = {}
    if point is not None:
        box = bounds(shape)
        rays = BRepIntCurveSurface_Inter()
        rays.Load(shape, 1e-7)
        s, c = sin(radians(25)), cos(radians(25))
        for name, axis in [('Z',(0,0,1)), ('-X',(-s,0,c)), ('+X',(s,0,c)),
                           ('-Y',(0,-s,c)), ('+Y',(0,s,c))]:
            clearance[name] = clear(shape, box, point, axis, rays)
            if clearance[name]:
                break
    return dict(**counts, undercut=bool(visibility['undercut_face_count']),
                deep_fillet=bool(arcs['deep_fillet_count']), max_ld=round(arcs['max_ld_ratio'],6),
                thin_wall=width is not None and width <= 1.200001,
                wall_mm=None if width is None else round(width,6),
                probe_mm=None if point is None else [round(x,6) for x in point.Coord()],
                clearance=clearance)
