"""Build notebooks/web-search-demo.ipynb, without outputs.

The cells are written here and in the part_*.py files beside this one
(each defines a list of cells: OPENAI_CELLS, BLOCK_CELLS, QUOTE_CELLS).
Building replaces the notebook and its outputs. To run it, from notebooks/:

    ../.venv/bin/python web-search-demo/build.py
    ../.venv/bin/jupyter nbconvert --to notebook --execute --inplace \
        --ExecutePreprocessor.timeout=900 web-search-demo.ipynb

A full run calls the Anthropic and OpenAI APIs (about $1.40) and needs
ANTHROPIC_API_KEY and OPENAI_API_KEY in the repo's .env. The "What this run
shows" cells were written from the committed run; searches vary, so a new
run can disagree with them.
"""
from pathlib import Path

import nbformat as nbf

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "web-search-demo.ipynb"

md = nbf.v4.new_markdown_cell
code = nbf.v4.new_code_cell
cells = []

cells.append(md("""# Web search: Claude Code's `WebSearch` vs the Messages API's `web_search`

Two different things are both called "web search", and they are easy to confuse (part 2b adds OpenAI's, which works like the second):

| | Claude Code's `WebSearch` (and `WebFetch`) | The Messages API's `web_search` (and `web_fetch`) |
|---|---|---|
| What it is | a tool of the Claude Code harness (CLI, Agent SDK), the one `mmqc-harness` grants with `web=True` | a *server tool* of the Claude API, declared in `tools=[...]` of a `messages.create` call |
| Who runs it | the CLI, which makes its own API call to run the search | Anthropic's servers, inside the same API call |
| What the model reads | a text result the CLI writes | the search results themselves |

This notebook runs both on the same question and prints **exactly what comes back**: what the session's model reads, and what our code can see. Then it does the same for fetching a page.

**Cost:** parts 1 to 4 about \\$0.30, part 5 about \\$0.60, part 6 about \\$0.50. **Needs** `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` (read from the repo's `.env`). Run it with the repo's `.venv` kernel."""))

cells.append(code("""import base64, json, os, tempfile, textwrap
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from claude_agent_sdk import (
    AssistantMessage, ClaudeAgentOptions, ResultMessage, TextBlock,
    ToolResultBlock, ToolUseBlock, UserMessage, query,
)

load_dotenv(Path.cwd().parent / ".env" if Path.cwd().name == "notebooks" else ".env")
assert os.environ.get("ANTHROPIC_API_KEY"), "ANTHROPIC_API_KEY not found"

MODEL = "claude-opus-5-5"     # the session's model in both cases ("claude-haiku-5-5" is much cheaper)
QUESTION = (
    "Do the colorectal cancer cell lines HCT-15 and DLD-1 come from the same patient? "
    "Search the web once, then answer in three sentences with your sources."
)
client = anthropic.Anthropic()
print("anthropic", anthropic.__version__, "| model", MODEL)"""))

