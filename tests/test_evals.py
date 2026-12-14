"""Eval harness: verified-only rule, split rule, gate behaviour, aggregation, stale items, label-pairs."""

import json
from pathlib import Path

import pytest
import yaml

from fd.evals import gate as gate_mod
from fd.evals.golden import is_verified, split_for, stale_check, verified_items
from fd.evals.hashes import source_hashes
from fd.evals.label_pairs import label_session
from fd.evals.run import aggregate, change_detection

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def evals_dir(tmp_path):
    d = tmp_path / "evals"
    (d / "results").mkdir(parents=True)
    # Same metric names as the committed file, every bound reset to null: tests set their own bounds.
    th = yaml.safe_load((REPO / "evals" / "thresholds.yaml").read_text())
    for rule in th["metrics"].values():
        for key in ("min", "max"):
            if key in rule:
                rule[key] = None
    (d / "thresholds.yaml").write_text(yaml.safe_dump(th))
    (d / "golden.yaml").write_text("[]\n")
    (d / "holdout.yaml").write_text("[]\n")
    return d


def _results(d, **over):
    data = {
        "git_commit": "abc",
        "source_hashes": source_hashes(),
        "counts": {"verified_total": 0, "stale_items": 0},
        "metrics": {"tuning": {}, "holdout": {}},
    }
    data.update(over)
    (d / "results" / "20261214T120000.json").write_text(json.dumps(data))


def _item(i, verified=True):
    return {
        "id": i,
        "type": "factual",
        "question": "q",
        "verified_by": "Pranav" if verified else None,
        "verified_date": "2026-12-22" if verified else None,
    }


def test_only_items_with_both_fields_count(evals_dir):
    items = [_item("g1"), _item("g2", verified=False), {**_item("g3"), "verified_date": None}]
    (evals_dir / "golden.yaml").write_text(yaml.safe_dump(items))
    assert [i["id"] for i in verified_items(evals_dir)["tuning"]] == ["g1"]
    assert not is_verified({"verified_by": "", "verified_date": "2026-01-01"})


def test_split_rule_is_fixed_and_about_a_quarter():
    ids = [f"g{i:03d}" for i in range(400)]
    share = sum(split_for(i) == "holdout" for i in ids) / len(ids)
    assert 0.18 < share < 0.32
    assert split_for("g001") == split_for("g001")


def test_gate_inactive_with_zero_verified(evals_dir, monkeypatch, tmp_path):
    _results(evals_dir)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(gate_mod.config, "EVALS_DIR", evals_dir)
    code, lines = gate_mod.run_gate(evals_dir)
    assert code == 0 and lines[-1] == gate_mod.INACTIVE
    assert not any("PASS" in line for line in lines)
    gate_mod._summary(lines)
    assert gate_mod.INACTIVE in summary.read_text()


def test_gate_fails_on_stale_hash_even_when_inactive(evals_dir):
    hashes = source_hashes()
    hashes["fd/retrieve.py"] = "0" * 64
    _results(evals_dir, source_hashes=hashes)
    code, lines = gate_mod.run_gate(evals_dir)
    assert code == 1 and "stale" in lines[-1] and "fd/retrieve.py" in lines[-1]


def test_gate_fails_without_results(evals_dir):
    code, lines = gate_mod.run_gate(evals_dir)
    assert code == 1


def test_gate_with_verified_items_null_thresholds_not_gated(evals_dir):
    (evals_dir / "golden.yaml").write_text(yaml.safe_dump([_item("g1")]))
    _results(evals_dir, counts={"verified_total": 1, "stale_items": 0}, metrics={"tuning": {"recall_at_5": 0.8}})
    code, lines = gate_mod.run_gate(evals_dir)
    assert code == 0 and lines[-1].startswith("GATE: NOT GATED")
    assert any("recall_at_5: 0.8 (not gated)" in line for line in lines)


def test_gate_pass_and_fail_on_thresholds(evals_dir):
    (evals_dir / "golden.yaml").write_text(yaml.safe_dump([_item("g1")]))
    th = yaml.safe_load((evals_dir / "thresholds.yaml").read_text())
    th["metrics"]["recall_at_5"]["min"] = 0.7
    th["metrics"]["false_refusal_rate"]["max"] = 0.1
    (evals_dir / "thresholds.yaml").write_text(yaml.safe_dump(th))
    _results(
        evals_dir,
        counts={"verified_total": 1, "stale_items": 0},
        metrics={"tuning": {"recall_at_5": 0.8, "false_refusal_rate": 0.05}},
    )
    assert gate_mod.run_gate(evals_dir)[0] == 0
    _results(
        evals_dir,
        counts={"verified_total": 1, "stale_items": 0},
        metrics={"tuning": {"recall_at_5": 0.6, "false_refusal_rate": 0.05}},
    )
    code, lines = gate_mod.run_gate(evals_dir)
    assert code == 1 and "recall_at_5" in lines[-1]


