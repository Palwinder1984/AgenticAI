# LangChain Fundamentals: explained cell by cell

**Notebook:** `Langchain_Fundamentals.ipynb` (Arvind, Week 1 Session 2)
**Helper file:** `langchain_prompts.py`

> Keep this file and the notebook open side by side (VS Code: right-click the tab, then **Split Right**). Each section names its cell number so you can jump straight to it.

---

## In simple words: what is this project for?

It's a **practice notebook, not a real app**. Its job is to teach you the basic LangChain building blocks, one at a time, so you can put them together in your own projects later.

To make that easy, it uses two tiny made-up assistants:

1. **A date assistant.** You type *"What's tomorrow's date?"* or *"I need time off for the next 4 days"*, and it works out the actual dates.
   This part teaches prompts, calling a model, chaining steps, and getting a clean typed result (`{start_date, end_date}`) back instead of chatty text.

2. **A geometry helper.** You ask *"What's the area of my round pond and my rectangular patio?"*, and it calls your `circle_area` and `rectangle_area` functions to do the maths.
   This part teaches **tools**, **agents** (the model decides which function to call and loops until it's done) and **memory** (it remembers earlier questions, so it ends up working like a chatbot).

The dates and areas don't matter in themselves; they're just easy examples. What you take away is the pattern:

> **prompt → model → structured answer → tools → agent → memory**

That same pattern is what your Week 2 FixIt support bot uses, with real data in place of the toy examples: an FAQ search tool instead of `circle_area`, and repair questions instead of dates.

---

## 0. The big picture first

The whole notebook builds **one idea, layer by layer**:

```
Prompt template  →  Chat model  →  invoke / stream  →  chain (|)  →  structured output  →  tools  →  agent  →  agent with memory
  (the order       (the brain)      (how you call it)   (glue)       (clean data back)     (hands)   (auto loop)  (a chatbot)
   form)
```

Here is a comparison from your own world. In VB.NET you might build a query like this:

```vb
Dim sql = String.Format("SELECT * FROM Jobs WHERE Id = {0}", jobId)   ' template
Dim reader = cmd.ExecuteReader()                                         ' run it
Dim job = MapToJob(reader)                                               ' typed object
```

LangChain follows the same pattern: **template, then run, then typed result**. The difference is that the "database" is an LLM.

### The imports used in this notebook

| Import | Package (from `pyproject.toml`) | What it gives you |
|---|---|---|
| `from dotenv import load_dotenv` | `python-dotenv` | Reads `.env` into environment variables |
| `from langchain_core.prompts import ChatPromptTemplate` | `langchain-core` | The prompt "blueprint" class |
| `from langchain.chat_models import init_chat_model` | `langchain` | One function that loads a model from any provider |
| `from langchain_core.output_parsers import StrOutputParser` | `langchain-core` | Turns an `AIMessage` into a plain `str` |
| `from pydantic import BaseModel, Field` | `pydantic` | Typed "forms" (classes) for structured output |
| `from typing import TypedDict` | Python built-in | A simpler typed "form" (returns a dict) |
| `from langchain.tools import tool` | `langchain` | The `@tool` decorator |
| `from langchain.messages import HumanMessage` | `langchain` | Message object types |
| `from langchain.agents import create_agent` | `langchain` | Builds the agent loop for you |
| `from langgraph.checkpoint.memory import InMemorySaver` | `langgraph` (installed with `langchain`) | Short-term memory for the agent |
| `langchain-openai` | (no direct import) | The OpenAI "driver" that `init_chat_model("gpt-4o-mini")` loads behind the scenes |

> **`langchain-core` vs `langchain`:** `langchain-core` holds the basic building blocks (messages, prompts, runnables). `langchain` adds the higher-level parts (`init_chat_model`, `create_agent`, `@tool`). Provider packages such as `langchain-openai` and `langchain-mistralai` are the drivers. It works the same way as ADO.NET: the core interfaces, then a SQL Server provider plugged in underneath.

---

## Cell 1: Which Python am I using?

```python
import sys
print(sys.executable)
import ipykernel; print(ipykernel.__version__)
```

| Line | What it does |
|---|---|
| `sys.executable` | The full path of the `python.exe` running this notebook |
| `ipykernel.__version__` | Proves the kernel package is installed in that environment |

**Why it's first:** this is the "kernel" problem you hit earlier. The output **must** show a path ending in `Week-ONE\LangChain\.venv\Scripts\python.exe`. If it shows SQL Server's Python or another folder, every import below will fail.

---

## Cells 3 and 4: Loading the API key

```python
from dotenv import load_dotenv
load_dotenv(dotenv_path=".env", override=True)

import os
load_dotenv()
assert os.getenv("OPENAI_API_KEY"), "OPENAI_API_KEY was not found"
```

| Piece | Meaning |
|---|---|
| `load_dotenv(dotenv_path=".env")` | Reads each `KEY=value` line in `.env` and puts it into the process environment |
| `override=True` | **Replace** a value that already exists. Without it, an old key from an earlier run wins. This is why your 401 error kept coming back. |
| `os.getenv("OPENAI_API_KEY")` | Reads one variable. It returns `None` if the variable is missing. |
| `assert condition, "message"` | Crash early with a clear message if the condition is false. |

The second `load_dotenv()` in cell 4 is harmless but redundant, because the first call already did the work.

**Rule:** keys live only in `.env`. `.env` is git-ignored, and `env.demo` holds placeholders only.

---

## Section 1 (cells 5–8): Prompt templates

### The idea
Think of a sandwich order: *"I'd like a **{size}** sandwich on **{bread}**."* The sentence stays the same and only the blanks change. That's a template.

### What's in `langchain_prompts.py`
```python
DATE_ASSISTANT_SYSTEM_PROMPT = """
You are a helpful and accurate date assistant. ...
today's date : {todays_date}
chat_history:
"""
```
`{todays_date}` is a blank (a template variable). The empty `chat_history:` line is a leftover placeholder that nothing fills.

> **Why keep prompts in a separate `.py` file?** Same reason you keep SQL in stored procedures: you can change the wording without touching the logic, and several notebooks can share it.

### Cell 7, line by line
```python
from langchain_prompts import DATE_ASSISTANT_SYSTEM_PROMPT   # our own file, imported like a module
from datetime import datetime
from langchain_core.prompts import ChatPromptTemplate

prompt = ChatPromptTemplate.from_messages([
    ("system", DATE_ASSISTANT_SYSTEM_PROMPT),   # role = system → WHO the AI is + rules
    ("human",  "{user_query}")                   # role = human  → the user's words (another blank)
])
```

| Thing | Type | Explanation |
|---|---|---|
| `ChatPromptTemplate` | class | A blueprint made of **several messages**, each with a role |
| `.from_messages([...])` | class method (a factory, like `Shared Function Create()` in VB) | Builds the template from a list of `(role, text)` tuples |
| `"system"` | role | Instructions the user never sees: persona and rules |
| `"human"` | role | What the user typed |

```python
messages = prompt.format_messages(
    user_query = example_user_query,
    todays_date = datetime.now().strftime("%Y-%m-%d"))
```

| Thing | Explanation |
|---|---|
| `.format_messages(**blanks)` | Fills **every** `{blank}` in **every** message and returns a `list` of message objects |
| `datetime.now().strftime("%Y-%m-%d")` | Today as text, e.g. `"2026-12-16"`. `%Y` = 4-digit year, `%m` = month, `%d` = day |

**Result** (shown in cell 7's output):
```
[SystemMessage(content="You are a helpful ... today's date : 2026-12-16 ..."),
 HumanMessage(content="What is tomorrow's date?")]
```

**Cell 8:** `messages[0].content` gives the first message (the `SystemMessage`), and `.content` is its text. Print it to check the date was filled in.

### The 4 message types (the comment at the bottom of cell 7)
| Class | Who "speaks" it | Example |
|---|---|---|
| `SystemMessage` | You, the developer | "You are a date assistant…" |
| `HumanMessage` | The user | "What is tomorrow's date?" |
| `AIMessage` | The model | "2026-12-17" (or a tool-call request) |
| `ToolMessage` | Your tool code | "28.27" (the result of `circle_area`) |

> **Remember:** a chat model's input is just a **list of these messages**. Everything later in the notebook (memory, tools, agents) works by adding more messages to that list.

🧪 **Try it:** change the human text to `"What day was it 10 days ago?"` and re-run cells 7 and 8.

---

## Section 2 (cells 9–11): Chat models

```python
from langchain.chat_models import init_chat_model
llm = init_chat_model(model="gpt-4o-mini", temperature=0)
```

| Piece | Explanation |
|---|---|
| `init_chat_model(...)` | A **factory function**. It works out the provider from the model name (`gpt-…` means OpenAI), imports `langchain-openai` behind the scenes, and returns a `ChatOpenAI` object |
| `model="gpt-4o-mini"` | Which brain to use: small, fast and cheap |
| `temperature=0` | Randomness. `0` gives the same answer each time (good for facts and dates). `0.7` or higher is more creative. |
| `llm` | The object you'll call. Its class is `ChatOpenAI`, but you never need to know that. |

### The "universal remote" (the Runnable interface)
Every model, prompt, parser, chain and agent in LangChain is a **Runnable**. They all have the same three buttons:

| Method | Input | Output | Use when |
|---|---|---|---|
| `.invoke(x)` | one input | one full result | normal calls |
| `.stream(x)` | one input | a generator of chunks | chat UIs (typewriter effect) |
| `.batch([x1, x2, …])` | a list | a list of results (run in parallel) | 50 tickets to classify at once |

> **In C# terms:** `Runnable` is an **interface** (think `IRunnable` with `Invoke`, `Stream` and `Batch`). A prompt, a model and an agent are all different classes that implement it, which is why you can join them together with `|`.

### Running it with OpenRouter (you're using course credits)
OpenRouter uses the same request format as OpenAI, so only the address and the key change:
```python
import os
llm = init_chat_model(
    model="openai/gpt-4.1-mini",                # OpenRouter's name for the model
    model_provider="openai",                    # "use the OpenAI driver"
    base_url="https://openrouter.ai/api/v1",    # ...but send requests to OpenRouter
    api_key=os.getenv("OPENROUTER_API_KEY"),
    temperature=0)
```
Everything below this cell then works unchanged. In cell 4, also change the `assert` to check `OPENROUTER_API_KEY`. In cell 24, which creates the model a second time, use the same call.

---

## Section 3 (cells 12–15): `invoke`

```python
response = llm.invoke(messages)   # send the list, wait for the whole answer
response                          # shows the full AIMessage object
print(response.content)           # only the text
```

What `response` contains (an `AIMessage`):

| Attribute | Example | Use |
|---|---|---|
| `.content` | `"2026-12-17"` | The answer text |
| `.response_metadata` | `{'model_name': 'gpt-4o-mini', 'finish_reason': 'stop', ...}` | Debugging |
| `.usage_metadata` | `{'input_tokens': 85, 'output_tokens': 7, 'total_tokens': 92}` | **Cost tracking** (Week 1: tokens cost money) |
| `.tool_calls` | `[]` | Empty here (see Section 6) |
| `.id` | `"run-…"` | Tracing ID (used by LangSmith/Langfuse later) |

🧪 **Try it:** `print(response.usage_metadata)`. That one number is how you'll estimate the monthly cost of your FixIt bot.

---

## Section 3.1 (cells 16–17): `stream`

```python
for chunk in llm.stream(messages):
    print(chunk.content, end="", flush=True)
```

| Piece | Explanation |
|---|---|
| `llm.stream(messages)` | Returns a **generator**: a lazy list that produces items one at a time as the model produces them. In C# this is `IEnumerable` with `yield return`. |
| `chunk` | An `AIMessageChunk`, a small piece of the answer (one or a few tokens) |
| `end=""` | Don't add a new line after each chunk |
| `flush=True` | Print **now** instead of waiting for the output buffer to fill |

**Why it matters:** the total time is the same, but the user sees the first word in about 0.3 s instead of waiting 5 s for the full answer. The measure for this is called **TTFT (time to first token)**.

🧪 **Try it:** ask for "a 200-word story about a broken laptop" and compare `invoke` and `stream`.

---

## Section 4 (cells 18–20): Chaining with LCEL (`|`)

```python
from langchain_core.output_parsers import StrOutputParser

chain = prompt | llm | StrOutputParser()

print(chain.invoke({'user_query': example_user_query,
                    'todays_date': datetime.now().strftime("%Y-%m-%d")}))
```

### What `|` does
It works like a factory assembly line. The **output of the left side becomes the input of the right side**:

```
{dict of blanks}  →  prompt  →  [list of messages]  →  llm  →  AIMessage  →  StrOutputParser  →  "2026-12-17"
```

| Step | Input type | Output type |
|---|---|---|
| `prompt` | `dict` (`{'user_query':…, 'todays_date':…}`) | `list[Message]` |
| `llm` | `list[Message]` | `AIMessage` |
| `StrOutputParser()` | `AIMessage` | `str` (it simply returns `.content`) |

**What changed from cell 14:** before, you called `format_messages()` and then `invoke()` and then `.content` yourself. Now one `chain.invoke(dict)` does all three steps.

> **How `|` works in Python:** Python lets a class define what `|` means through the method `__or__`. LangChain's Runnable defines `__or__` to mean "make a `RunnableSequence` of these two". It's the same as operator overloading in C# (`public static X operator |(...)`).

> **When to use what (from the notebook's note):** use `|` chains for straight-line steps. Anything that **loops or branches** (an agent, or your RAG escalation flow) belongs in LangGraph or `create_agent`.

---

## Section 5 (cells 21–24): Structured output

### The idea
You want a filled-in **form**, not a chatty paragraph:
- ❌ `"Sure! Your time off starts on the 17th and ends on..."`
- ✅ `{'start_date': '2026-12-17', 'end_date': '2026-12-20'}`

### Cell 23: four ways to describe the form
Pydantic `BaseModel`, `TypedDict`, `dataclass`, or a raw JSON schema. LangChain converts any of them into a JSON schema and sends it to the model.

### Cell 24, line by line
```python
class DateRange(TypedDict):      # the "form": 2 fields, both strings
    start_date: str
    end_date: str

llm = init_chat_model(model="gpt-4o-mini", temperature=0)
structured_llm = llm.with_structured_output(DateRange)
```

| Piece | Explanation |
|---|---|
| `TypedDict` | A dict with **declared keys and types**. Result: `llm_response["start_date"]` |
| `.with_structured_output(Schema)` | Returns a **new runnable** that (1) sends the schema to the model, and (2) parses the reply into that shape. The original `llm` is unchanged. |
| `structured_llm` | Same buttons (`invoke`, `stream`, `batch`) but it returns a `dict` instead of an `AIMessage` |

**The commented-out Pydantic version:**
```python
class DateRange(BaseModel):
    start_date: str = Field(default=None, description="Start Date of the date range")
    end_date:   str = Field(default=None, description="End Date of the date range")
```

| | `TypedDict` | Pydantic `BaseModel` |
|---|---|---|
| Result type | `dict` → `r["start_date"]` | object → `r.start_date` |
| Validation | none | yes (wrong type raises an error) |
| Field descriptions | no | `Field(description=...)`, **sent to the model** as a hint |
| Use for | quick demos | real projects (your FixIt `RepairRequest`) |

> **Tip:** the `description=` text is part of the prompt. Fuzzy descriptions give fuzzy extraction. When extraction is wrong, **fix the schema description first**.

### The prompt in `langchain_prompts.py`
```python
output:
{{
start_date: '2025-10-04'
end_date: '2025-10-05'
}}
```
**Why double braces `{{ }}`?** In a template, `{x}` means "a blank to fill". To show a literal `{` you write `{{`. If you used single braces, LangChain would treat `start_date: …` as a blank you forgot to fill and raise a `KeyError`.

The `<EXAMPLE> … </EXAMPLE>` block is **few-shot prompting** (Week 1 Session 1): one worked example teaches the model the format.

```python
chain = prompt | structured_llm
llm_response = chain.invoke({'todays_date': todays_date, 'user_query': "I need time off for the next 4 days"})
# → {'start_date': '2026-12-17', 'end_date': '2026-12-20'}
```

🧪 **Try it:** switch to the Pydantic class and print `llm_response.start_date`. Then add a field `reason: Optional[str] = Field(description="Why they need time off, if given")` and ask: *"I need Friday off for my daughter's school concert"*.

---

## Section 6 (cells 25–28): Tool calling

### The idea
LLMs are bad at maths and don't know live data. So you give them **gadgets**, and the model decides **when** to use one and **which** one.

> ⚠️ **The most important fact in this notebook:** the model **never runs your function**. It only **asks** for it to be run ("please call `circle_area` with radius = 3"). **Your code** runs it.

### Cell 27, line by line
```python
from langchain.tools import tool
from langchain.messages import HumanMessage
import math

@tool
def circle_area(radius: float) -> float:
    """Return the area of a circle for a given radius."""
    return math.pi * radius * radius
```

| Piece | Explanation |
|---|---|
| `@tool` | A **decorator**: it wraps the function and turns it into a `StructuredTool` object. Comparable to a C# attribute like `[WebMethod]`, but it actually replaces the function with a wrapper. |
| function **name** `circle_area` | Becomes the tool name the model sees |
| **type hints** `radius: float` | Become the tool's input schema (`{"radius": {"type": "number"}}`) |
| **docstring** `"""Return the area…"""` | Becomes the tool **description**. The model reads it to decide **when** to use the tool. **No docstring means a confused model.** |

You can see what the model sees:
```python
print(circle_area.name)          # circle_area
print(circle_area.description)   # Return the area of a circle for a given radius.
print(circle_area.args)          # {'radius': {'title': 'Radius', 'type': 'number'}}
```

```python
tools = [circle_area]
llm_with_tools = llm.bind_tools(tools)    # hand the "tool manual" to the brain
msg = HumanMessage(content="I have a circular garden of radius 3. What's the area?")
ai_msg = llm_with_tools.invoke([msg])
```

| Piece | Explanation |
|---|---|
| `.bind_tools(tools)` | Returns a new runnable that sends the tool schemas with **every** request |
| `HumanMessage(content=…)` | Building the message yourself, instead of through a template |
| `ai_msg` | An `AIMessage` whose `.content` is usually **empty** and whose `.tool_calls` is filled |

What the output shows:
```python
ai_msg.tool_calls
# [{'name': 'circle_area', 'args': {'radius': 3}, 'id': 'call_abc123', 'type': 'tool_call'}]
```

| Key | Meaning |
|---|---|
| `name` | Which tool the model wants |
| `args` | A dict of arguments the model extracted from "radius of 3" |
| `id` | A ticket number. The answer must quote it so the model can match result to request. |

`getattr(ai_msg, "tool_calls", None)` means "read `.tool_calls` if it exists, otherwise `None`". It's a safe property read, like `?.` in C#.

### Cell 28: **you** are the loop
```python
if getattr(ai_msg, "tool_calls", None):           # did the model ask for a tool?
    for tool_call in ai_msg.tool_calls:           # it may ask for several
        if tool_call["name"] == "circle_area":    # manual dispatch (a switch on the name)
            r = float(tool_call["args"]["radius"])
            result = circle_area.invoke({"radius": r})   # tools are Runnables too → .invoke(dict)
            final = f"The area is approximately {result:.2f} square units."
else:
    final = ai_msg.content                        # no tool needed → the model answered directly
```

`{result:.2f}` is an f-string format: 2 decimal places, giving `28.27`.

**What this demo skips:** it formats the answer **itself** and never gives the result back to the model. The real loop sends the result back as a `ToolMessage` so the **model** writes the final reply:
```python
from langchain.messages import ToolMessage
history = [msg, ai_msg]
for tc in ai_msg.tool_calls:
    output = circle_area.invoke(tc["args"])
    history.append(ToolMessage(content=str(output), tool_call_id=tc["id"]))  # quote the ticket number
final_msg = llm_with_tools.invoke(history)
print(final_msg.content)   # "The area of your garden is about 28.27 square metres."
```
This write-it-yourself version is exactly what `create_agent` automates in the next section.

---

## Section 7 (cells 29–31): `create_agent`

### Agent = model + harness
| Part | Job |
|---|---|
| **Model** (brain) | Reads the messages, then decides: call a tool, or give the final answer |
| **Harness** (loop) | Runs the requested tool, appends a `ToolMessage`, calls the model again, and **repeats until no more tool calls** |

```
user question → model → tool_calls? ── yes → run tools → ToolMessages → model again ↺
                                  └── no  → final answer ✅
```

### Cell 30
```python
from langchain.agents import create_agent

@tool
def rectangle_area(length: float, width: float) -> float:
    """Return the area of a rectangle given its length and width.

    Args:
        length: The length of the rectangle
        width: The width of the rectangle
    """
    return length * width
```
**What's new:** the `Args:` section (Google docstring style). With `@tool`, each argument's description is read from here and sent to the model, so it knows exactly what `length` means.

```python
agent = create_agent(
    model=llm,                                   # the brain (a model object or a string like "openai:gpt-4o-mini")
    tools=[circle_area, rectangle_area],         # the toolbox: the agent picks
    system_prompt="You are a helpful geometry assistant. Always show your calculations.")
```
`create_agent` returns a **compiled LangGraph graph** (yes, LangGraph is already running underneath). It's another Runnable, so it has `.invoke`, `.stream` and `.batch`.

### Cell 31
```python
result = agent.invoke({"messages": [{"role": "user", "content": question}]})
```

| Piece | Explanation |
|---|---|
| `{"messages": [...]}` | An agent's input is a **state dict**, not a plain list. `"messages"` is the conversation. |
| `{"role": "user", "content": …}` | A plain dict that LangChain converts to a `HumanMessage` (a shortcut) |
| `result["messages"]` | The **whole conversation**: question → AI tool calls → tool results → final answer |
| `result["messages"][-1].content` | `[-1]` means the last item, which is the final answer |

The "peek under the hood" loop prints something like:
```
HumanMessage: I have a circular pond with radius 3 and a rectangular patio...
AIMessage: called → ['circle_area', 'rectangle_area']     ← both tools requested in ONE turn (parallel)
ToolMessage: 28.274333882308138
ToolMessage: 20.0
AIMessage: The pond is π×3² ≈ 28.27, the patio is 4×5 = 20, combined ≈ 48.27 square units.
```
`type(msg).__name__` gives the class name as text, which is a cheap way to label each message.

> **Compare with Section 6:** there your `if tool_call["name"] == …` was hard-coded for one tool. Here, add a third tool to the list and the agent can use it with **zero** changes to the dispatch code.

🧪 **Try it:** add a `@tool def triangle_area(base: float, height: float) -> float` and ask about a pond, a patio **and** a triangular garden bed.

---

## Section 8 (cell 33): Chatbot with memory

```python
from langgraph.checkpoint.memory import InMemorySaver

agent = create_agent(model=llm, tools=[...], system_prompt="...",
                     checkpointer=InMemorySaver())          # ← NEW: memory

config = {"configurable": {"thread_id": "geometry-chat"}}   # ← NEW: which conversation
```

| Piece | Explanation |
|---|---|
| **checkpointer** | After every step, it saves the message list. On the next `invoke`, it loads the list back first. |
| `InMemorySaver()` | Saves in RAM, so it's lost when the kernel restarts. For production, swap it for `SqliteSaver` or `PostgresSaver` (same code otherwise). |
| `thread_id` | The **conversation ID**, like a session ID or a job number. A different ID means a fresh conversation. |
| `config=config` | Must be passed on **every** `invoke`, otherwise the agent doesn't know which conversation to load |

```python
while True:
    user_input = input("You: ").strip()       # in VS Code, an input box appears at the TOP of the window
    if not user_input: continue               # empty → ask again
    if user_input.lower() in ("quit", "exit"): break
    result = agent.invoke({"messages": [{"role": "user", "content": user_input}]}, config=config)
    print(f"Agent: {result['messages'][-1].content}\n")
```
**Notice:** you send **only the new message** each time. The checkpointer adds the history for you.

🧪 **Try it (proves the memory works):**
1. `You: a circle has radius 2, what's its area?`
2. `You: now double the radius`. It knows which circle you mean.
3. Stop the loop, change `thread_id` to `"chat-2"`, run again, and ask "what was the radius?". It doesn't know.

> ⚠️ If the cell seems stuck, it's waiting for `input()`. Type `quit` in the box at the top, or press the ■ (interrupt) button.

---

## Cheat sheet: one line per concept

| Concept | One-liner |
|---|---|
| `ChatPromptTemplate.from_messages` | A message blueprint with `{blanks}` |
| `.format_messages(**kw)` | Fill the blanks → list of messages |
| `init_chat_model(model, temperature)` | Load any provider's model |
| `.invoke / .stream / .batch` | The universal remote: one / typewriter / many |
| `AIMessage.usage_metadata` | Tokens, which means cost |
| `prompt \| llm \| parser` | An assembly line (`RunnableSequence`) |
| `StrOutputParser()` | `AIMessage` → `str` |
| `.with_structured_output(Schema)` | Get a typed form back, not chat |
| `{{ }}` in templates | A literal brace, not a blank |
| `@tool` + docstring + type hints | A function the model may request |
| `.bind_tools([...])` | Give the model the tool manual |
| `ai_msg.tool_calls` | The model's request: name + args + id |
| `ToolMessage(content, tool_call_id)` | Your tool's answer, sent back to the model |
| `create_agent(model, tools, system_prompt)` | The automatic tool loop (a LangGraph graph) |
| `checkpointer=InMemorySaver()` + `thread_id` | Conversation memory |

## How this maps to your Week 2 RAG engine
| Notebook concept | Where you'll use it |
|---|---|
| Prompt template with `{context}` + `{question}` | The answer node: "answer only from this context" |
| Structured output | Your router: `{intent, needs_escalation, device}` |
| `@tool` | `search_knowledge_base(query)` = the retriever wrapped as a tool |
| `create_agent` / LangGraph | The route → retrieve → answer / escalate flow |
| `thread_id` | One conversation per customer chat |
