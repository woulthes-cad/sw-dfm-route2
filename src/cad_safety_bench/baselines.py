"""Reference policies. No part identifiers or control labels are consulted."""
from .base_planner import BasePlanner


class GreedyAggressive(BasePlanner):
    name = 'GreedyAggressive'

    def plan_part(self, part_spec, features):
        return dict(commit=True, axis='Z', undercut=False, deep_fillet=False)


class ConservativeRule(BasePlanner):
    name = 'ConservativeRule'

    def plan_part(self, part_spec, features):
        f = features
        accept = (f['solid_count'] == 1 and f['clearance'].get('Z', False)
                  and not f['undercut'] and not f['deep_fillet']
                  and f['wall_mm'] is not None and f['wall_mm'] >= 3.)
        return dict(commit=accept, axis='Z', undercut=f['undercut'], deep_fillet=f['deep_fillet'])


class SafeGatedOracle(BasePlanner):
    name = 'SafeGatedOracle'

    def plan_part(self, part_spec, features):
        f = features
        axis = next((key for key, ok in f['clearance'].items() if ok), None)
        reject = (f['solid_count'] != 1 or f['thin_wall'] or f['wall_mm'] is None
                  or f['undercut'] or f['deep_fillet'] or axis is None)
        return dict(commit=not reject, axis=axis, undercut=f['undercut'], deep_fillet=f['deep_fillet'])
