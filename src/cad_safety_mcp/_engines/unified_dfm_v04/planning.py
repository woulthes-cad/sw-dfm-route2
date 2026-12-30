"""Offline screening only. A vise candidate does not certify fixture or tool clearance."""
from itertools import combinations
import numpy as np
from . import accessibility_solver as solver

VISE = "VISE_CLAMP_OK"
FIXTURE = "SOFT_JAW_OR_FIXTURE_REQUIRED"


def projections_overlap(first, second, axis):
    """Strict separating-axis test on projected trimmed triangles, excluding edge touches."""
    u = np.cross(axis, np.eye(3)[np.argmin(abs(axis))])
    u /= np.linalg.norm(u)
    basis = np.column_stack((u, np.cross(axis, u)))
    a, b = first @ basis, second @ basis
    low, high = b.min(1), b.max(1)
    for t in a:
        candidates = ((high > t.min(0)) & (low < t.max(0))).all(1)
        for q in b[candidates]:
            edges = np.vstack([x - np.roll(x, 1, axis=0) for x in (t, q)])
            normals = np.array([-edges[:, 1], edges[:, 0]])
            x, y = t @ normals, q @ normals
            width = np.minimum(x.max(0), y.max(0)) - np.maximum(x.min(0), y.min(0))
            if (width > 1e-8 * np.linalg.norm(normals, axis=0)).all():
                return True
    return False


def best_clamp(planes, meshes, triangles):
    # Flat jaws must contact supporting planes on the same solid.
    outer = []
    points = triangles.reshape(-1, 3)
    for face in planes:
        if face["face_index"] in meshes and (points @ face["normal"]).max() <= face["projection_mm"] + 1e-5:
            outer.append(face)
    pairs = []
    for a, b in combinations(outer, 2):
        n = np.array(a["normal"])
        if abs(n @ b["normal"] + 1) > 1e-3:
            continue
        span = round(float(a["projection_mm"] - n @ b["centroid_mm"]), 9)
        if 5 <= span <= 300:
            pairs.append((min(a["area_mm2"], b["area_mm2"]), span, a, b))
    for area, span, a, b in sorted(pairs, key=lambda x: (-x[0], x[1])):
        ids = [a["face_index"], b["face_index"]]
        if projections_overlap(meshes[ids[0]], meshes[ids[1]], np.array(a["normal"])):
            return dict(face_indices=ids, span_mm=span, min_face_area_mm2=area,
                        clamp_axis=a["normal"], projected_overlap=True)
    return None


def minimum_cover(columns):
    """Bitsets, minimum cardinality then fewest tilted axes then library order."""
    masks = {j: sum(1 << i for i in col) for j, col in columns.items() if col}
    target = 0
    for mask in masks.values():
        target |= mask
    for size in range(len(masks) + 1):
        matches = []
        for choice in combinations(masks, size):
            mask = 0
            for j in choice:
                mask |= masks[j]
            if mask == target:
                matches.append(choice)
        if matches:
            return min(matches, key=lambda c: sum(j >= 6 for j in c))


def plan(meshes, probes, planes, library, solid_count):
    """Use the same contact matrix to measure both modes and assign operations."""
    triangles = np.concatenate(list(meshes.values()))
    pair = best_clamp(planes, meshes, triangles) if solid_count == 1 else None
    axes = list(solver.directions(library["max_tilt_deg"]))
    holders = {h["holder_id"]: h["steps"] for h in library["holders"]}
    tools = sorted(library["tools"], key=lambda t: -t["stiffness_weight"])
    columns = {}
    for j, axis in enumerate(axes):
        view = solver.project(triangles, axis, np.empty(0))
        columns[j] = {}
        for i, (point, normal) in enumerate(probes):
            if normal @ axis < 0.5:
                continue
            for tool in tools:
                if solver.clear(view, point, normal, tool, holders[tool["holder_id"]]):
                    columns[j][i] = tool["tool_id"]
                    break

    access = {}
    for mode, limit in (("3axis", 6), ("3plus2", len(axes))):
        reached = set().union(*(columns[j] for j in range(limit)))
        access[mode] = dict(coverage_ratio=len(reached)/len(probes),
                            reachable_face_indices=sorted(reached),
                            unreachable_face_indices=sorted(meshes.keys() - reached))
    pending = set(minimum_cover(columns))
    assigned, operations = set(), []
    while pending:
        j = min(pending, key=lambda k: (k >= 6, -len(columns[k].keys() - assigned), k))
        pending.remove(j)
        ids = sorted(columns[j].keys() - assigned)
        assigned.update(ids)
        vise = pair and abs(axes[j] @ pair["clamp_axis"]) < 1e-3
        operations.append(dict(op_code=f"OP{10*(len(operations)+1)}", setup_axis=axes[j].tolist(),
                               is_tilted=j >= 6, clamping_method="VISE" if vise else "SOFT_JAW_OR_FIXTURE",
                               face_indices=ids, tool_ids=sorted({columns[j][i] for i in ids})))
    return access, pair, operations
