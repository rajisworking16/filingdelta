"""Answer: cited Q&A over retrieved paragraphs, with refusals.

Flow:
1. Advice pre-filter (deterministic, before any retrieval or model call): questions asking
   whether to buy/sell/hold, for price targets or valuation opinions get a fixed refusal.
2. Retrieve top-k paragraphs (fd/retrieve.py).
3. Prompt: the paragraphs as numbered blocks [C1]..[Ck] with ticker, form, filed date, item
   and paragraph index. The model must answer only from them, cite block labels for every
   claim, quote numbers exactly, and refuse when the blocks don't contain the answer.
4. Ask for JSON {"refused": bool, "answer": str, "citations": ["C2", ...]} at temperature 0
   with a fixed seed. Malformed JSON: one retry, then a logged failure (never a crash).
5. Map labels back to (accession, item, para_idx, chunk_id, url) and run the deterministic
   checks in fd/citations/.

Not investment advice: the prompt forbids it and the pre-filter refuses it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

import duckdb

from fd import config, llm
from fd.citations.support import check_support
from fd.citations.validity import check_validity
from fd.retrieve import Hit, plan_query, search

ADVICE_REFUSAL = (
    "I can't help with investment decisions, price targets or valuation opinions. I can answer questions about "
    "what these companies' SEC filings say. Not investment advice."
)
ADVICE_PATTERNS = re.compile(
    r"\b(?:should|would|could|do|can) (?:i|we|you) (?:buy|sell|short|hold|invest)\b|"
    r"\b(?:buy|sell|short|hold)(?:ing)? (?:the |its |their )?(?:stock|shares?|position)\b|"
    r"\bis \w+(?: \w+)? a (?:good |great |bad )?(?:buy|sell|investment)\b|"
    r"\b(?:price target|target price|fair value of the (?:stock|shares)|intrinsic value)\b|"
    r"\b(?:under|over)valued\b|\bvaluation\b|\bgood investment\b|\bworth (?:buying|investing)\b|"
    r"\binvestment advice\b|\b(?:stock|share) price (?:prediction|forecast|go(?:ing)? (?:up|down))\b|"
    r"\bwill \w+(?: \w+)? (?:stock|shares) (?:go|rise|fall|drop)\b|\bbullish\b|\bbearish\b",
    re.I,
)
NO_CONTEXT_REFUSAL = "The retrieved filing paragraphs don't contain the answer, so I won't guess."

SYSTEM = (
    "You answer questions about US retailers' SEC 10-K and 10-Q filings using ONLY the numbered context blocks "
    "provided. Rules: (1) Every claim must cite the block labels it comes from, like [C2]. (2) Copy numbers exactly "
    "as written in the blocks. (3) If the blocks do not contain the answer, set refused to true. (4) Never give "
    "investment advice, recommendations, price targets, valuations or opinions about a stock. (5) Reply with JSON "
    'only: {"refused": true|false, "answer": "...", "citations": ["C1", ...]}.'
)


@dataclass
class AnswerResult:
    question: str
    refused: bool
    answer: str
    citations: list[dict] = field(default_factory=list)
    refusal_kind: str | None = None  # advice | no_context | model | None
    raw_output: str | None = None
    error: str | None = None
    plan_log: list[str] = field(default_factory=list)
    context: list[dict] = field(default_factory=list)
    validity: dict | None = None
    support: dict | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def is_advice_question(question: str) -> bool:
    return bool(ADVICE_PATTERNS.search(question))


def build_prompt(question: str, hits: list[Hit]) -> str:
    blocks = []
    for i, h in enumerate(hits, 1):
        status = f", change status: {h.status}" if h.status else ""
        blocks.append(
            f"[C{i}] {h.ticker} {h.form} filed {h.filed_date}, item {h.item}, paragraph {h.para_idx}{status}\n{h.text}"
        )
    return "Context blocks:\n\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}\nJSON answer:"


def parse_model_json(raw: str) -> dict:
    """Parse the model's JSON; tolerate code fences. Raises ValueError if unusable."""
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    data = json.loads(text)
    if not isinstance(data, dict) or "refused" not in data or "answer" not in data:
        raise ValueError("missing keys")
    cites = data.get("citations") or []
    if not isinstance(cites, list):
        raise ValueError("citations is not a list")
    return {"refused": bool(data["refused"]), "answer": str(data["answer"]), "citations": [str(c) for c in cites]}


