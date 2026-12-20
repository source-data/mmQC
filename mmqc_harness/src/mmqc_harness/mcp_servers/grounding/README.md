# The grounding MCP server

A web search for checking facts in agent sessions: one tool, `ask_web`. A
question goes in; an answer comes out in segments, each with the sources and
the quoted page text it rests on, or marked `cited: false`. Behind it,
Anthropic's web search on the Messages API (`web_search_20250305`), run by a
model (Sonnet 5.5 by default) that sees the question and its own prompt
and nothing else.

Install it with `pip install "mmqc-harness[grounding-server]"`. Design and
decisions: `thinking/plans/2026-12-16-phase-2-web-search.md` (G1 to G10) and
`thinking/plans/2026-12-17-grounding-search-implementation.md`.

## What the caller controls

Nothing is applied unless the caller sets it (G3), except the cap on
questions:

| control | header | default |
|---|---|---|
| excluded works, by title and DOI (G8) | `Mmqc-Excluded-Works` (JSON list) | none |
| what a match does: `withhold` or `flag` | `Mmqc-On-Excluded` | none: required with excluded works |
| blocked domains | `Mmqc-Blocked-Domains` (comma-separated) | none; `PREPRINT_AND_REVIEW_DOMAINS` is offered |
| questions per session (G9) | `Mmqc-Call-Cap` | the server's `--call-cap`, 10 |
| the run's budget in dollars (G9) | the server's `--run-budget-usd` | none |
| the model, its effort, searches per question (G2) | the server's `--model`, `--effort`, `--max-uses` | Sonnet 5.5, medium, 5 |

There is no date limit (G10): no search backend holds one. A page cited from
a blocked domain withholds the answer; an uncited one is dropped from the
sources. The model never sees the headers.

## Files

| file | what it holds |
|---|---|
| `server.py` | the tool, the session's controls from its headers, the cap and budget, the record |
| `backend.py` | the search: Anthropic's Messages API call, segments and citations, the cache, cost estimates |
| `leakage.py` | the excluded-works check and blocked domains |
| `models.py` | the result's schema (`SCHEMA_VERSION`) |
| `manager.py` | `grounding_server`: the server as a run's local process |
| `prompts/ask_web.v2.md` | the inner model's prompt (v2, approved after gate 2A; v1 of gate 1A kept for the records) |
| `skills/builtin-grounding-search/` | the sessions' skill (gate 4A): when to ask, how to phrase a question, how to read and report the answer; staged with a `grounding` grant and offered as the server's MCP prompt |

## Running it

```python
from mmqc_harness.mcp_servers.grounding import grounding_server

with grounding_server(cache_dir=Path("cache/grounding"), record_dir=Path("runs/x/grounding")) as grounding:
    headers = grounding.headers("example-1", excluded_works=[{"doi": "10.1101/745133"}],
                                on_excluded="withhold", blocked_domains=["biorxiv.org"])
    ...  # an MCP client at grounding.url, sending these headers
```

A harness session gets it by name, `web=("grounding",)`, with what it is
searched with in `assemble_runtime(..., grounding=GroundingSettings(...))`;
`run_session(..., servers={"grounding": grounding})` connects it, sending
the headers above (the guide, section 4). On its own:

```
mmqc-grounding-server                                    # stdio, one session
mmqc-grounding-server --transport streamable-http --port 8792 --cache-dir cache/grounding --record-dir runs/x
```

The key comes from `ANTHROPIC_API_KEY` or an `ant auth login` profile, never
the command line. Each call is recorded in `<record dir>/<session>/grounding.jsonl`,
without the response parts only Anthropic can read. The cache holds the
search's answer before the checks, which run on every call, so one cached
answer serves sessions with different excluded works.
