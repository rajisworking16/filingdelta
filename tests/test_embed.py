"""Embedding cache: only misses are embedded; a new embed_spec makes everything a miss."""

import pytest

from fd import config, llm
from fd.embed import embed


class FakeEmbedder:
    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, texts):
        self.calls.append(list(texts))
        return [[float(len(t) % 7 + 1)] + [0.0] * (config.EMBED_DIM - 1) for t in texts]

    @property
    def n_texts(self):
        return sum(len(c) for c in self.calls)


def _seed(con):
    con.execute(
        "INSERT INTO filings (cik, ticker, form, accession) VALUES ('1','WMT','10-K','A1'), ('1','WMT','10-K','A2')"
    )
    rows = [
        ("A1", 0, "h1", "para one"),
        ("A1", 1, "h2", "para two"),
        ("A2", 0, "h1", "para one"),
        ("A2", 1, "h3", "new"),
    ]
    con.executemany("INSERT INTO chunks VALUES (?, '1A', ?, ?, ?, 2)", rows)


def test_embeds_distinct_misses_then_nothing(con):
    _seed(con)
    fake = FakeEmbedder()
    assert embed(con, embed_fn=fake, spec="m|search_document|v1") == {"considered": 3, "embedded": 3}
    assert fake.n_texts == 3  # h1 shared by two filings is embedded once
    fake2 = FakeEmbedder()
    assert embed(con, embed_fn=fake2, spec="m|search_document|v1") == {"considered": 3, "embedded": 0}
    assert fake2.n_texts == 0
    run = con.execute("SELECT rows_in, rows_out FROM pipeline_runs WHERE stage='embed' ORDER BY started_at").fetchall()
    assert run == [(3, 3), (3, 0)]


def test_new_spec_makes_everything_a_miss(con):
    _seed(con)
    embed(con, embed_fn=FakeEmbedder(), spec="m|search_document|v1")
    fake = FakeEmbedder()
    assert embed(con, embed_fn=fake, spec="m|search_document|v2")["embedded"] == 3
    assert con.execute("SELECT count(*) FROM embeddings").fetchone()[0] == 6


def test_batches(con):
    _seed(con)
    fake = FakeEmbedder()
    embed(con, embed_fn=fake, spec="s", batch_size=2)
    assert [len(c) for c in fake.calls] == [2, 1]


def test_prefixes_and_truncate_false(monkeypatch):
    sent = {}

    class Resp:
        status_code = 200

        def json(self):
            return {"embeddings": [[0.0] * config.EMBED_DIM]}

    def fake_post(url, json, timeout):
        sent.update(json)
        return Resp()

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    llm.embed(["hello"], kind="document")
    assert sent["input"] == ["search_document: hello"] and sent["truncate"] is False
    llm.embed(["what changed?"], kind="query")
    assert sent["input"] == ["search_query: what changed?"]
    with pytest.raises(ValueError):
        llm.embed(["x"], kind="other")


def test_spec_includes_model_prefix_version():
    assert config.embed_spec("search_document") == f"{config.EMBED_MODEL}|search_document|{config.EMBED_PREFIX_VERSION}"


@pytest.mark.ollama
def test_real_ollama_768_and_overlong_errors():
    assert len(llm.embed(["Walmart faces supply chain risk."])[0]) == 768
    with pytest.raises(llm.LLMError):
        llm.embed(["word " * 6000])
