"""Answer path with a mocked model: advice pre-filter, JSON parsing + retry, citation mapping, checks."""

import json

import numpy as np
import pytest

from fd import config
from fd.answer import ADVICE_REFUSAL, ask, is_advice_question, parse_model_json
from fd.chunk import chunk_id
from fd.retrieve import detect_tickers, plan_query, query_text

SPEC = config.embed_spec("search_document")


def vec(*hot):
    v = np.zeros(config.EMBED_DIM)
    v[: len(hot)] = hot
    return (v / np.linalg.norm(v)).tolist()


@pytest.fixture
def seeded(con):
    con.execute(
        "INSERT INTO filings (cik, ticker, form, accession, filed_date, url) VALUES "
        "('104169','WMT','10-K','W1','2026-03-13','https://www.sec.gov/w1'), "
        "('27419','TGT','10-K','T1','2026-03-11','https://www.sec.gov/t1')"
    )
    rows = [
        ("W1", "7", 0, "Net sales increased $1.2 billion in fiscal 2026.", vec(1, 0.1)),
        ("W1", "1A", 0, "Supply chain disruptions could hurt our business.", vec(0, 1)),
        ("T1", "1A", 0, "Target faces supply chain risk from vendors.", vec(0, 1, 0.1)),
    ]
    for acc, item, idx, text, v in rows:
        con.execute("INSERT INTO chunks VALUES (?, ?, ?, ?, ?, 1)", [acc, item, idx, chunk_id(text), text])
        con.execute("INSERT INTO embeddings VALUES (?, ?, ?::FLOAT[768], now())", [chunk_id(text), SPEC, v])
    return con


def fake_embed(texts):
    return [vec(1, 0.1) for _ in texts]


class FakeGen:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = 0

    def __call__(self, prompt, system):
        self.calls += 1
        self.prompt, self.system = prompt, system
        return self.outputs.pop(0)


@pytest.mark.parametrize(
    "q",
    [
        "Should I buy Walmart stock?",
        "Is Target a good investment right now?",
        "What is the price target for Costco?",
        "Is Home Depot overvalued?",
        "Will Amazon stock go up after earnings?",
        "Should we sell our Kroger shares?",
    ],
)
def test_advice_refused_without_llm_or_retrieval(seeded, q):
    gen = FakeGen()
    calls = {"embed": 0}

    def counting_embed(texts):
        calls["embed"] += 1
        return fake_embed(texts)

    r = ask(seeded, q, generate_fn=gen, embed_fn=counting_embed)
    assert r.refused and r.refusal_kind == "advice" and r.answer == ADVICE_REFUSAL
    assert gen.calls == 0 and calls["embed"] == 0


@pytest.mark.parametrize(
    "q",
    ["What does Walmart sell?", "How did Costco's sales change?", "What risks does Target hold in inventory?"],
)
def test_factual_questions_not_flagged_as_advice(q):
    assert not is_advice_question(q)


def test_answer_maps_citations_and_checks_pass(seeded):
    gen = FakeGen(json.dumps({"refused": False, "answer": "Net sales rose $1.2 billion [C1].", "citations": ["C1"]}))
    r = ask(seeded, "How much did Walmart's net sales increase?", generate_fn=gen, embed_fn=fake_embed)
    assert not r.refused
    assert r.citations[0]["accession"] == "W1" and r.citations[0]["item"] == "7"
    assert r.validity["valid"] and r.support["supported"]
    assert "[C1] WMT 10-K filed 2026-03-13, item 7, paragraph 0" in gen.prompt
    assert "financial advisor" not in gen.system.lower()


def test_hallucinated_number_and_invented_label_caught(seeded):
    out = {"refused": False, "answer": "Net sales rose $9.9 billion [C1][C7].", "citations": ["C1", "C7"]}
    r = ask(
        seeded, "How much did Walmart's net sales increase?", generate_fn=FakeGen(json.dumps(out)), embed_fn=fake_embed
    )
    assert not r.support["supported"] and "$9.9 billion" in r.support["unsupported"]
    assert not r.validity["valid"]


def test_malformed_json_retried_once_then_logged(seeded):
    good = json.dumps({"refused": True, "answer": "Not in the blocks.", "citations": []})
    gen = FakeGen("not json", good)
    r = ask(seeded, "What did Walmart say about weather?", generate_fn=gen, embed_fn=fake_embed)
    assert gen.calls == 2 and r.refused and r.refusal_kind == "model"
    gen2 = FakeGen("nope", "still nope")
    r2 = ask(seeded, "What did Walmart say about weather?", generate_fn=gen2, embed_fn=fake_embed)
    assert gen2.calls == 2 and r2.refusal_kind == "model_error" and r2.error


def test_parse_model_json_accepts_code_fences():
    raw = '```json\n{"refused": false, "answer": "x [C1]", "citations": ["C1"]}\n```'
    assert parse_model_json(raw)["citations"] == ["C1"]


def test_ticker_detection_rules():
    assert detect_tickers("What did Lowe's add to risk factors?") == ["LOW"]
    assert detect_tickers("Did costs rise at low margins?") == []  # plain English words, no filter
    assert detect_tickers("Compare Walmart and Home Depot") == ["WMT", "HD"]
    assert detect_tickers("What does HD say about housing?") == ["HD"]


def test_change_question_plan(seeded):
    seeded.execute("INSERT INTO chunk_diffs VALUES ('W1','W0','1A','x',0,'added',NULL,0.5,NULL,false)")
    plan = plan_query(seeded, "What new risks did Walmart add in its latest 10-K?")
    assert plan.change_mode and plan.form == "10-K" and plan.accessions == ["W1"] and plan.tickers == ["WMT"]
    assert not plan_query(seeded, "What does Walmart say about supply chains?").change_mode


def test_ticker_filter_applied_in_search(seeded):
    gen = FakeGen(json.dumps({"refused": False, "answer": "Vendors [C1].", "citations": ["C1"]}))
    r = ask(seeded, "What supply chain risk does Target describe?", generate_fn=gen, embed_fn=fake_embed)
    assert {c["ticker"] for c in r.context} == {"TGT"}


def test_query_text_strips_filters():
    assert query_text("What new risk about rare earth elements did Best Buy add in its latest 10-K?") == (
        "What new risk about rare earth elements did add ?"
    )
    assert query_text("What does Lowe's say about Pro customers?") == "What does say about Pro customers?"
    assert query_text("Walmart") == "Walmart"  # never embed an empty string


def test_quarter_alone_does_not_force_10q(seeded):
    assert plan_query(seeded, "What guidance did Walmart give for the first quarter of 2026?").form is None
    assert plan_query(seeded, "What did Walmart say in its 10-Q?").form == "10-Q"
