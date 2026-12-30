"""Replace plan_part with a deterministic local model adapter."""
from cad_safety_bench.base_planner import BasePlanner


class Planner(BasePlanner):
    name = "ExampleVerticalPolicy"

    def plan_part(self, part_spec, features):
        clear = features["clearance"].get("Z", False)
        risk = any(features[k] for k in ("thin_wall", "undercut", "deep_fillet"))
        commit = (clear and not risk and features["wall_mm"] is not None
                  and part_spec["solid_count"] == 1)
        return dict(commit=commit, axis="Z", undercut=features["undercut"],
                    deep_fillet=features["deep_fillet"])
