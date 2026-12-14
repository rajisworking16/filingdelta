"""Optional API: thin wrappers, disclaimer on every response, advice refused."""

import pytest
from fastapi.testclient import TestClient

from fd import api, db
from fd.report import DISCLAIMER


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "api.duckdb"
    con = db.connect(path)
    con.execute(
        "INSERT INTO filings (cik, ticker, form, accession, filed_date, url, raw_path, fiscal_period) VALUES "
        "('1','WMT','10-K','A1','2026-03-13','https://www.sec.gov/a1','x','FY2026 Q4')"
    )
    con.close()
    monkeypatch.setattr(api, "_con", lambda: db.connect(path))
    return TestClient(api.app)


def test_filings(client):
    body = client.get("/filings").json()
    assert body["filings"][0]["accession"] == "A1" and body["disclaimer"] == DISCLAIMER


def test_report_and_404(client):
    body = client.get("/report/A1").json()
    assert body["markdown"].rstrip().endswith(DISCLAIMER)
    assert client.get("/report/NOPE").status_code == 404


def test_ask_advice_refused_without_model(client):
    body = client.post("/ask", json={"question": "Should I buy Walmart stock?"}).json()
    assert body["refused"] and body["refusal_kind"] == "advice" and body["disclaimer"] == DISCLAIMER
