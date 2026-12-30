"""Validate plan structure and find load paths by reverse graph reachability."""
from collections import defaultdict, deque
from math import isfinite, hypot


def _name(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) in (float, int) and -1e308 <= value <= 1e308 and isfinite(value)


def _refs(value):
    if value is None or value == "":
        return []
    return value if isinstance(value, list) else [value]


def axis_vector(axis):
    if isinstance(axis, str) and axis.upper() in ("X", "Y", "Z"):
        return tuple(int(axis.upper() == a) for a in "XYZ")
    if isinstance(axis, (list, tuple)) and len(axis) == 3 and all(map(_number, axis)):
        norm = hypot(*axis)
        if norm > 0 and isfinite(norm):
            return tuple(v / norm for v in axis)
    raise ValueError("Expected an axis name or nonzero vector")


def violation(code, message, part_id=None, interface=None):
    return dict(code=code, part_id=part_id, interface=interface, message=message)


def interface_fields(item, index):
    item = item if isinstance(item, dict) else {}
    return dict(id=item.get("id", f"interface_{index}"), a=item.get("a"),
                b=item.get("b"), type=item.get("type"))


def lint_plan(plan: dict) -> dict:
    errors = []
    plan = plan if isinstance(plan, dict) else {}
    parts, interfaces = plan.get("parts"), plan.get("interfaces")
    if not isinstance(parts, list) or not parts:
        errors.append(violation("INVALID_PARTS", "Provide a nonempty parts array"))
        parts = []
    if not isinstance(interfaces, list):
        errors.append(violation("INVALID_INTERFACES", "Provide an interfaces array"))
        interfaces = []

    known, indices = {}, set()
    for part in parts:
        if not isinstance(part, dict) or not _name(part.get("id")):
            errors.append(violation("INVALID_PART", "Part requires a string id"))
            continue
        pid = part["id"]
        if pid in known:
            errors.append(violation("DUPLICATE_PART", "Duplicate part id", pid))
            continue
        known[pid] = part
        if type(part.get("fixed")) is not bool:
            errors.append(violation("INVALID_FIXED", "fixed must be boolean", pid))
        index = part.get("solid_index")
        if type(index) is not int or index < 0 or index in indices:
            errors.append(violation("INVALID_SOLID_INDEX", "Expected unique zero-based index", pid))
        else:
            indices.add(index)

    children, grounded, loaded = defaultdict(list), set(), []
    for pid, part in known.items():
        if part.get("fixed") is True:
            grounded.add(pid)
            continue
        supports = _refs(part.get("held_by"))
        if not supports:
            errors.append(violation("FLOATING_PART", "No load support declared", pid))
        else:
            loaded.append(pid)
        for parent in supports:
            if not _name(parent) or parent not in known:
                errors.append(violation("INVALID_SUPPORT", "Unknown support", pid))
            else:
                children[parent].append(pid)
        for field in ("driven_by", "dofs"):
            if not isinstance(part.get(field), list):
                errors.append(violation("INVALID_" + field.upper(), field + " must be a list", pid))
        stops = part.get("axial_retention")
        for side in ("plus", "minus"):
            refs = _refs(stops.get(side)) if isinstance(stops, dict) else []
            if not refs:
                errors.append(violation("MISSING_AXIAL_RETENTION", "Missing " + side, pid))
            for ref in refs:
                if not _name(ref) or ref not in known or ref == pid:
                    errors.append(violation("INVALID_RETENTION", "Invalid stop on " + side, pid))
                elif str(known[ref].get("role")).strip().lower() == "spacer":
                    errors.append(violation("SPACER_AS_FINAL_RETENTION", "Spacer on " + side, pid))

    queue = deque(sorted(grounded))
    while queue:
        for child in children[queue.popleft()]:
            if child not in grounded:
                grounded.add(child)
                queue.append(child)
    for pid in loaded:
        if pid not in grounded:
            errors.append(violation("UNGROUNDED_LOAD_PATH", "No path to a fixed part", pid))

    names, adjacent = set(), set()
    for i, item in enumerate(interfaces):
        fields = interface_fields(item, i)
        label, a, b, kind = fields["id"], fields["a"], fields["b"], fields["type"]
        if not _name(label) or label in names:
            errors.append(violation("INVALID_INTERFACE_ID", "Expected unique interface id"))
            label = f"interface_{i}"
        names.add(label)

        def reject(code, message):
            errors.append(violation(code, message, interface=label))

        if not (_name(a) and _name(b) and a in known and b in known and a != b):
            reject("INVALID_ENDPOINTS", "Expected two distinct known parts")
        else:
            adjacent.add(frozenset((a, b)))
        if kind not in ("MATE", "RUB", "CLEAR", "ENGAGE"):
            reject("INVALID_INTERFACE_TYPE", "Unknown interface type")
            continue
        if kind == "MATE":
            gap = item.get("max_gap_mm", 0.05)
            if not _number(gap) or gap < 0:
                reject("INVALID_MAX_GAP", "max_gap_mm must be nonnegative")
        elif kind == "RUB":
            gap = item.get("gap_mm")
            if not _name(item.get("bearing_surface")) and not (_number(gap) and gap > 0):
                reject("INVALID_RUB", "Declare bearing_surface or positive gap_mm")
        else:
            key = "min_gap_mm" if kind == "CLEAR" else "min_engagement_mm"
            if not _number(item.get(key)) or item[key] <= 0:
                reject("INVALID_" + kind, key + " must be positive")
            if kind == "ENGAGE":
                try:
                    axis_vector(item.get("axis", "Z"))
                except ValueError:
                    reject("INVALID_AXIS", "Invalid engagement axis")

    pairs = plan.get("adjacent_pairs", [])
    if not isinstance(pairs, list):
        errors.append(violation("INVALID_ADJACENCY", "Expected a list of pairs"))
    else:
        for pair in pairs:
            if not (isinstance(pair, list) and len(pair) == 2 and all(map(_name, pair))
                    and frozenset(pair) in adjacent):
                errors.append(violation("MISSING_INTERFACE", "Adjacent pair lacks an interface"))
    return dict(passed=not errors, violations=errors,
                summary=dict(part_count=len(parts), grounded_count=len(grounded),
                             interface_count=len(interfaces), violation_count=len(errors)))
