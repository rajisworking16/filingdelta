"""Citation validity: the cited paragraph exists and belongs to the cited filing and item.

A citation is a dict with accession, item, para_idx and chunk_id (as mapped from a [Cn]
label by fd/answer.py). A label the model invented (no such block) has chunk_id None and is
invalid. Validity is necessary but not sufficient: see support.py for whether the
paragraph actually says what the answer claims.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import duckdb


@dataclass
class ValidityResult:
    valid: bool
    invalid: list[str] = field(default_factory=list)


def check_validity(con: duckdb.DuckDBPyConnection, citations: list[dict]) -> ValidityResult:
    invalid: list[str] = []
    for c in citations:
        label = c.get("label", "?")
        if not c.get("chunk_id") or not c.get("accession"):
            invalid.append(f"{label}: no such context block")
            continue
        ok = con.execute(
            "SELECT count(*) FROM chunks WHERE accession = ? AND item = ? AND para_idx = ? AND chunk_id = ?",
            [c["accession"], c["item"], c["para_idx"], c["chunk_id"]],
        ).fetchone()[0]
        if not ok:
            invalid.append(f"{label}: {c['accession']} {c['item']} para {c['para_idx']} not found")
    return ValidityResult(valid=not invalid, invalid=invalid)
