"""Step 4: the support bot as a LangGraph workflow with ONE bounded corrective step.

    start -> route ──escalate──────────────────────────────────────────► escalate ─┐
               │                                                                   │
               └─lookup/quote─► retrieve ─► grade ──answer──► generate ─► check ──ok──► finish
                                   ▲          ├──clarify──► generate                │
                                   │          ├──insufficient (1st)──► rewrite ─────┘(back to retrieve)
                                   │          └──insufficient (2nd) / budget ─► handoff ─► finish
                                   └──────────────────────── rewrite

Pattern: Advanced RAG + corrective step (not a free agent): the path is fixed except for one
retry, so cost, latency and behaviour stay predictable. Memory: a checkpointer keyed by
thread_id keeps the conversation (LangGraph thread-scoped state).

Try it:
    uv run python graph.py "How much to fix my screen?"
    uv run python graph.py "T-0082" --mode staff
    uv run python graph.py --chat           # multi-turn chat in the terminal (memory demo)
"""
from __future__ import annotations

import argparse
import csv
import re
import time
import uuid
from datetime import datetime
from typing import Literal, Optional, TypedDict

from pydantic import BaseModel, Field

import config
import prompts
import retrieve as R
import tools

MAX_REWRITES = 1          # the one corrective retry
DEADLINE_S = 30           # stop retrying after this many seconds; hand off instead
ESCALATIONS_CSV = config.DATA_DIR / "escalations.csv"

# Fast rules before any LLM call: refunds/complaints must never depend on a model's mood.
# Eval run 1: the router LLM escalated "the fan you replaced is grinding again, will I have to pay?"
# (a warranty question). Escalation is now decided ONLY by these deterministic rules.
ESCALATE_PATTERNS = re.compile(
    r"refund|money back|my money|chargeback|reimburs|compensat|complain|complaint|rude|"
    r"close my account|delete my account|change my (?:account|details)|"
    r"रिफंड|पैसे वापस|शिकायत|ਰਿਫੰਡ|ਪੈਸੇ ਵਾਪਸ|ਸ਼ਿਕਾਇਤ", re.I)


# ---------------------------------------------------------------------------
# Structured outputs (Pydantic): the model fills a form, code decides what happens next
# ---------------------------------------------------------------------------
# LLM output for step 1: intent (lookup / quote), language, clean question, items.
class Route(BaseModel):
    intent: Literal["lookup", "quote"]
    language: Literal["en", "hi", "pa"] = "en"
    standalone_question: str = Field(description="latest message rewritten to stand alone")
    items: list[tools.Item] = Field(default_factory=list,
                                    description="services to price; only for intent=quote")


# LLM output for the grade step: answer, clarify or insufficient.
class Sufficiency(BaseModel):
    verdict: Literal["answer", "clarify", "insufficient"]
    missing: str = Field(default="", description="what is missing, if anything")


# LLM output for the rewrite step: a better search question.
class Rewrite(BaseModel):
    query: str


# LLM output for the answer step: reply text + the ids it cited.
class Answer(BaseModel):
    text: str = Field(description="the reply to the customer, with [ID] citations inline")
    citations: list[str] = Field(description="every evidence id used, e.g. ['FAQ-08']")


# ---------------------------------------------------------------------------
# Graph state (one conversation thread; per-turn fields are reset in `start`)
# ---------------------------------------------------------------------------
# The shared notebook every step reads and writes while one question runs.
class State(TypedDict, total=False):
    question: str
    mode: str                                  # customer | staff
    thread_id: str
    history: list[tuple[str, str]]             # kept across turns by the checkpointer
    language: str
    intent: str
    standalone: str
    query: str                                 # what we actually searched with
    items: list[str]
    quote: Optional[dict]
    retrieval: Optional[dict]                  # trace of the LAST retrieval
    retrieval_first: Optional[dict]            # trace of the first retrieval (before rewrite)
    context_ids: list[str]
    attempts: int
    verdict: str
    missing: str
    answer: str
    citations: list[str]
    end_state: str        # answered | clarified | escalated_policy | handoff_no_evidence | escalated_check_failed
    llm_calls: int
    started: float
    timings_ms: dict


