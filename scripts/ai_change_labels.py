# ruff: noqa: E501  (data table of labels; long reasons kept on one line for review)
"""Write evals/change_labels.yaml: change-detection labels made by Claude (AI), 2026-12-14.

HONESTY NOTE: Pranav asked Claude to do this labeling. Every label below is an AI judgement, not a
human one, and `labeled_by` says so. Not human-reviewed.

Sample: fd.evals.label_pairs.sample_pairs_by_similarity, a fixed-hash sample spread over the whole
similarity range (46 added/modified rows in 7 similarity bins, 7 removed, 7 unchanged), so the
MODIFIED_THRESHOLD can be tuned anywhere, not only near the 0.90 placeholder.

Label meaning (applied to the paragraph, whatever the diff matched it with):
- unchanged: identical text.
- modified: the paragraph is the same disclosure as one in the previous filing, edited (including a
  recurring line item rolled forward to new numbers or a new period).
- added: no paragraph in the previous filing carries this disclosure (mostly new content).
- removed: no paragraph in the current filing carries the previous paragraph's disclosure.
Each label was decided by reading the current paragraph, the previous filing's nearest paragraphs by
cosine similarity, and, where unclear, a text search of the other filing (noted in `reason`).

Usage: .venv/bin/python scripts/ai_change_labels.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fd import config, db  # noqa: E402
from fd.evals.label_pairs import sample_pairs_by_similarity  # noqa: E402

LABELED_BY = "claude (AI, not human-reviewed)"
LABELED_DATE = "2026-12-14"

LABELS: dict[str, tuple[str, str]] = {
    "cp_3a126dd5aa": ("added", "HD credit facilities: mostly the new Dec 2024 facility reduction; the renewal sentence rolled forward from a prior paragraph that has its own counterpart"),
    "cp_6f77e2b1c1": ("added", "DG: new WOTC expiration paragraph"),
    "cp_86720f54e6": ("added", "KR: new Giant Eagle merger announcement"),
    "cp_c3b83b95ae": ("added", "TGT: new 2024 accomplishment bullets (Target Plus, reimagined Target Circle)"),
    "cp_2792f38b9e": ("added", "DLTR: new paragraph on retaliatory tariffs"),
    "cp_3f49626048": ("modified", "BBY: rewritten lead-in of the exclusive-brand product risk; the old 'greater exposure to product-related risks' wording is gone from the current filing"),
    "cp_254bacf554": ("added", "BBY: new Best Buy Health goodwill impairment"),
    "cp_7eb8f3f4f6": ("modified", "KR: alternative-profit bullet rolled forward ($1.3B in 2023 -> $1.35B in 2024; prior filing para 17)"),
    "cp_4a524b946c": ("added", "KR: new Key Performance Indicators paragraph; the non-GAAP paragraph it resembles still exists separately"),
    "cp_5933f53588": ("added", "WMT: new AI-integration risk sentence (absent from the prior 10-K)"),
    "cp_f47aaf0f21": ("added", "LOW: new ROIC footnote on the Canadian sale (no such footnote in the prior 10-K)"),
    "cp_9e43ec5756": ("added", "BBY: new trade-restrictions sentence (absent from the prior 10-K)"),
    "cp_900cb13423": ("added", "DLTR: new tariff-refund reinvestment cost expectation"),
    "cp_473af81b78": ("added", "BBY: new 'operational efficiency' fiscal 2026 priority (no strategic-priority text in the prior 10-K)"),
    "cp_cbc8128eec": ("added", "WMT: one carried-over sentence plus a mostly new independent-contractor risk"),
    "cp_3178c70642": ("added", "LOW: new Total Home progress paragraph"),
    "cp_f5c19d837c": ("modified", "KR: recurring 'FIFO gross margin rate excluding fuel' paragraph rolled forward to the second quarter"),
    "cp_f6bcd970bf": ("added", "TGT: new Adjusted SG&A non-GAAP footnote (no Adjusted SG&A in the prior 10-Q)"),
    "cp_abc01c3d02": ("added", "BBY: new store-closure restructuring paragraph"),
    "cp_ecb2f293fd": ("modified", "KR: recurring OG&A adjusted-items bullet rolled forward to 2024"),
    "cp_6b309f25cb": ("modified", "HD: executive summary rolled forward to fiscal 2025"),
    "cp_10a8f399d9": ("added", "DLTR: new standalone TSA income section (prior 10-Q had TSA only in a bullet list that persists)"),
    "cp_469cc8c87c": ("modified", "TGT: recurring same-day fulfillment highlight bullet updated (60% -> 65%)"),
    "cp_5d08000334": ("modified", "DLTR: multi-price assortment / merchandising paragraph rewritten"),
    "cp_242c89a6be": ("added", "TGT: new litigation risk factor (absent from the prior 10-K)"),
    "cp_9f62ff62b4": ("modified", "BBY: Domestic revenue discussion rolled forward (prior filing para 20)"),
    "cp_179d31e418": ("modified", "LOW: recurring Interest - Net line item, new quarter"),
    "cp_91f64af562": ("modified", "DLTR: recurring interest expense line item, new year"),
    "cp_36aaa67275": ("modified", "TGT: recurring gross-margin driver bullets, new quarter"),
    "cp_db5b8f3f1b": ("modified", "AMZN: recurring International operating income explanation, new year"),
    "cp_c0dc1711d3": ("modified", "BBY: litigation/regulatory bullets edited"),
    "cp_c1fe22da37": ("modified", "DLTR: recurring highlight bullets, new year"),
    "cp_3134b86339": ("modified", "HD: department comparable sales sentence, new year"),
    "cp_eded1ff9da": ("modified", "DLTR: SG&A rate explanation, new year"),
    "cp_4934639cf1": ("modified", "TGT: recurring gross margin discussion (year-to-date block), new quarter"),
    "cp_11c05fbf59": ("modified", "BBY: non-GAAP reconciliation lead-in edited"),
    "cp_e2db7646f3": ("modified", "DLTR: Technology Investment paragraph rewritten"),
    "cp_08de1d5198": ("modified", "WMT: contingent liabilities sentence, prior sentence dropped"),
    "cp_07095a1f65": ("modified", "DG: tariff uncertainty paragraph updated with IEEPA refund claims"),
    "cp_cc66fe276a": ("modified", "HD: recurring financing activities paragraph, new year"),
    "cp_e8714c2612": ("modified", "WMT: recurring share repurchase paragraph, new period"),
    "cp_ec014a6868": ("modified", "COST: overview paragraph lightly edited"),
    "cp_386c8bb039": ("modified", "AMZN: recurring finance lease footnote, new years"),
    "cp_595713dbb7": ("modified", "WMT: recurring membership income paragraph, new period"),
    "cp_b6515b3033": ("modified", "LOW: recurring executive overview, new quarter"),
    "cp_b151ad276c": ("modified", "DLTR: results of operations definitions lightly edited"),
    "cp_29d2e4b283": ("modified", "KR: prior highlight bullets have a rolled-forward counterpart in the current filing (para 11)"),
    "cp_b1b2d0f9ea": ("removed", "BBY: trade-restrictions sentence dropped; its theme was folded into a rewritten geopolitical paragraph that has its own counterpart"),
    "cp_d4091edd68": ("modified", "BBY: warranty-exposure bullet rewritten into the 'greater exposure to product-related risks' list (current para 38)"),
    "cp_f755d22b5a": ("modified", "WMT: divestiture bullets; Asda/Seiyu dropped, Massmart bullet kept (current para 5)"),
    "cp_b74223770c": ("removed", "HD: SRS acquisition paragraph dropped; the GMS paragraph is a different deal"),
    "cp_9bf20f91a5": ("modified", "BBY: supply chain risk list re-split; its content persists (current paras 36-37)"),
    "cp_81f1b713db": ("modified", "DLTR: recurring investing-activities paragraph has a rolled-forward counterpart (current para 59)"),
    "cp_6585109045": ("unchanged", "identical text"),
    "cp_9416735a39": ("unchanged", "identical text"),
    "cp_adc75b6440": ("unchanged", "identical text"),
    "cp_84fe42b545": ("unchanged", "identical text"),
    "cp_a713592c5f": ("unchanged", "identical text"),
    "cp_0b04b55ff4": ("unchanged", "identical text"),
    "cp_420fadb8d0": ("unchanged", "identical text"),
}


def main() -> None:
    con = db.connect()
    sample = {p["id"]: p for p in sample_pairs_by_similarity(con, set())}
    missing = set(LABELS) - set(sample)
    assert not missing, f"labels for pairs not in the sample: {missing}"
    out = []
    for pid, (label, reason) in LABELS.items():
        p = sample[pid]
        out.append(
            {
                "id": pid,
                "accession": p["accession"],
                "prev_accession": p["prev_accession"],
                "item": p["item"],
                "chunk_id": p["chunk_id"],
                "prev_chunk_id": p["prev_chunk_id"],
                "similarity_at_labeling": None if p["similarity"] is None else round(p["similarity"], 4),
                "label": label,
                "reason": reason,
                "labeled_by": LABELED_BY,
                "labeled_date": LABELED_DATE,
            }
        )
    header = (
        "# Change-detection labels (added | removed | modified | unchanged). Written by scripts/ai_change_labels.py.\n"
        "# Labeled by Claude (AI) on 2026-12-14 at Pranav's request. NOT human-reviewed.\n"
        "# Only labels with labeled_by and labeled_date count. Split rule: same as the golden set (fd/evals/golden.py).\n"
    )
    (config.EVALS_DIR / "change_labels.yaml").write_text(
        header + yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=120)
    )
    print(f"wrote {len(out)} labels")


if __name__ == "__main__":
    main()
