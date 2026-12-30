"""Independent worst-case diameter and film thickness intervals."""
from decimal import Decimal

# One-sided total film in micrometres, inward fraction. Configurable estimates.
PROCESSES = {
    "anodize": (5, 15, .67), "hard_anodize": (25, 50, .5),
    "electroless_nickel": (10, 25, 0), "zinc": (5, 12, 0),
    "hard_chrome": (10, 30, 0)
}


def number(x):
    if type(x) not in (int, float):
        raise ValueError("需要有限数值")
    d = Decimal(str(x))
    if not d.is_finite() or abs(d)>1000000 or d.as_tuple().exponent < -9:
        raise ValueError("数值越界或超过九位小数")
    return d


def limits(lo, hi):
    return [float(lo), float(hi)]


def check_coating_tolerance_shift(feature, nominal_mm, lower_dev_mm, upper_dev_mm, process,
                                  film_min_um=None, film_max_um=None, penetration_ratio=None,
                                  pre_lower_dev_mm=None, pre_upper_dev_mm=None):
    """Deviations reference the same nominal diameter before and after treatment."""
    if feature not in ("bore", "shaft") or process not in PROCESSES:
        raise ValueError("未知特征或工艺")
    n, low, high = map(number, (nominal_mm, lower_dev_mm, upper_dev_mm))
    if (film_min_um is None) != (film_max_um is None) or (
            (pre_lower_dev_mm is None) != (pre_upper_dev_mm is None)):
        raise ValueError("上下界须成对提供")
    a, b, r = PROCESSES[process]
    if film_min_um is not None:
        a, b = film_min_um, film_max_um
    a, b, r = map(number, (a, b, r if penetration_ratio is None else penetration_ratio))
    if not (0 <= a <= b and 0 <= r <= 1 and n > 0 and 0 < n+low <= n+high):
        raise ValueError("直径、膜厚、渗透比或公差带无效")
    assumed = pre_lower_dev_mm is None
    x, y = (low, high) if assumed else map(number, (pre_lower_dev_mm, pre_upper_dev_mm))
    if not 0 < n+x <= n+y:
        raise ValueError("镀前尺寸无效")
    growth = [t*(1-r) for t in (a,b)]
    sign = 2 if feature == "shaft" else -2
    left, right = sorted(sign*g/1000 for g in growth)
    post_min, post_max = x+left, y+right
    # All film outcomes must fit. Intersect the translated target bands.
    lo, hi = low-left, high-right
    feasible = lo <= hi and n+hi > 0
    target = None
    if feasible:
        lo = max(lo, -n)
        target = dict(diameter_mm=limits(n+lo,n+hi), deviations_mm=limits(lo,hi),
                      lower_exclusive=(n+lo==0), width_mm=float(hi-lo),
                      zero_width=(hi==lo))
    inside = post_min >= low and post_max <= high
    outside = post_max < low or post_min > high
    if not feasible:
        status, advice = "FAIL", "无保证合格的镀前公差带，收紧膜厚波动或评估镀后精加工。"
    elif outside:
        status, advice = "FAIL", "镀后范围完全超差，按反算带调整镀前尺寸。"
    elif not inside or hi==lo:
        status, advice = "WARN", "存在超差风险或目标带零宽，复核膜厚分散和机加工能力。"
    else:
        status, advice = "PASS", "在给定均匀膜厚及尺寸区间内满足目标。"
    return dict(status=status, feature=feature, process=process, nominal_mm=float(n),
                film_um=limits(a,b), penetration_ratio=float(r), growth_per_side_um=limits(*growth),
                diameter_shift_mm=limits(left,right), pre_diameter_mm=limits(n+x,n+y),
                pre_assumed_same_as_post=assumed, post_diameter_mm=limits(n+post_min,n+post_max),
                post_target_mm=limits(n+low,n+high), guaranteed_in_tolerance=inside,
                always_out_of_tolerance=outside, possible_bore_closure=n+post_min<=0,
                pre_plating_machining_target=target, feasible=feasible, advice=advice)
