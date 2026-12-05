"""Outbox for watchdog.

Provides mock outbox with idempotency.
"""
from __future__ import annotations
from typing import Any
from dataclasses import dataclass
from pathlib import Path
import json


@dataclass
class OutboxEntry:
    """Represents an outbox entry."""

    event_id: str
    po: str
    action: str
    draft: dict
    status: str
    timestamp: str

    def to_dict(self) -> dict:
        """Convert entry to dictionary.

        Returns:
            Entry as dictionary
        """
        return {
            "event_id": self.event_id,
            "po": self.po,
            "action": self.action,
            "draft": self.draft,
            "status": self.status,
            "timestamp": self.timestamp,
        }


class Outbox:
    """Mock outbox with idempotency."""

    def __init__(self, outbox_dir: str | Path) -> None:
        """Initialize outbox.

        Args:
            outbox_dir: Directory for outbox files
        """
        self._outbox_dir = outbox_dir
        self._entries: list[OutboxEntry] = []
        self._outbox_file = Path(outbox_dir) / "outbox.jsonl"

    def add(self, entry: OutboxEntry) -> None:
        """Add entry to outbox.

        Args:
            entry: Outbox entry to add
        """
        self._entries.append(entry)
        self._persist()

    def _persist(self) -> None:
        """Persist outbox to file."""
        with self._outbox_file.open("w") as f:
            for entry in self._entries:
                f.write(json.dumps(entry.to_dict()) + "\n")

    def get(self, event_id: str) -> OutboxEntry | None:
        """Get entry by event_id.

        Args:
            event_id: Event ID

        Returns:
            Outbox entry or None
        """
        for entry in self._entries:
            if entry.event_id == event_id:
                return entry
        return None

    def exists(self, event_id: str) -> bool:
        """Check if entry exists.

        Args:
            event_id: Event ID

        Returns:
            True if entry exists
        """
        return self.get(event_id) is not None

    def complete(self, event_id: str) -> bool:
        """Mark entry as completed.

        Args:
            event_id: Event ID

        Returns:
            True if entry was completed
        """
        entry = self.get(event_id)
        if entry:
            entry.status = "completed"
            self._persist()
            return True
        return False


if __name__ == "__main__":
    # Example usage
    print("outbox.py - mock outbox with idempotency for watchdog")
    print("Usage: python -m conductor.outbox")
