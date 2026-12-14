"""CI replay: recorded LLM outputs through the deterministic parser + citation checkers."""

from pathlib import Path

import pytest

from fd.evals.replay import replay

RECORDED = sorted((Path(__file__).resolve().parent.parent / "evals" / "recorded").glob("*.json"))


def test_recorded_fixtures_exist():
    assert RECORDED, "evals/recorded/ is empty; run `fd evals --record N`"


@pytest.mark.parametrize("path", RECORDED, ids=[p.stem for p in RECORDED])
def test_replay_matches_recorded(path):
    expected, actual = replay(path)
    assert actual == expected
