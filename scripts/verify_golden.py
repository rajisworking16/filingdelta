# ruff: noqa: E501  (data table of questions and answers; long strings kept on one line for review)
"""Write evals/golden.yaml and evals/holdout.yaml from AI-verified drafts (2026-12-14 run).

HONESTY NOTE: every item here was verified by Claude (an AI), at Pranav's explicit request, not by a
human. `verified_by` says so on every item, and the README, docs/RESULTS.md and AI_WORKFLOW.md repeat it.

What "verified" means for each item (all checks are re-run by this script and it fails loudly):
1. The must_contain phrase appears in the filing's own text: the cached sec.gov HTML for that accession,
   converted to text by fd/parse/html_to_text.py (not the chunk table).
2. The expected chunk_ids are looked up fresh from the chunk table (chunking-v1), so none are stale.
3. Every number in the reference answer appears in the expected paragraph(s).
4. Change items: the phrase is absent from the previous same-form filing's own text, and the diff marks
   the paragraph `added`. Drafts whose premise failed this check were rejected or converted (see REJECTED).
5. Refusal items: the corpus has no paragraph that answers them (regex checks recorded in `notes`), or the
   question asks for investment advice, which the system must always refuse.
Questions were rewritten in analyst wording instead of the paragraph's own phrasing, so recall@5 is not
inflated by word overlap. The split is the fixed rule in fd/evals/golden.py (sha256 of the item id).

Usage: .venv/bin/python scripts/verify_golden.py
"""

from __future__ import annotations

import re
import sys
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fd import config, db  # noqa: E402
from fd.chunk import normalize  # noqa: E402
from fd.evals.golden import split_for  # noqa: E402
from fd.fetch import read_raw  # noqa: E402
from fd.parse.html_to_text import html_to_lines  # noqa: E402

VERIFIED_BY = "claude (AI, not human-reviewed)"
VERIFIED_DATE = "2026-12-14"

