"""Command-line entry point: `fd discover|fetch|parse|chunk|embed|diff|report|ask|status|evals|gate`.

Each command is a thin wrapper over a function in fd/. Logic lives in the modules,
not here, so the CLI and the optional API call the same code.
"""

from __future__ import annotations

import typer

app = typer.Typer(
    help="FilingDelta: SEC 10-K/10-Q change detection and cited Q&A. Not investment advice.", no_args_is_help=True
)

TickerOpt = typer.Option(None, "--ticker", "-t", help="Limit to one ticker, e.g. WMT")
FormOpt = typer.Option(None, "--form", "-f", help="Limit to one form: 10-K or 10-Q")


def _tickers(ticker: str | None) -> list[str]:
    from fd import config

    if ticker is None:
        return list(config.COMPANIES)
    t = ticker.upper()
    if t not in config.COMPANIES:
        raise typer.BadParameter(f"unknown ticker {ticker}; configured: {', '.join(config.COMPANIES)}")
    return [t]


def _con():
    from fd import config, db

    config.require_data_dir()
    return db.connect()


def _todo(name: str) -> None:
    typer.echo(f"{name}: not implemented yet")
    raise typer.Exit(1)


@app.command()
def discover(ticker: str | None = TickerOpt) -> None:
    """Read SEC submissions JSON and record the latest 10-K/10-Q filings."""
    from fd import http
    from fd.discover import discover as run

    con = _con()
    client = http.SecClient()
    for t, res in run(con, client, _tickers(ticker)).items():
        typer.echo(
            f"{t}: selected={res['selected']} new={res['new']} "
            f"amendments_excluded={res['amendments']} pages_read={res['pages']}"
        )
    typer.echo(f"SEC requests made: {http.REQUEST_COUNT}")


@app.command()
def fetch(ticker: str | None = TickerOpt) -> None:
    """Download filing documents into the raw cache (never re-downloads)."""
    from fd import http
    from fd.fetch import fetch as run

    con = _con()
    counts = run(con, http.SecClient(), _tickers(ticker))
    typer.echo(
        f"downloaded={counts['downloaded']} already_cached={counts['already_cached']} "
        f"quarantined={counts['quarantined']}"
    )
    typer.echo(f"SEC requests made: {http.REQUEST_COUNT}")


@app.command()
def parse(ticker: str | None = TickerOpt, form: str | None = FormOpt) -> None:
    """Extract Risk Factors and MD&A sections; quarantine failures."""
    from fd.parse.stage import parse as run

    counts = run(_con(), _tickers(ticker), [form] if form else None)
    typer.echo(f"filings={counts['filings']} sections={counts['sections']} quarantined={counts['quarantined']}")


@app.command()
def chunk(ticker: str | None = TickerOpt, form: str | None = FormOpt) -> None:
    """Split sections into paragraphs with content-hash ids."""
    from fd.chunk import chunk as run

    counts = run(_con(), _tickers(ticker), [form] if form else None)
    typer.echo(f"sections={counts['sections']} chunks={counts['chunks']}")


@app.command()
def embed(ticker: str | None = TickerOpt) -> None:
    """Embed chunks not yet in the embedding cache."""
    import time

    from fd.embed import embed as run

    t0 = time.time()

    def progress(done: int, total: int) -> None:
        if done == total or done % 320 == 0:
            typer.echo(f"  embedded {done}/{total} ({time.time() - t0:.0f}s)")

    counts = run(_con(), _tickers(ticker) if ticker else None, progress=progress)
    typer.echo(f"distinct chunks considered={counts['considered']} newly embedded={counts['embedded']}")


@app.command()
def diff(ticker: str | None = TickerOpt, form: str | None = FormOpt) -> None:
    """Compare each filing with the previous same-form filing."""
    from fd.diff import diff as run

    counts = run(_con(), _tickers(ticker), [form] if form else None)
    typer.echo(f"diffed={counts['diffed']} baseline={counts['baseline']} (filing/item pairs)")


@app.command()
def report(accession: str) -> None:
    """Print a Markdown 'what changed' report for one filing."""
    from fd.report import render_report

    typer.echo(render_report(_con(), accession))


