"""Step 6: FixIt Tech Repairs support chat (Streamlit UI over graph.py).

Run (from Week-TWO/rag-engine):
    uv run streamlit run app.py

Design: a friendly repair-shop chat that works on phones and desktops.
  * Customer mode: clean chat, tap-to-ask suggestions, source chips, quote and escalation cards,
    thumbs up/down feedback (saved to data/feedback.csv: an end-to-end quality signal).
  * Staff mode: same chat plus internal tickets and a "how this answer was made" trace.
"""
from __future__ import annotations

import csv
import html
import re
import uuid
from datetime import datetime

import streamlit as st

import config
import graph as G
import retrieve as R

st.set_page_config(page_title="FixIt Support", page_icon="🔧", layout="centered",
                   initial_sidebar_state="collapsed")

FEEDBACK_CSV = config.DATA_DIR / "feedback.csv"

STATUS = {   # end_state -> (label, css class)
    "answered": ("Answered from our help docs", "ok"),
    "clarified": ("Quick question for you", "ask"),
    "handoff_no_evidence": ("Passed to a technician", "hand"),
    "escalated_policy": ("Sent to our service manager", "esc"),
    "escalated_check_failed": ("Passed to a technician", "hand"),
}

SUGGESTIONS = {
    "customer": ["💻 How much to fix my screen?", "🔋 Phone battery + data transfer price?",
                 "🛡️ Is my repair under warranty?", "🔥 My laptop gets really hot",
                 "🕘 When are you open on Saturday?", "💬 मेरी फ़ोन की बैटरी जल्दी खत्म होती है"],
    "staff": ["🎫 What was done for T-0082?", "🔎 T-0109 how much did we charge?",
              "🔥 Overheating fixes on HP Pavilion?", "📦 Past data recovery jobs on damaged drives"],
}

