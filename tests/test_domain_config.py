"""Tests for domain_detection.yaml keyword routing."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from tools.domain_config import detect_domain, domain_keywords, load_domain_config  # noqa: E402


def test_domain_config_loads():
    cfg = load_domain_config()
    assert cfg.get("domains")


def test_detect_domain_tax():
    assert detect_domain("What is the VAT rate?") == "tax"
    assert detect_domain("ضريبة الدخل") == "tax"


def test_detect_domain_labor():
    assert detect_domain("worker dismissal wage") == "labor"


def test_detect_domain_investment():
    assert detect_domain("commercial company investment") == "investment"


def test_detect_domain_none():
    assert detect_domain("hello world") is None


def test_domain_keywords_builtin_fallback():
    kw = domain_keywords({})
    assert "tax" in kw
    assert kw["tax"]


if __name__ == "__main__":
    test_domain_config_loads()
    test_detect_domain_tax()
    test_detect_domain_labor()
    test_detect_domain_investment()
    test_detect_domain_none()
    test_domain_keywords_builtin_fallback()
    print("OK: test_domain_config")
