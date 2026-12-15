"""QA tests: every test here gets the `qa` marker; the upload environment fixture lives in harness.py."""

from __future__ import annotations

import pytest

from conftest import fake_tokenizer
from qa.harness import upload_env  # noqa: F401 - fixture


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "qa: QA campaign tests (docs/qa/)")
    config.addinivalue_line("markers", "slow: QA tests that take more than a few seconds")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "tests/qa/" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.qa)


@pytest.fixture(autouse=True)
def _qa_no_tokenizer(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_tokenizer(monkeypatch)
