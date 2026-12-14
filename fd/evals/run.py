"""`fd evals`: the Tier 2 local eval run (needs Ollama). Writes evals/results/{timestamp}.json.

Only verified golden items count (fd/evals/golden.py). Metrics are reported per split,
tuning and holdout separately:
- recall@5: answerable items (factual, change) with at least one expected chunk in the top 5.
  Refusal items are excluded (they have no expected paragraph).
- citation validity / support: share of non-refused answers whose citations all pass.
- correct-refusal rate: refused among should-refuse items; false-refusal rate: refused among
  answerable items.
- change detection precision and recall per class, from labeled pairs (change_labels.yaml).
- judge correctness and judge-vs-human agreement: null. No LLM judge is built in v1 (recorded as "not built").
- Ragas: optional, never gating; not run in v1.
Pipeline metrics (fd/metrics.py) are included too.

`--record` also writes evals/recorded/{id}.json (question, retrieved context with text, raw
model output, checker results) so CI can replay the deterministic parts without a model.
Draft items may be recorded for that purpose; their numbers go under `drafts_smoke` and are
never compared with thresholds.
"""

from __future__ import annotations

import json
import platform
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

from fd import config, metrics
from fd.answer import AnswerResult, ask
from fd.evals.golden import is_labeled, load_items, stale_check, verified_items
from fd.evals.hashes import source_hashes

CENTRAL = ZoneInfo("America/Chicago")
ANSWERABLE = {"factual", "change"}
CLASSES = ["added", "removed", "modified", "unchanged"]
NO_ITEMS = "0 verified items"


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def evaluate_item(con: duckdb.DuckDBPyConnection, item: dict, **ask_kwargs) -> tuple[dict, AnswerResult]:
    exp = item.get("expected") or {}
    r = ask(con, item["question"], **ask_kwargs)
    retrieved = [c["chunk_id"] for c in r.context]
    expected_ids = exp.get("chunk_ids") or []
    row = {
        "id": item["id"],
        "type": item.get("type"),
        "stale": stale_check(con, item),
        "refused": r.refused,
        "refusal_kind": r.refusal_kind,
        "hit_at_5": bool(set(expected_ids) & set(retrieved[:5])) if expected_ids else None,
        "citation_valid": None if r.refused else bool((r.validity or {}).get("valid")),
        "citation_supported": None if r.refused else bool((r.support or {}).get("supported")),
        "unsupported": (r.support or {}).get("unsupported"),
        "error": r.error,
    }
    return row, r


def aggregate(rows: list[dict]) -> dict:
    if not rows:
        return {
            k: None
            for k in (
                "recall_at_5",
                "citation_validity",
                "citation_support",
                "correct_refusal_rate",
                "false_refusal_rate",
            )
        } | {"reason": NO_ITEMS}
    answerable = [r for r in rows if r["type"] in ANSWERABLE]
    with_expected = [r for r in answerable if r["hit_at_5"] is not None]
    answered = [r for r in rows if not r["refused"]]
    should_refuse = [r for r in rows if r["type"] == "refusal"]
    return {
        "recall_at_5": _rate(sum(r["hit_at_5"] for r in with_expected), len(with_expected)),
        "citation_validity": _rate(sum(r["citation_valid"] for r in answered), len(answered)),
        "citation_support": _rate(sum(r["citation_supported"] for r in answered), len(answered)),
        "correct_refusal_rate": _rate(sum(r["refused"] for r in should_refuse), len(should_refuse)),
        "false_refusal_rate": _rate(sum(r["refused"] for r in answerable), len(answerable)),
        "n_items": len(rows),
    }