_DOCS: dict = {}   # doc_id -> Document for the current turn (not stored in state: keeps it serialisable)


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------
# Step 0: resets the per-question fields (keeps chat history).
def start(state: State) -> State:
    return {"attempts": 0, "quote": None, "retrieval": None, "retrieval_first": None,
            "context_ids": [], "citations": [], "answer": "", "end_state": "", "missing": "",
            "items": [], "llm_calls": 0, "started": time.perf_counter(), "timings_ms": {},
            "history": state.get("history", []), "mode": state.get("mode", "customer")}


# Step 1: escalation rules first, then the LLM decides intent and language.
def route(state: State) -> State:
    t0 = time.perf_counter()
    q = state["question"]
    history = "\n".join(f"{r}: {t}" for r, t in state["history"][-6:]) or "(none)"
    r: Route = config.ask_structured(Route, [("system", prompts.ROUTE_SYSTEM),
                                 ("human", f"History:\n{history}\n\nLatest message: {q}")])
    intent = "escalate" if ESCALATE_PATTERNS.search(q) else r.intent    # only rules can escalate
    return {"intent": intent, "language": r.language, "standalone": r.standalone_question or q,
            "query": r.standalone_question or q, "items": list(r.items),
            "llm_calls": state["llm_calls"] + 1,
            "timings_ms": {**state["timings_ms"], "route": _ms(t0)}}


# Step 2: hybrid search, plus the price calculator for quote questions.
def retrieve_node(state: State) -> State:
    t0 = time.perf_counter()
    res = R.retrieve(state["query"], mode=state["mode"], use_rerank=config.USE_RERANK)
    quote = state.get("quote")
    extra = []
    if state["intent"] == "quote" and state["items"]:
        quote = tools.quote_calculator(state["items"])
        chunks = R.get_chunks()
        have = {h.doc_id for h in res.final}
        extra = [chunks[s] for s in quote["sources"] if s not in have and s in chunks]
    _DOCS.clear()
    for h in res.final:
        _DOCS[h.doc_id] = h.doc
    for d in extra:                     # FAQs that state the quoted prices
        _DOCS[d.metadata["doc_id"]] = d
    out = {"retrieval": res.to_trace(), "context_ids": list(_DOCS), "quote": quote,
           "timings_ms": {**state["timings_ms"],
                          f"retrieve{state['attempts']}": _ms(t0)}}
    if state["attempts"] == 0:
        out["retrieval_first"] = out["retrieval"]
    return out


# Step 3: LLM checks if the evidence is enough to answer.
def grade(state: State) -> State:
    t0 = time.perf_counter()
    if not _DOCS:                                  # nothing survived the rerank floor: no LLM needed
        return {"verdict": "insufficient", "missing": "no relevant evidence",
                "timings_ms": {**state["timings_ms"], f"grade{state['attempts']}": _ms(t0)}}
    evidence = "\n".join(prompts.evidence_block(d) for d in _DOCS.values())
    if state.get("quote"):
        evidence += "\n<tool_result>\n" + tools.format_quote(state["quote"]) + "\n</tool_result>"
    s: Sufficiency = config.ask_structured(Sufficiency,
        [("system", prompts.GRADE_SYSTEM),
         ("human", f"Question: {state['standalone']}\n\nEvidence:\n{evidence}")])
    return {"verdict": s.verdict, "missing": s.missing, "llm_calls": state["llm_calls"] + 1,
            "timings_ms": {**state["timings_ms"], f"grade{state['attempts']}": _ms(t0)}}


# Step 3b: one retry with a better search question.
def rewrite(state: State) -> State:
    t0 = time.perf_counter()
    r: Rewrite = config.ask_structured(Rewrite,
        [("system", prompts.REWRITE_SYSTEM),
         ("human", f"Question: {state['standalone']}\nMissing: {state.get('missing', '')}")])
    return {"query": r.query, "attempts": state["attempts"] + 1,
            "llm_calls": state["llm_calls"] + 1,
            "timings_ms": {**state["timings_ms"], "rewrite": _ms(t0)}}