# ---------------------------------------------------------------------------
# Look and feel (CSS). Colours: teal = trust/tech, amber = warm/human; responsive below 640px.
# ---------------------------------------------------------------------------
st.markdown("""
<style>
:root { --teal:#0f766e; --teal-2:#14b8a6; --amber:#f59e0b; --ink:#0f172a; --muted:#64748b;
        --card:#ffffff; --line:#e2e8f0; --bg:#f6f8fb; }
.stApp { background: radial-gradient(1200px 500px at 10% -10%, #e6fffb 0%, transparent 60%),
                     radial-gradient(900px 400px at 110% 0%, #fff7e6 0%, transparent 55%), var(--bg); }
.block-container { padding-top: 1.2rem; padding-bottom: 7rem; max-width: 820px; }
header[data-testid="stHeader"] { background: transparent; }

.hero { background: linear-gradient(135deg, var(--teal) 0%, #115e59 60%, #134e4a 100%);
        color: #fff; border-radius: 22px; padding: 22px 24px; position: relative; overflow: hidden;
        box-shadow: 0 10px 30px rgba(15,118,110,.25); margin-bottom: 14px; }
.hero:after { content:"🔧"; position:absolute; right:-10px; bottom:-28px; font-size:120px; opacity:.12;
              transform: rotate(-18deg); }
.hero h1 { font-size: 1.65rem; margin: 0 0 4px 0; color:#fff; letter-spacing:-.02em; }
.hero p { margin: 0; opacity: .92; font-size: .98rem; }
.hero .row { display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }
.hero .tag { background: rgba(255,255,255,.14); border:1px solid rgba(255,255,255,.22);
             padding: 4px 10px; border-radius: 999px; font-size: .82rem; white-space: nowrap; }
.hero .tag.live:before { content:""; display:inline-block; width:8px; height:8px; border-radius:50%;
             background:#4ade80; margin-right:6px; box-shadow:0 0 0 3px rgba(74,222,128,.25); }
.staffband { background: repeating-linear-gradient(45deg,#fef3c7,#fef3c7 10px,#fde68a 10px,#fde68a 20px);
             color:#78350f; border-radius:12px; padding:8px 12px; font-weight:600; font-size:.88rem;
             margin-bottom: 10px; border:1px solid #fcd34d; }

.pill { display:inline-flex; align-items:center; gap:6px; font-size:.78rem; font-weight:600;
        padding:3px 10px; border-radius:999px; margin: 2px 0 8px 0; }
.pill.ok   { background:#dcfce7; color:#166534; }   .pill.ok:before   { content:"✓"; }
.pill.ask  { background:#e0f2fe; color:#075985; }   .pill.ask:before  { content:"?"; }
.pill.hand { background:#f1f5f9; color:#334155; }   .pill.hand:before { content:"→"; }
.pill.esc  { background:#fef3c7; color:#92400e; }   .pill.esc:before  { content:"✉"; }

.sources { display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }
.src { font-size:.76rem; background:#f8fafc; border:1px solid var(--line); color:var(--ink);
       padding:3px 9px; border-radius:8px; cursor:help; }
.src b { color: var(--teal); }

.card { background:var(--card); border:1px solid var(--line); border-radius:16px; padding:14px 16px;
        margin-top:10px; box-shadow: 0 2px 10px rgba(15,23,42,.05); }
.receipt { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:.86rem; }
.receipt .line span:last-child, .receipt .total span:last-child { white-space: nowrap; }
.receipt .line { display:flex; justify-content:space-between; gap:12px; padding:3px 0;
                 border-bottom:1px dashed var(--line); }
.receipt .total { display:flex; justify-content:space-between; font-weight:700; padding-top:8px;
                  color: var(--teal); font-size: .95rem; }
.receipt .note { color: var(--muted); font-size:.75rem; margin-top:6px; font-family: inherit; }
.ticket { border-left: 5px solid var(--amber); }
.ticket .ref { font-weight:700; letter-spacing:.04em; color:#92400e; }
.ticket .sub { color: var(--muted); font-size: .82rem; }

.meta { color: var(--muted); font-size: .72rem; margin-top: 6px; }
sup.cite { font-size: .62rem; font-weight:700; color: var(--teal); background:#ccfbf1;
           padding: 1px 5px; border-radius: 6px; margin-left: 2px; letter-spacing: .02em; white-space: nowrap; }
.empty { text-align:center; color: var(--muted); margin: 6px 0 4px 0; font-size:.9rem; }

div[data-testid="stChatMessage"] { background: rgba(255,255,255,.75); border:1px solid var(--line);
        border-radius: 18px; padding: 10px 14px; backdrop-filter: blur(4px); }
div[data-testid="stChatInput"] textarea { font-size: 1rem; }
.stButton > button { border-radius: 999px; border:1px solid var(--line); background:#fff;
        font-size:.86rem; padding: 6px 12px; width:100%; text-align:left; transition: all .15s; }
.stButton > button:hover { border-color: var(--teal-2); color: var(--teal);
        box-shadow: 0 4px 12px rgba(20,184,166,.18); transform: translateY(-1px); }

@media (max-width: 640px) {
  .block-container { padding-left: .7rem; padding-right: .7rem; padding-top: 3.2rem; }
  .hero { padding: 16px 16px; border-radius: 18px; }
  .hero h1 { font-size: 1.3rem; }
  .hero:after { font-size: 90px; }
  div[data-testid="stChatMessage"] { padding: 8px 10px; }
}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
# Loads models once when the app starts (cached by Streamlit).
@st.cache_resource(show_spinner="Getting our help docs ready (first time ~10 s)…")
def warm():
    return R.warm_up()


warm()
ss = st.session_state
if "thread_id" not in ss:
    ss.thread_id, ss.messages, ss.pending = str(uuid.uuid4()), [], None

with st.sidebar:
    st.markdown("### 🔧 FixIt Tech Repairs")
    mode = st.radio("Who is chatting?", ["customer", "staff"], format_func=lambda m:
                    "🙋 Customer" if m == "customer" else "🧑‍🔧 Staff (internal)",
                    help="Customers see our public help docs only. Staff also see past repair tickets.")
    # Switching who is chatting starts a fresh conversation (new thread_id = empty memory too),
    # so staff answers about internal tickets never stay on screen or in the chat history.
    if ss.get("active_mode") != mode:
        if "active_mode" in ss:
            ss.thread_id, ss.messages, ss.pending = str(uuid.uuid4()), [], None
        ss.active_mode = mode
    show_trace = st.toggle("Show how answers are made", value=(mode == "staff"))
    if st.button("✨ New conversation", use_container_width=True):
        ss.thread_id, ss.messages, ss.pending = str(uuid.uuid4()), [], None
        st.rerun()
    st.caption("Fictional shop for a course project (Mastering Agentic AI, Week 2). "
               "Answers come only from our help docs, with sources.")


# ---------------------------------------------------------------------------
# Rendering helpers (all user/model text is HTML-escaped before it goes into markup)
# ---------------------------------------------------------------------------
# Shows the cited sources as small chips under the answer.
def source_chips(ids: list[str]) -> str:
    chunks = R.get_chunks()
    chips = []
    for i in ids:
        d = chunks.get(i)
        title = d.metadata.get("title", "") if d else ""
        chips.append(f'<span class="src" title="{html.escape(title)}"><b>{html.escape(i)}</b> '
                     f'{html.escape(title[:38] + ("…" if len(title) > 38 else ""))}</span>')
    return f'<div class="sources">{"".join(chips)}</div>' if chips else ""


# Shows the price quote as a receipt card.
def quote_card(q: dict) -> str:
    rows = "".join(f'<div class="line"><span>{html.escape(l["item"])}</span>'
                   f'<span>{"from " if l["starts_at"] else ""}${l["price"]}</span></div>' for l in q["lines"])
    total = f'{"from " if q["total_is_minimum"] else ""}${q["total"]}'
    return (f'<div class="card receipt">🧾 <b>Your quick quote</b>{rows}'
            f'<div class="total"><span>Total (AUD, incl. GST)</span><span>{total}</span></div>'
            f'<div class="note">Calculated from our price list · final price confirmed after we check your device</div></div>')


# Shows the escalation ticket card (request number FX-...).
def ticket_card(thread_id: str, end_state: str) -> str:
    ref = "FX-" + re.sub(r"[^A-Z0-9]", "", thread_id.upper())[:6]
    who = "our service manager" if end_state == "escalated_policy" else "a technician"
    when = "within 1 business day" if end_state == "escalated_policy" else "as soon as possible"
    return (f'<div class="card ticket"><div class="ref">Request {ref}</div>'
            f'<div>Sent to {who}. We\'ll contact you {when}.</div>'
            f'<div class="sub">Keep this reference if you call us on (03) 9000 0000.</div></div>')


# Turns [FAQ-08] in the text into small citation badges.
def pretty_citations(text: str) -> str:
    """Escape the model's text, then turn [FAQ-08] / [T-0082] into small superscript badges."""
    safe = html.escape(text)
    return re.sub(r"\[((?:FAQ|T)-\d+)\]", r'<sup class="cite">\1</sup>', safe)


# Draws one bot reply: status pill, answer, sources, cards, feedback.
def render_assistant(m: dict, idx: int) -> None:
    label, css = STATUS.get(m["end_state"], (m["end_state"], "hand"))
    st.markdown(f'<span class="pill {css}">{label}</span>', unsafe_allow_html=True)
    st.markdown(pretty_citations(m["content"]), unsafe_allow_html=True)
    if m.get("quote"):
        st.markdown(quote_card(m["quote"]), unsafe_allow_html=True)
    if m["end_state"] in ("escalated_policy", "handoff_no_evidence", "escalated_check_failed"):
        st.markdown(ticket_card(m["thread"], m["end_state"]), unsafe_allow_html=True)
    if m.get("citations"):
        st.markdown(source_chips(m["citations"]), unsafe_allow_html=True)
    fb = st.feedback("thumbs", key=f"fb_{idx}")
    if fb is not None and not m.get("fb_saved"):
        save_feedback(m, fb)
        m["fb_saved"] = True
        st.toast("Thanks for the feedback!", icon="🙏")
    if show_trace and m.get("trace"):
        t = m["trace"]
        with st.expander("🔍 How this answer was made"):
            st.markdown(f"**Intent:** {t['intent']} · **language:** {t['language']} · "
                        f"**searched for:** _{html.escape(t['query'])}_ · **retries:** {t['attempts']} · "
                        f"**LLM calls:** {t['llm_calls']}")
            if t.get("final"):
                st.caption("Context sent to the model: eligibility filter → hybrid search → rerank")
                st.dataframe(t["final"], use_container_width=True, hide_index=True)
            st.caption(f"Timings (ms): {t['timings']}")


# Saves thumbs up / down to data/feedback.csv.
def save_feedback(m: dict, value: int) -> None:
    config.DATA_DIR.mkdir(exist_ok=True)
    new = not FEEDBACK_CSV.exists()
    with FEEDBACK_CSV.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "thread_id", "mode", "question", "end_state", "citations", "thumbs_up"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), m["thread"], m["mode"],
                    m["question"], m["end_state"], ";".join(m.get("citations") or []), value])


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
st.markdown("""
<div class="hero">
  <h1>Hi! How can we help with your device? 👋</h1>
  <p>Instant answers on repairs, prices and warranty, straight from our help docs.</p>
  <div class="row">
    <span class="tag live">Online now</span>
    <span class="tag">Mon–Fri 9–5:30 · Sat 10–2</span>
    <span class="tag">English · हिंदी · ਪੰਜਾਬੀ</span>
    <span class="tag">Refunds &amp; complaints → a real person</span>
  </div>
</div>""", unsafe_allow_html=True)

