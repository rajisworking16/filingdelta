"""`fd label-pairs`: interactive helper for hand-labeling change-detection pairs.

Samples pairs from chunk_diffs, stratified across statuses and concentrated near the
MODIFIED_THRESHOLD (where labels are most informative), shows both paragraphs, and asks
YOU for a label in the terminal. It never labels anything itself: every label it writes
to evals/change_labels.yaml is the one you typed, with labeled_by and today's date.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import duckdb
import yaml

from fd import config
from fd.evals.golden import load_items

KEYS = {"a": "added", "r": "removed", "m": "modified", "u": "unchanged"}


def all_pairs(con: duckdb.DuckDBPyConnection, thr: float = config.MODIFIED_THRESHOLD) -> list[dict]:
    """Every chunk_diffs row as a labelable pair with a stable id (sha256 of accession|item|chunk|prev chunk)."""
    rows = con.execute(
        """SELECT d.accession, d.prev_accession, d.item, d.status, d.similarity,
                  CASE WHEN d.status = 'removed' THEN NULL ELSE d.chunk_id END AS chunk_id,
                  CASE WHEN d.status = 'removed' THEN d.chunk_id ELSE d.matched_prev_chunk_id END AS prev_chunk_id,
                  abs(coalesce(d.similarity, 0) - ?) AS dist, hash(d.accession || d.item || d.chunk_id) AS h
           FROM chunk_diffs d""",
        [thr],
    ).fetchall()
    pairs = [
        dict(
            zip(
                [
                    "accession",
                    "prev_accession",
                    "item",
                    "status",
                    "similarity",
                    "chunk_id",
                    "prev_chunk_id",
                    "dist",
                    "h",
                ],
                r,
                strict=True,
            )
        )
        for r in rows
    ]
    for p in pairs:
        p["id"] = (
            "cp_"
            + hashlib.sha256(f"{p['accession']}|{p['item']}|{p['chunk_id']}|{p['prev_chunk_id']}".encode()).hexdigest()[
                :10
            ]
        )
    return pairs


def sample_pairs(con: duckdb.DuckDBPyConnection, n: int, exclude: set[str]) -> list[dict]:
    """Deterministic sample: half near the threshold (modified and near-miss added), rest spread over statuses."""
    pairs = [p for p in all_pairs(con) if p["id"] not in exclude]
    near = sorted(
        (p for p in pairs if p["status"] in ("modified", "added") and p["similarity"] is not None),
        key=lambda p: (p["dist"], p["h"]),
    )[: n // 2]
    chosen = {p["id"] for p in near}
    rest = []
    for status in ("added", "removed", "modified", "unchanged"):
        pool = sorted((p for p in pairs if p["status"] == status and p["id"] not in chosen), key=lambda p: p["h"])
        rest += pool[: max(1, (n - len(near)) // 4)]
    return (near + rest)[:n]


# Similarity bins for the threshold-tuning sample: (low, high, how many). Added and modified rows only.
SIMILARITY_BINS: list[tuple[float, float, int]] = [
    (0.0, 0.70, 4),
    (0.70, 0.75, 6),
    (0.75, 0.80, 7),
    (0.80, 0.85, 7),
    (0.85, 0.90, 8),
    (0.90, 0.95, 8),
    (0.95, 1.01, 6),
]


def sample_pairs_by_similarity(
    con: duckdb.DuckDBPyConnection, exclude: set[str], bins=SIMILARITY_BINS, n_removed: int = 7, n_unchanged: int = 7
) -> list[dict]:
    """Deterministic sample spread across the whole similarity range, so a threshold can be tuned anywhere.

    `sample_pairs` concentrates on the current threshold, which only tests a narrow window around it.
    Within each bin, rows are taken in a fixed hash order (no hand-picking).
    """
    pairs = [p for p in all_pairs(con) if p["id"] not in exclude]
    out: list[dict] = []
    for lo, hi, k in bins:
        pool = [
            p
            for p in pairs
            if p["status"] in ("added", "modified") and p["similarity"] is not None and lo <= p["similarity"] < hi
        ]
        out += sorted(pool, key=lambda p: p["h"])[:k]
    for status, k in (("removed", n_removed), ("unchanged", n_unchanged)):
        out += sorted((p for p in pairs if p["status"] == status), key=lambda p: p["h"])[:k]
    return out


def _text(con, accession, item, chunk_id) -> str:
    row = (
        con.execute(
            "SELECT text FROM chunks WHERE accession = ? AND item = ? AND chunk_id = ? LIMIT 1",
            [accession, item, chunk_id],
        ).fetchone()
        if chunk_id
        else None
    )
    return row[0] if row else "(none)"


def label_session(con: duckdb.DuckDBPyConnection, n: int, labeled_by: str, path: Path, ask=input, show=print) -> int:
    existing = load_items(path)
    done = {p.get("id") for p in existing}
    added = 0
    for p in sample_pairs(con, n, done):
        show("\n" + "=" * 80)
        show(f"{p['accession']} vs {p['prev_accession']}  item {p['item']}  (similarity {p['similarity']})")
        show(f"\nPREVIOUS:\n{_text(con, p['prev_accession'], p['item'], p['prev_chunk_id'])}")
        show(f"\nCURRENT:\n{_text(con, p['accession'], p['item'], p['chunk_id'])}")
        answer = ask("\nYour label [a]dded [r]emoved [m]odified [u]nchanged, [s]kip, [q]uit: ").strip().lower()
        if answer == "q":
            break
        if answer not in KEYS:
            continue
        existing.append(
            {
                "id": p["id"],
                "accession": p["accession"],
                "prev_accession": p["prev_accession"],
                "item": p["item"],
                "chunk_id": p["chunk_id"],
                "prev_chunk_id": p["prev_chunk_id"],
                "label": KEYS[answer],
                "labeled_by": labeled_by,
                "labeled_date": date.today().isoformat(),
            }
        )
        added += 1
        header = (
            "".join(line + "\n" for line in path.read_text().splitlines() if line.startswith("#"))
            if path.exists()
            else ""
        )
        path.write_text(header + yaml.safe_dump(existing, sort_keys=False, allow_unicode=True))
    return added
