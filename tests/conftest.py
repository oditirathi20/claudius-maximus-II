"""Pytest configuration: load the repo .env for every test.

Uses python-dotenv (a project dependency) so OPENAI_API_KEY and any other
keys defined in the repo .env are available to all tests. Existing
environment variables are not overridden (load_dotenv default).
"""
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
