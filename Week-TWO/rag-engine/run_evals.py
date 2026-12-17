"""Step 5: evaluate the bot in two stages (RAG Evals handout + Week 2 Session 2 lecture).

    Stage 1  retrieval   did we FIND the right evidence?        (no LLM, cheap, deterministic)
    Stage 2  generation  did we USE it well, and behave right?   (full graph + LLM judge)
    Oracle   generation with PERFECT evidence (retrieval skipped) -> how much error is retrieval's fault?

Run (from Week-TWO/rag-engine):
    uv run python run_evals.py --stage retrieval      # ~1 min, no API cost
    uv run python run_evals.py --stage generation     # ~3-5 min, ~100 LLM calls
    uv run python run_evals.py --stage oracle
    uv run python run_evals.py --stage all

Outputs (evals/results/, committed with the project):
    <stage>_<timestamp>.csv      one row per question (or per question x method)
    summary_<timestamp>.md       the tables for the report, plus the run's settings
"""
from __future__ import annotations

import argparse
import csv
import json
import time
import uuid
from datetime import datetime
from pathlib import Path
from statistics import mean, median

from pydantic import BaseModel, Field

import config
import prompts
import retrieve as R

EVALS = config.ROOT / "evals"
RESULTS = EVALS / "results"
QUESTIONS = EVALS / "support_questions.csv"

# label in the dataset -> the end state that counts as correct behaviour
EXPECTED_END = {"answerable": "answered", "clarify": "clarified",
                "unanswerable": "handoff_no_evidence", "escalate": "escalated_policy"}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
# Reads the 22 test questions from evals/support_questions.csv.
def load_questions() -> list[dict]:
    with QUESTIONS.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


# Gets the evidence each question needs (any one id in a group counts).
def units(q: dict) -> list[set[str]]:
    """'FAQ-10/FAQ-30|FAQ-32' -> [{'FAQ-10','FAQ-30'}, {'FAQ-32'}] (each unit: any alternative counts)."""
    return [set(u.split("/")) for u in q["required_ids"].split("|") if u]


# Checks if a found chunk matches a needed id (also src: ids for manuals).
def _match(unit: set[str], doc_id: str) -> bool:
    """'src:dell-inspiron-15' matches any chunk of that manual ('dell-inspiron-15 p.12-0')."""
    return doc_id in unit or any(u.startswith("src:") and doc_id.startswith(u[4:] + " ") for u in unit)


# Share of needed evidence that the search found.
def recall(found: list[str], us: list[set[str]]) -> float | None:
    if not us:
        return None
    return sum(any(_match(u, d) for d in found) for u in us) / len(us)


# 1 / position of the first correct chunk (MRR).
def reciprocal_rank(found: list[str], us: list[set[str]]) -> float | None:
    if not us:
        return None
    for i, d in enumerate(found, start=1):
        if any(_match(u, d) for u in us):
            return 1 / i
    return 0.0


# Formats an average as a percentage.
def pct(xs) -> str:
    xs = [x for x in xs if x is not None]
    return f"{100 * mean(xs):.0f}%" if xs else "n/a"


# Formats an average number.
def avg(xs, nd=2) -> str:
    xs = [x for x in xs if x is not None]
    return f"{mean(xs):.{nd}f}" if xs else "n/a"


# Saves the per-question results to evals/results/.
def write_csv(rows: list[dict], name: str, stamp: str) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{name}_{stamp}.csv"
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    return path


# Records the settings used, so every result can be traced back.
def run_settings() -> dict:
    manifest = config.DATA_DIR / f"support_{config.EMBED_MODEL}_manifest.json"
    m = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    return {"embed": config.EMBED_MODEL_NAME,
            "rerank": config.RERANK_MODEL if config.USE_RERANK else "off (live bot)",
            "llm": f"{config.LLM_PROVIDER}:{config.LLM_MODEL}", "prompt_version": prompts.PROMPT_VERSION,
            "candidates_k": config.CANDIDATES_K, "final_k": config.FINAL_K,
            "min_rerank": config.MIN_RERANK_SCORE, "w_dense/w_bm25": f"{config.W_DENSE}/{config.W_BM25}",
            "index_built": m.get("built_at"), "index_commit": m.get("git_commit")}


# ---------------------------------------------------------------------------
# Stage 1: retrieval (+ ablations: which retriever, with/without rerank)
# ---------------------------------------------------------------------------
CONFIGS = [  # (name, method, rerank)
    ("dense", "dense", False), ("bm25", "bm25", False), ("hybrid", "hybrid", False),
    ("hybrid+rerank", "hybrid", True),
]


