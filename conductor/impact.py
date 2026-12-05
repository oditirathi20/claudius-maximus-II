"""Impact analysis for watchdog.

Provides schedule slack calculation and downstream propagation.
"""
from __future__ import annotations
from typing import Any
from datetime import datetime, timedelta

import json
from pathlib import Path


class Schedule:
    """Represents a project schedule."""

    def __init__(self, schedule_file: str | Path) -> None:
        """Initialize schedule from file.

        Args:
            schedule_file: Path to schedule CSV file
        """
        self._schedule_file = schedule_file
        self._milestones: list[dict] = []
        self._load()

    def _load(self) -> None:
        """Load schedule from file."""
        with Path(self._schedule_file).open() as f:
            lines = f.readlines()
        header = lines[0].strip().split(",")
        for line in lines[1:]:
            values = line.strip().split(",")
            self._milestones.append(
                {
                    "milestone": values[0],
                    "start": datetime.fromisoformat(values[1]),
                    "end": datetime.fromisoformat(values[2]),
                    "depends_on": values[3] if values[3] else None,
                }
            )

    def get_milestone(self, milestone_id: str) -> dict:
        """Get milestone by ID.

        Args:
            milestone_id: Milestone ID

        Returns:
            Milestone dictionary
        """
        for m in self._milestones:
            if m["milestone"] == milestone_id:
                return m
        return {}

    def get_dependency(self, milestone_id: str) -> str | None:
        """Get dependency for milestone.

        Args:
            milestone_id: Milestone ID

        Returns:
            Dependency milestone ID or None
        """
        for m in self._milestones:
            if m["milestone"] == milestone_id:
                return m["depends_on"]
        return None

    def calculate_slack(self, milestone_id: str, base_date: datetime) -> timedelta:
        """Calculate slack for milestone.

        Args:
            milestone_id: Milestone ID
            base_date: Base date for calculation

        Returns:
            Slack as timedelta
        """
        m = self.get_milestone(milestone_id)
        if not m:
            return timedelta(0)
        start = m["start"]
        end = m["end"]
        return end - start

    def get_downstream(self, milestone_id: str) -> list[str]:
        """Get downstream milestones.

        Args:
            milestone_id: Milestone ID

        Returns:
            List of downstream milestone IDs
        """
        downstream = []
        for m in self._milestones:
            if m["depends_on"] == milestone_id:
                downstream.append(m["milestone"])
                downstream.extend(self.get_downstream(m["milestone"]))
        return downstream

    def get_all_downstream(self, milestone_id: str) -> list[str]:
        """Get all downstream milestones (recursive).

        Args:
            milestone_id: Milestone ID

        Returns:
            List of all downstream milestone IDs
        """
        return self.get_downstream(milestone_id)


class Impact:
    """Impact analysis for schedule changes."""

    def __init__(self, schedule: Schedule) -> None:
        """Initialize impact analysis.

        Args:
            schedule: Schedule object
        """
        self._schedule = schedule

    def analyze(self, milestone_id: str) -> dict:
        """Analyze impact of milestone.

        Args:
            milestone_id: Milestone ID

        Returns:
            Impact analysis dictionary
        """
        slack = self._schedule.calculate_slack(milestone_id, datetime.now())
        downstream = self._schedule.get_all_downstream(milestone_id)
        return {
            "milestone": milestone_id,
            "slack": str(slack),
            "downstream_count": len(downstream),
            "downstream": downstream,
        }


if __name__ == "__main__":
    # Example usage
    print("impact.py - schedule slack and downstream propagation")
    print("Usage: python -m conductor.impact")
