"""Command-line entry point: `fd discover|fetch|parse|chunk|embed|diff|report|ask|status|evals|gate`.

Each command is a thin wrapper over a function in fd/. Logic lives in the modules,
not here, so the CLI and the optional API call the same code.
"""

from __future__ import annotations

import typer

app = typer.Typer(help="FilingDelta: SEC 10-K/10-Q change detection and cited Q&A. Not investment advice.",
                  no_args_is_help=True)

TickerOpt = typer.Option(None, "--ticker", "-t", help="Limit to one ticker, e.g. WMT")


def _todo(name: str) -> None:
    typer.echo(f"{name}: not implemented yet")
    raise typer.Exit(1)


@app.command()
def discover(ticker: str | None = TickerOpt) -> None:
    """Read SEC submissions JSON and record the latest 10-K/10-Q filings."""
    _todo("discover")


@app.command()
def fetch(ticker: str | None = TickerOpt) -> None:
    """Download filing documents into the raw cache (never re-downloads)."""
    _todo("fetch")


@app.command()
def parse(ticker: str | None = TickerOpt) -> None:
    """Extract Risk Factors and MD&A sections; quarantine failures."""
    _todo("parse")


@app.command()
def chunk(ticker: str | None = TickerOpt) -> None:
    """Split sections into paragraphs with content-hash ids."""
    _todo("chunk")


@app.command()
def embed(ticker: str | None = TickerOpt) -> None:
    """Embed chunks not yet in the embedding cache."""
    _todo("embed")


@app.command()
def diff(ticker: str | None = TickerOpt) -> None:
    """Compare each filing with the previous same-form filing."""
    _todo("diff")


@app.command()
def report(accession: str) -> None:
    """Print a Markdown 'what changed' report for one filing."""
    _todo("report")


@app.command()
def ask(question: str) -> None:
    """Answer a question from filings, with citations."""
    _todo("ask")


@app.command()
def status() -> None:
    """Print pipeline counts from the database."""
    _todo("status")


@app.command()
def evals() -> None:
    """Run local evals against Ollama (Tier 2)."""
    _todo("evals")


@app.command()
def gate() -> None:
    """CI eval gate (Tier 1): freshness + thresholds, no network."""
    _todo("gate")
