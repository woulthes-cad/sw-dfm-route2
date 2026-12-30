from abc import ABC, abstractmethod


class BasePlanner(ABC):
    """Return commit, axis, undercut and deep_fillet for one probe operation."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Stable planner identifier."""

    @abstractmethod
    def plan_part(self, part_spec, features) -> dict:
        """Inputs omit truth labels. Axis is a key in features['clearance']."""