@app.command()
def ask(
    question: str,
    ticker: str | None = TickerOpt,
    form: str | None = FormOpt,
    k: int = typer.Option(5, "--k", help="Paragraphs to retrieve"),
    as_json: bool = typer.Option(False, "--json", help="Print the full result as JSON"),
) -> None:
    """Answer a question from filings, with citations and checker results. Not investment advice."""
    import json

    from fd.answer import ask as run

    r = run(_con(), question, k=k, ticker=ticker, form=form)
    if as_json:
        typer.echo(json.dumps(r.to_dict(), indent=2, default=str))
        return
    typer.echo(f"\n{r.answer}\n")
    for c in r.citations:
        typer.echo(
            f"  [{c['label']}] {c['ticker']} {c['form']} {c['accession']} item {c['item']} "
            f"para {c['para_idx']}  {c['url']}"
        )
    if r.refused:
        typer.echo(f"\n(refused: {r.refusal_kind})")
    else:
        v = r.validity or {}
        s = r.support or {}
        typer.echo(f"\ncitation validity: {'PASS' if v.get('valid') else 'FAIL ' + str(v.get('invalid'))}")
        sup = "PASS" if s.get("supported") else "FAIL " + str(s.get("unsupported") or s.get("reason"))
        typer.echo(f"citation support:  {sup}")
    typer.echo("plan: " + "; ".join(r.plan_log))
    typer.echo("\nNot investment advice. Research and portfolio project built on public SEC filings.")


@app.command()
def status() -> None:
    """Print pipeline counts from the database."""
    from fd.status import status_report

    typer.echo(status_report(_con()))


@app.command()
def evals(
    record: int = typer.Option(0, "--record", help="Also record N draft items (and all verified items) for CI replay"),
    ragas: bool = typer.Option(False, "--ragas", help="Optional Ragas run (not implemented in v1)"),
) -> None:
    """Run local evals against Ollama (Tier 2). Writes evals/results/{timestamp}.json."""
    from fd.evals.run import run_evals, write_results

    if ragas:
        typer.echo("--ragas: not implemented in v1 (optional, never gating)")
    results = run_evals(_con(), record_drafts=record)
    path = write_results(results)
    c = results["counts"]
    typer.echo(f"wrote {path.relative_to(path.parents[2])}")
    typer.echo(
        f"verified items: tuning={c['verified_tuning']} holdout={c['verified_holdout']} stale={c['stale_items']}"
    )
    if c["verified_total"] == 0:
        typer.echo("eval metrics: null (0 verified items)")


@app.command()
def gate() -> None:
    """CI eval gate (Tier 1): freshness + thresholds, no network."""
    from fd.evals.gate import main

    raise typer.Exit(main())


@app.command()
def metrics() -> None:
    """Compute pipeline metrics from the database; write evals/results/pipeline_metrics.json."""
    import json

    from fd import config
    from fd.evals.run import git_commit, pipeline_runtime
    from fd.metrics import pipeline_metrics

    con = _con()
    m = pipeline_metrics(con)
    m["runtime"] = pipeline_runtime(con)
    m["git_commit"] = git_commit()
    out = config.EVALS_DIR / "results" / "pipeline_metrics.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(m, indent=2, default=str) + "\n")
    typer.echo(json.dumps(m, indent=2, default=str))
    typer.echo(f"wrote {out}")


@app.command("show-chunk")
def show_chunk(accession: str, item: str, para_idx: int) -> None:
    """Print one paragraph with its chunk_id and sec.gov link (for verifying golden items)."""
    con = _con()
    row = con.execute(
        "SELECT c.chunk_id, c.text, f.ticker, f.form, f.filed_date, f.url "
        "FROM chunks c JOIN filings f USING (accession) "
        "WHERE c.accession = ? AND c.item = ? AND c.para_idx = ?",
        [accession, item, para_idx],
    ).fetchone()
    if row is None:
        typer.echo("no such chunk")
        raise typer.Exit(1)
    cid, text, t, form, filed, url = row
    typer.echo(f"{t} {form} filed {filed}  {accession} item {item} para {para_idx}\nchunk_id: {cid}\n{url}\n\n{text}")


@app.command("label-pairs")
def label_pairs(
    n: int = typer.Option(20, "--n", help="Pairs to show this session"),
    labeled_by: str = typer.Option(..., "--by", prompt="Your name (stored as labeled_by)"),
) -> None:
    """Hand-label change-detection pairs. You type every label; nothing is labeled automatically."""
    from fd import config
    from fd.evals.label_pairs import label_session

    added = label_session(_con(), n, labeled_by, config.EVALS_DIR / "change_labels.yaml")
    typer.echo(f"saved {added} labels to evals/change_labels.yaml")
