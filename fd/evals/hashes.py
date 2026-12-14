"""Source hashes for the eval freshness check.

The results JSON records sha256 of the files that can change eval results. The CI gate
recomputes them; any mismatch means the results are stale. Content hashes, never file
timestamps (a fresh clone has new timestamps but the same content).
"""

from __future__ import annotations

import hashlib

from fd import config

HASHED_FILES = ["fd/answer.py", "fd/retrieve.py", "fd/embed.py", "fd/diff.py", "fd/config.py"]


def source_hashes() -> dict[str, str]:
    return {f: hashlib.sha256((config.REPO_ROOT / f).read_bytes()).hexdigest() for f in HASHED_FILES}
