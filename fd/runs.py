"""pipeline_runs bookkeeping: one row per stage run with rows in/out/quarantined.

Usage:
    with stage_run(con, "parse") as run:
        run.rows_in = 7
        ...
        run.rows_out = 12
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime

import duckdb


@dataclass
class StageRun:
    stage: str
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    started_at: datetime = field(default_factory=datetime.now)
    rows_in: int = 0
    rows_out: int = 0
    rows_quarantined: int = 0
    notes: list[str] = field(default_factory=list)

    def note(self, text: str) -> None:
        self.notes.append(text)


@contextmanager
def stage_run(con: duckdb.DuckDBPyConnection, stage: str) -> Iterator[StageRun]:
    """Record a stage run. Writes the row even if the stage raises (note says so)."""
    run = StageRun(stage=stage)
    try:
        yield run
    except BaseException as exc:
        run.note(f"failed: {type(exc).__name__}: {exc}")
        raise
    finally:
        con.execute(
            "INSERT INTO pipeline_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                run.run_id,
                stage,
                run.started_at,
                datetime.now(),
                run.rows_in,
                run.rows_out,
                run.rows_quarantined,
                "; ".join(run.notes) or None,
            ],
        )
