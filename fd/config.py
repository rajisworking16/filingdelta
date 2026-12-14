"""Project configuration: companies, forms, target items, limits, model names, paths.

Everything tunable lives here so other modules don't hard-code numbers. Changing this
file changes the eval freshness hash (see fd/evals), which is intended: config changes
can change results.
"""

from __future__ import annotations

import os
from pathlib import Path

# --- Companies (CIKs from docs/SETUP_REPORT.md, sec.gov company_tickers.json) ---
COMPANIES: dict[str, int] = {
    "WMT": 104169,
    "TGT": 27419,
    "COST": 909832,
    "KR": 56873,
    "HD": 354950,
    "LOW": 60667,
    "AMZN": 1018724,
    "BBY": 764478,
    "DG": 29534,
    "DLTR": 935703,
}

# Company-name aliases for rule-based ticker detection in questions (fd/retrieve.py).
# Matched case-insensitively as whole words. Tickers themselves are matched only in
# UPPERCASE (so "low", "cost" and "hd" in ordinary English don't trigger a filter).
TICKER_ALIASES: dict[str, list[str]] = {
    "WMT": ["walmart", "wal-mart", "sam's club"],
    "TGT": ["target corp", "target corporation", "target's", "target"],
    "COST": ["costco"],
    "KR": ["kroger"],
    "HD": ["home depot"],
    "LOW": ["lowe's", "lowes", "lowe\u2019s"],
    "AMZN": ["amazon", "aws"],
    "BBY": ["best buy"],
    "DG": ["dollar general"],
    "DLTR": ["dollar tree", "family dollar"],
}

# --- Forms and how many of each to keep per company ---
FORMS: list[str] = ["10-K", "10-Q"]
KEEP_LATEST: dict[str, int] = {"10-K": 3, "10-Q": 4}

# Target items per form. 10-Q items are prefixed with their Part.
TARGET_ITEMS: dict[str, list[str]] = {
    "10-K": ["1A", "7"],
    "10-Q": ["I-2", "II-1A"],
}

# --- SEC fair access ---
MAX_RPS: float = 8.0  # token bucket refill rate; capacity is 1 (125 ms spacing)
HTTP_MAX_TRIES: int = 6
HTTP_BACKOFF_CAP_S: float = 60.0
HTTP_TIMEOUT_S: float = 60.0

# --- Parsing ---
MIN_SECTION_CHARS: int = 1500  # below this a section is "short" (ok_reference or item_empty)
REFERENCE_MAX_CHARS: int = 6000  # a short section may be ok_reference if it says "no material change"

# --- Chunking (frozen once golden items are verified; see docs/BUILD_GUIDE.md Step 3) ---
CHUNK_WORD_CAP: int = 300  # ~400 tokens, far under nomic-embed-text's 2048-token context
SHORT_LINE_WORDS: int = 25  # lines shorter than this merge into the next paragraph
RISK_HEADING_MAX_WORDS: int = 60  # Risk Factors only: one-sentence risk headings up to this long also merge
CHUNKING_VERSION: str = "v1"  # git tag chunking-v1 freezes these rules (docs/CHUNKING_REVIEW.md)

# --- Models (local Ollama by default) ---
OLLAMA_HOST: str = os.getenv("OLLAMA_HOST", "http://localhost:11434")
EMBED_MODEL: str = os.getenv("FD_EMBED_MODEL", "nomic-embed-text")
GEN_MODEL: str = os.getenv("FD_GEN_MODEL", "qwen2.5:7b")
EMBED_DIM: int = 768
EMBED_BATCH: int = 32
EMBED_PREFIX_VERSION: str = "v1"
GEN_SEED: int = 42
GEN_TEMPERATURE: float = 0.0
GROQ_MODEL: str = "llama-3.1-8b-instant"  # optional generation fallback, off by default


def embed_spec(kind: str = "search_document") -> str:
    """Cache key for vectors: model + prefix kind + version. Changing any part forces re-embed."""
    return f"{EMBED_MODEL}|{kind}|{EMBED_PREFIX_VERSION}"


# --- Diff ---
# Tuned 2026-12-14 on the TUNING split of evals/change_labels.yaml (47 AI-labeled pairs, not human-reviewed) with
# scripts/tune_threshold.py -> evals/results/sweeps/threshold_sweep_tuning.json. Macro F1 peaked at 0.81 (0.822) as a
# one-point spike; 0.85-0.86 is a plateau at 0.821, so 0.85 was chosen for stability. Holdout is reported by `fd evals`.
MODIFIED_THRESHOLD: float = 0.85
NEAR_MISS_MARGIN: float = 0.10  # lexical_ratio is recorded for pairs within this margin below the threshold

# --- Retrieval ---
TOP_K: int = 5

# --- Hardware note for eval results JSON (typed once, not measured) ---
HARDWARE_NOTE: str = "MacBook Air (Mac17,3), Apple M5, 24 GB RAM"

# --- Paths ---
REPO_ROOT: Path = Path(__file__).resolve().parent.parent
DATA_DIR: Path = Path(os.getenv("FD_DATA_DIR", REPO_ROOT / "data"))
RAW_DIR: Path = DATA_DIR / "raw"
SUBMISSIONS_DIR: Path = RAW_DIR / "submissions"
DB_PATH: Path = Path(os.getenv("FD_DB_PATH", DATA_DIR / "filingdelta.duckdb"))
EVALS_DIR: Path = REPO_ROOT / "evals"


def require_data_dir() -> Path:
    """Stop with a clear message if data/ doesn't resolve to an existing directory.

    Called by CLI commands (not at import), so tests on fixtures never need data/.
    """
    resolved = DATA_DIR.resolve()
    if not resolved.is_dir():
        raise SystemExit(
            f"data directory not found: {DATA_DIR} -> {resolved}. "
            "Create it (mkdir -p data/raw) or plug in the external drive it points to."
        )
    return resolved