cells.append(code("""def show(label, text, width=100, limit=None):
    \"\"\"Print a labelled block of text, wrapped, optionally cut at `limit` characters.\"\"\"
    text = str(text)
    cut = limit is not None and len(text) > limit
    body = text[:limit] if cut else text
    print(f"── {label} " + "─" * max(0, width - len(label) - 4))
    for line in body.splitlines() or [""]:
        print(textwrap.fill(line, width) if line.strip() else "")
    if cut:
        print(f"[... {len(text) - limit:,} more characters]")
    print()


async def run_claude_code(prompt, tool):
    \"\"\"One Claude Code session (Agent SDK) whose only tool is `tool`. Returns every message.\"\"\"
    options = ClaudeAgentOptions(
        model=MODEL,
        tools=[tool],                # the only tool the session has
        allowed_tools=[tool],        # run it without asking
        permission_mode="dontAsk",
        setting_sources=[],          # no ~/.claude or project settings
        max_turns=6,
        cwd=tempfile.mkdtemp(),
        stderr=lambda line: None,    # the CLI's own notices
    )
    return [m async for m in query(prompt=prompt, options=options)]


def show_claude_code(messages):
    \"\"\"Print the session: the model's tool calls, the tool results it read, its answer.\"\"\"
    results = []
    for m in messages:
        if isinstance(m, AssistantMessage):
            for b in m.content:
                if isinstance(b, ToolUseBlock):
                    show(f"MODEL CALLS {b.name}", json.dumps(b.input, ensure_ascii=False))
                elif isinstance(b, TextBlock):
                    show("MODEL WRITES", b.text)
        elif isinstance(m, UserMessage) and isinstance(m.content, list):
            for b in m.content:
                if isinstance(b, ToolResultBlock):
                    text = b.content if isinstance(b.content, str) else "\\n".join(
                        part.get("text", "") for part in b.content or [])
                    results.append(text)
                    show(f"TOOL RESULT: what the model reads ({len(text):,} characters)", text)
        elif isinstance(m, ResultMessage):
            print(f"Session: {m.num_turns} turns, ${m.total_cost_usd:.4f}")
    return results"""))

# ---------------- Part 1
cells.append(md("""## 1. Claude Code's `WebSearch` (through the Agent SDK)

A Claude Code session whose only tool is `WebSearch`, as `mmqc-harness` runs it. The model calls the tool with a query; the CLI runs the search and hands back a **text**. That text is everything the model gets."""))

cells.append(code("""cc_search = await run_claude_code(QUESTION, "WebSearch")
cc_search_results = show_claude_code(cc_search)"""))

cells.append(md("""**What to notice.**

- The result is not the search engine's output. It is a list of links (titles and URLs only) followed by a few paragraphs **written by another model call** that the CLI makes. The session's model never sees the pages, only that text.
- The CLI appends an instruction of its own to the result ("REMINDER: You MUST include the sources above...").
- The model can pass `allowed_domains` or `blocked_domains` in its call, but nothing outside the model enforces them: Claude Code's permission rules cannot block domains for `WebSearch`.

The Agent SDK also gives our code a structured copy of the result (`tool_use_result`). Its `tool_use_id` starts with `srvtoolu_`, the id of a Messages API server tool call: the CLI's `WebSearch` **is** a Messages API `web_search` call (part 2) made by the CLI, plus the summary."""))

cells.append(code("""for m in cc_search:
    if isinstance(m, UserMessage) and m.tool_use_result:
        r = m.tool_use_result
        print("keys:", list(r) if isinstance(r, dict) else type(r).__name__)
        show("tool_use_result (first 1,500 characters)", json.dumps(r, indent=1, ensure_ascii=False), limit=1500)"""))

# ---------------- Part 2
cells.append(md("""## 2. The Messages API's `web_search` (server tool)

The same question, as one `messages.create` call with the server tool declared. The search runs on Anthropic's side **within the call**, and the response contains every step as content blocks. (This uses the basic version, `web_search_20250305`. Newer versions add "dynamic filtering", where Claude writes code to filter results before reading them; left out here to keep the blocks readable.)"""))

cells.append(code("""def call_api(**request):
    # one Messages API call; returns the response body exactly as sent over the wire (JSON)
    raw = client.messages.with_raw_response.create(model=MODEL, max_tokens=16000, **request)
    return json.loads(raw.http_response.text)

api_search = call_api(
    tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 2}],
    messages=[{"role": "user", "content": QUESTION}],
)
blocks = api_search["content"]
print("stop_reason:", api_search["stop_reason"])
print("blocks:", [b["type"] for b in blocks])
print("usage:", json.dumps(api_search["usage"], indent=1))"""))

