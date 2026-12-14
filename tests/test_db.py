"""Schema creation and key choices."""

import duckdb
import pytest

from fd import db


def test_schema_creates_all_tables(con):
    names = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    assert {"filings", "sections", "quarantine", "chunks", "embeddings", "chunk_diffs", "pipeline_runs"} <= names


def test_connect_is_idempotent(tmp_path):
    p = tmp_path / "x.duckdb"
    db.connect(p).close()
    con = db.connect(p)  # second open must not fail or duplicate anything
    assert con.execute("SELECT count(*) FROM filings").fetchone()[0] == 0


def test_chunks_allow_same_chunk_id_in_two_filings(con):
    con.execute("INSERT INTO chunks VALUES ('a1','1A',0,'h','t',1), ('a2','1A',0,'h','t',1)")
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO chunks VALUES ('a1','1A',0,'other','t',1)")


def test_embedding_vector_is_fixed_size(con):
    con.execute("INSERT INTO embeddings VALUES ('h', 'spec', ?::FLOAT[768], now())", [[0.1] * 768])
    sim = con.execute("SELECT array_cosine_similarity(vector, vector) FROM embeddings").fetchone()[0]
    assert sim == pytest.approx(1.0)
