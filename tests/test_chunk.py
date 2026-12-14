"""Chunking: normalization, content-hash ids, short-line merge, word cap, idempotency."""

from fd import config, db
from fd.chunk import (
    chunk,
    chunk_id,
    chunk_text,
    join_continuations,
    merge_short,
    normalize,
    split_long,
    split_sentences,
)

BODY = "Our business depends on suppliers delivering goods on time and at agreed costs across many markets " * 3


def test_curly_quotes_and_spaces_give_same_id():
    a = "We call this “Everyday Low Price” — it’s our  model. "
    b = 'We call this "Everyday Low Price" - it\'s our model.'
    assert normalize(a) == normalize(b)
    assert chunk_id(normalize(a)) == chunk_id(normalize(b))


def test_case_is_kept():
    assert chunk_id(normalize("Walmart Inc.")) != chunk_id(normalize("walmart inc."))


def test_chunk_id_is_sha256_hex():
    cid = chunk_id("abc")
    assert cid == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_short_heading_merges_into_following_paragraph():
    out = merge_short(["Supply chain disruptions could hurt us.", BODY.strip()])
    assert len(out) == 1 and out[0].startswith("Supply chain disruptions could hurt us. Our business")


def test_trailing_short_line_merges_into_previous():
    out = merge_short([BODY.strip(), "Short tail."])
    assert len(out) == 1 and out[0].endswith("Short tail.")


def test_long_paragraph_split_under_cap():
    sentence = "This is one sentence about risks that has exactly twelve words in it. "
    para = normalize(sentence * 80)  # ~960 words
    pieces = split_long(para, cap=config.CHUNK_WORD_CAP)
    assert len(pieces) > 1
    assert all(len(p.split()) <= config.CHUNK_WORD_CAP for p in pieces)
    assert " ".join(pieces) == para  # nothing lost or reordered


def test_giant_sentence_hard_split():
    para = " ".join(["word"] * 700)
    pieces = split_long(para, cap=300)
    assert [len(p.split()) for p in pieces] == [300, 300, 100]


def test_chunk_text_every_piece_under_cap():
    text = "\n".join(["Heading line.", BODY * 10, "Another heading.", BODY])
    assert all(len(p.split()) <= config.CHUNK_WORD_CAP for p in chunk_text(text))


def test_chunk_stage_idempotent(con):
    con.execute("INSERT INTO filings (cik, ticker, form, accession) VALUES ('1','WMT','10-K','A1')")
    con.execute("INSERT INTO sections VALUES ('A1','1A',?,1,'ok',0)", ["Heading.\n" + BODY + "\n" + BODY * 6])
    con.execute("INSERT INTO sections VALUES ('A1','7','x',1,'quarantined',0)")
    chunk(con, ["WMT"])
    first = db.table_rows(con, "chunks")
    chunk(con, ["WMT"])
    assert db.table_rows(con, "chunks") == first
    assert {r[1] for r in first} == {"1A"}  # quarantined section not chunked
    assert [r[2] for r in first] == list(range(len(first)))  # para_idx contiguous


def test_no_split_after_abbreviations():
    text = (
        "We discuss matters with the U.S. Environmental Protection Agency. Walmart Inc. operates stores. "
        "See Note No. 9 for details. J. Smith signed it."
    )
    assert split_sentences(text) == [
        "We discuss matters with the U.S. Environmental Protection Agency.",
        "Walmart Inc. operates stores.",
        "See Note No. 9 for details.",
        "J. Smith signed it.",
    ]


def test_page_break_continuations_rejoined():
    long_start = "Our business depends on many things including the ability to grow omni-"
    assert join_continuations([long_start, "channel retailing in every market."]) == [
        "Our business depends on many things including the ability to grow omni-channel retailing in every market."
    ]
    cut = " ".join(["word"] * 30) + " and the"
    assert join_continuations([cut, "Environmental Protection Agency said so."]) == [
        cut + " Environmental Protection Agency said so."
    ]
    # a short heading without a period is NOT a continuation target (merge_short handles it)
    assert join_continuations(["Strategic Risks", "Our strategy is described here."]) == [
        "Strategic Risks",
        "Our strategy is described here.",
    ]


# --- Long risk headings (chunking review before the chunking-v1 freeze) ---
LONG_HEADING = (
    "If the quality or safety of products offered for sale on our third-party marketplace fails to meet our "
    "customers' expectations or regulatory standards, we could lose customers and incur losses."
)


def test_long_risk_heading_detected():
    from fd.chunk import is_long_risk_heading

    assert len(LONG_HEADING.split()) >= config.SHORT_LINE_WORDS
    assert is_long_risk_heading(LONG_HEADING)
    assert not is_long_risk_heading(BODY.strip())  # several sentences: body text, not a heading


def test_long_risk_heading_merges_into_body_in_risk_items_only():
    text = LONG_HEADING + "\n" + BODY.strip()
    assert chunk_text(text, "1A")[0].startswith(LONG_HEADING + " ")
    assert len(chunk_text(text, "1A")) == 1
    assert chunk_text(text, "II-1A") == chunk_text(text, "1A")
    assert chunk_text(text, "7")[0] == LONG_HEADING  # MD&A keeps one-sentence paragraphs as they are
