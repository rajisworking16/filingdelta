import { useEffect, useMemo, useState } from "react";
import Markdown from "react-markdown";
import { ask, filings, report, type AskResult, type Filing } from "./api";

const DISCLAIMER = "Not investment advice. Research and portfolio project built on public SEC filings.";

function Badge({ ok, label }: { ok: boolean; label: string }) {
  return <span className={`badge ${ok ? "ok" : "fail"}`}>{label}: {ok ? "pass" : "fail"}</span>;
}

function AskTab() {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<AskResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!question.trim()) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await ask(question));
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <form onSubmit={submit} className="ask">
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="What did Target add to its risk factors in its latest 10-K?"
          aria-label="Question"
        />
        <button disabled={busy}>{busy ? "Answering…" : "Ask"}</button>
      </form>
      {error && <p className="error">{error}</p>}
      {result && (
        <article className="answer">
          <p>{result.answer}</p>
          {result.refused ? (
            <p className="muted">Refused ({result.refusal_kind}).</p>
          ) : (
            <div className="badges">
              <Badge ok={!!result.validity?.valid} label="Citation validity" />
              <Badge ok={!!result.support?.supported} label="Citation support" />
              {result.support && !result.support.supported && (
                <span className="muted">Unsupported: {result.support.unsupported.join(", ") || result.support.reason}</span>
              )}
            </div>
          )}
          <ol className="citations">
            {result.citations.map((c) => (
              <li key={c.label}>
                <strong>[{c.label}]</strong> {c.ticker} {c.form} {c.accession}, item {c.item}, para {c.para_idx}{" "}
                {c.url && (
                  <a href={c.url} target="_blank" rel="noreferrer">
                    sec.gov
                  </a>
                )}
                {c.text && <blockquote>{c.text}</blockquote>}
              </li>
            ))}
          </ol>
        </article>
      )}
    </section>
  );
}

function ChangesTab() {
  const [all, setAll] = useState<Filing[]>([]);
  const [ticker, setTicker] = useState("");
  const [accession, setAccession] = useState("");
  const [markdown, setMarkdown] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    filings().then(setAll).catch((err) => setError(String(err)));
  }, []);
  const tickers = useMemo(() => [...new Set(all.map((f) => f.ticker))], [all]);
  const forTicker = all.filter((f) => f.ticker === ticker);

  useEffect(() => {
    if (!accession) return;
    report(accession).then(setMarkdown).catch((err) => setError(String(err)));
  }, [accession]);

  return (
    <section>
      <div className="pickers">
        <select value={ticker} onChange={(e) => { setTicker(e.target.value); setAccession(""); setMarkdown(""); }}>
          <option value="">Company…</option>
          {tickers.map((t) => <option key={t}>{t}</option>)}
        </select>
        <select value={accession} onChange={(e) => setAccession(e.target.value)} disabled={!ticker}>
          <option value="">Filing…</option>
          {forTicker.map((f) => (
            <option key={f.accession} value={f.accession}>
              {f.form} filed {f.filed_date} ({f.fiscal_period})
            </option>
          ))}
        </select>
      </div>
      {error && <p className="error">{error}</p>}
      {markdown && <article className="report"><Markdown>{markdown}</Markdown></article>}
    </section>
  );
}

export default function App() {
  const [tab, setTab] = useState<"ask" | "changes">("ask");
  return (
    <main>
      <header>
        <h1>FilingDelta</h1>
        <p className="disclaimer" role="note">{DISCLAIMER}</p>
        <nav>
          <button className={tab === "ask" ? "active" : ""} onClick={() => setTab("ask")}>Ask</button>
          <button className={tab === "changes" ? "active" : ""} onClick={() => setTab("changes")}>What changed</button>
        </nav>
      </header>
      {tab === "ask" ? <AskTab /> : <ChangesTab />}
      <footer className="disclaimer">{DISCLAIMER}</footer>
    </main>
  );
}
