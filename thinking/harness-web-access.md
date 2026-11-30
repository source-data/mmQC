# Web search and web fetch in `mmqc-harness` — design note

**Status:** draft, 2026-11-30. Branch `harness-web-access` (from
`harness-pdf-part`). Nothing implemented. Seven decisions at the end.

## What is asked

A session should be able to **search the web** and **fetch a page by URL**.
Today it can do neither: its only tool is `Skill`
([guide §4](../mmqc_harness/docs/guide.md#4-containment-what-a-session-can-do)),
and `WebFetch` and `WebSearch` are on `runtime.AGENTIC_FORBIDDEN_TOOLS` with
the reason "no network capability is justified by any skill's needs". That
reason no longer holds for every caller; the rest of the containment profile
should.

## What is already decided

[ref-checklist-design.md](ref-checklist-design.md) § Harness extension
(2026-10-21) settled most of the shape:

- **Network only through tools we control. No built-in `WebFetch`.** It
  converts the page and has a second, unpinned model answer a prompt about
  it, so what the session sees depends on that model; it cannot be recorded
  and replayed at our layer; OpenAI has no equivalent.
- **A registry owned by the runtime.** A capability name maps to one Python
  function with an input schema and a `network` flag. A checklist may choose
  from the registry, never add to it. `model-defaults.yaml` still cannot set
  tools.
- **Record, then replay.** Production records every network response;
  benchmark runs replay them, and a request missing from the store fails
  rather than going live.
- **Thin adapters per provider**: an in-process MCP server on `claude-sdk`,
  function tools on OpenAI.

One thing has changed since: that note deferred the OpenAI arm. OpenAI is now
the default provider (`agentic-openai`), and exp-12 compares providers, so
**both adapters are needed from the first step**.

## Native tools or our own

| | Native (Claude Code `WebSearch`/`WebFetch`; OpenAI hosted `web_search`) | Our own (`web-search`, `fetch-url` in the registry) |
|---|---|---|
| Same on both providers | No. Claude has search and fetch; OpenAI has search only, which opens pages itself. Different indexes. | Yes: one function, the same text to both models |
| What the model sees | Claude `WebFetch`: a second model's answer, not the page | The page's text, as we extracted it |
| Recorded | Partly: queries and URLs through the `PreToolUse` hook; OpenAI's result content is not fully exposed | Fully: request, response, hash |
| Replayable for benchmarks | No | Yes |
| New dependency | None | A search API (key, cost, terms) and an HTTP client |
| Effort | Small: remove two names from the forbidden list on `claude-sdk`, add one hosted tool on OpenAI | Plumbing in both adapters, plus the two functions |

**Recommendation: our own, for both.** Native tools would make exp-12-style
comparisons measure the providers' web tooling rather than the models, and
they cannot be replayed. The 2026-10-21 decision already excludes
`WebFetch`. Search is the only place where native is tempting, because any
search backend is someone else's index anyway; but a backend we call still
gives the same results to both providers and lets us record them. Native
search stays a fallback if no search API is acceptable (decision 2).

## Design

**1. The grant.** `assemble_runtime(..., capabilities=("web-search",
"fetch-url"))` and the same on `runtime_session`. Names are validated against
the registry; an unknown one is refused. The set is recorded like the
orientation and the instruction: on the layout, in `tool_audit.json` under
`capabilities`, and in `session_cache_key`. **The default is empty, and an
empty grant leaves a session exactly as it is today**: same options, same
`CLAUDE.md`, same cache key. A regression test pins that. Checklist-declared
requests (ref-checklist's `model-config.yaml`, union over the closure) come
later and feed the same parameter.

**2. The registry.** A new module, `mmqc_harness.capabilities`: name → async
function, input JSON schema, description, `network` flag. Both adapters read
it, and unit tests call the functions directly.

**3. Adapters.**
- `claude-sdk`: `create_sdk_mcp_server("mmqc", [...])` (present in 0.2.165)
  serves the granted functions in our own process; the model sees
  `mcp__mmqc__web_search`. Those names go into `allowed_tools`; `tools`
  stays `["Skill"]`; `WebFetch` and `WebSearch` stay forbidden. To verify,
  as gate 3B did: the tool set the SDK *reports* at start-up is `Skill` plus
  the grant, nothing else.
- OpenAI: one function schema per granted capability next to `Skill`,
  dispatched in the loop where it now answers "No tool named …".
- Both go through the existing `PreToolUse` hook, so the audit's `calls`
  and an operator's approver see every web call.

**4. Orientation.** The default `CLAUDE.md` says the session has exactly one
tool and that nothing has to be fetched. A session with a grant needs
different text: a second template, chosen only when the grant is non-empty,
so `fig-checklist` sessions keep today's text. The opening instruction is
not touched (it is benchmarked).

**5. What is recorded.** For each network call, in the audit under `web`:
the tool, the request (query or URL), final URL after redirects, status,
content type, byte count, SHA-256 of the body, and time. Bodies are saved
under `artifacts/intermediates/web/`, which is the record half of record
and replay. The replay mode itself waits for the first benchmark that needs
it (step 4).

**6. `fetch-url`.** GET only, `http` and `https`, at most a few redirects, a
timeout, and a size cap. HTML is reduced to readable text; plain text and
JSON pass through; the output is truncated with a marker that says so.
Loopback, private and link-local addresses are refused, after DNS
resolution and after every redirect: in production the harness runs inside
soda-curation's container network. PDFs: decision 6.

**7. Limits.** A per-session budget of web calls, separate from
`max_turns`, reported in the audit when hit. Retries with backoff for 429
and 5xx, since 38 concurrent sessions share one key.

**8. Untrusted content.** A fetched page is third-party text inside a
session and can carry instructions. Results are returned labelled as
fetched content, and the orientation says that fetched content is evidence,
never instruction. The recorded bodies make an incident reproducible.

**9. Egress and confidentiality.** Today a session sends nothing anywhere
except to the model provider. With these tools, text the model writes
leaves the process: a search query, or a URL with a query string. That text
can come from an unpublished manuscript. The OpenAI session already sets
`store=False` so that unpublished figures are not stored at OpenAI; a search
API's retention terms matter for the same reason. Options: accept it and
record every outgoing request; restrict `fetch-url` to an allowlist of
domains (doi.org, Crossref, PubMed, Europe PMC, bioRxiv, …); or both, with
the allowlist as a caller setting. Decision 5.

## Plan

1. **Plumbing, no network.** The grant, the registry, both adapters, the
   orientation variant, the audit fields and the cache key, tested with a
   fake offline capability. The regression test for an empty grant. The
   reported tool set checked on a real `claude-sdk` session.
2. **`fetch-url`**, with the address checks and recording.
3. **`web-search`**, once the backend is chosen.
4. **Replay**, with the first benchmark that uses web tools.

Each step updates the CHANGELOG and guide §4, whose table and
forbidden-tool reasons change.

## Decisions needed

1. **Our own tools or native ones?** Recommended: our own, for both search
   and fetch. Native search is a departure from 2026-10-21.
2. **Search backend.** Candidates: Brave Search API, Tavily, Exa, a Google
   results API (Serper, SerpAPI). Criteria: result quality for scientific
   queries, cost at 38 concurrent sessions, retention terms for queries.
3. **Who grants.** Recommended: the caller only, for now; checklist-declared
   capabilities with ref-checklist.
4. **Fetch scope.** Any public URL, or an allowlist by default?
5. **Confidentiality.** May text derived from an unpublished manuscript
   leave in search queries and URLs? For production this may need EMBO's
   answer, not ours.
6. **PDFs from `fetch-url`.** Return extracted text, refuse, or return the
   PDF? Whether a tool result can carry a document on both APIs is
   unverified.
7. **First user.** dagskill's reviews, ref-checklist, or soda-curation?
   That sets the order of steps 3 and 4: a benchmark needs replay before it
   needs search.
