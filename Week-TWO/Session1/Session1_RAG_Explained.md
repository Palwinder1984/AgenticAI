# Week 2 Session 1: RAG explained, cell by cell

**Folder:** `Week-TWO/Session1` (Arvind's demo, MIT licence)
**Files:** `1_rag_pipeline.ipynb` · `2_metadata_filtering.ipynb` · `3_hybrid_rag.ipynb` · `company_kb_viewer.py` · `shopeasy_knowledge_base.json`

> Open this guide and the notebook side by side (right-click the tab, then **Split Right**). Each section names its cell number.

---

## In simple words: what is this project for?

**ShopEasy** is a made-up online shop. Its support team has **51 internal documents**: runbooks, past tickets, product docs, bug reports and FAQs. When a customer writes in, a support agent wants an AI to **look up the right documents and suggest an answer**, instead of hunting through all 51 by hand.

That's **RAG** (Retrieval-Augmented Generation):

> **Retrieve** the relevant pieces of *your* documents, then **generate** an answer from them.

The three notebooks build it in three levels:

| Notebook | Level | Problem it fixes |
|---|---|---|
| **1 – Basic RAG** | search by **meaning** | The LLM doesn't know ShopEasy's rules, so we give it the right documents |
| **2 – Metadata filtering** | search by meaning **inside the right drawer** | Basic search returns noise: returns docs for a shipping question |
| **3 – Hybrid RAG** | meaning **+ exact keywords** | Meaning-search can't find an exact code like `ORD-97654` |

Then `company_kb_viewer.py` wraps all three into a **Streamlit app**: a knowledge-base browser plus a support chat where you pick the strategy.

**Why it matters to you:** it's the same idea as your FixIt RAG engine. ShopEasy docs become FixIt FAQs and tickets, and Pinecone becomes Chroma.

---

## 0. The big picture

```
               ONE-TIME SETUP (indexing)                                  EVERY QUESTION (query time)
JSON ─▶ Document ─▶ split into chunks ─▶ embed (512 numbers) ─▶ Pinecone    question ─▶ embed ─▶ find nearest chunks ─▶ prompt + chunks ─▶ LLM ─▶ answer
 load      wrap        RecursiveCharacter    OpenAIEmbeddings      store       (same embed model!)   similarity_search      PromptTemplate      ChatOpenAI
```

Two phases, like a database:
- **Indexing** is like `CREATE INDEX` plus `INSERT`. You do it **once**, or when the data changes.
- **Querying** is like `SELECT … ORDER BY similarity LIMIT 5`. It happens on **every** question.

### Imports used (all three notebooks)

| Import | Package | What it gives you |
|---|---|---|
| `json`, `os` | Python built-in | Read the JSON file · read environment variables |
| `from dotenv import load_dotenv` | `python-dotenv` | Loads the root `.env` (it searches upward) |
| `from langchain_core.documents import Document` | `langchain-core` | The "one piece of text + its labels" class |
| `from langchain_text_splitters import RecursiveCharacterTextSplitter` | `langchain-text-splitters` | Chunking |
| `from langchain_openai import OpenAIEmbeddings, ChatOpenAI` | `langchain-openai` | Embedding model + chat model (OpenAI driver) |
| `from pinecone import Pinecone` | `pinecone` | Pinecone's **own** client: connect, get index, stats |
| `from langchain_pinecone import PineconeVectorStore` | `langchain-pinecone` | LangChain wrapper so Pinecone behaves like any vector store |
| `from langchain_core.prompts import PromptTemplate, ChatPromptTemplate` | `langchain-core` | Templates (only `PromptTemplate` is actually used) |
| `from pydantic import BaseModel, Field` · `from typing import Optional` | `pydantic` / built-in | Structured output schema (NB2) |
| `from langchain_community.retrievers import BM25Retriever` | `langchain-community` | Keyword search (NB3) |
| `from langchain_classic.retrievers import EnsembleRetriever` | `langchain-classic` | Fuses two retrievers with RRF (NB3) |
| `from langchain_typesafe import Choice, TypeSafeClassifier` | **not installed** | Optional "Jev" demo (NB2 cell 23): skip it |
| `import streamlit as st` | `streamlit` | The web app |

> **Two Pinecone packages?** `pinecone` is the vendor's own SDK, which talks to the Pinecone service. `langchain_pinecone` is LangChain's adapter that makes it look like every other vector store (`.similarity_search`, `.as_retriever`). It's like ADO.NET's `SqlConnection` (vendor) versus Entity Framework's `DbContext` (common interface).

---

## Before you run: 4 checks

1. **Kernel:** **AgenticAI (shared)**.
2. **Keys** in the root `.env`: `PINECONE_API_KEY`, `PINECONE_INDEX_NAME` (yours is `agentichub`), plus an LLM key. Your index must be **dimension 512, metric cosine**. Check this in the Pinecone console, under Indexes, then `agentichub`.
3. **Your OpenAI key works** (tested 16 Dec: embeddings and `gpt-4.1-mini` both OK), so the notebooks run **unchanged**.
   *Optional:* to spend your OpenRouter credits instead, change these two lines in **each** notebook (and in the viewer, see section 4):
   ```python
   embeddings = OpenAIEmbeddings(
       model="openai/text-embedding-3-small", dimensions=512,
       base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"],
       check_embedding_ctx_length=False)        # OpenRouter takes text, not pre-tokenised ids

   llm = ChatOpenAI(
       model="openai/gpt-4.1-mini",
       base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"])
   ```
   Do the same for `classifier_llm` in NB2.
4. **Your index is empty until you fill it.** NB1 cell 19 is commented out with "Already done". That was true for **Arvind's** index, not yours. See section 1.5.

---

# Notebook 1: Basic RAG pipeline

## 1.1 Load the data (cells 0–8)

### What's in `shopeasy_knowledge_base.json`
A list of 51 objects, each shaped like this:
```json
{
  "content": "Handling Payment Declined Errors (PAY_DECLINED_402)\n\nSymptoms: ...",
  "metadata": {"doc_type": "runbook", "product_area": "payments", "priority": "P1",
               "platform": "all", "customer_tier": "all", "status": "active",
               "title": "Handling Payment Declined Errors (PAY_DECLINED_402)"}
}
```
**content** is the text to search. **metadata** holds labels about the text (used for filtering and citations).

### Cell 5
```python
with open("shopeasy_knowledge_base.json") as f:   # 'with' = auto-close the file (like VB 'Using')
    kb = json.load(f)                              # JSON text → Python list of dicts

docs = [
    Document(page_content=entry["content"], metadata=entry["metadata"])
    for entry in kb                                 # list comprehension = a one-line For Each
]
```

| Piece | Explanation |
|---|---|
| `json.load(f)` | Parses the file into Python objects (`list` of `dict`) |
| `Document(page_content=…, metadata=…)` | LangChain's standard unit: **text + a label dict**. Every splitter, vector store and retriever passes `Document`s around. |
| `[… for entry in kb]` | List comprehension. In VB: `kb.Select(Function(e) New Document(...)).ToList()` |

**Cells 6–7:** `len(docs)` gives 51. `docs[0].page_content` is the text, and `docs[0].metadata` is the labels.
**Cell 8:** `wrap_text` slices the string every 80 characters (`text[i:i+80]`) so long lines print neatly. It's cosmetic only.

## 1.2 Chunking (cells 9–14)

### Why chunk?
A long runbook covers 5 causes and 6 fixes. If it were stored as one vector, that vector would be a **blurry average** of everything in it. Smaller chunks each hold **one idea**, so they match questions more sharply, and you send the LLM less irrelevant text (fewer tokens, lower cost).

### Cell 11
```python
text_splitter = RecursiveCharacterTextSplitter(
    chunk_size=500,        # max 500 CHARACTERS per chunk (not tokens!)
    chunk_overlap=100,     # last 100 chars of chunk N are repeated at the start of chunk N+1
    add_start_index=True)  # remember where each chunk started in the original text
splits = text_splitter.split_documents(docs)
```

**How "recursive" works.** It tries to cut at the **nicest** boundary first, and only falls back to a worse one if a piece is still too big:
```
"\n\n" (paragraph)  →  "\n" (line)  →  " " (word)  →  "" (character)
```
So chunks end at paragraph breaks where possible, not halfway through a word.

**Overlap, by example.** With `chunk_overlap=100`, if a sentence like "Refunds take 5–7 business days **after the carrier scan**" sits on the cut line, it appears in both chunks, so neither chunk loses it.

| Method | Input | Output |
|---|---|---|
| `split_documents(docs)` | `list[Document]` | `list[Document]` (more of them). **Each chunk keeps a copy of its parent's metadata**, plus `start_index` |
| `split_text(str)` | a string | `list[str]` (no metadata) |

### Cell 12: seeing it work
```python
longest_idx = max(range(len(docs)), key=lambda i: len(docs[i].page_content))
```
`max(..., key=…)` means "find the item with the biggest value of `key`". The `lambda i: …` is an inline function. In VB: `Enumerable.Range(0, n).OrderByDescending(Function(i) docs(i).Length).First()`.
It then lists that document's chunks with their `start_index`. Compare the end of one chunk with the start of the next, and you'll see the 100-character overlap.

**Cell 14:** `splits[2].metadata` shows the parent's labels **plus** `start_index`. That's how a chunk "remembers where it came from".

## 1.3 Indexing (cells 15–20)

### Cell 18, line by line
```python
embeddings = OpenAIEmbeddings(model="text-embedding-3-small", dimensions=512)
```
| Piece | Explanation |
|---|---|
| `OpenAIEmbeddings` | The **embedding model**: turns text into a list of numbers that represent its meaning |
| `dimensions=512` | The model gives 1,536 numbers by default; `text-embedding-3` models can shorten that to 512 (smaller and cheaper, with nearly the same quality). **It must equal the Pinecone index dimension.** |
| Methods | `embed_query("text")` gives one vector · `embed_documents([...])` gives many |

🧪 **See an embedding:**
```python
v = embeddings.embed_query("parcel never arrived")
print(len(v), v[:5])     # 512 [0.021, -0.044, ...]
```

```python
pc = Pinecone(api_key=os.environ["PINECONE_API_KEY"])   # log in to Pinecone
index = pc.Index(os.environ["PINECONE_INDEX_NAME"])     # open YOUR index ("agentichub")
```
`os.environ["X"]` **crashes** if X is missing (a `KeyError`). `os.getenv("X")` returns `None` instead. Crashing is better here: you find out straight away.

```python
vector_store = PineconeVectorStore(index=index, embedding=embeddings, namespace="shopeasy-basic-rag")
```

| Piece | Explanation |
|---|---|
| `index` | **Where** vectors live |
| `embedding` | **How** text becomes vectors. It's used both when adding chunks **and** when embedding your question. The same model on both sides is the golden rule. |
| `namespace` | A **folder inside the index**. One index can hold several separate datasets, like schemas in one SQL database. NB2 and NB3 reuse this same namespace. |

## 1.4 The vector store, as a table

| Method | What it does | Returns |
|---|---|---|
| `add_documents(docs)` | Embeds each chunk and **upserts** (inserts or updates) it into Pinecone | list of IDs |
| `similarity_search(q, k=5)` | Embeds `q` and finds the 5 nearest chunks | `list[Document]` |
| `similarity_search_with_score(q, k=5)` | Same, plus a score | `list[(Document, float)]` |
| `as_retriever(search_type, search_kwargs)` | Wraps the store as a **Retriever** (Runnable) | a retriever |

> **Pinecone cosine score: higher means more similar** (1.0 is identical). **Chroma** (your rag-engine) returns a **distance**, where **lower** means more similar. Don't mix these up when you set thresholds later.

## 1.5 ⚠️ Cell 19: fill YOUR index (run once)

The cell reads `# document_ids = vecre.add_documents(docutor_stoments=splits)`. It's commented out, and the text got scrambled at some point. The correct line is:
```python
document_ids = vector_store.add_documents(documents=splits)   # run ONCE
len(document_ids)
```
Check it worked (this is NB2 cell 5's code):
```python
index.describe_index_stats()["namespaces"].get("shopeasy-basic-rag")   # → {'vector_count': N}
```
- If it returns `None`, the namespace is empty: run the cell above.
- If it returns a count, the vectors are there. **Don't run it again.** Chunks have no fixed IDs here, so every run adds **duplicate** vectors.

**Cell 20:** `index.fetch(ids=[...], namespace=...)` reads one vector back by ID, like `SELECT … WHERE id = …`. Pinecone is *eventually consistent*: a vector you just added can take a second to appear.

## 1.6 Retrieval (cells 21–27)

### Cell 23: the LLM and the prompt
```python
llm = ChatOpenAI(model="gpt-4.1-mini")      # no temperature → provider default (≈1, a bit creative)
template = """You are a customer-support assistant for ShopEasy ...
If the context doesn't contain the answer, say you don't have that information rather than guessing.
...
Context:
{context}

Customer issue: {question}
Support guidance:"""
rag_prompt_template = PromptTemplate.from_template(template)
```

| Piece | Explanation |
|---|---|
| `ChatOpenAI(model=…)` | The chat model class directly (Week 1 used `init_chat_model`, which builds this same class for you) |
| `PromptTemplate` | A **single-string** template. Week 1's `ChatPromptTemplate` was a **list of role messages**. Both work. |
| `.from_template(str)` | Finds the `{blanks}` automatically: here `context` and `question` |
| "say you don't have that information…" | The **grounding rule**, the most important line in any RAG prompt. It stops the model inventing policies. |

### Cells 24–27
```python
retrieved_docs = vector_store.similarity_search(user_question, k=5)
vector_store.similarity_search_with_score(user_question, k=5)
```
In cell 26's loop, `m = doc.metadata`, then it prints `[doc_type / product_area] title`. That header is how you **see the noise**: for a shipping question, some returns docs sneak in.

## 1.7 Generation (cells 28–32)

```python
docs_content = "\n\n".join(doc.page_content for doc in retrieved_docs)   # 5 chunks → one big string
prompt   = rag_prompt_template.invoke({"question": user_question, "context": docs_content})
response = llm.invoke(prompt)
response.content
```

| Line | What happens |
|---|---|
| `"\n\n".join(...)` | Glues the chunks together with blank lines between them (like `String.Join`) |
| `template.invoke(dict)` | Fills the blanks and returns a `StringPromptValue` (templates are Runnables too) |
| `llm.invoke(prompt)` | Sends it to the model and returns an `AIMessage` |

**Cell 32 (citations):**
```python
sources = [f"{doc.metadata['title']} ({doc.metadata['doc_type']})" for doc in retrieved_docs]
```
Citations come from **metadata**, not from the embedding. Embeddings are only numbers and carry no name.

## 1.8 Retriever interface (cells 33–36)

```python
retriever = vector_store.as_retriever(search_kwargs={"k": 5}, search_type="similarity")
retrieved_docs = retriever.invoke(user_question)
```

| Piece | Explanation |
|---|---|
| `as_retriever()` | Turns the store into a **Retriever**: something with `.invoke(query)` that returns `list[Document]` |
| `search_type` | `"similarity"` (top-k nearest) · `"mmr"` (nearest **but varied**, avoiding near-duplicates) · `"similarity_score_threshold"` (only above a score) |
| `search_kwargs` | Settings for that search: `k`, and later `filter` |

**Why bother?** BM25, Ensemble, a store with filters and the rerankers coming later are **all retrievers**. Code written against `retriever.invoke(q)` works with any of them, the way code written against an interface works with any implementation.

**Cell 36, `generate_answer()`:** the whole pipeline in one function: retrieve, join, fill the prompt, call the LLM. **This is your RAG engine in about 6 lines.**

## 1.9 Seeing the noise (cells 37–40)

```python
from collections import Counter      # counts things: Counter(["a","b","a"]) → {'a': 2, 'b': 1}
from textwrap import shorten         # cuts long text to a width and adds " …"

for rank, (doc, score) in enumerate(results, start=1):   # enumerate gives (position, item); start=1 → 1-based
areas = Counter(doc.metadata["product_area"] for doc, _ in results)   # _ = "ignore this value"
areas.most_common()                   # [('shipping', 3), ('returns', 2)]
```
Query 3 ("charged but never received") returns **payments + shipping + returns** mixed together. Notebooks 2 and 3 fix this.

🧪 **Try it:** ask `"Customer locked out after too many password attempts"` and look at the areas tally.

---

# Notebook 2: Metadata filtering

## The idea
Plain semantic search has **no idea what a "bug report" is**. It only matches meaning. But every chunk carries labels (`doc_type`, `product_area`, …), and Pinecone stores those labels **next to each vector**. So we can say:

> "Search by meaning, **but only inside** `doc_type = bug_report AND product_area = payments`."

It's like adding a `WHERE` clause before `ORDER BY similarity`.

## 2.1 Setup (cells 1–8)
- `warnings.filterwarnings("ignore")` hides library deprecation warnings (cosmetic only).
- **Cell 5:** it reconnects to the **same** namespace, so there's **no re-indexing**: filtering is purely a query-time option.
  `index.describe_index_stats()` gives the vector count per namespace (your sanity check from section 1.5).
- **Cell 8:** lists every distinct value per field, using a **set comprehension** `{… for entry in kb}` (a set removes duplicates) and `sorted(...)`. Result: the menu of things you can filter on.

## 2.2 The baseline problem (cells 11–12)
Question: *"Are there any known bugs with the checkout process?"* The top 5 results are past tickets, runbooks and product docs, with **zero bug reports**. "Checkout" and "crash" appear in every doc type.

## 2.3 Manual filter (cells 14–16)
```python
bug_filter = {
    "doc_type":     {"$eq": "bug_report"},
    "product_area": {"$eq": "payments"},
}                                         # two fields in one dict = AND
retriever = vector_store.as_retriever(search_kwargs={"k": 5, "filter": bug_filter})
```

**Pinecone filter operators** (MongoDB-style):

| Operator | Means | Example |
|---|---|---|
| `$eq` / `$ne` | equals / not equals | `{"status": {"$eq": "active"}}` |
| `$in` / `$nin` | in list / not in list | `{"priority": {"$in": ["P0","P1"]}}` |
| `$gt` `$gte` `$lt` `$lte` | number comparisons | `{"turnaround_days": {"$lte": 2}}` |
| `$exists` | the field is present | `{"platform": {"$exists": True}}` |
| `$and` / `$or` | combine conditions | `{"$or": [{...}, {...}]}` |

In SQL terms: `WHERE doc_type='bug_report' AND product_area='payments' ORDER BY similarity LIMIT 5`.

## 2.4 Let the LLM build the filter (cells 17–21)

Customers don't type filters. So an **LLM reads the ticket and fills in a form**, which is Week 1's structured output again.

```python
class TicketFilter(BaseModel):
    """Structured metadata filter inferred from a customer support ticket."""   # ← sent to the model too
    product_area: str = Field(description="One of: payments, returns, shipping, orders, account")
    doc_type: Optional[str] = Field(default=None, description="Optionally one of: ... Set only if clearly ...")
    customer_tier: Optional[str] = Field(default=None, description="... Set only if explicitly mentioned.")
```

| Piece | Explanation |
|---|---|
| `product_area: str` | **Required**: the model must always choose one |
| `Optional[str] = None` | **May be empty**. In C# that's `string?`. |
| `description=` | Instructions **to the model**. "Set only if clearly…" stops it over-filtering. |
| class docstring | Also sent as the schema description |

```python
classifier_llm = ChatOpenAI(model="gpt-4.1-mini", temperature=0)   # 0 = consistent classification
structured_llm = classifier_llm.with_structured_output(TicketFilter)
ticket_filter  = structured_llm.invoke(classify_prompt_template.invoke({"question": user_question}))
# → TicketFilter(product_area='returns', doc_type=None, customer_tier='plus')
```

### Cell 21: `build_pinecone_filter`, the smartest function in the session
```python
def build_pinecone_filter(ticket_filter: TicketFilter) -> dict:
    pinecone_filter = {}
    for field, value in ticket_filter.model_dump().items():   # model_dump() = object → plain dict
        if not value:                                           # None or "" → skip (don't filter on it)
            continue
        if field == "customer_tier":
            pinecone_filter[field] = {"$in": [value, "all"]}   # ← the trick
        else:
            pinecone_filter[field] = {"$eq": value}
    return pinecone_filter
```

**The `$in: [tier, "all"]` trick, with an example.** A Plus member asks about returns. Every returns doc in the knowledge base is tagged `customer_tier = "all"` (it applies to everyone).
- `{"customer_tier": {"$eq": "plus"}}` returns **zero results**, so the bot says "I don't know".
- `{"customer_tier": {"$in": ["plus", "all"]}}` returns the general Returns runbook, which **does** say "Plus members get 60 days". ✅

**Lesson:** a filter that's too strict is as bad as no filter. Always ask: "could a general document also answer this?"

Type hints `(ticket_filter: TicketFilter) -> dict` are documentation for you and your editor. Python doesn't enforce them.

## 2.5 Jev, a decision model (cells 22–23): optional, skip it
TypeSafe's **Jev** doesn't *write* JSON token by token. It **picks** one option per question and returns a **confidence** score. This is the "decision model" from Week 1 Session 2.
- `Choice(instructions=…, criteria={option: description})` is one multiple-choice question.
- `"none"` options play the role of `Optional = None`.
- It needs `pip install langchain-typesafe` and a `TYPESAFE_API_KEY`, and **neither is set up**, so this cell raises `ModuleNotFoundError`. Read it for the idea and skip running it.

## 2.6 Filtered answer (cells 24–28)
`generate_filtered_answer(q, filter)` is NB1's `generate_answer` plus a `filter` in `search_kwargs`. It returns a **tuple** `(docs, answer)`, so cell 24 unpacks it: `retrieved_docs, answer = …`.

Cell 28 closes the loop: *"app keeps crashing when paying on Android, known issue?"* The classifier sets `product_area=payments, doc_type=bug_report` automatically, and now the bug report is found.

🧪 **Try it:** *"I'm a regular customer, my discount code SAVE20 says invalid"*. Print the classified filter. Did it set `customer_tier=regular`? Did it guess a `doc_type`?

---

# Notebook 3: Hybrid RAG

## The idea
| Search type | Good at | Bad at |
|---|---|---|
| **Dense / semantic** (vectors) | Meaning: "courier left parcel" matches "carrier delivered package" | Exact codes: `ORD-97654` gets split into pieces every order shares |
| **Sparse / keyword** (BM25) | Exact tokens: `ORD-97654`, `PAY_DECLINED_402` | Synonyms: "courier" ≠ "carrier" |

**Hybrid** runs both and merges the lists, so you get the best of each.

## 3.1 Vector retriever (cells 6–8)
Same connection as before, then `vector_store.as_retriever(search_kwargs={"k": 3})`, the top 3 by meaning.

## 3.2 BM25 retriever (cells 9–11)

```python
docs = text_splitter.split_documents(raw_docs)   # SAME splitter settings as NB1 → same chunk units
bm25_retriever = BM25Retriever.from_documents(docs)
bm25_retriever.k = 3
```

| Piece | Explanation |
|---|---|
| `BM25Retriever.from_documents(docs)` | Builds an **in-memory** keyword index (no Pinecone, no API calls, free) |
| `.k = 3` | Return the top 3. It's set as an attribute after creation (you could also pass `k=3` to `from_documents`). |
| "sparse" | Each document is scored on the few words that **match**, not on a 512-number meaning vector |

**How BM25 scores (in plain terms).** A chunk scores higher when:
1. it contains your query words **often** (term frequency, but with diminishing returns: 10 mentions isn't 10× better),
2. those words are **rare** across all chunks (IDF: `ORD-97654` appears once, so it's worth a lot; "customer" appears everywhere, so it's worth almost nothing),
3. the chunk is **short** (a hit in a short chunk counts for more).

⚠️ **Tokenizer trap** (you'll hit this in your FixIt project): by default BM25 splits on **spaces only** and keeps punctuation and case.
`"ORD-91045?"` ≠ `"ORD-91045"`, and `"Refund"` ≠ `"refund"`. The fix is a custom tokenizer:
```python
import re
def tokenize(text): return re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text.lower())   # keeps "ord-91045" together
bm25_retriever = BM25Retriever.from_documents(docs, preprocess_func=tokenize)
```

## 3.3 EnsembleRetriever and RRF (cells 15–17)

```python
ensemble_retriever = EnsembleRetriever(
    retrievers=[vector_retriever, bm25_retriever],
    weights=[0.5, 0.5])
```

**Why not just add the scores?** Cosine similarity (0–1) and BM25 scores (0–30 or more) are on **different scales**. Adding them is like adding metres to kilograms. **RRF uses only the rank position:**

```
score(doc) = Σ  weight × 1 / (60 + rank_in_that_list)
```

| Doc | Vector rank | BM25 rank | RRF score (weights 0.5) |
|---|---|---|---|
| A | 1 | – | 0.5 × 1/61 = **0.0082** |
| B | 2 | 1 | 0.5 × 1/62 + 0.5 × 1/61 = **0.0163** ✅ top |
| C | – | 2 | 0.5 × 1/62 = **0.0081** |

**Being found by both lists beats being first in one.** The 60 keeps rank 1 and rank 2 almost equal, so agreement between the lists dominates.

| Piece | Explanation |
|---|---|
| `langchain_classic` | Where older LangChain building blocks (`EnsembleRetriever`, legacy chains) moved in LangChain 1.x. The name doesn't mean it's deprecated. |
| `weights` | Lean towards one side: `[0.3, 0.7]` favours keywords (good for ID-heavy tickets) |
| Output size | The **union** of both lists with duplicates merged, so 3 + 3 can give **up to 6** docs, not 3 |

`show_hybrid(query)` prints all three views (vector, BM25, fused) so you can **see** which retriever found what.

## 3.4 The three examples (cells 19–25)

| Example | Query | Winner | Why |
|---|---|---|---|
| 1 | `ORD-97654` | **BM25** | Exact rare token. Vectors drift to "some order ticket". |
| 2 | "courier left their **parcel**…" | **Vector** | The knowledge base says "carrier/package", so keyword search finds nothing useful |
| 3 | "stuck refund for **ORD-91045**" | **Hybrid** | Vector finds the refund ticket. BM25 adds the Return Policy and the Stripe-timeout bug report. |

Cell 25 then generates the answer from the **fused** documents: the same `join → prompt → llm` as before.

## 3.5 Other rerankers (cell 26): where you go next
- **Cross-encoder rerank:** reads the question **and** each chunk *together*, which is much more accurate than RRF. Common pattern: take the ensemble's top ~10, rerank, keep 5. It's planned for your FixIt `retrieve.py`.
- **MMR:** `search_type="mmr"` adds variety and avoids 3 near-identical chunks.
- **Native hybrid:** Pinecone can do dense + sparse in one call.

---

# 4. `company_kb_viewer.py`: the Streamlit app

**Run it** (from the `Session1` folder):
```powershell
uv run streamlit run company_kb_viewer.py
```

Two tabs: **📚 Knowledge Base** (browse and filter the 51 docs, no AI involved) and **💬 Support Assistant** (chat, where you pick **basic / metadata / hybrid**).

### The Streamlit ideas used
| Thing | What it does | Comparison |
|---|---|---|
| The script **reruns top to bottom on every click** | The whole UI is redrawn on each interaction | Like a WebForms full postback |
| `@st.cache_resource` | Run once, then reuse the **object** (model clients, retrievers) | A singleton |
| `@st.cache_data` | Run once, then reuse the **data** (the loaded JSON) | A memoised function |
| `st.session_state` | A dict that **survives reruns** (chat history, selected doc) | `Session["x"]` in ASP.NET |
| `st.tabs`, `st.columns`, `st.sidebar` | Layout | |
| `st.chat_message`, `st.chat_input` | Chat bubbles + input box | |
| `st.spinner`, `st.expander`, `st.json` | Loading indicator · collapsible "Sources" · pretty JSON | |
| `if prompt := st.chat_input(...)` | The **walrus** operator `:=` assigns and tests in one step | `If (prompt = …) IsNot Nothing` |

### How the code is organised (same functions as the notebooks, packaged)
| Function | From notebook | Job |
|---|---|---|
| `get_embeddings()`, `get_vector_store()`, `get_llm()` | NB1 | Build the clients once (cached) |
| `get_bm25_retriever()`, `get_ensemble_retriever()` | NB3 | Keyword index + RRF fusion |
| `get_ticket_classifier()`, `build_pinecone_filter()` | NB2 | LLM → metadata filter |
| `retrieve(question, strategy)` | all | `if strategy == "basic" / "metadata" / "hybrid"` dispatch. Returns `(docs, debug)`. |
| `answer_question()` | NB1 `generate_answer` | Retrieve, prompt, LLM, plus **deduplicated sources** (using a `seen` set) |
| `render_support_assistant()`, `render_kb_browser()`, `main()` | – | The UI |

Imports sit **inside** the functions (`from langchain_openai import …` inside `get_llm`). That's called **lazy import**: the Knowledge Base tab opens instantly even without API keys, and the heavy libraries only load when you use the chat.

**To use OpenRouter here:** change `get_embeddings()` and `get_llm()` (and the `ChatOpenAI(...)` inside `get_ticket_classifier()`) exactly like the "Before you run" snippet. The required-keys check (`REQUIRED_ENV`) lists `OPENAI_API_KEY`. Your root `.env` has one, so the check passes.

`main.py` is just the `uv init` placeholder ("Hello from week2-session1"), so ignore it.

---

## Cheat sheet

| Concept | One-liner |
|---|---|
| `Document(page_content, metadata)` | Text + labels: LangChain's unit of data |
| `RecursiveCharacterTextSplitter(chunk_size, chunk_overlap, add_start_index)` | Cut at the nicest boundary. Characters, not tokens. Metadata is copied to each chunk. |
| `OpenAIEmbeddings(model, dimensions=512)` | Text → 512 numbers. **Same model for documents and questions.** |
| `Pinecone(api_key).Index(name)` | Vendor client → your index |
| `PineconeVectorStore(index, embedding, namespace)` | LangChain wrapper. A namespace is a folder inside the index. |
| `add_documents` | Embed + upsert. **Once.** (Re-running duplicates.) |
| `similarity_search(_with_score)(q, k)` | Nearest chunks (Pinecone cosine: higher is better) |
| `as_retriever(search_type, search_kwargs={"k", "filter"})` | Store → Retriever interface |
| `PromptTemplate.from_template` | A single-string template with `{context}` and `{question}` |
| Grounding line | "If the context doesn't contain the answer, say so": no guessing |
| Metadata filter `{"field": {"$eq": v}}` | WHERE clause before similarity. Several fields = AND. |
| `$in: [tier, "all"]` | Don't filter out the general docs |
| `with_structured_output(TicketFilter)` | LLM fills in the filter form |
| `BM25Retriever.from_documents(docs, preprocess_func=…)` | Keyword search in memory. Fix the tokenizer! |
| `EnsembleRetriever(retrievers, weights)` | RRF fusion by rank: 1/(60+rank) |
| Cross-encoder rerank | The next level after RRF: rescore the top ~10 |

## How this maps to your Week 2 FixIt RAG engine

| ShopEasy demo | Your `rag-engine` |
|---|---|
| `shopeasy_knowledge_base.json` (51 docs) | `faqs.md` (60) + `tickets.csv` (150) + manuals |
| `RecursiveCharacterTextSplitter(500 chars)` | **Structural** chunks: one FAQ = one chunk, one ticket = one chunk (manuals: token splitter) |
| Pinecone + namespace | **Chroma** (local, free) with one folder per embed profile |
| `text-embedding-3-small` @512 | Switchable: `minilm` / `bge-m3` / `openai` (multilingual for hi/pa tickets) |
| Metadata `doc_type`, `product_area` | `source` (faq/ticket/manual), `category`, `device`, `language`, `status` |
| `TicketFilter` + `build_pinecone_filter` | Your router's structured output → Chroma `where` filter |
| BM25 (default tokenizer) | BM25 **with the punctuation-safe tokenizer** (`T-0412?` must match `T-0412`) |
| EnsembleRetriever RRF | Same, **plus** a cross-encoder rerank down to the top 5 |
| "say you don't have that information" | Plus **escalation**: refunds and complaints go to a human (FAQ-20 / FAQ-49) |
| Streamlit viewer | Your Streamlit demo for the video |
