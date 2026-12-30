"""Per-solid OCCT properties and deterministic trimmed-face mesh probes, in mm."""
from io import BytesIO
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Plane
import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS


def children(shape, kind):
    if shape is None or shape.IsNull():
        raise ValueError("null topology")
    it = TopExp_Explorer(shape, kind)
    while it.More():
        sub = it.Current()
        if sub is not None and not sub.IsNull():
            yield sub
        it.Next()


def face_mesh(face):
    if face.IsNull() or BRep_Tool.Surface_s(face) is None:
        return None
    loc = TopLoc_Location()
    mesh = BRep_Tool.Triangulation_s(face, loc)
    if mesh is None or not mesh.NbTriangles():
        return None
    transform = loc.Transformation()
    nodes = np.array([mesh.Node(i).Transformed(transform).Coord()
                      for i in range(1, mesh.NbNodes()+1)])
    idx = np.array([mesh.Triangle(i).Get() for i in range(1, mesh.NbTriangles()+1)])
    tri = nodes[idx-1]
    if face.Orientation() == TopAbs_REVERSED:
        tri = tri[:, [0, 2, 1]]
    cross = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
    size = np.linalg.norm(cross, axis=1)
    ok = np.isfinite(size) & (size > 1e-10)
    if not ok.any():
        return None
    i = np.argmax(np.where(ok, size, 0))
    return tri[ok], (tri[i].mean(axis=0), cross[i]/size[i])


def measure(data):
    reader = STEPControl_Reader()
    if reader.ReadStream("part.step", BytesIO(data)) != IFSelect_RetDone or not reader.TransferRoots():
        raise ValueError("STEP transfer failed")
    shape = reader.OneShape()
    solids = list(children(shape, TopAbs_SOLID))
    if not solids:
        raise ValueError("expected a solid part")
    props = GProp_GProps()
    volume = 0.
    for solid in solids:
        BRepGProp.VolumeProperties_s(solid, props)
        if not np.isfinite(props.Mass()) or not props.Mass():
            raise ValueError("invalid volume")
        volume += abs(props.Mass())
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    bounds = np.array(box.Get())
    dims = (bounds[3:] - bounds[:3]).tolist()
    if not BRepMesh_IncrementalMesh(shape, 0.08, False, 0.32, False).IsDone():
        raise ValueError("mesh failed")
    meshes, probes, planes = {}, [], []
    for i, sub in enumerate(children(shape, TopAbs_FACE)):
        face = TopoDS.Face_s(sub)
        result = face_mesh(face)
        if result is None:
            raise ValueError(f"cannot screen unmeshed face {i}")
        meshes[i], sample = result
        probes.append(sample)
        if BRepAdaptor_Surface(face).GetType() == GeomAbs_Plane:
            BRepGProp.SurfaceProperties_s(face, props)
            if props.Mass() >= 50:
                center = np.array(props.CentreOfMass().Coord())
                normal = sample[1]
                planes.append(dict(face_index=i, normal=normal.tolist(), area_mm2=props.Mass(),
                                   centroid_mm=center.tolist(), projection_mm=float(center @ normal)))
    return shape, dims, volume, len(solids), meshes, probes, planes