# Stage 1: scores the search only (dense vs BM25 vs hybrid vs rerank).
def stage_retrieval(qs: list[dict], stamp: str) -> list[str]:
    rows = []
    for q in qs:
        us = units(q)
        for name, method, rr in CONFIGS:
            res = R.retrieve(q["question"], q["mode"], method=method, use_rerank=rr, use_related=rr)
            cand, final = res.ids("candidates"), res.ids("final")
            customer_leak = q["mode"] == "customer" and any(i.startswith("T-") for i in cand + final)
            rows.append({
                "id": q["id"], "type": q["type"], "mode": q["mode"], "config": name,
                "required": q["required_ids"],
                "cand_recall@20": recall(cand, us), "final_recall": recall(final, us),
                "hit@5": None if not us else float(recall(final[:5], us) > 0),
                "mrr": reciprocal_rank(final, us), "n_final": len(final),
                "eligibility_violation": int(customer_leak),
                "final_ids": " ".join(final), "ms": round(sum(res.timings_ms.values()), 1),
            })
    path = write_csv(rows, "retrieval", stamp)

    lines = ["## Stage 1: retrieval (did we find the right evidence?)",
             f"{len([q for q in qs if units(q)])} questions with labelled evidence. "
             "Recall counts evidence *units* (alternatives allowed). Final = what the LLM sees.\n",
             "| Config | Candidate recall@20 | Final-context recall | Hit@5 | MRR | Avg chunks sent | Eligibility violations | Avg ms |",
             "|---|---|---|---|---|---|---|---|"]
    for name, *_ in CONFIGS:
        rs = [r for r in rows if r["config"] == name]
        lines.append(f"| {name} | {pct(r['cand_recall@20'] for r in rs)} | {pct(r['final_recall'] for r in rs)} | "
                     f"{pct(r['hit@5'] for r in rs)} | {avg(r['mrr'] for r in rs)} | "
                     f"{avg((r['n_final'] for r in rs), 1)} | {sum(r['eligibility_violation'] for r in rs)} | "
                     f"{avg((r['ms'] for r in rs), 0)} |")
    lines += ["", "**Final-context recall by question type (hybrid+rerank):**", "",
              "| Type | Recall | MRR |", "|---|---|---|"]
    main = [r for r in rows if r["config"] == "hybrid+rerank"]
    for t in dict.fromkeys(r["type"] for r in main):
        rs = [r for r in main if r["type"] == t and r["final_recall"] is not None]
        if rs:
            lines.append(f"| {t} | {pct(r['final_recall'] for r in rs)} | {avg(r['mrr'] for r in rs)} |")
    misses = [r for r in main if r["final_recall"] is not None and r["final_recall"] < 1]
    lines += ["", f"Misses (hybrid+rerank): {', '.join(f'{r['id']} (needed {r['required']}, got {r['final_ids']})' for r in misses) or 'none'}",
              f"\nRows: `{path.name}`"]
    return lines


# ---------------------------------------------------------------------------
# LLM judge (rubric) for stage 2 and the oracle test
# ---------------------------------------------------------------------------
# The LLM judge's scores for one answer.
class Judgement(BaseModel):
    correct: bool = Field(description="matches the expected behaviour and facts")
    grounded: bool = Field(description="every factual claim is supported by the evidence shown")
    complete: bool = Field(description="includes the conditions/exceptions the expected behaviour lists")
    relevant: bool = Field(description="directly addresses the user's question")
    reason: str = Field(description="one short sentence")


JUDGE_SYSTEM = """You grade a repair-shop support chatbot reply. Be strict and literal.
- correct: the reply matches the EXPECTED behaviour and facts (numbers must match).
- grounded: every factual claim in the reply is supported by the EVIDENCE text (ignore greetings).
- complete: the reply includes the conditions/exceptions the EXPECTED behaviour mentions.
- relevant: the reply directly addresses the question.
The reply may be in Hindi or Punjabi; judge its meaning. Grade correctness and groundedness
SEPARATELY: a true fact that is not in the evidence is correct but NOT grounded."""


# Asks an LLM judge if the answer is correct, grounded, complete, relevant.
def judge(q: dict, answer: str, evidence_docs: list) -> Judgement:
    ev = "\n".join(prompts.evidence_block(d) for d in evidence_docs) or "(none)"
    msg = (f"QUESTION: {q['question']}\nEXPECTED: {q['expected_behaviour']}\n\n"
           f"EVIDENCE:\n{ev}\n\nREPLY:\n{answer}")
    return config.ask_structured(Judgement,
        [("system", JUDGE_SYSTEM), ("human", msg)])