cells.append(code("""for b in blocks:
    t = b["type"]
    if t == "thinking":
        show("THINKING (hidden by default)", repr(b.get("thinking", ""))[:200])
    elif t == "server_tool_use":
        show(f"MODEL CALLS {b['name']}", json.dumps(b["input"], ensure_ascii=False))
    elif t == "web_search_tool_result":
        content = b["content"]
        if isinstance(content, dict):                       # an error comes back as one object
            show("SEARCH ERROR", content)
            continue
        lines = []
        for r in content:
            blob = r.get("encrypted_content", "")
            lines.append(f"• {r['title']}\\n  {r['url']}\\n  page_age={r.get('page_age')}  "
                         f"encrypted_content: {len(blob):,} characters, starts {blob[:40]!r}")
        show(f"SEARCH RESULTS: {len(content)} results", "\\n".join(lines))
    elif t == "text":
        show("MODEL WRITES", b["text"])
        for c in b.get("citations") or []:
            print(f"   cites {c.get('url')}\\n     cited_text: {c.get('cited_text')!r}\\n")"""))

cells.append(md("""**What to notice.**

- **The model read the results directly**, inside the API call: no second model wrote a summary for it.
- **Our code sees titles, URLs and `page_age`, but not the page text.** The text is in `encrypted_content`, which only Anthropic's API can read. It exists so that the conversation can continue: in a later turn, these blocks are sent back unchanged and Claude can read and cite them again.
- **The citations are the only page text we see in the clear:** `cited_text`, at most 150 characters, copied word for word from the page.

Trying to read `encrypted_content` ourselves gives nothing usable:"""))

cells.append(code("""first = next(b for b in blocks if b["type"] == "web_search_tool_result")["content"][0]
blob = first["encrypted_content"]
try:
    raw = base64.b64decode(blob + "=" * (-len(blob) % 4))
    print(f"{len(raw):,} bytes after base64; first bytes: {raw[:60]!r}")
    print("printable fraction:", round(sum(32 <= x < 127 for x in raw) / len(raw), 2))
except Exception as exc:
    print("not base64:", exc)"""))

exec((HERE / "part_openai.py").read_text())
cells.extend(OPENAI_CELLS)

# ---------------- Part 3
cells.append(md("""## 3. Fetching a page: Claude Code's `WebFetch` vs the Messages API's `web_fetch`

Here the two differ the other way round. Claude Code's `WebFetch` takes a URL **and a prompt**: the CLI fetches the page, a smaller model answers the prompt from it, and the session's model reads only that answer. The Messages API's `web_fetch` returns the page's text itself, in the clear.

The URL is Cellosaurus's page for HCT 15 (change `FETCH_URL` to try another, for example one of the search results; the Messages API only fetches URLs that already appear in the conversation, so it goes in the user message). The two fetch from different places: Claude Code's `WebFetch` from our machine, the API's `web_fetch` from Anthropic's servers, so a site can answer one and refuse the other."""))

cells.append(code("""search_urls = [r["url"] for b in blocks if b["type"] == "web_search_tool_result"
               and isinstance(b["content"], list) for r in b["content"]]
print("search results:", *search_urls, sep="\\n  ")
FETCH_URL = "https://www.cellosaurus.org/CVCL_0292"   # Cellosaurus, HCT 15: open, no JavaScript needed
FETCH_ASK = "What does this page say about where HCT-15 and DLD-1 come from?"
print(FETCH_URL)"""))

cells.append(code("""cc_fetch = await run_claude_code(
    f"Use WebFetch on {FETCH_URL} with the prompt: {FETCH_ASK!r}. Then report what it returned.",
    "WebFetch",
)
cc_fetch_results = show_claude_code(cc_fetch)"""))