if mode == "staff":
    st.markdown('<div class="staffband">🧑‍🔧 STAFF MODE: answers may use internal past tickets. '
                'Do not share ticket details with customers.</div>', unsafe_allow_html=True)

if not ss.messages and not ss.get("pending"):
    st.markdown('<div class="empty">Tap a question to start, or type your own below</div>',
                unsafe_allow_html=True)
    cols = st.columns(2)
    for i, s in enumerate(SUGGESTIONS[mode]):
        if cols[i % 2].button(s, key=f"sugg_{mode}_{i}", use_container_width=True):
            ss.pending = s.split(" ", 1)[1]     # drop the emoji
            st.rerun()

for i, m in enumerate(ss.messages):
    with st.chat_message(m["role"], avatar="🙋" if m["role"] == "user" else "🔧"):
        if m["role"] == "user":
            st.markdown(m["content"])
        else:
            render_assistant(m, i)

typed = st.chat_input("Ask about repairs, prices, warranty… (English, हिंदी, ਪੰਜਾਬੀ)")
q = typed or ss.pop("pending", None)
if q:
    ss.messages.append({"role": "user", "content": q})
    with st.chat_message("user", avatar="🙋"):
        st.markdown(q)
    with st.chat_message("assistant", avatar="🔧"):
        with st.spinner("Checking our help docs…"):
            out = G.ask(q, mode, ss.thread_id)
        m = {"role": "assistant", "content": out["answer"], "end_state": out["end_state"],
             "citations": out.get("citations") or [], "quote": out.get("quote"),
             "thread": ss.thread_id, "mode": mode, "question": q,
             "trace": {"intent": out.get("intent"), "language": out.get("language"),
                       "query": out.get("query", q), "attempts": out.get("attempts", 0),
                       "llm_calls": out.get("llm_calls"),
                       "final": (out.get("retrieval") or {}).get("final", []),
                       "timings": out.get("timings_ms")}}
        ss.messages.append(m)
        render_assistant(m, len(ss.messages) - 1)
