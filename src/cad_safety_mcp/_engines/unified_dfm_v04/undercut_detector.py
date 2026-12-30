"""Directional visibility screen. Area refers to whole flagged faces."""
from math import hypot, isfinite
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepClass3d import BRepClass3d_SolidExplorer
from OCP.BRepGProp import BRepGProp
from OCP.BRepIntCurveSurface import BRepIntCurveSurface_Inter
from OCP.GProp import GProp_GProps
from OCP.Geom import Geom_Line
from OCP.GeomAdaptor import GeomAdaptor_Curve
from OCP.TopAbs import TopAbs_FACE, TopAbs_IN, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Dir, gp_Pnt, gp_Pnt2d, gp_Vec


def surfaces(shape):
    it = TopExp_Explorer(shape, TopAbs_FACE)
    while it.More():
        face = TopoDS.Face_s(it.Current())
        yield face, BRepAdaptor_Surface(face)
        it.Next()


def point_normal(face, surf, u, v):
    p, a, b = gp_Pnt(), gp_Vec(), gp_Vec()
    surf.D1(u, v, p, a, b)
    n = a.Crossed(b)
    if n.Magnitude() < 1e-12:
        return p, None
    if face.Orientation() == TopAbs_REVERSED:
        n.Reverse()
    return p, n.Normalized()


def samples(face, surf):
    u0, v0 = surf.FirstUParameter(), surf.FirstVParameter()
    du, dv = surf.LastUParameter()-u0, surf.LastVParameter()-v0
    count = 0
    for size in (3, 8, 21):
        for i in range(size):
            for j in range(size):
                u, v = u0 + du*(i+.5)/size, v0 + dv*(j+.5)/size
                if BRepClass_FaceClassifier(face, gp_Pnt2d(u,v), 1e-7).State() != TopAbs_IN:
                    continue
                p, n = point_normal(face, surf, u, v)
                if n is not None:
                    yield p, n
                    count += 1
                    if count >= 9:
                        return
        if count >= 3:
            return
    # Narrow trimmed patches can fall between every grid line.
    for seed in (.2, .5, .8):
        p, a, b = gp_Pnt(), gp_Vec(), gp_Vec()
        if BRepClass3d_SolidExplorer.FindAPointInTheFace_s(face, p, 0., 0., seed, a, b):
            n = a.Crossed(b)
            if n.Magnitude() > 1e-12:
                if face.Orientation() == TopAbs_REVERSED:
                    n.Reverse()
                yield p, n.Normalized()


def analyze_undercuts(shape, tool_axis=(0.0, 0.0, 1.0)):
    length = hypot(*tool_axis)
    if len(tool_axis) != 3 or not isfinite(length) or length < 1e-12:
        raise ValueError("Expected a finite nonzero 3D axis")
    axis = gp_Dir(*tool_axis)
    direction = gp_Vec(axis)
    rays = BRepIntCurveSurface_Inter()
    rays.Load(shape, 1e-7)
    faces = []
    for idx, (face, surf) in enumerate(surfaces(shape)):
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, props)
        dots = []
        blocked = overhang = shadow = 0
        for p, normal in samples(face, surf):
            dot = normal.Dot(direction)
            dots.append(dot)
            if abs(dot) <= 1e-6:
                continue
            rays.Init(GeomAdaptor_Curve(Geom_Line(p, axis)))
            above = below = False
            while rays.More():
                t = rays.W()
                above |= t > 1e-3
                below |= t < -1e-3
                rays.Next()
            blocked += above
            # A back-facing sample shoots through its own material.
            # Require another boundary below the air gap to exclude the base.
            overhang += above and below and dot < 0
            shadow += above and dot > 0
        reason = ('OVERHANG' if overhang else 'SHADOWED' if shadow else
                  'UNSAMPLED' if not dots else 'VERTICAL' if max(map(abs,dots)) <= 1e-6
                  else 'EXTERIOR_BOTTOM' if max(dots) < 0 else 'VISIBLE')
        faces.append(dict(face_index=idx, surface_type=surf.GetType().name.removeprefix('GeomAbs_'),
                          area_mm2=abs(props.Mass()), normal_dot=sum(dots)/max(len(dots),1),
                          occluded_ray_ratio=blocked/max(len(dots),1),
                          is_undercut=bool(overhang or shadow), reason=reason))
    flagged = [f for f in faces if f['is_undercut']]
    area = sum(f['area_mm2'] for f in flagged)
    total = sum(f['area_mm2'] for f in faces)
    rec = ('NONE' if not flagged else
           '5AXIS_OR_EDM' if any(f['surface_type'] != 'Plane' for f in flagged) else
           'T_SLOT_CUTTER' if any(f['reason']=='OVERHANG' for f in flagged) else 'FLIP_SETUP')
    return dict(tool_axis=list(axis.Coord()), total_faces=len(faces), total_area_mm2=total,
                undercut_face_count=len(flagged), undercut_face_indices=[f['face_index'] for f in flagged],
                undercut_area_mm2=area, undercut_area_ratio=area/total if total else 0.,
                recommendation=rec, faces=faces)
