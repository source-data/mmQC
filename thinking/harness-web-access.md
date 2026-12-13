# Web search and web fetch in `mmqc-harness` — design note

**Status:** implemented and checked live (web tools and PubMed), 2026-11-30, on branch
`harness-web-access` (from `harness-pdf-part`).

## What is asked

dagskill's peer-review skills run through `mmqc-harness`. A reviewer checks
novelty claims, related work and the resources a manuscript cites, and for
that a session should be able to **search the web** and **read a page**.
Claude first. The model should decide for itself when to search.

Until now a session could do neither: its only tool was `Skill`, and
`WebSearch` and `WebFetch` were on `runtime.AGENTIC_FORBIDDEN_TOOLS`.

## Decided

**1. Claude Code's built-in tools, not our own.** The model is trained on
`WebSearch` and `WebFetch`, Anthropic runs the search, and there is no
search API, key or contract to manage. For reviews, performance and
reliability come first. Building our own `web-search` and `fetch-url` (the
earlier draft of this note) would have bought identical tools on both
providers and record and replay, at the price of a tool the model was never
trained on and a third-party search API. Google is not an option for that
anyway: its Custom Search JSON API closed to new customers in January 2026
and shuts down on 1 January 2027.

This reverses, for this use, the 2026-10-21 decision in
[ref-checklist-design.md](ref-checklist-design.md) ("no built-in
`WebFetch`"). Its reasons were reproducibility (no replay), the second
model inside `WebFetch`, and the lack of an OpenAI equivalent. The first and
third matter for a benchmark, less for reviews. The second is real and is
documented rather than avoided (below). The reference checklist, when it is
built, can still choose its own tools.

**2. Both search and fetch.** Search returns titles, URLs and some text,
which often answers "does related work exist". Fetch is for reading one
page: a key earlier paper's abstract, a repository or accession the
manuscript cites, a protocol. It costs only tokens and the model uses it
only when search falls short. The audit records every call, so after a few
runs dagskill can count how often `WebFetch` was used; if rarely, drop it.

**3. The caller grants it, off by default, with one switch.** `web=` on
`runtime_session` or `assemble_runtime` covers everything that reaches the
network: `False` (the default) means none of it, `True` all of it, and a
collection of names a subset. Without it, a session is exactly what it was:
same options, same `CLAUDE.md`, same cache key. mmQC's checks never set it.

**4. Claude only, for now.** `run_session` refuses a grant on any provider
other than `claude-sdk`, before anything is sent. Otherwise the OpenAI
session would run without web tools, silently. OpenAI's hosted `web_search`
can come later as its own step.

**5. PubMed is part of the network grant (decided 2026-11-30).** Anthropic's
PubMed MCP server (`https://pubmed.mcp.claude.com/mcp`) gives structured,
read-only lookups (search, metadata, related articles, citation lookup, ID
conversion, PMC full text) that publisher pages often refuse to
`WebFetch`. It needs no credentials: an unauthenticated MCP `initialize`
answered 200. It is granted through `web=`, not a switch of its own,
because a caller who sets `web=False` expects no network at all (Thomas).
`web=("pubmed",)` grants it alone, for an arm without open web access.

## What was implemented

- `runtime.AGENTIC_WEB_TOOLS = ("WebSearch", "WebFetch")`;
  `runtime.AGENTIC_MCP_SERVERS = {"pubmed": …}`, a list a caller chooses
  from and cannot add to; `runtime.AGENTIC_NETWORK_CAPABILITIES`, the two
  together: what `web=True` grants.
- `RuntimeLayout.web`, the granted names; `web=` on `assemble_runtime` and
  `runtime_session`. Unknown names are refused.
- `session_options`: granted web tools are added to `tools` and
  `allowed_tools` and dropped from `disallowed_tools`; a granted server goes
  into `mcp_servers`, with `mcp__<name>` in `allowed_tools`. Nothing else
  changes; a test pins that. All domains are allowed.
- `model-defaults.yaml` may set neither `tools` nor `mcp_servers`, like the
  other permission keys.
- **The grant needs the caller's orientation.** The default `CLAUDE.md`
  tells the session that `Skill` is its only tool and nothing has to be
  found, so `web=True` without `orientation=` is refused. The harness does
  not supply a web-aware template: what the web is for is the
  application's call.
- `tool_audit.json` has `web`, the granted names (empty for none). Every
  query, URL and PubMed call is already in `calls`, through the `PreToolUse`
  hook.
- `session_cache_key` adds `web` when granted; keys without it are
  unchanged.
- Guide §4, README and CHANGELOG.

## What dagskill has to do

1. **A v2 review orientation.** `prompts/orientation-review.v1.md` says:
   "You have exactly one tool, `Skill`, and no way to [...] search [...]. If
   something was not sent to you, it is not available and it is not needed."
   With the grant, that contradicts the tools. v2 should say the session may
   search and fetch when it helps, and may name where: novelty, related
   work, resources the manuscript cites.
2. **Pass `web=True` and `provider="claude-sdk"`** to `runtime_session` and
   `run_session`.
3. **Where exact text matters, say what to ask `WebFetch` for.** The session
   writes a URL and a prompt; a small second model reads the page and
   answers the prompt; the session sees only that answer. A skill that needs
   an exact title or quotation should say so in what the session asks. As
   remembered, not verified for 0.2.165: `WebFetch` limits verbatim quotes
   from sites it does not recognise.

## Known limits

- **Not replayable.** What a search or fetch returned is not recorded, only
  what was asked. A benchmark with web access runs live and absorbs the
  variation through replicates.
- **Egress.** With the grant, text the model writes (a query, a URL) leaves
  the process. dagskill's manuscripts are bioRxiv preprints, so this exposes
  nothing unpublished. It is a question again for confidential submissions.
- **Cost.** Anthropic bills $10 per 1,000 searches plus the tokens of the
  results, which count again in every later turn.

## Live check (2026-11-30)

Two sessions on a throwaway one-skill checklist (find a paper's DOI with
`WebSearch`, then read a record with `WebFetch`), `claude-haiku-5-5`,
claude-agent-sdk 0.2.165, `ANTHROPIC_API_KEY` from the environment.

- **Reported tool set:** `Skill`, `StructuredOutput`, `WebFetch`,
  `WebSearch`. `StructuredOutput` is how the SDK enforces `output_format`,
  in every session. Nothing else.
- **Under `dontAsk` and the isolated `CLAUDE_CONFIG_DIR`,** every call was
  allowed, and each appears in the audit's `calls` with its input: the
  search query, and the URL and prompt of each fetch.
- **Search worked;** the model found DOI `10.1126/science.1225829` itself.
- **Fetch, publisher page:** `https://doi.org/…` redirected to science.org,
  which answered HTTP 403. The model retried on the final URL, then
  reported the failure instead of inventing a title. Publisher sites that
  block automated fetches will be common for a reviewer's lookups.
- **Fetch, open source:** `https://api.crossref.org/works/…` returned the
  title exactly as Crossref has it ("A Programmable Dual-RNA–Guided DNA
  Endonuclease in Adaptive Bacterial Immunity", en dash included).
- About $0.013 and 6–7 turns per session.

**Login.** The harness gives each session its own `CLAUDE_CONFIG_DIR`, so a
Claude Code login on the machine is not found ("Not logged in"). Sessions
need `ANTHROPIC_API_KEY` in the environment, as dagskill already provides
from its `.env`.

## Live check of PubMed (2026-11-30)

Two sessions, same toy checklist rewritten to look the paper up through
PubMed, `claude-haiku-5-5`.

- **`web=True`:** reported `Skill`, `StructuredOutput`, `WebFetch`,
  `WebSearch` and the seven `mcp__pubmed__…` tools. The model used
  `lookup_article_by_citation`, `search_articles` and
  `get_article_metadata`; all allowed; PMID 22745249, the right DOI and
  title. $0.0024, 7 turns.
- **`web=("pubmed",)`:** reported `Skill`, `StructuredOutput` and the seven
  PubMed tools; no `WebSearch` or `WebFetch`. `tools` does not filter MCP
  tools; the grant alone decides. Same answer, $0.0021, 6 turns.

## Next

1. dagskill's v2 orientation and a few runs; count the web calls in the
   audit, and how many fetches hit a 403.
2. Later, if wanted: a domain allowlist (`WebFetch(domain:…)` rules in
   `allowed_tools`); OpenAI's hosted `web_search`; recording what came back;
   more MCP servers in `AGENTIC_MCP_SERVERS`.