# Step 4: LLM writes the answer, citing only the evidence it was given.
def generate(state: State) -> State:
    t0 = time.perf_counter()
    task = prompts.TASK_CLARIFY if state["verdict"] == "clarify" else prompts.TASK_ANSWER
    user = prompts.answer_user_message(
        question=state["question"], language=state["language"], history=state["history"],
        docs=list(_DOCS.values()),
        tool_result=tools.format_quote(state["quote"]) if state.get("quote") else None, task=task)
    a: Answer = config.ask_structured(Answer,
        [("system", prompts.ANSWER_SYSTEM), ("human", user)])
    return {"answer": a.text, "citations": a.citations, "llm_calls": state["llm_calls"] + 1,
            "end_state": "clarified" if state["verdict"] == "clarify" else "answered",
            "timings_ms": {**state["timings_ms"], "generate": _ms(t0)}}


# Step 5: every cited id must be one we sent, otherwise hand off.
def citation_check(state: State) -> State:
    """Every id cited in the text or the list must be one we actually sent. Code, not a model."""
    cited = set(state["citations"]) | set(re.findall(r"\[((?:FAQ|T)-\d+[^\]]*)\]", state["answer"]))
    cited = {c.split(",")[0].strip() for c in cited}
    allowed = set(state["context_ids"])
    bad = sorted(c for c in cited if c not in allowed)
    if not cited or bad:
        return {"end_state": "escalated_check_failed",
                "missing": f"citation check failed: cited={sorted(cited)} not_in_context={bad}"}
    return {"citations": sorted(cited)}


# Refund / complaint (or failed check): create a ticket for a human.
def escalate(state: State) -> State:
    """Policy escalation (refund/complaint) or a failed check: record it, reply from a template."""
    end = state.get("end_state") or "escalated_policy"
    if end not in ("escalated_policy", "escalated_check_failed"):
        end = "escalated_policy"
    _record(state, end)
    msg = prompts.HANDOFF[end].get(state.get("language", "en"), prompts.HANDOFF[end]["en"])
    cites = []
    if end == "escalated_policy":
        cites = ["FAQ-49"] if re.search(r"complain|rude|शिकायत|ਸ਼ਿਕਾਇਤ", state["question"], re.I) else ["FAQ-20"]
        msg = msg.format(ids=cites[0])
    return {"end_state": end, "answer": msg, "citations": cites}


# Not enough evidence: say so honestly and hand off, never guess.
def handoff(state: State) -> State:
    """Not enough evidence after the one retry (or out of time): never guess, hand off politely."""
    _record(state, "handoff_no_evidence")
    msg = prompts.HANDOFF["handoff_no_evidence"].get(state.get("language", "en"))
    return {"end_state": "handoff_no_evidence", "answer": msg, "citations": []}


# Last step: save the turn to chat history and record the total time.
def finish(state: State) -> State:
    hist = state["history"] + [("user", state["question"]), ("assistant", state["answer"])]
    total = round((time.perf_counter() - state["started"]) * 1000, 1)
    return {"history": hist[-12:], "timings_ms": {**state["timings_ms"], "total": total}}


# ---------------------------------------------------------------------------
# Edges (all branching is plain Python on the state)
# ---------------------------------------------------------------------------
# Decides the next step after route: escalate or retrieve.
def after_route(state: State) -> str:
    return "escalate" if state["intent"] == "escalate" else "retrieve"


# Decides after grade: generate, rewrite once, or hand off.
def after_grade(state: State) -> str:
    if state["verdict"] in ("answer", "clarify"):
        return "generate"
    out_of_time = time.perf_counter() - state["started"] > DEADLINE_S
    if state["attempts"] < MAX_REWRITES and not out_of_time:
        return "rewrite"
    return "handoff"


# Decides after the citation check: finish or escalate.
def after_check(state: State) -> str:
    return "escalate" if state.get("end_state") == "escalated_check_failed" else "finish"