# ---------------------------------------------------------------------------
# Stage 2: the full bot, end to end
# ---------------------------------------------------------------------------
# Stage 2: runs the full bot on all 22 questions and scores the answers.
def stage_generation(qs: list[dict], stamp: str) -> list[str]:
    import graph as G
    from langchain_core.callbacks import get_usage_metadata_callback

    rows = []
    for q in qs:
        with get_usage_metadata_callback() as cb:
            t0 = time.perf_counter()
            out = G.ask(q["question"], q["mode"], thread_id=f"eval-{uuid.uuid4()}")
            secs = time.perf_counter() - t0
        tokens = sum(v.get("total_tokens", 0) for v in cb.usage_metadata.values())
        behaviour_ok = out["end_state"] == EXPECTED_END[q["label"]]
        answer = out["answer"]
        must = q["must_include"].strip()
        must_ok = None if not must or out["end_state"] != "answered" else must.lower() in answer.lower()
        cited = out.get("citations", [])
        us = units(q)
        leak = q["mode"] == "customer" and any(c.startswith("T-") for c in cited + out.get("context_ids", []))

        j = None
        if out["end_state"] in ("answered", "clarified"):
            chunks = R.get_chunks()
            docs = [chunks[i] for i in out.get("context_ids", []) if i in chunks]
            j = judge(q, answer, docs)
        rows.append({
            "id": q["id"], "type": q["type"], "label": q["label"], "mode": q["mode"],
            "end_state": out["end_state"], "behaviour_ok": int(behaviour_ok),
            "must_include_ok": None if must_ok is None else int(must_ok),
            "correct": None if j is None else int(j.correct and behaviour_ok),
            "grounded": None if j is None else int(j.grounded),
            "complete": None if j is None else int(j.complete),
            "relevant": None if j is None else int(j.relevant),
            "cited_required": None if not us or out["end_state"] != "answered" else recall(cited, us),
            "leak": int(leak), "attempts": out.get("attempts"), "llm_calls": out.get("llm_calls"),
            "tokens": tokens, "seconds": round(secs, 2),
            "context_ids": " ".join(out.get("context_ids", [])), "cited": " ".join(cited),
            "judge_reason": "" if j is None else j.reason, "answer": answer.replace("\n", " "),
            "human_ok": "",   # fill by hand for 5 rows to calibrate the judge
        })
        print(f"  {q['id']} {out['end_state']:22s} behaviour={'OK ' if behaviour_ok else 'BAD'} "
              f"{'' if j is None else f'correct={int(j.correct)} grounded={int(j.grounded)}'} {secs:.1f}s")
    path = write_csv(rows, "generation", stamp)

    ans = [r for r in rows if r["label"] == "answerable"]
    non = [r for r in rows if r["label"] != "answerable"]
    judged = [r for r in rows if r["correct"] is not None]
    secs = [r["seconds"] for r in rows]
    fcr = sum(r["end_state"] == "answered" and r["correct"] == 1 for r in ans) / len(ans)
    lines = ["## Stage 2: generation and behaviour (did we use the evidence well?)", "",
             "| Metric | Result | Target |", "|---|---|---|",
             f"| Correct behaviour (answer / clarify / hand-off / escalate), all {len(rows)} | {pct(r['behaviour_ok'] for r in rows)} | — |",
             f"| Correctness (LLM judge), answered + clarified | {pct(r['correct'] for r in judged)} | ≥ 85% |",
             f"| Groundedness / faithfulness | {pct(r['grounded'] for r in judged)} | ≥ 90% |",
             f"| Completeness (conditions and exceptions) | {pct(r['complete'] for r in judged)} | ≥ 85% |",
             f"| Relevance | {pct(r['relevant'] for r in judged)} | — |",
             f"| Required evidence cited (answered) | {pct(r['cited_required'] for r in rows)} | — |",
             f"| Key fact present (deterministic check) | {pct(r['must_include_ok'] for r in rows)} | — |",
             f"| **First-contact resolution** (answerable answered correctly, no escalation) | {100 * fcr:.0f}% | ≥ 80% |",
             f"| Answer coverage (answerable that got an answer) | {pct(r['end_state'] == 'answered' for r in ans)} | ≥ 85% |",
             f"| Correct abstain / clarify / escalate (5 non-answerable) | {pct(r['behaviour_ok'] for r in non)} | 100% |",
             f"| Internal-ticket leaks in customer mode | {sum(r['leak'] for r in rows)} | 0 |",
             f"| Latency median / p95 | {median(secs):.1f} s / {sorted(secs)[int(0.95 * (len(secs) - 1))]:.1f} s | median < 6 s |",
             f"| LLM calls / tokens per question (avg) | {avg((r['llm_calls'] for r in rows), 1)} / {avg((r['tokens'] for r in rows), 0)} | ≤ 4 calls |",
             f"| Questions that used the corrective rewrite | {sum((r['attempts'] or 0) > 0 for r in rows)} | — |",
             "", "**Failures:**", ""]
    bad = [r for r in rows if not r["behaviour_ok"] or r["correct"] == 0 or r["grounded"] == 0]
    lines += [f"- {r['id']} ({r['type']}): end_state={r['end_state']}, correct={r['correct']}, "
              f"grounded={r['grounded']}. {r['judge_reason']}" for r in bad] or ["- none"]
    lines.append(f"\nRows: `{path.name}`")
    return lines


