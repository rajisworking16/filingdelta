"""Golden set: loading, the verified-only rule, the split rule, and stale-item detection.

- Only items with BOTH verified_by and verified_date set count. drafts.yaml never counts.
- Split rule (fixed, decided before any results): an item goes to holdout when the last hex
  digit of sha256(item id) is 0, 1, 2 or 3 (about a quarter), otherwise to tuning (golden.yaml).
  Applied when the item is verified; items never move between files after results are seen.
- Chunk-id freeze safety net: if an item's expected chunk_id no longer exists in `chunks`
  (chunking changed), we look for its must_contain phrase. Found elsewhere -> the item is
  `stale` and the gate fails until it's re-verified. A loud failure instead of a silent one.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import duckdb
import yaml

from fd import config

HOLDOUT_DIGITS = set("0123")


def split_for(item_id: str) -> str:
    return "holdout" if hashlib.sha256(item_id.encode()).hexdigest()[-1] in HOLDOUT_DIGITS else "tuning"


def load_items(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text()) or []
    if not isinstance(data, list):
        raise ValueError(f"{path} must be a YAML list")
    return data


def is_verified(item: dict) -> bool:
    return bool(item.get("verified_by")) and bool(item.get("verified_date"))


def verified_items(evals_dir: Path = config.EVALS_DIR) -> dict[str, list[dict]]:
    """{'tuning': [...], 'holdout': [...]} of verified items only."""
    return {
        "tuning": [i for i in load_items(evals_dir / "golden.yaml") if is_verified(i)],
        "holdout": [i for i in load_items(evals_dir / "holdout.yaml") if is_verified(i)],
    }


def is_labeled(pair: dict) -> bool:
    return bool(pair.get("label")) and bool(pair.get("labeled_by")) and bool(pair.get("labeled_date"))


def stale_check(con: duckdb.DuckDBPyConnection, item: dict) -> str:
    """'ok' | 'stale' (expected chunk gone, phrase found elsewhere) | 'missing' (neither found) | 'n/a'."""
    exp = item.get("expected") or {}
    ids = exp.get("chunk_ids") or []
    if not ids:
        return "n/a"
    present = con.execute(
        "SELECT count(DISTINCT chunk_id) FROM chunks WHERE list_contains(?, chunk_id)", [ids]
    ).fetchone()[0]
    if present == len(set(ids)):
        return "ok"
    phrase = exp.get("must_contain")
    if phrase and con.execute("SELECT count(*) FROM chunks WHERE contains(text, ?)", [phrase]).fetchone()[0]:
        return "stale"
    return "missing"