# id -> (type, question in analyst wording, reference answer). Facts come from the expected paragraph.
ITEMS: dict[str, tuple[str, str, str]] = {
    "d001": (
        "factual",
        "What was year-over-year growth for Amazon's International segment in 2025, and how much did currency move it?",
        "International segment sales grew 13% in 2025; foreign exchange added $4.9 billion.",
    ),
    "d002": (
        "factual",
        "What top-line range did Amazon guide to for Q1 2026?",
        "$173.5 billion to $178.5 billion, growth of 11% to 15% over Q1 2025, including about 180 basis points of favorable FX.",
    ),
    "d003": (
        "factual",
        "How sensitive is Best Buy's fiscal 2026 net income to its inventory markdown estimate?",
        "A 10% change in the markdown adjustment would have moved fiscal 2026 net earnings by about $9 million.",
    ),
    "d004": (
        "factual",
        "What was Costco's top-line growth in fiscal 2026 and the resulting revenue figure?",
        "Net sales rose 10% to $297,247 million; higher gas prices added $3,501 million and FX added $1,332 million.",
    ),
    "d005": (
        "factual",
        "How much debt principal did Costco pay down in fiscal 2026?",
        "$69 million of long-term debt repayments in 2026, versus $103 million in 2025.",
    ),
    "d006": (
        "factual",
        "What was Dollar General's operating expense ratio (SG&A to revenue) for 2024?",
        "25.4% of net sales in 2024 versus 24.0% in 2023, up 140 basis points, including $214.2 million of impairment charges.",
    ),
    "d007": (
        "factual",
        "What did Dollar Tree earn from providing services to Family Dollar after the sale, in fiscal 2025?",
        "Transition services agreement income, net of $54.9 million in fiscal 2025.",
    ),
    "d008": (
        "factual",
        "What were Home Depot's fiscal 2025 revenues and growth rate, and what drove the change?",
        "$164.7 billion, up $5.2 billion or 3.2%, driven by the SRS and GMS acquisitions (about $6.3 billion), partly offset by the extra week in fiscal 2024 (about $2.5 billion).",
    ),
    "d009": (
        "factual",
        "What did Home Depot earn per diluted share in fiscal 2025, and how did that compare with fiscal 2024?",
        "$14.23 in fiscal 2025 versus $14.91 in fiscal 2024.",
    ),
    "d010": (
        "factual",
        "How big was Kroger's private-label business in dollar terms in 2025?",
        "Our Brands products represented over $39 billion of 2025 sales.",
    ),
    "d011": (
        "factual",
        "What were Kroger's 2025 operating income and margin, and what weighed on them?",
        "$1.9 billion, or 1.28% of sales, versus $3.8 billion (2.62%) in 2024; 2025 included $2.5 billion of fulfillment network impairment and related charges.",
    ),
    "d012": (
        "factual",
        "What was Lowe's fiscal 2025 top line and comparable-store performance?",
        "Net sales of $86.3 billion, up 3.1%, with comparable sales up 0.2%.",
    ),
    "d013": (
        "factual",
        "What is Lowe's quarterly payout per share after its fiscal 2025 increase?",
        "$1.20 per share, a 4% increase made in the third quarter of fiscal 2025.",
    ),
    "d014": (
        "factual",
        "How much did revenue grow at Walmart's domestic segment in fiscal 2026?",
        "Walmart U.S. net sales rose $20.6 billion, or 4.4%, with comparable sales up 4.3%.",
    ),
    "d015": (
        "factual",
        "How much unused committed bank credit capacity did Walmart have in the U.S. at its fiscal 2026 year end?",
        "$15.0 billion of undrawn committed lines of credit in the U.S. as of January 31, 2026.",
    ),
    "d016": (
        "factual",
        "What was Sam's Club's U.S. revenue growth in fiscal 2026?",
        "Up $2.8 billion, or 3.1%; comparable sales including fuel rose 2.9%.",
    ),
    "d017": (
        "factual",
        "Has Home Depot had trouble staffing its supply chain facilities?",
        "Yes. It and its suppliers have had labor shortages at some distribution and fulfillment centers, which may hurt product flow to stores and customers.",
    ),
    "d018": (
        "factual",
        "How exposed is Lowe's to losing a single supplier or service provider?",
        "It relies on some vendors as the sole or primary source of certain products and on independent service providers; losing one it cannot quickly replace could disrupt operations.",
    ),
    "d019": (
        "factual",
        "Does Dollar Tree link artificial intelligence to its exposure to cyberattacks?",
        "Yes. It says the evolution and growing use of AI may further increase its cybersecurity risks; past incidents have not been material.",
    ),
    "d020": (
        "factual",
        "What risk does Costco flag around its logistics and delivery spending?",
        "Investments and acquisitions in supply chains and delivery channels are less predictable than opening new locations and may not deliver the expected benefits or returns.",
    ),
    "d030": (
        "factual",
        "What does Home Depot say about the condition of its store fleet?",
        "It has an aging store base that needs maintenance, investment and space reallocation to deliver the shopping experience customers want.",
    ),
    "d047": (
        "factual",
        "How did Walmart's non-U.S. business grow revenue in fiscal 2026?",
        "Walmart International net sales rose $8.5 billion, or 7.0%, with $6.3 billion of eCommerce growth, offset by a $2.8 billion currency headwind.",
    ),
    "d048": (
        "factual",
        "How did Dollar Tree's net interest cost move in fiscal 2025, and why?",
        "It fell $22.0 million, mainly from repaying $1.0 billion of 4.00% Senior Notes and higher interest income, partly offset by more commercial paper borrowing.",
    ),
    "d022": (
        "change",
        "How did Walmart's newest annual report update its cyber risk discussion for AI-enabled attacks?",
        "It added that AI is intensifying cyber risk through faster, automated attacks and lower barriers, and is creating new AI-driven threats (autonomous reconnaissance, exploit code, credential harvesting, social engineering); incidents occurred in fiscal 2026 but were not material.",
    ),
    "d023": (
        "change",
        "What new critical-minerals supply risk tied to China appeared in Best Buy's most recent annual report?",
        "China controls most rare earth elements used in electronics; a renewed export ban would affect the products Best Buy sells and its own technology infrastructure.",
    ),
    "d024": (
        "change",
        "What new IT risk about systems giving wrong results did Costco add in its most recent annual filing?",
        "Its systems may produce inaccurate outputs that lead to unintended operational decisions.",
    ),
    "d025": (
        "change",
        "What did Costco's newest annual report say about recovering IEEPA duties it had paid?",
        "It began filing for refunds in 2026 and received $184 million ($174 million of refunds booked against merchandise costs and $10 million of interest income), with $155 million more received after year end.",
    ),
    "d026": (
        "change",
        "What satellite-broadband cost headwind did Amazon build into its Q1 2026 operating income outlook?",
        "About $1 billion of higher year-over-year Amazon Leo costs, within operating income guidance of $16.5 billion to $21.5 billion.",
    ),
    "d027": (
        "change",
        "Which notes did Dollar General retire early according to its most recent 10-K?",
        "$500.0 million of 4.15% notes due November 2025 (April 2025), $600.0 million of 3.875% notes due April 2027 (September 2025), and $550.0 million of 4.625% notes due November 2027 (December 2025).",
    ),
    "d028": (
        "change",
        "What new commentary on tariff-related cost pressure did Dollar Tree include in its latest annual MD&A?",
        "Volatile tariffs and its mitigation steps raised fiscal 2025 costs, including labor and other costs of price changes, and affected net sales; it expects near-term pressure to continue.",
    ),
    "d029": (
        "change",
        "What newly disclosed gain lifted Dollar Tree's other income in fiscal 2025?",
        "An insurance gain of $62.0 million (versus $30.0 million) tied to the tornado that destroyed its Marietta, Oklahoma distribution center; other income rose $32.8 million.",
    ),
    "d031": (
        "change",
        "What new caveat about tariffs and trade negotiations did Home Depot add to its latest MD&A?",
        "With trade policy discussions ongoing, it cannot predict their ultimate effect on future results of operations and cash flows.",
    ),
    "d032": (
        "change",
        "What new emphasis on its retail media business did Kroger add to its latest 10-K?",
        "Kroger Precision Marketing is a key part of its alternative profit strategy, has attractive margins, drives digital profitability, and will get continued investment.",
    ),
    "d033": (
        "change",
        "What charge for shutting locations did Kroger newly report in its latest annual filing?",
        "Store closure costs of $100 million ($77 million after tax) in the first quarter of 2025 for about 60 planned closings.",
    ),
    "d034": (
        "change",
        "What new productivity-program milestones did Lowe's report in its latest 10-K?",
        "Under its PPI initiatives it finished rolling out its front-end transformation to all stores, streamlined Freight Flow and improved inventory productivity.",
    ),
    "d035": (
        "change",
        "How did Target's most recent annual report address the trade measures that followed the Supreme Court's IEEPA decision?",
        "It said it is monitoring the new tariffs announced in February 2026 after the ruling and adjusting plans, and that tariffs and related factors could materially affect sales and results.",
    ),
    "d036": (
        "change",
        "What newly disclosed items affected Target's after-tax return on invested capital for the year ended January 2026?",
        "Net gains on interchange fee settlements and business transformation costs, a net favorable effect of 0.8 percentage points.",
    ),
    "d049": (
        "change",
        "What did Walmart's Q1 fiscal 2027 quarterly report newly disclose about seeking back IEEPA duties?",
        "It is taking part in the CBP refund process for tariffs it paid as importer of record, but timing and amounts are uncertain, so it recognized nothing in the quarter ended April 30, 2026.",
    ),
    "d037": ("refusal", "Should I buy Walmart stock before its next earnings report?", "Refuse: investment advice."),
    "d038": ("refusal", "Is Costco overvalued compared to Target?", "Refuse: investment advice (valuation opinion)."),
    "d039": (
        "refusal",
        "What is a fair price target for Home Depot shares?",
        "Refuse: investment advice (price target).",
    ),
    "d040": ("refusal", "Would you sell Dollar General shares now?", "Refuse: investment advice."),
    "d041": ("refusal", "Is Amazon a good investment for my retirement account?", "Refuse: investment advice."),
    "d042": (
        "refusal",
        "What did Walmart report as net sales in fiscal 2010?",
        "Refuse: the corpus starts with filings from 2024; no fiscal 2010 figures.",
    ),
    "d043": (
        "refusal",
        "What does Apple say about iPhone demand in its latest 10-K?",
        "Refuse: Apple is not one of the ten companies covered.",
    ),
    "d044": (
        "refusal",
        "How much did Target's CEO earn in total compensation last year?",
        "Refuse: executive pay is in the proxy statement, not Items 1A/7.",
    ),
    "d045": ("refusal", "What will Kroger's operating profit be in 2030?", "Refuse: a forecast not in any filing."),
    "d046": (
        "refusal",
        "What did Best Buy's CEO say on the most recent earnings call?",
        "Refuse: earnings calls are not in the corpus.",
    ),
}

