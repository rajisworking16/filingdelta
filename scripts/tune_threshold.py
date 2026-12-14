"""Sweep MODIFIED_THRESHOLD against the labeled change pairs of ONE split (tuning by default).

For each candidate threshold the real diff algorithm (fd.diff.diff_paragraphs) is re-run in memory on
every filing/item that has a labeled pair, and the predicted status of each labeled pair is read the same
way `fd evals` reads it. Prints per-threshold macro precision/recall/F1 and writes the sweep to
evals/results/sweeps/threshold_sweep_{split}.json. Choosing a threshold uses the tuning split only; the holdout
split is reported once, at the chosen value, by `fd evals`.

Usage: .venv/bin/python scripts/tune_threshold.py [--split tuning]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fd import config, db  # noqa: E402
from fd.diff import _paras, _vectors, diff_paragraphs  # noqa: E402
from fd.evals.golden import is_labeled, load_items, split_for  # noqa: E402

CLASSES = ["added", "removed", "modified", "unchanged"]


def predict(rows: list[dict], pair: dict) -> str | None:
    if pair.get("chunk_id"):
        for r in rows:
            if r["status"] != "removed" and r["para"].chunk_id == pair["chunk_id"]:
                return r["status"]
        return None
    for r in rows:
        if (r["status"] == "removed" and r["para"].chunk_id == pair["prev_chunk_id"]) or r["match"] == pair[
            "prev_chunk_id"
        ]:
            return r["status"]
    return None


def scores(preds: list[tuple[str, str | None]]) -> dict:
    ps, rs = [], []
    for cls in CLASSES:
        n_lab = sum(lab == cls for lab, _ in preds)
        if not n_lab:
            continue
        tp = sum(lab == cls and p == cls for lab, p in preds)
        n_pred = sum(p == cls for _, p in preds)
        ps.append(tp / n_pred if n_pred else 0.0)
        rs.append(tp / n_lab)
    p, r = sum(ps) / len(ps), sum(rs) / len(rs)
    return {"precision_macro": round(p, 4), "recall_macro": round(r, 4), "f1_macro": round(2 * p * r / (p + r), 4)}


def main(split: str = "tuning") -> None:
    con = db.connect()
    spec = config.embed_spec("search_document")
    pairs = [
        p for p in load_items(config.EVALS_DIR / "change_labels.yaml") if is_labeled(p) and split_for(p["id"]) == split
    ]
    groups = {(p["accession"], p["prev_accession"], p["item"]) for p in pairs}
    data = {}
    for acc, prev, item in groups:
        cur, old = _paras(con, acc, item), _paras(con, prev, item)
        data[(acc, prev, item)] = (cur, old, _vectors(con, [x.chunk_id for x in cur + old], spec))
    sweep = []
    for t in [round(0.60 + 0.01 * i, 2) for i in range(39)]:
        rows = {k: diff_paragraphs(cur, old, vec, t) for k, (cur, old, vec) in data.items()}
        preds = [(p["label"], predict(rows[(p["accession"], p["prev_accession"], p["item"])], p)) for p in pairs]
        sweep.append({"threshold": t, **scores(preds)})
    for s in sweep:
        print(f"{s['threshold']:.2f}  P={s['precision_macro']:.3f}  R={s['recall_macro']:.3f}  F1={s['f1_macro']:.3f}")
    out = config.EVALS_DIR / "results" / "sweeps" / f"threshold_sweep_{split}.json"
    out.write_text(json.dumps({"split": split, "n_pairs": len(pairs), "sweep": sweep}, indent=2) + "\n")
    print(f"{len(pairs)} labeled {split} pairs; wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--split") + 1] if "--split" in sys.argv else "tuning")