def predicted_status(con: duckdb.DuckDBPyConnection, pair: dict) -> str | None:
    if pair.get("chunk_id"):
        row = con.execute(
            "SELECT status FROM chunk_diffs WHERE accession = ? AND item = ? AND chunk_id = ? AND status != 'removed' "
            "LIMIT 1",
            [pair["accession"], pair["item"], pair["chunk_id"]],
        ).fetchone()
        return row[0] if row else None
    row = con.execute(
        "SELECT status FROM chunk_diffs WHERE accession = ? AND item = ? AND "
        "((status = 'removed' AND chunk_id = ?) OR matched_prev_chunk_id = ?) LIMIT 1",
        [pair["accession"], pair["item"], pair.get("prev_chunk_id"), pair.get("prev_chunk_id")],
    ).fetchone()
    return row[0] if row else None


def change_detection(con: duckdb.DuckDBPyConnection, pairs: list[dict]) -> dict:
    if not pairs:
        return {"per_class": None, "precision_macro": None, "recall_macro": None, "reason": "0 labeled pairs"}
    preds = [(p["label"], predicted_status(con, p)) for p in pairs]
    per_class, ps, rs = {}, [], []
    for cls in CLASSES:
        tp = sum(lab == cls and pred == cls for lab, pred in preds)
        n_pred = sum(pred == cls for _, pred in preds)
        n_lab = sum(lab == cls for lab, _ in preds)
        p, r = _rate(tp, n_pred), _rate(tp, n_lab)
        per_class[cls] = {"precision": p, "recall": r, "labeled": n_lab, "predicted": n_pred}
        if n_lab:
            ps.append(p or 0.0)
            rs.append(r or 0.0)
    return {
        "per_class": per_class,
        "precision_macro": _rate(sum(ps), len(ps) or 1) if ps else None,
        "recall_macro": _rate(sum(rs), len(rs) or 1) if rs else None,
        "n_pairs": len(pairs),
    }


def pipeline_runtime(con: duckdb.DuckDBPyConnection) -> dict:
    """Seconds per stage: latest run (may be a warm-cache rerun) and slowest recorded run (cold)."""
    stages = ["discover", "fetch", "parse", "chunk", "embed", "diff"]
    rows = con.execute(
        "SELECT stage, arg_max(epoch(finished_at) - epoch(started_at), started_at), "
        "max(epoch(finished_at) - epoch(started_at)) FROM pipeline_runs WHERE list_contains(?, stage) GROUP BY stage",
        [stages],
    ).fetchall()
    latest = {s: round(a, 1) for s, a, _ in rows}
    slowest = {s: round(b, 1) for s, _, b in rows}
    return {
        "latest_run_s": latest,
        "latest_run_total_s": round(sum(latest.values()), 1),
        "slowest_run_s": slowest,
        "slowest_run_total_s": round(sum(slowest.values()), 1),
        "definition": "sum over stages of each stage's latest run / slowest recorded run (pipeline_runs)",
    }


def git_commit() -> str:
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=config.REPO_ROOT, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", "fd"], capture_output=True, text=True, cwd=config.REPO_ROOT
        ).stdout.strip()
        return sha + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def record(r: AnswerResult, item: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "id": item["id"],
        "source": item.get("_source", "golden"),
        "question": r.question,
        "plan_log": r.plan_log,
        "context": [
            {
                k: c[k]
                for k in (
                    "label",
                    "accession",
                    "item",
                    "para_idx",
                    "chunk_id",
                    "text",
                    "ticker",
                    "form",
                    "filed_date",
                    "url",
                    "status",
                )
            }
            for c in r.context
        ],
        "raw_output": r.raw_output,
        "expected": {
            "refused": r.refused,
            "refusal_kind": r.refusal_kind,
            "citations": [c["label"] for c in r.citations],
            "validity": r.validity,
            "support": r.support,
        },
    }
    (out_dir / f"{item['id']}.json").write_text(json.dumps(data, indent=2, default=str) + "\n")


