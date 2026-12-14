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
        typer.echo(
            f"citation support:  {'PASS' if s.get('supported') else 'FAIL ' + str(s.get('unsupported') or s.get('reason'))}"
        )
    typer.echo("plan: " + "; ".join(r.plan_log))
    typer.echo("\nNot investment advice. Research and portfolio project built on public SEC filings.")


@app.command()
def status() -> None:
    """Print pipeline counts from the database."""
    from fd.status import status_report

    typer.echo(status_report(_con()))


@app.command()
def evals() -> None:
    """Run local evals against Ollama (Tier 2)."""
    _todo("evals")


@app.command()
def gate() -> None:
    """CI eval gate (Tier 1): freshness + thresholds, no network."""
    _todo("gate")
