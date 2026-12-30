"""Metric coarse cutting taps. Screening assumptions, not a tool guarantee."""
from decimal import Decimal, ROUND_CEILING
from math import radians, tan

# Pitch and pilot drill in mm. Cutting taps only.
THREADS = {
    "M3": (.5, 2.5), "M3.5": (.6, 2.9), "M4": (.7, 3.3),
    "M4.5": (.75, 3.7), "M5": (.8, 4.2), "M6": (1, 5),
    "M7": (1, 6), "M8": (1.25, 6.8), "M9": (1.25, 7.8),
    "M10": (1.5, 8.5), "M11": (1.5, 9.5), "M12": (1.75, 10.2),
    "M14": (2, 12), "M16": (2, 14), "M18": (2.5, 15.5), "M20": (2.5, 17.5)
}
# Design allowances in pitches: lead, then chip space and reversal.
TAPS = {"blind_spiral": (3, 2), "through_spiral_point": (5, 3)}


def number(x):
    if type(x) not in (int, float):
        raise ValueError("需要有限数值")
    d = Decimal(str(x))
    if not d.is_finite() or abs(d) > 1000000 or d.as_tuple().exponent < -9:
        raise ValueError("数值越界或超过九位小数")
    return d


def check_blind_tap_clearance(thread, hole_depth_mm, thread_depth_mm,
                              tap_type="blind_spiral", include_drill_tip=True,
                              point_angle_deg=118, lead_pitches=None, reserve_pitches=None):
    """With tip enabled, hole depth extends to the apex. Otherwise use cylinder depth."""
    if not isinstance(thread, str) or thread not in THREADS or tap_type not in TAPS:
        raise ValueError("不支持的粗牙规格或丝锥")
    if type(include_drill_tip) is not bool or point_angle_deg not in (118, 140):
        raise ValueError("钻尖开关须为布尔值，角度限 118 或 140")
    depth, full = map(number, (hole_depth_mm, thread_depth_mm))
    pitch, drill = map(number, THREADS[thread])
    lead, reserve = TAPS[tap_type]
    lead = number(lead if lead_pitches is None else lead_pitches)
    reserve = number(reserve if reserve_pitches is None else reserve_pitches)
    if min(depth, full, lead, reserve) <= 0 or max(lead, reserve) > 100:
        raise ValueError("深度与余量须为正，余量最大 100P")
    tip = Decimal(0)
    if include_drill_tip:
        tip = (drill / Decimal(str(2*tan(radians(point_angle_deg/2))))).quantize(
            Decimal("0.000001"), rounding=ROUND_CEILING)
    allowance = pitch * (lead + reserve)
    minimum = full + allowance + tip
    margin = depth - minimum
    advice = []
    if margin < 0:
        status = "FAIL"
        advice.append("余量不足，有触底或断丝锥风险。复核底壁后加深底孔，或经设计确认缩短有效牙深。")
    elif margin < pitch:
        status = "WARN"
        advice.append("额外余量不足一个螺距，核对深度公差和主轴反转超程。")
    else:
        status = "PASS"
        advice.append("满足当前轴向余量模型，须按实际刀具复核。")
    if tap_type == "through_spiral_point":
        status = "FAIL" if margin < 0 else "WARN"
        advice.append("通孔丝锥向孔底推屑，优先改用盲孔螺旋槽丝锥。")
    return dict(status=status, thread=thread, tap_type=tap_type,
                depth_reference="APEX" if include_drill_tip else "FULL_DIAMETER",
                pitch_mm=float(pitch), drill_diameter_mm=float(drill), tip_mm=float(tip),
                usable_depth_mm=float(max(0, depth-tip)), lead_mm=float(pitch*lead),
                reserve_mm=float(pitch*reserve), minimum_allowance_mm=float(allowance),
                minimum_safe_depth_mm=float(minimum), margin_mm=float(margin),
                required_increase_mm=float(max(0, -margin)), advice=advice)