def run_evals(
    con: duckdb.DuckDBPyConnection,
    *,
    record_drafts: int = 0,
    evals_dir: Path = config.EVALS_DIR,
    backend: str = "ollama",
    **ask_kwargs,
) -> dict:
    started = datetime.now(CENTRAL)
    splits = verified_items(evals_dir)
    metrics_out, items_out, stale = {}, {}, 0
    for split, items in splits.items():
        rows = []
        for item in items:
            row, r = evaluate_item(con, item, backend=backend, **ask_kwargs)
            rows.append(row)
            stale += row["stale"] in ("stale", "missing")
            if record_drafts:
                record(r, item, evals_dir / "recorded")
        metrics_out[split] = aggregate(rows)
        items_out[split] = rows

    drafts_smoke = None
    if record_drafts:
        drafts = load_items(evals_dir / "drafts.yaml")
        chosen = pick_drafts(drafts, record_drafts)
        rows = []
        for item in chosen:
            row, r = evaluate_item(con, item, backend=backend, **ask_kwargs)
            rows.append(row)
            record(r, {**item, "_source": "drafts"}, evals_dir / "recorded")
        drafts_smoke = {
            "note": "AI-drafted, UNVERIFIED items; for replay fixtures only; never compared to thresholds",
            "metrics": aggregate(rows),
            "items": rows,
        }

    labels = [p for p in load_items(evals_dir / "change_labels.yaml") if is_labeled(p)]
    by_split = {"tuning": [], "holdout": []}
    from fd.evals.golden import split_for

    for p in labels:
        by_split[split_for(str(p.get("id", "")))].append(p)
    for split in by_split:
        cd = change_detection(con, by_split[split])
        metrics_out.setdefault(split, {})
        metrics_out[split]["change_detection"] = cd
        metrics_out[split]["change_precision_macro"] = cd["precision_macro"]
        metrics_out[split]["change_recall_macro"] = cd["recall_macro"]

    pipe = metrics.pipeline_metrics(con)
    pipe["runtime"] = pipeline_runtime(con)
    return {
        "timestamp": started.isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "embed_spec": config.embed_spec("search_document"),
        "generation": {
            "model": config.GEN_MODEL if backend == "ollama" else config.GROQ_MODEL,
            "backend": backend,
            "temperature": config.GEN_TEMPERATURE,
            "seed": config.GEN_SEED,
        },
        "hardware_note": config.HARDWARE_NOTE,
        "python": platform.python_version(),
        "source_hashes": source_hashes(),
        "counts": {
            "verified_tuning": len(splits["tuning"]),
            "verified_holdout": len(splits["holdout"]),
            "verified_total": len(splits["tuning"]) + len(splits["holdout"]),
            "verified_by_type": {s: _by_type(v) for s, v in splits.items()},
            "stale_items": stale,
            "labeled_change_pairs": len(labels),
        },
        "metrics": metrics_out,
        "judge": {
            "correctness": None,
            "agreement_with_human": None,
            "reason": "not built: v1 has no LLM judge, so judge-vs-human agreement is not measured",
        },
        "ragas": {"result": None, "reason": "not run"},
        "pipeline": pipe,
        "drafts_smoke": drafts_smoke,
        "items": items_out,
        "eval_runtime_s": round((datetime.now(CENTRAL) - started).total_seconds(), 1),
    }


def _by_type(items: list[dict]) -> dict:
    out: dict[str, int] = {}
    for i in items:
        out[i.get("type", "?")] = out.get(i.get("type", "?"), 0) + 1
    return out


def pick_drafts(drafts: list[dict], n: int) -> list[dict]:
    """A deterministic, type-balanced handful of drafts for replay fixtures."""
    by_type: dict[str, list[dict]] = {}
    for d in drafts:
        by_type.setdefault(d.get("type", "?"), []).append(d)
    chosen, i = [], 0
    while len(chosen) < n and any(i < len(v) for v in by_type.values()):
        for t in sorted(by_type):
            if i < len(by_type[t]) and len(chosen) < n:
                chosen.append(by_type[t][i])
        i += 1
    return chosen


def write_results(results: dict, evals_dir: Path = config.EVALS_DIR) -> Path:
    out_dir = evals_dir / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromisoformat(results["timestamp"]).strftime("%Y%m%dT%H%M%S")
    path = out_dir / f"{stamp}.json"
    path.write_text(json.dumps(results, indent=2, default=str) + "\n")
    return path