def test_gate_fails_on_stale_golden_items(evals_dir):
    (evals_dir / "golden.yaml").write_text(yaml.safe_dump([_item("g1")]))
    _results(evals_dir, counts={"verified_total": 1, "stale_items": 1})
    assert gate_mod.run_gate(evals_dir)[0] == 1


def test_aggregate_excludes_refusal_items_from_recall():
    rows = [
        {"type": "factual", "hit_at_5": True, "refused": False, "citation_valid": True, "citation_supported": True},
        {"type": "change", "hit_at_5": False, "refused": True, "citation_valid": None, "citation_supported": None},
        {"type": "refusal", "hit_at_5": None, "refused": True, "citation_valid": None, "citation_supported": None},
    ]
    m = aggregate(rows)
    assert m["recall_at_5"] == 0.5
    assert m["correct_refusal_rate"] == 1.0 and m["false_refusal_rate"] == 0.5
    assert m["citation_validity"] == 1.0
    assert aggregate([])["reason"] == "0 verified items"


def test_stale_item_detection(con):
    con.execute("INSERT INTO chunks VALUES ('A','1A',0,'newid','Our supply chain is complex and global.',7)")
    item = {"expected": {"chunk_ids": ["oldid"], "must_contain": "supply chain is complex"}}
    assert stale_check(con, item) == "stale"
    assert stale_check(con, {"expected": {"chunk_ids": ["newid"]}}) == "ok"
    assert stale_check(con, {"expected": {"chunk_ids": ["x"], "must_contain": "absent"}}) == "missing"


def test_change_detection_per_class(con):
    con.execute(
        "INSERT INTO chunk_diffs VALUES ('A','P','1A','c1',0,'added',NULL,0.5,NULL,false), "
        "('A','P','1A','c2',1,'modified','p2',0.95,NULL,false)"
    )
    pairs = [
        {"accession": "A", "item": "1A", "chunk_id": "c1", "label": "added"},
        {"accession": "A", "item": "1A", "chunk_id": "c2", "label": "added"},
    ]
    cd = change_detection(con, pairs)
    assert cd["per_class"]["added"] == {"precision": 1.0, "recall": 0.5, "labeled": 2, "predicted": 1}


def test_label_pairs_never_labels_by_itself(con, tmp_path):
    con.execute("INSERT INTO chunks VALUES ('A','1A',0,'c1','new text',2), ('P','1A',0,'p1','old text',2)")
    con.execute("INSERT INTO chunk_diffs VALUES ('A','P','1A','c1',0,'modified','p1',0.91,0.5,false)")
    path = tmp_path / "labels.yaml"
    path.write_text("# header\n[]\n")
    assert label_session(con, 5, "Pranav", path, ask=lambda _: "s", show=lambda *_: None) == 0
    assert yaml.safe_load(path.read_text()) == []
    assert label_session(con, 5, "Pranav", path, ask=lambda _: "m", show=lambda *_: None) == 1
    saved = yaml.safe_load(path.read_text())
    assert saved[0]["label"] == "modified" and saved[0]["labeled_by"] == "Pranav"
    assert path.read_text().startswith("# header")


def test_committed_golden_items_are_honest_and_in_the_right_split():
    """Golden items: verifier named, AI verification labelled as such, file matches the fixed split rule.

    On 2026-12-14 Pranav asked Claude to do the verification, so items carry
    verified_by "claude (AI, not human-reviewed)". A human verifier writes their own name.
    """
    from fd.evals.golden import split_for

    for name, split in (("golden.yaml", "tuning"), ("holdout.yaml", "holdout")):
        for item in yaml.safe_load((REPO / "evals" / name).read_text()) or []:
            assert item["verified_by"] and item["verified_date"], item["id"]
            if "claude" in item["verified_by"].lower():
                assert "AI" in item["verified_by"] and "not human-reviewed" in item["verified_by"], item["id"]
            assert split_for(item["id"]) == split, f"{item['id']} is in the wrong file for the split rule"
    drafts = REPO / "evals" / "drafts.yaml"
    if drafts.exists():
        text = drafts.read_text()
        assert text.splitlines()[0].startswith("# UNVERIFIED: AI-drafted candidates.")
        for d in yaml.safe_load(text) or []:
            assert d.get("verified_by") is None and d.get("verified_date") is None


def test_gate_reads_only_timestamped_run_files(tmp_path):
    from fd.evals.gate import newest_results

    for name in ("20261214T150930.json", "20261214T160000.json", "pipeline_metrics.json", "threshold_sweep.json"):
        (tmp_path / name).write_text("{}")
    assert newest_results(tmp_path).name == "20261214T160000.json"
