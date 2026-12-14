"""Deterministic citation checks: support, validity, and the no-LLM rule for fd/citations/."""

import re
from pathlib import Path

from fd.citations.support import check_support, numbers
from fd.citations.validity import check_validity

PARA = "Net sales increased $1.2 billion, or 4.7%, in fiscal 2026. We call this our “people-led, tech-powered” model."


def test_number_present_passes():
    assert check_support("Net sales rose $1.2 billion [C1].", [PARA]).supported


def test_number_wrong_fails_and_is_listed():
    r = check_support("Net sales rose $1.3 billion [C1].", [PARA])
    assert not r.supported and r.unsupported == ["$1.3 billion"]


def test_scale_word_matters():
    assert not check_support("Net sales rose $1.2 million [C1].", [PARA]).supported


def test_percent_and_word_percent_equivalent():
    assert check_support("Sales grew 4.7 percent [C1].", [PARA]).supported


def test_quoted_phrase_present_passes_absent_fails():
    assert check_support('Walmart calls it a "people-led, tech-powered" model [C1].', [PARA]).supported
    r = check_support('Walmart calls it a "customer-first omnichannel" model [C1].', [PARA])
    assert not r.supported and r.unsupported == ['"customer-first omnichannel"']


def test_non_refused_without_citations_fails():
    r = check_support("Walmart faces many risks.", [])
    assert not r.supported and "zero citations" in r.reason


def test_refused_passes():
    assert check_support("I can't answer that.", [], refused=True).supported


def test_citation_labels_are_not_numbers():
    assert check_support("Sales rose $1.2 billion [C1][C2].", [PARA]).supported


def test_number_canonical_forms():
    assert [c for _, c in numbers("$1,234.5 million and 36 basis points and 12%")] == ["1234.5|million", "36", "12|%"]


def test_validity_checks_chunk_exists_in_cited_filing(con):
    con.execute("INSERT INTO chunks VALUES ('A1', '1A', 3, 'h1', 'text', 1)")
    good = {"label": "C1", "accession": "A1", "item": "1A", "para_idx": 3, "chunk_id": "h1"}
    assert check_validity(con, [good]).valid
    wrong_filing = {**good, "accession": "A2"}
    invented = {"label": "C9", "accession": None, "item": None, "para_idx": None, "chunk_id": None}
    r = check_validity(con, [good, wrong_filing, invented])
    assert not r.valid and len(r.invalid) == 2


def test_no_llm_or_network_imports_in_citations():
    banned = re.compile(r"^\s*(?:from|import)\s+(?:fd\.llm|fd import llm|httpx|requests|ollama|groq|openai)\b", re.M)
    folder = Path(__file__).resolve().parent.parent / "fd" / "citations"
    files = list(folder.glob("*.py"))
    assert files
    for f in files:
        src = f.read_text()
        assert not banned.search(src), f"{f.name} imports an LLM/network module"
        assert "llm" not in re.findall(r"^\s*from fd import ([\w, ]+)", src, re.M), f.name