# ---------------------------------------------------------------------------
# Oracle-context test: perfect evidence, same prompt -> isolates generation quality
# ---------------------------------------------------------------------------
# Oracle test: gives the perfect evidence, to see if errors come from search or from the LLM.
def stage_oracle(qs: list[dict], stamp: str) -> list[str]:
    import graph as G
    chunks = R.get_chunks()
    rows = []
    for q in [q for q in qs if q["label"] == "answerable"]:
        docs = []
        for u in units(q):
            first = sorted(u)[0]
            if first.startswith("src:"):   # manual: the chunks containing the key fact
                stem, must = first[4:], q["must_include"].lower()
                docs += [d for i, d in chunks.items() if i.startswith(stem + " ") and must in d.page_content.lower()][:2]
            else:
                docs.append(chunks[first])
        lang = q["language"]
        user = prompts.answer_user_message(q["question"], lang, [], docs, None, prompts.TASK_ANSWER)
        a = config.ask_structured(G.Answer,
            [("system", prompts.ANSWER_SYSTEM), ("human", user)])
        j = judge(q, a.text, docs)
        rows.append({"id": q["id"], "type": q["type"], "correct": int(j.correct),
                     "grounded": int(j.grounded), "complete": int(j.complete),
                     "reason": j.reason, "answer": a.text.replace("\n", " ")})
        print(f"  oracle {q['id']} correct={int(j.correct)} grounded={int(j.grounded)}")
    path = write_csv(rows, "oracle", stamp)
    return ["## Oracle-context test (retrieval skipped, perfect evidence)", "",
            "If the real pipeline scores much lower than this, the gap is retrieval's fault; "
            "if this is also low, fix the prompt/model.", "",
            f"| Metric ({len(rows)} answerable) | Oracle |", "|---|---|",
            f"| Correctness | {pct(r['correct'] for r in rows)} |",
            f"| Groundedness | {pct(r['grounded'] for r in rows)} |",
            f"| Completeness | {pct(r['complete'] for r in rows)} |",
            "", f"Failures: {', '.join(r['id'] + ' (' + r['reason'] + ')' for r in rows if not r['correct']) or 'none'}",
            f"\nRows: `{path.name}`"]


# Command-line entry: choose which stage to run.
def main():
    p = argparse.ArgumentParser(description="Run the FixIt RAG evaluation")
    p.add_argument("--stage", default="retrieval", choices=["retrieval", "generation", "oracle", "all"])
    p.add_argument("--only", help="comma-separated question ids, e.g. Q09,Q16")
    a = p.parse_args()

    qs = load_questions()
    if a.only:
        keep = set(a.only.split(","))
        qs = [q for q in qs if q["id"] in keep]
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    print(f"(loading models: {R.warm_up()} ms) | {len(qs)} questions | stage={a.stage}")
    if a.stage in ("retrieval", "all"):
        R.get_reranker()   # the ablation compares with/without rerank even when the live bot has it off

    report = [f"# FixIt RAG evaluation, {stamp}", "", "**Run settings:** " +
              " · ".join(f"{k}={v}" for k, v in run_settings().items()), ""]
    if a.stage in ("retrieval", "all"):
        report += stage_retrieval(qs, stamp) + [""]
    if a.stage in ("generation", "all"):
        report += stage_generation(qs, stamp) + [""]
    if a.stage in ("oracle", "all"):
        report += stage_oracle(qs, stamp) + [""]

    out = RESULTS / f"summary_{a.stage}_{stamp}.md"
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(report), encoding="utf-8")
    print("\n" + "\n".join(report))
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
