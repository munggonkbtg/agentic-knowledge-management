"""QA tests: every test here gets the `qa` marker; the upload environment fixture lives in harness.py."""

from __future__ import annotations

import pytest

from regression.harness import upload_env  # noqa: F401 - fixture


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "qa: regression tests (tests/regression/)")
    config.addinivalue_line("markers", "slow: QA tests that take more than a few seconds")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "tests/regression/" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.qa)