# Wires all the steps and decisions into one LangGraph flow.
def build_graph(checkpointer=None):
    from langgraph.graph import END, START, StateGraph

    g = StateGraph(State)
    for name, fn in [("start", start), ("route", route), ("retrieve", retrieve_node),
                     ("grade", grade), ("rewrite", rewrite), ("generate", generate),
                     ("check", citation_check), ("escalate", escalate),
                     ("handoff", handoff), ("finish", finish)]:
        g.add_node(name, fn)
    g.add_edge(START, "start")
    g.add_edge("start", "route")
    g.add_conditional_edges("route", after_route, {"escalate": "escalate", "retrieve": "retrieve"})
    g.add_edge("retrieve", "grade")
    g.add_conditional_edges("grade", after_grade,
                            {"generate": "generate", "rewrite": "rewrite", "handoff": "handoff"})
    g.add_edge("rewrite", "retrieve")
    g.add_edge("generate", "check")
    g.add_conditional_edges("check", after_check, {"escalate": "escalate", "finish": "finish"})
    g.add_edge("escalate", "finish")
    g.add_edge("handoff", "finish")
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer)


_APP = None


# Builds the graph once, with memory per conversation.
def get_app():
    """One compiled graph with in-memory conversation memory (per thread_id)."""
    global _APP
    if _APP is None:
        from langgraph.checkpoint.memory import InMemorySaver
        _APP = build_graph(InMemorySaver())
    return _APP


# Runs one question through the graph (same thread_id = same chat).
def ask(question: str, mode: str = "customer", thread_id: str | None = None) -> dict:
    """Run one turn. Same thread_id = same conversation (memory)."""
    thread_id = thread_id or str(uuid.uuid4())
    out = get_app().invoke({"question": question, "mode": mode, "thread_id": thread_id},
                           config={"configurable": {"thread_id": thread_id}})
    out["thread_id"] = thread_id
    return out


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
# Time since t0, in milliseconds.
def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


# Saves an escalation / hand-off to data/escalations.csv for the team.
def _record(state: State, end_state: str) -> None:
    """Append an escalation / hand-off record for the team (data/ is git-ignored)."""
    config.DATA_DIR.mkdir(exist_ok=True)
    new = not ESCALATIONS_CSV.exists()
    with ESCALATIONS_CSV.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "thread_id", "mode", "end_state", "question", "reason", "evidence_ids"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), state.get("thread_id", ""),
                    state.get("mode", ""), end_state, state["question"], state.get("missing", ""),
                    ";".join(state.get("context_ids", []))])


# Prints the answer and its details in the terminal.
def print_result(out: dict) -> None:
    print(f"\n[{out['end_state']}] lang={out.get('language')} intent={out.get('intent')} "
          f"attempts={out.get('attempts')} llm_calls={out.get('llm_calls')}")
    print(f"context: {out.get('context_ids')}  cited: {out.get('citations')}")
    print(f"timings(ms): {out.get('timings_ms')}")
    print(f"\nBOT: {out['answer']}\n")


# Command-line entry: one question, or --chat for a conversation.
def main():
    p = argparse.ArgumentParser(description="Ask the FixIt support bot")
    p.add_argument("question", nargs="?", default="")
    p.add_argument("--mode", default="customer", choices=["customer", "staff"])
    p.add_argument("--file", help="read the question from a UTF-8 file (Hindi/Punjabi in PowerShell)")
    p.add_argument("--chat", action="store_true", help="interactive multi-turn chat")
    a = p.parse_args()
    print(f"(loading models: {R.warm_up()} ms)")
    if a.chat:
        tid = str(uuid.uuid4())
        print(f"Chat started (thread {tid[:8]}, mode={a.mode}). Type 'quit' to stop.")
        while (q := input("YOU: ").strip()).lower() not in ("quit", "exit"):
            if q:
                print_result(ask(q, a.mode, tid))
        return
    if a.file:
        from pathlib import Path
        a.question = Path(a.file).read_text(encoding="utf-8").strip()
    print_result(ask(a.question, a.mode))


if __name__ == "__main__":
    main()
