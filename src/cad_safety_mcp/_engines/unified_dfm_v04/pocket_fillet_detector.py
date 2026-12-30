"""Screen concave cylindrical arcs using their trimmed axial span."""
from math import degrees
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer
from OCP.gp import gp_Lin, gp_Vec
from .undercut_detector import surfaces, point_normal


def analyze_pocket_fillets(shape, ld_limit=4.0, small_radius_mm=1.5, deep_depth_mm=6.0):
    arcs = {}
    edges = {}
    neighbors = {}
    for i, (face, s) in enumerate(surfaces(shape)):
        if s.GetType() != GeomAbs_Cylinder:
            continue
        cyl = s.Cylinder()
        u, v = s.FirstUParameter(), s.FirstVParameter()
        p, n = point_normal(face, s, u, v)
        if n is None or n.Dot(gp_Vec(p, cyl.Location())) <= 0:
            continue
        arcs[i] = (cyl, degrees(s.LastUParameter()-u), s.LastVParameter()-v)
        neighbors[i] = set()
        # STEP commonly splits a bore into two semicylinders. Join only
        # coaxial patches sharing a longitudinal edge (not stacked bands).
        it = TopExp_Explorer(face, TopAbs_EDGE)
        while it.More():
            edge = it.Current()
            for j in edges.setdefault(edge, []):
                other = arcs[j][0]
                if (i != j and abs(cyl.Radius()-other.Radius()) < 1e-6
                        and cyl.Axis().IsParallel(other.Axis(), 1e-7)
                        and gp_Lin(cyl.Axis()).Distance(other.Location()) < 1e-6):
                    from OCP.BRepAdaptor import BRepAdaptor_Curve
                    from OCP.TopoDS import TopoDS
                    curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
                    delta = gp_Vec(curve.Value(curve.FirstParameter()), curve.Value(curve.LastParameter()))
                    if abs(delta.Dot(gp_Vec(cyl.Axis().Direction()))) > 1e-6:
                        neighbors[i].add(j)
                        neighbors[j].add(i)
            edges[edge].append(i)
            it.Next()

    excluded = set()
    seen = set()
    for i in arcs:
        if i in seen:
            continue
        group, todo = set(), [i]
        while todo:
            j = todo.pop()
            group.add(j)
            todo.extend(neighbors[j]-group)
        seen.update(group)
        if sum(arcs[j][1] for j in group) >= 270-1e-7:
            excluded.update(group)

    fillets = []
    for i, (cyl, angle, depth) in arcs.items():
        if i in excluded:
            continue
        radius = cyl.Radius()
        ld = depth/(2*radius)
        violation = ld > ld_limit
        edm = radius < small_radius_mm and depth >= deep_depth_mm
        fillets.append(dict(face_index=i, radius_mm=radius, depth_mm=depth, arc_angle_deg=angle,
                            ld_ratio=ld, is_ld_violation=violation, is_edm_risk=edm,
                            is_deep_fillet=violation or edm,
                            recommendation='EDM' if edm else 'INCREASE_RADIUS' if violation else 'NONE'))
    deep = [f['face_index'] for f in fillets if f['is_deep_fillet']]
    return dict(concave_cyl_face_count=len(fillets), deep_fillet_count=len(deep),
                deep_fillet_face_indices=deep, max_ld_ratio=max((f['ld_ratio'] for f in fillets), default=0.),
                min_radius_mm=min((f['radius_mm'] for f in fillets), default=0.),
                edm_risk_count=sum(f['is_edm_risk'] for f in fillets), fillets=fillets)
