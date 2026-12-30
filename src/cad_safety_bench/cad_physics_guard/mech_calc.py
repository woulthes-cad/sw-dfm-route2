"""Static elastic screening of rectangular beams and solid circular shafts.
Loads are positive magnitudes. No stress concentrations or dynamic factors.
"""
from math import hypot, isfinite, pi, sqrt


def _positive(*values):
    for value in values:
        if type(value) not in (int, float) or value <= 0 or not isfinite(value):
            raise ValueError("Expected a finite positive number")


def _beam(force, length, width, height, modulus, strength, simply_supported):
    _positive(force, length, width, height, modulus, strength)
    inertia = width * height**3 / 12
    moment = force * length / (4 if simply_supported else 1)
    stress = moment * height / (2 * inertia)
    deflection = force * length**3 / ((48 if simply_supported else 3) * modulus * inertia)
    return dict(stress_mpa=stress, deflection_mm=deflection, safety_factor=strength / stress)


def cantilever_beam(force_n, length_mm, width_mm, height_mm, E_mpa, yield_mpa):
    """Free-end point load, maximum stress at root and deflection at tip."""
    return _beam(force_n, length_mm, width_mm, height_mm, E_mpa, yield_mpa, False)


def simply_supported_beam(force_n, length_mm, width_mm, height_mm, E_mpa, yield_mpa):
    """Single midspan point load, maximum stress and deflection at midspan."""
    return _beam(force_n, length_mm, width_mm, height_mm, E_mpa, yield_mpa, True)


def shaft_von_mises(bending_moment_nmm, torque_nmm, diameter_mm, yield_mpa):
    _positive(bending_moment_nmm, torque_nmm, diameter_mm, yield_mpa)
    denominator = pi * diameter_mm**3
    bending = 32 * bending_moment_nmm / denominator
    shear = 16 * torque_nmm / denominator
    equivalent = hypot(bending, sqrt(3) * shear)
    return dict(bending_stress_mpa=bending, shear_stress_mpa=shear,
                von_mises_mpa=equivalent, safety_factor=yield_mpa / equivalent)


def expected_volume_and_mass(shape_type, params_mm, density_g_per_cm3):
    """Box length/width/height or cylinder radius/height (inner/outer for tube)."""
    _positive(density_g_per_cm3)
    if not isinstance(params_mm, dict):
        raise ValueError("Expected a dimensions object")

    def dim(key):
        value = params_mm.get(key + "_mm", params_mm.get(key))
        _positive(value)
        return value

    height = dim("height")
    if shape_type == "box":
        area = dim("width") * dim("length")
    elif shape_type == "cylinder":
        area = pi * dim("radius")**2
    elif shape_type == "hollow_cylinder":
        outer, inner = dim("outer_radius"), dim("inner_radius")
        if outer <= inner:
            raise ValueError("Outer radius must exceed inner radius")
        area = pi * (outer - inner) * (outer + inner)
    else:
        raise ValueError("Unsupported shape")
    volume = area * height
    return dict(volume_mm3=volume, mass_g=volume / 1000 * density_g_per_cm3)