cells.append(code("""page_texts = []
api_fetch = call_api(
    tools=[{"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 2}],
    messages=[{"role": "user", "content": f"Fetch {FETCH_URL}. {FETCH_ASK}"}],
)
fetch_blocks = api_fetch["content"]
print("blocks:", [b["type"] for b in fetch_blocks])
for b in fetch_blocks:
    if b["type"] == "web_fetch_tool_result":
        result = b["content"]
        if result.get("type") != "web_fetch_result":
            show("FETCH ERROR", result)
            continue
        doc = result["content"]
        source = doc["source"]
        print("url:", result["url"], "| retrieved_at:", result.get("retrieved_at"))
        print("document title:", doc.get("title"), "| source type:", source["type"], source.get("media_type"))
        page_text = source.get("data", "")
        page_texts.append(page_text)
        show(f"PAGE TEXT, in the clear ({len(page_text):,} characters)", page_text, limit=2000)
    elif b["type"] == "text":
        show("MODEL WRITES", b["text"])
print("usage:", json.dumps(api_fetch["usage"]))"""))

# ---------------- Part 4
cells.append(md("""## 4. Side by side"""))

cells.append(code("""def chars(xs):
    return sum(len(x) for x in xs)

search_results = [b for b in blocks if b["type"] == "web_search_tool_result" and isinstance(b["content"], list)]
rows = [
    ("Claude Code WebSearch: text the model reads", f"{chars(cc_search_results):,} characters"),
    ("Messages API web_search: results returned", f"{sum(len(b['content']) for b in search_results)} results, "
        f"{sum(len(r.get('encrypted_content', '')) for b in search_results for r in b['content']):,} encrypted characters"),
    ("Messages API web_search: input tokens of the call", f"{api_search['usage']['input_tokens']:,}"),
    ("OpenAI web_search: sources consulted", f"{len(oa_sources)} URLs, no page text"),
    ("OpenAI web_search: input tokens of the call", f"{oa['usage']['input_tokens']:,}"),
    ("Claude Code WebFetch: text the model reads", f"{chars(cc_fetch_results):,} characters"),
    ("Messages API web_fetch: page text returned", f"{len(page_texts)} page(s), " + ", ".join(f"{len(t):,}" for t in page_texts) + " characters"),
]
for k, v in rows:
    print(f"{k:<55} {v}")"""))

cells.append(md("""| | Claude Code `WebSearch` | API `web_search` | OpenAI `web_search` | Claude Code `WebFetch` | API `web_fetch` |
|---|---|---|---|---|---|
| Session's model reads | a text the CLI writes: links and a summary by another model call | the search results (inside the API call) | the search results, and pages it opens (inside the API call) | a smaller model's answer to the fetch prompt | the whole page text |
| Our code sees | that same text, and a structured copy | titles, URLs, `page_age`; page text **encrypted**; citations with up to 150 characters of page text | the queries, every source URL consulted, citations as URL, title and position in the answer; no page text | that same answer | the whole page text |
| Raw page text reaches the session's model | no | yes | yes | no | yes |
| Blocking domains | only if the model passes them; nothing enforces it | `allowed_domains` or `blocked_domains` | `filters.allowed_domains` or `blocked_domains`, up to 100 | `WebFetch(domain:…)` rules | `allowed_domains` or `blocked_domains` |
| Where it runs | Claude Code (CLI, Agent SDK); a Messages API search made by the CLI | any Messages API call; not on Bedrock | any Responses API call; EU processing on EU-region projects | Claude Code; fetches from our machine | any Messages API call, fetching from Anthropic's servers; not on Bedrock |

**For the plan** ([`thinking/plans/2026-12-16-phase-2-web-search.md`](../thinking/plans/2026-12-16-phase-2-web-search.md)): our `ask_web` tool would make a call like part 2 with an inner model that is given only the question. The session that calls `ask_web` then sees an answer with citations, as with Claude Code's `WebSearch`, but with domain blocking and the full list of sources, and on every provider."""))

exec((HERE / "part_blocking.py").read_text())
cells.extend(BLOCK_CELLS)

exec((HERE / "part_quotes.py").read_text())
cells.extend(QUOTE_CELLS)

nb = nbf.v4.new_notebook(cells=cells)
nb.metadata["kernelspec"] = {"display_name": "Python 3", "language": "python", "name": "python3"}
nbf.write(nb, OUT)
print("written", OUT)