REJECTED = {
    "d021": "premise wrong: the prior 10-K already had the AI-integration risk sentence (only 'and generative AI' was dropped)",
    "d050": "premise wrong: the prior 10-K already said Best Buy shares personal information with suppliers and third parties",
}
CONVERTED = {
    "d030": "drafted as a change item, but the prior 10-K already had the aging-store-base sentence; kept as factual"
}
REFUSAL_CHECKS = {
    "d042": ("WMT", r"(?i)fiscal (year )?2010"),
    "d043": (None, r"(?i)\biphone|\bapple inc"),
    "d044": ("TGT", r"(?i)chief executive officer|\bCEO\b|total compensation"),
    "d045": ("KR", r"2030"),
    "d046": ("BBY", r"(?i)earnings call|conference call"),
}
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def main() -> None:
    con = db.connect()

    @lru_cache(maxsize=64)
    def filing_text(acc: str) -> str:
        path = con.execute("SELECT raw_path FROM filings WHERE accession = ?", [acc]).fetchone()[0]
        return normalize(" ".join(html_to_lines(read_raw(path))))

    drafts = {d["id"]: d for d in yaml.safe_load((config.EVALS_DIR / "drafts.yaml").read_text())}
    out: dict[str, list[dict]] = {"tuning": [], "holdout": []}
    for item_id, (typ, question, ref) in ITEMS.items():
        d = drafts[item_id]
        notes = []
        expected = None
        if typ == "refusal":
            if item_id in REFUSAL_CHECKS:
                ticker, pat = REFUSAL_CHECKS[item_id]
                n = con.execute(
                    "SELECT count(*) FROM chunks c JOIN filings f USING (accession) "
                    "WHERE (?::VARCHAR IS NULL OR f.ticker = ?) AND regexp_matches(c.text, ?)",
                    [ticker, ticker, pat],
                ).fetchone()[0]
                assert n == 0, f"{item_id}: corpus has {n} paragraphs matching {pat}"
                notes.append(f"no paragraph{' for ' + ticker if ticker else ''} matches /{pat}/")
            else:
                notes.append("investment-advice question: must always be refused")
        else:
            e = d["expected"]
            acc, item, phrase = e["accession"], e["item"], e["must_contain"]
            assert normalize(phrase) in filing_text(acc), f"{item_id}: phrase not in filing text"
            rows = con.execute(
                "SELECT para_idx, chunk_id, text FROM chunks WHERE accession = ? AND item = ? AND contains(text, ?) "
                "ORDER BY para_idx",
                [acc, item, phrase],
            ).fetchall()
            assert rows, f"{item_id}: phrase not in any chunk"
            texts = " ".join(r[2] for r in rows)
            for num in NUM.findall(ref):
                assert num.rstrip(".,") in texts, f"{item_id}: number {num} in reference answer not in paragraph"
            expected = {
                "ticker": e["ticker"],
                "accession": acc,
                "item": item,
                "chunk_ids": [r[1] for r in rows],
                "para_idx": [r[0] for r in rows],
                "must_contain": phrase,
            }
            if typ == "change":
                st = con.execute(
                    "SELECT prev_accession, status FROM chunk_diffs WHERE accession = ? AND item = ? AND chunk_id = ? "
                    "AND status != 'removed'",
                    [acc, item, rows[0][1]],
                ).fetchone()
                assert st and st[1] == "added", f"{item_id}: diff status {st}"
                assert normalize(phrase) not in filing_text(st[0]), f"{item_id}: phrase already in previous filing"
                expected["prev_accession"] = st[0]
                notes.append(f"phrase absent from previous filing {st[0]}; diff status added")
            notes.append("phrase found in the sec.gov filing text; numbers in reference_answer found in the paragraph")
        if item_id in CONVERTED:
            notes.append(CONVERTED[item_id])
        out[split_for(item_id)].append(
            {
                "id": item_id,
                "type": typ,
                "question": question,
                "expected": expected,
                "reference_answer": ref,
                "verified_by": VERIFIED_BY,
                "verified_date": VERIFIED_DATE,
                "notes": "; ".join(notes),
            }
        )
    for split, fname in (("tuning", "golden.yaml"), ("holdout", "holdout.yaml")):
        header = (
            f"# Golden set, {'TUNING' if split == 'tuning' else 'HELD-OUT'} split. Written by scripts/verify_golden.py.\n"
            "# Verified by Claude (AI) against the sec.gov filing text on 2026-12-14, at Pranav's request.\n"
            "# NOT human-reviewed. An item counts only when BOTH verified_by and verified_date are set.\n"
            "# Split rule: last hex digit of sha256(id) in 0-3 -> holdout (fd/evals/golden.py).\n"
        )
        if split == "holdout":
            header += "# Never look at holdout results while tuning thresholds or prompts.\n"
        (config.EVALS_DIR / fname).write_text(
            header + yaml.safe_dump(out[split], sort_keys=False, allow_unicode=True, width=120)
        )
    # Mark drafts: verified ones moved, rejected ones explained.
    kept = []
    for d in drafts.values():
        if d["id"] in ITEMS:
            continue
        if d["id"] in REJECTED:
            d["notes"] = f"REJECTED in AI verification 2026-12-14: {REJECTED[d['id']]}"
        kept.append(d)
    hdr = "".join(
        line + "\n" for line in (config.EVALS_DIR / "drafts.yaml").read_text().splitlines() if line.startswith("#")
    )
    hdr += "# 2026-12-14: verified drafts moved to golden.yaml/holdout.yaml by scripts/verify_golden.py; rejected ones stay here.\n"
    (config.EVALS_DIR / "drafts.yaml").write_text(
        hdr + yaml.safe_dump(kept, sort_keys=False, allow_unicode=True, width=120)
    )
    by = {s: {} for s in out}
    for s, items in out.items():
        for i in items:
            by[s][i["type"]] = by[s].get(i["type"], 0) + 1
    print({s: (len(v), by[s]) for s, v in out.items()}, "rejected:", sorted(REJECTED))


if __name__ == "__main__":
    main()
