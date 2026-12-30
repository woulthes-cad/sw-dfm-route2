"""Sampled ball-end approach. Projected triangle boxes conservatively bound
the mesh for axial retraction. No claim of continuous BRep collision proof.
"""
import math
import numpy as np


def directions(tilt):
    yield from np.eye(3)
    yield from -np.eye(3)
    if tilt:
        a = math.radians(min(45, tilt))
        for sign in (1, -1):
            for i in range(4):
                yield np.array([math.sin(a)*math.cos(i*math.pi/2),
                                math.sin(a)*math.sin(i*math.pi/2), sign*math.cos(a)])


def project(tri, axis, guards):
    if not tri.size or not np.isfinite(tri).all():
        raise ValueError("invalid sweep mesh")
    x = np.cross(axis, np.eye(3)[np.argmin(abs(axis))])
    x /= np.linalg.norm(x)
    basis = np.column_stack((x, np.cross(axis, x), axis))
    coords = tri @ basis
    low, high = coords.min(axis=1), coords.max(axis=1)
    if guards.size:
        boxes = guards @ basis
        low = np.vstack((low, boxes.min(axis=1)))
        high = np.vstack((high, boxes.max(axis=1)))
    return basis, low, high


def clear(view, point, normal, tool, steps):
    basis, low, high = view
    r = tool["flute_radius_mm"]
    x, y, z = (point + r*normal) @ basis
    # Sweep every section to free space. A triangle entirely below its
    # leading plane cannot intersect it, even during withdrawal.
    ahead = high[:, 2] > z + 1e-6
    if not ahead.any():
        return True
    dx = np.maximum(np.maximum(low[:, 0]-x, x-high[:, 0]), 0)
    dy = np.maximum(np.maximum(low[:, 1]-y, y-high[:, 1]), 0)
    radial2 = dx*dx + dy*dy
    if np.any(ahead & (radial2 < r*r)):
        return False
    depth = high[:, 2]-z+r
    if np.any((depth > tool["flute_length_mm"]) & (radial2 < tool["shank_radius_mm"]**2)):
        return False
    for offset, radius in steps[:-1]:
        if np.any((depth > tool["total_length_mm"]+offset) & (radial2 < radius**2)):
            return False
    return True
