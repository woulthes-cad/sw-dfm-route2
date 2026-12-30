import hashlib
import json
from pathlib import Path
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer

ROOT = Path(__file__).resolve().parent / "data"
MANIFEST = ROOT / "BENCHMARK_MANIFEST.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj, sort_keys=True, indent=2, allow_nan=False)+'\n').encode()


def count(shape, kind):
    it = TopExp_Explorer(shape, kind)
    n = 0
    while it.More():
        n += 1
        it.Next()
    return n


def load_part(row, root=ROOT):
    path = (root / row['rel_path']).resolve()
    if not path.is_relative_to(root/'corpus') or path.suffix.lower() not in ('.step','.stp'):
        raise ValueError('Invalid corpus path')
    if digest(path.read_bytes()) != row['sha256']:
        raise ValueError('Digest mismatch: '+path.name)
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone or not reader.TransferRoots():
        raise ValueError(path.name)
    shape = reader.OneShape()
    if shape.IsNull() or not BRepCheck_Analyzer(shape).IsValid():
        raise ValueError('Invalid B-Rep: '+path.name)
    counts = dict(solid_count=count(shape, TopAbs_SOLID), face_count=count(shape, TopAbs_FACE))
    if not all(counts.values()) or any(row.get(k,v) != v for k,v in counts.items()):
        raise ValueError('Unexpected topology: '+path.name)
    return shape, counts