def map_citations(labels: list[str], hits: list[Hit]) -> list[dict]:
    out = []
    for label in labels:
        m = re.fullmatch(r"\[?C(\d+)\]?", label.strip())
        idx = int(m.group(1)) - 1 if m else -1
        if 0 <= idx < len(hits):
            h = hits[idx]
            out.append(
                {
                    "label": f"C{idx + 1}",
                    "accession": h.accession,
                    "item": h.item,
                    "para_idx": h.para_idx,
                    "chunk_id": h.chunk_id,
                    "url": h.url,
                    "ticker": h.ticker,
                    "form": h.form,
                    "text": h.text,
                }
            )
        else:
            out.append(
                {
                    "label": label,
                    "accession": None,
                    "item": None,
                    "para_idx": None,
                    "chunk_id": None,
                    "url": None,
                    "ticker": None,
                    "form": None,
                    "text": None,
                }
            )
    return out


def finalize(con: duckdb.DuckDBPyConnection | None, result: AnswerResult) -> AnswerResult:
    """Run deterministic checks on a parsed answer (also used by CI replay without a model)."""
    if con is not None:
        result.validity = asdict(check_validity(con, result.citations))
    texts = [c["text"] for c in result.citations if c.get("text")]
    result.support = asdict(check_support(result.answer, texts, refused=result.refused))
    return result


def answer_from_raw(question: str, raw: str, hits: list[Hit]) -> AnswerResult:
    parsed = parse_model_json(raw)
    return AnswerResult(
        question=question,
        refused=parsed["refused"],
        answer=parsed["answer"],
        citations=[] if parsed["refused"] else map_citations(parsed["citations"], hits),
        refusal_kind="model" if parsed["refused"] else None,
        raw_output=raw,
    )


def ask(
    con: duckdb.DuckDBPyConnection,
    question: str,
    k: int = config.TOP_K,
    ticker: str | None = None,
    form: str | None = None,
    generate_fn: Callable[[str, str], str] | None = None,
    embed_fn: Callable[[list[str]], list[list[float]]] | None = None,
    backend: str = "ollama",
) -> AnswerResult:
    if is_advice_question(question):
        return AnswerResult(
            question,
            True,
            ADVICE_REFUSAL,
            refusal_kind="advice",
            plan_log=["advice pre-filter: refused before retrieval"],
        )
    plan = plan_query(con, question, ticker, form)
    hits = search(con, question, k=k, plan=plan, embed_fn=embed_fn)
    context = [{"label": f"C{i}", **asdict(h)} for i, h in enumerate(hits, 1)]
    if not hits:
        return AnswerResult(question, True, NO_CONTEXT_REFUSAL, refusal_kind="no_context", plan_log=plan.log)
    generate_fn = generate_fn or (lambda prompt, system: llm.generate(prompt, system, json_mode=True, backend=backend))
    prompt = build_prompt(question, hits)
    raw = None
    last_error = None
    for _attempt in range(2):  # one retry on malformed JSON
        raw = generate_fn(prompt, SYSTEM)
        try:
            result = answer_from_raw(question, raw, hits)
            break
        except (ValueError, json.JSONDecodeError) as exc:
            last_error = f"malformed model JSON: {exc}"
    else:
        result = AnswerResult(
            question,
            True,
            "The model returned malformed output twice; no answer.",
            refusal_kind="model_error",
            raw_output=raw,
            error=last_error,
        )
    result.plan_log = plan.log
    result.context = context
    return finalize(con, result)
