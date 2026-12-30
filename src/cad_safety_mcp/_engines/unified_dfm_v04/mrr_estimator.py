"""Scenario assumptions for one part per stock blank, without scrap credit.
Rates and prices are illustrative inputs. The factor multiplies cutting time.
"""
from math import prod, isfinite

MATERIALS = ["AL6061_T6", "AL7075_T6", "SS304", "STEEL_45"]
DISCLAIMER = "Deterministic MRR Parametric Proxy, NOT an ERP workshop quote"


def _row(mrr, finish, price, density, factor):
    return dict(mrr_cm3_per_min=mrr, finishing_cm2_per_min=finish,
                material_price_usd_per_kg=price, density_g_per_cm3=density,
                machinability_factor=factor)


MATERIAL_TABLE = {
    "AL6061_T6": _row(110., 45., 5., 2.70, 1.),
    "AL7075_T6": _row(95., 40., 8., 2.81, 1.05),
    "SS304": _row(18., 12., 4.5, 7.93, 1.45),
    "STEEL_45": _row(38., 22., 1.8, 7.85, 1.2),
}


def estimate_mrr(bbox_mm, volume_mm3, area_mm2, setup_count, undercut_count,
                 deep_fillet_count, tilted_setup_count, material="AL6061_T6",
                 default_hourly_rate_usd=85.0):
    if material not in MATERIALS:
        raise ValueError("unknown material")
    if len(bbox_mm) != 3 or not all(isfinite(x) and x > 0 for x in
                                    (*bbox_mm, volume_mm3, area_mm2, default_hourly_rate_usd)):
        raise ValueError("expected positive dimensions, volume, area and rate")
    counts = (setup_count, undercut_count, deep_fillet_count, tilted_setup_count)
    if any(type(x) is not int or x < 0 for x in counts) or tilted_setup_count > setup_count:
        raise ValueError("invalid setup or risk count")
    stock = prod(x + 4. for x in bbox_mm)
    removal = max(stock - volume_mm3, 0.)
    params = dict(V_stock_mm3=stock, V_part_mm3=volume_mm3, V_rem_mm3=removal,
                  A_part_mm2=area_mm2, setup_count=setup_count, undercut_count=undercut_count,
                  deep_fillet_count=deep_fillet_count, tilted_setup_count=tilted_setup_count,
                  material_table={k: v.copy() for k, v in MATERIAL_TABLE.items()},
                  default_hourly_rate_usd=default_hourly_rate_usd,
                  setup_minutes_each=12., undercut_minutes_each=2.,
                  deep_fillet_minutes_each=3., tilted_minutes_each=8.)
    setup = params["setup_minutes_each"] * setup_count
    risk = (params["undercut_minutes_each"] * undercut_count
            + params["deep_fillet_minutes_each"] * deep_fillet_count
            + params["tilted_minutes_each"] * tilted_setup_count)
    rows = {}
    for name, row in params["material_table"].items():
        factor = row["machinability_factor"]
        rough = removal / 1000 / row["mrr_cm3_per_min"] * factor
        finish = area_mm2 / 100 / row["finishing_cm2_per_min"] * factor
        cycle = rough + finish + setup + risk
        metal = stock / 1e6 * row["density_g_per_cm3"] * row["material_price_usd_per_kg"]
        machining = cycle / 60 * default_hourly_rate_usd
        rows[name] = dict(roughing_min=rough, finishing_min=finish, setup_min=setup,
                          risk_penalty_min=risk, total_cycle_min=cycle, material_cost_usd=metal,
                          machining_cost_usd=machining, estimated_unit_cost_usd=metal + machining)
    return dict(default_material=material, all_materials=rows, mrr_formula_params=params,
                is_erp_quote=False, cost_disclaimer=DISCLAIMER)
