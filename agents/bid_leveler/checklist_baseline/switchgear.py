"""Switchgear baseline checklist."""
import yaml
from pathlib import Path

BASE_DIR = Path(__file__).parent
DATA_FILE = BASE_DIR / "switchgear.yaml"

with DATA_FILE.open(encoding="utf-8") as f:
    data = yaml.safe_load(f)
