"""Adversarial tests for the evidence verifier (testing priority #1).

Cover: exact match, line-break hyphenation, smart quotes, wrong page,
paraphrase (must fail), empty quote (must fail), quote from a different
document (must fail). See docs/shared_infrastructure.md §3.
"""
import pytest


def test_exact_match() -> None:
    pytest.skip("TODO: implement after common/verify.py")


def test_line_break_hyphenation() -> None:
    pytest.skip("TODO")


def test_smart_quotes() -> None:
    pytest.skip("TODO")


def test_wrong_page_fails() -> None:
    pytest.skip("TODO")


def test_paraphrase_fails() -> None:
    pytest.skip("TODO")


def test_empty_quote_fails() -> None:
    pytest.skip("TODO")


def test_other_document_fails() -> None:
    pytest.skip("TODO")
