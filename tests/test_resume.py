"""Kill and restart recovery: zero duplicate actions (docs/conductor.md §9, S5)."""
import pytest


def test_kill_restart_no_duplicates() -> None:
    pytest.skip("TODO: kill mid-run after email queued, before step marked done")
