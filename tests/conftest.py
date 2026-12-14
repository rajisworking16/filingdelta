"""Shared test fixtures: a fresh temp DuckDB per test."""

from pathlib import Path

import pytest

from fd import db

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def con(tmp_path):
    c = db.connect(tmp_path / "test.duckdb")
    yield c
    c.close()
