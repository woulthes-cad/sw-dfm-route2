import json
import math
from pathlib import Path


LIBRARIES = ("bt30_compact", "bt40_standard", "hsk63a_slim")


def load_library(path):
    if str(path) in LIBRARIES:
        path = Path(__file__).with_name("tool_libraries") / (str(path) + ".json")
    lib = json.loads(Path(path).read_bytes())
    holders = {h["holder_id"]: h["steps"] for h in lib["holders"]}
    if not lib["tools"] or len(holders) != len(lib["holders"]):
        raise ValueError("empty tools or duplicate holder")
    if not (0 <= lib["max_tilt_deg"] <= 90 and lib["min_wall_thickness_mm"] > 0):
        raise ValueError("invalid limits")
    for steps in holders.values():
        previous = -1
        if len(steps) < 2 or steps[0][0] != 0:
            raise ValueError("invalid profile")
        for z, radius in steps:
            if not (previous < z < math.inf and 0 < radius < math.inf):
                raise ValueError("invalid holder step")
            previous = z
    ids = set()
    for t in lib["tools"]:
        if t["holder_id"] not in holders or t["tool_id"] in ids:
            raise ValueError("invalid tool id or reference")
        ids.add(t["tool_id"])
        if not (0 < t["flute_length_mm"] <= t["total_length_mm"] < math.inf
                and all(0 < t[k] < math.inf for k in
                        ("stiffness_weight", "flute_radius_mm", "shank_radius_mm"))):
            raise ValueError("invalid tool")
    return lib
