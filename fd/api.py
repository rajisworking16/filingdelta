"""Optional HTTP API: thin wrappers over the same functions the CLI calls. No logic lives here.

    POST /ask                 {"question": "...", "ticker": null, "form": null} -> answer + citations + checks
    GET  /filings             filings with fiscal period and links
    GET  /report/{accession}  the Markdown "what changed" report

Run with `make api`. Local only (binds 127.0.0.1). Not investment advice.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from fd import config, db
from fd.answer import ask as answer_question
from fd.report import DISCLAIMER, render_report

app = FastAPI(title="FilingDelta", description=DISCLAIMER)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


def _con():
    config.require_data_dir()
    return db.connect()


class AskRequest(BaseModel):
    question: str
    ticker: str | None = None
    form: str | None = None


@app.post("/ask")
def ask(req: AskRequest) -> dict:
    result = answer_question(_con(), req.question, ticker=req.ticker, form=req.form)
    return {**result.to_dict(), "disclaimer": DISCLAIMER}


@app.get("/filings")
def filings() -> dict:
    rows = (
        _con()
        .execute(
            "SELECT ticker, form, accession, filed_date::VARCHAR, fiscal_period, url FROM filings "
            "WHERE raw_path IS NOT NULL ORDER BY ticker, filed_date DESC"
        )
        .fetchall()
    )
    keys = ["ticker", "form", "accession", "filed_date", "fiscal_period", "url"]
    return {"filings": [dict(zip(keys, r, strict=True)) for r in rows], "disclaimer": DISCLAIMER}


@app.get("/report/{accession}")
def report(accession: str) -> dict:
    try:
        markdown = render_report(_con(), accession)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"accession": accession, "markdown": markdown, "disclaimer": DISCLAIMER}
