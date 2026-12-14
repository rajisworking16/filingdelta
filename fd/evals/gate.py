"""`fd gate`: the Tier 1 eval gate that runs in CI. No Ollama, no network.

1. Load the newest results JSON in evals/results/ (pipeline_metrics.json excluded).
2. Recompute source hashes; a mismatch fails: "eval results are stale, run `make evals`".
3. Parse thresholds.yaml.
4. With 0 verified golden items: print `GATE: INACTIVE (0 verified golden items)` (and write
   it to the GitHub Actions job summary), exit 0. Never PASS when nothing was gated.
5. Otherwise compare the configured split's metrics to thresholds. A null threshold is
   reported as `not gated`. Stale golden items fail the gate.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

from fd import config
from fd.evals.golden import verified_items
from fd.evals.hashes import source_hashes

INACTIVE = "GATE: INACTIVE (0 verified golden items)"


def newest_results(results_dir: Path) -> Path | None:
    """Newest eval run file. Run files are named by timestamp (20261214T150930.json); others are ignored."""
    files = sorted(p for p in results_dir.glob("*.json") if p.name[:1].isdigit())
    return files[-1] if files else None


def _summary(lines: list[str]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as f:
            f.write("\n".join(lines) + "\n")


def run_gate(evals_dir: Path = config.EVALS_DIR) -> tuple[int, list[str]]:
    """Return (exit code, output lines)."""
    out: list[str] = []
    results_path = newest_results(evals_dir / "results")
    if results_path is None:
        return 1, ["GATE: FAIL no eval results in evals/results/, run `make evals`"]
    results = json.loads(results_path.read_text())
    out.append(f"results: {results_path.name} (commit {results.get('git_commit')})")

    recorded, current = results.get("source_hashes", {}), source_hashes()
    stale = sorted(f for f in current if recorded.get(f) != current[f])
    if stale:
        return 1, out + [f"GATE: FAIL eval results are stale, run `make evals` (changed: {', '.join(stale)})"]
    out.append("freshness: source hashes match")

    thresholds = yaml.safe_load((evals_dir / "thresholds.yaml").read_text()) or {}
    metrics_cfg = thresholds.get("metrics") or {}
    out.append(f"thresholds: parsed ({len(metrics_cfg)} metrics)")

    n_verified = sum(len(v) for v in verified_items(evals_dir).values())
    if n_verified == 0:
        out.append(INACTIVE)
        return 0, out
    if results.get("counts", {}).get("verified_total") != n_verified:
        return 1, out + ["GATE: FAIL golden set changed since the results were produced, run `make evals`"]
    if results.get("counts", {}).get("stale_items"):
        return 1, out + [f"GATE: FAIL {results['counts']['stale_items']} stale golden items; re-verify them"]

    split = thresholds.get("split", "tuning")
    got = (results.get("metrics") or {}).get(split) or {}
    failures, gated = [], 0
    for name, rule in metrics_cfg.items():
        rule = rule or {}
        bound_key = "min" if "min" in rule else "max"
        bound = rule.get(bound_key)
        value = got.get(name)
        if bound is None:
            out.append(f"  {name}: {value} (not gated)")
            continue
        gated += 1
        ok = value is not None and (value >= bound if bound_key == "min" else value <= bound)
        out.append(f"  {name}: {value} {'>=' if bound_key == 'min' else '<='} {bound} {'ok' if ok else 'FAIL'}")
        if not ok:
            failures.append(name)
    if failures:
        return 1, out + [f"GATE: FAIL ({', '.join(failures)})"]
    if gated == 0:
        return 0, out + ["GATE: NOT GATED (all thresholds null)"]
    return 0, out + [f"GATE: PASS ({gated} thresholds on the {split} split)"]


def main() -> int:
    code, lines = run_gate()
    print("\n".join(lines))
    _summary(["### Eval gate", "", *[f"- {line}" for line in lines]])
    return code
