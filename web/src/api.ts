// Thin client for fd/api.py (proxied at /api by the Vite dev server). No logic here.

export type Citation = {
  label: string;
  accession: string | null;
  item: string | null;
  para_idx: number | null;
  ticker: string | null;
  form: string | null;
  url: string | null;
  text: string | null;
};

export type AskResult = {
  question: string;
  refused: boolean;
  refusal_kind: string | null;
  answer: string;
  citations: Citation[];
  validity: { valid: boolean; invalid: string[] } | null;
  support: { supported: boolean; unsupported: string[]; reason: string } | null;
  plan_log: string[];
  disclaimer: string;
};

export type Filing = {
  ticker: string;
  form: string;
  accession: string;
  filed_date: string;
  fiscal_period: string | null;
  url: string;
};

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

export async function ask(question: string): Promise<AskResult> {
  return json(await fetch("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  }));
}

export async function filings(): Promise<Filing[]> {
  return (await json<{ filings: Filing[] }>(await fetch("/api/filings"))).filings;
}

export async function report(accession: string): Promise<string> {
  return (await json<{ markdown: string }>(await fetch(`/api/report/${accession}`))).markdown;
}
