"""Replay recorded model outputs through the deterministic answer path (CI, no model).

For each evals/recorded/{id}.json we rebuild the retrieved context, feed the stored raw model
output through the JSON parser, label mapping and both citation checkers, and compare with
the recorded results. Validity runs against an in-memory DuckDB holding the recorded chunks.
Advice refusals are replayed through the deterministic pre-filter.
"""

from __future__ import annotations

import json
from pathlib import Path

from fd import db
from fd.answer import AnswerResult, answer_from_raw, finalize, is_advice_question
from fd.retrieve import Hit

COMPARED_KEYS = ("refused", "refusal_kind", "citations", "validity", "support")


def replay(path: Path) -> tuple[dict, dict]:
    """Return (expected, actual) for one recorded file, both restricted to COMPARED_KEYS."""
    rec = json.loads(path.read_text())
    expected = {k: rec["expected"].get(k) for k in COMPARED_KEYS}
    if expected["refusal_kind"] == "advice":
        refused = is_advice_question(rec["question"])
        actual = {
            "refused": refused,
            "refusal_kind": "advice" if refused else None,
            "citations": [],
            "validity": None,
            "support": None,
        }
        return expected, actual
    hits = [
        Hit(
            accession=c["accession"],
            item=c["item"],
            para_idx=c["para_idx"],
            chunk_id=c["chunk_id"],
            text=c["text"],
            score=0.0,
            ticker=c["ticker"],
            form=c["form"],
            filed_date=c["filed_date"],
            url=c["url"],
            status=c.get("status"),
        )
        for c in rec["context"]
    ]
    con = db.connect(":memory:")
    for h in hits:
        con.execute(
            "INSERT OR IGNORE INTO chunks VALUES (?, ?, ?, ?, ?, 0)",
            [h.accession, h.item, h.para_idx, h.chunk_id, h.text],
        )
    if rec.get("raw_output") is None:  # no_context refusal: nothing was generated
        r = AnswerResult(rec["question"], True, "", refusal_kind=expected["refusal_kind"])
    else:
        r = answer_from_raw(rec["question"], rec["raw_output"], hits)
        r = finalize(con, r)
    actual = {
        "refused": r.refused,
        "refusal_kind": r.refusal_kind,
        "citations": [c["label"] for c in r.citations],
        "validity": r.validity,
        "support": r.support,
    }
    return expected, actual
