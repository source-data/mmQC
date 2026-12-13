---
title: Three vendors' agent SDKs behind mmqc-harness, phase 1 — implementation plan
date: 2026-12-13
status: planned
---

# Three vendors' agent SDKs behind `mmqc-harness`, phase 1 — implementation plan

**Goal:** `mmqc-harness` runs a session on each of three vendors' agent SDKs:

- Claude on the Claude Agent SDK (as today);
- GPT on the OpenAI Agents SDK, as a plain `Agent` with our `Skill` tool;
- Gemini on Google's Agent Development Kit (ADK).

On each, a session gets the skills through `Skill`, can be granted PubMed
through a PubMed MCP server we run ourselves, and returns an answer that is
validated against the checklist's schema. The trace and the audit are the
same on all three.

**Background:** the reasoning is in
[`harness-own-vs-open-source.md`](../harness-own-vs-open-source.md). This
plan is the schedule, and the note gives the reasons. Read it before starting
a milestone.

**Scope:** `mmqc_harness` in this repository, and the mmQC runner's choice
of provider. dagskill and soda-curation get handover notes, not changes.

**Non-goals (later phases, sketched at the end):**

- web search and web fetch through our own server;
- EU platforms (Bedrock, OpenAI's EU project, Vertex AI in the EU);
- measurements and comparisons between hosts or models; live runs here are
  smoke runs of one or two sessions, and anything larger is an experiment
  with its own preregistration;
- OpenAI's harness mode as a host (one exploration only);
- Antigravity CLI.

## Delivery order

The riskiest unknowns are in the two new SDKs: whether our JSON Schema
contracts, our `Skill` tool, images and PDFs, and MCP all work together in
one session. Each new host therefore starts with an exploration whose
findings are read before the host is written. Before either, the existing
two hosts are put behind an explicit interface without changing what they
do, so that the new hosts are written against it.

| # | Milestone | Leaves behind |
|---|---|---|
| 0 | Base and baseline | one base branch, all extras locked together, smoke material |
| 1 | The host interface | `claude-sdk` and `openai` as hosts behind one interface; no behaviour change |
| 2 | Confinement as capabilities | one grant object; a contract test per host on what the model is offered |
| 3 | The PubMed MCP server | our server on E-utilities, with records, cache, date limits, tests |
| 4 | MCP server manager; PubMed on the Claude host | servers started per run, granted by name; Claude uses ours |
| 5 | OpenAI Agents SDK host | provider `openai-agents` |
| 6 | Google ADK host | provider `google-adk` |
| 7 | Callers, documentation, release | the mmQC runner on all four providers; dagskill handover; a release |

Milestones 0 to 2 change nothing a session does. Milestone 3 can be done in
parallel with 1 and 2. Milestones 5 and 6 are independent of each other.

## Gate protocol

As in the earlier plans
([2026-10-23](2026-10-23-harness-in-mmqc-utils.md#gate-protocol)):

- Every milestone ends with an automatic gate: the full suite,
  `uv run pytest`, in `mmqc_harness` and in mmQC.
- A human gate is a stop point. It names a **decision**, an **artifact**
  handed over to decide it, and what it **blocks**.
- Each decision is recorded under its milestone as it happens.
- A live session spends money. Smoke runs are one or two sessions on public
  material; anything more needs Thomas's agreement first.

| Gate | Sits before | Decision |
|---|---|---|
| 0A | any code | Which base branch? (recommended: `agentic` with `harness-web-access` merged) |
| 1A | Milestones 4 to 6 | Is the host interface the one the new hosts should be written against? |
| 3A | writing the server's tools | Which tools, and do they keep the names of Anthropic's PubMed server? |
| 3B | using the search skill | Is the PubMed search skill's text right? (skills need human review) |
| 3C | Milestone 4 | Our server's answers next to Anthropic's on the same queries: anything missing? |
| 4A | granting servers | How does a caller grant PubMed, and what happens to `web=`? |
| 5A | the `openai-agents` host | Exploration findings: does the plain `Agent` with `Skill`, `output_type`, content and MCP work? |
| 6A | the `google-adk` host | Exploration findings, and the skill mechanism: our `Skill` tool or ADK's `SkillToolset`? |
| 7A | the release | Is the public interface the one dagskill and soda-curation should depend on? |

---

## Milestone 0: Base and baseline

**Leaves behind:** one base branch, a lock file with every extra, and the
material every smoke run uses.

**Steps:**

1. **Base branch (gate 0A).** `pan-provider-harness` derives from `agentic`.
   `web=` (Claude Code's `WebSearch` and `WebFetch`, Anthropic's PubMed
   server) and the runner's provider fix are on `harness-web-access`, which
   dagskill pins (commit `656e042`). Recommended: merge `harness-web-access`
   into `agentic`, then rebase this branch on it, so that PubMed grants
   extend `web=` instead of colliding with it. `harness-pdf-file-id` adds only
   a design note and a probe and can follow later.
2. **Dependencies.** Add extras `openai-agents`, `google` (ADK) and
   `pubmed` (the `mcp` SDK, `httpx`) next to `claude`, pinned exactly like
   the Claude Agent SDK, and lock them together. A conflict between the
   three SDKs or with `mcp` shows up here, not in Milestone 6.
3. **Smoke material.**
   - One public figure from the benchmark with its caption, run through
     `fig-checklist`.
   - A test-only checklist under `tests/fixtures/` that needs PubMed (for
     example: given a citation, return its PMID and publication year). It is
     a fixture for the plumbing, not a skill for any user.
4. **Characterize the two current hosts.** Write down the fields every
   session fills (the `init` record, each turn's tool calls and usage, the
   result, the audit's inputs, orientation and instruction) and add tests
   that pin them for `claude-sdk` and `openai` with fake clients, where the
   existing tests do not already.

**Automatic gate:** the suite passes with all extras installed.

---

## Milestone 1: The host interface

**Leaves behind:** `claude-sdk` and `openai` as two hosts behind one
interface; sessions unchanged.

Today the contract is implicit. `run_session` hands a host a list of parts
and a dict of Claude Agent SDK options, and reads back messages in the
Claude Agent SDK's shapes. `openai_client` imitates those shapes, and
`session_client` chooses between the two with an `if`.

**Steps:**

1. **The interface.** A host has:
   - a name (the provider);
   - a function that builds its options from the runtime and the grant;
   - a run function that takes the parts and the options and yields the
     records `run_session` already reads: `init`, one per turn (tool calls,
     usage), and the result;
   - its own checks before anything is sent (the Claude CLI's document
     ceiling moves here from `run_session`).
2. **A registry** replaces the `if` in `session_client`. `PROVIDERS` is read
   from it.
3. **Two hosts.** Move the Claude Agent SDK adapter and the OpenAI loop into
   `mmqc_harness/hosts/`. Keep the old import paths working as re-exports:
   dagskill imports `session._claude_sdk_client`, `render.render_anthropic`,
   `session.ToolAuditLog`, `session.make_pretooluse_hook` and runtime
   internals.
4. **Options split.** What every host needs (runtime root, skill pool,
   answer schema, model, effort, grant) is separated from each host's
   translation. The Claude options produced from it are compared, key by
   key, with today's `session_options`.

**Automatic gate:** the suite; a snapshot test that the Claude options and
the OpenAI request are unchanged.

**Human gate 1A:** the interface, written up in `docs/guide.md`, with the
diff. Blocks Milestones 4 to 6.

---

## Milestone 2: Confinement as capabilities

**Leaves behind:** one object that says what a session may do, translated
by each host, and a test per host that checks the translation.

**Steps:**

1. **The grant.** One object holds what a session may use: the skill pool,
   the MCP servers granted by name (none by default), the vendor tools
   granted (none in phase 1), and the answer schema. The capabilities in the
   design note: reads only within the runtime, no writes, network only
   through granted servers, the skill closure and orientation, a validated
   answer, every tool call audited.
2. **A contract test per host:** the tools offered to the model are exactly
   `Skill` plus the tools of the granted servers; no file, shell or web
   tool; every tool call passes through the audit.
3. **The deny path.** Where an SDK lets a call be refused before it runs,
   the host routes it through the same approver as today; where it does not,
   the tool is simply not offered. Each host's mechanism is written in
   `docs/guide.md`.

**Automatic gate:** the suite, with the contract tests for both current
hosts.

---

## Milestone 3: The PubMed MCP server

**Leaves behind:** a PubMed MCP server of our own, on NCBI's E-utilities,
tested offline.

Can start after Milestone 0, in parallel with 1 and 2.

**Steps:**

1. **Tools (gate 3A).** Covering what dagskill uses on Anthropic's server
   today: search, article metadata, abstracts, related articles, ID
   conversion, lookup by citation, and full text from PubMed Central's open
   access subset. Recommended: keep the names of Anthropic's tools where the
   function is the same, so dagskill's skills and orientations carry over.
2. **Where it lives.** A module of `mmqc-harness`
   (`mmqc_harness.mcp_servers.pubmed`), installed with the `pubmed` extra,
   runnable as a console script.
3. **NCBI's terms.** The API key comes from `NCBI_API_KEY`. The `tool`
   parameter is a generic name, and the contact `email` comes from
   configuration, never from the code. One rate limiter enforces 10 requests
   a second per key, across every session of a run (see Milestone 4 for why
   that means one server per run).
4. **Date limits per session.** A latest publication date applies to search
   and is checked on related articles and lookups; dagskill's
   `gap-loop-pubmed/date_check.py` is the reference for what leaks
   otherwise.
5. **Records and cache.** Every call and its response are written to the
   session's directory, next to the trace. Responses are cached by request,
   which lightens the load on NCBI, lets a session be replayed, and lets the
   tests run offline.
6. **Failures** come back to the model as tool results it can read, not as
   exceptions; transient NCBI errors are retried with backoff.
7. **Tests:** offline, on recorded E-utilities responses. One live test,
   opt-in, against NCBI with a key.
8. **The search skill (gate 3B).** One `SKILL.md` on how to search PubMed
   (query syntax, MeSH, date limits, when to look up related articles),
   drafted and handed to Thomas before any session uses it.
9. **Side by side (gate 3C).** Ten or so queries from dagskill's sessions,
   sent to our server and to Anthropic's; the answers put next to each other
   for Thomas to read. Not scored.

**Automatic gate:** the suite, offline.

---

## Milestone 4: MCP server manager; PubMed on the Claude host

**Leaves behind:** servers that start and stop with a run, granted to a
session by name; the Claude host uses our PubMed server.

**Steps:**

1. **One server per run.** NCBI's limit is per key, and mmQC runs 38
   sessions at a time, so the server runs once per run as a local Streamable
   HTTP process, not once per session over stdio. The manager starts it,
   checks that it answers, gives each session its own address (which carries
   the session's date limit and where its records go), and stops it at the
   end. A single session (dagskill, the example script) gets a server of its
   own the same way.
2. **The grant (gate 4A).** Today `web=True` grants Claude Code's web tools
   and Anthropic's PubMed server together. Recommended: grant by name, with
   `pubmed` meaning our server and `pubmed-anthropic` kept for reproducing
   dagskill's runs; `web=True` keeps its current meaning until phase 2
   replaces the web tools.
3. **The Claude host** declares our server as an HTTP MCP server and allows
   `mcp__pubmed`. The trace and the audit record its calls as they record
   any tool call.
4. **Our OpenAI loop** stays without MCP for now. It is kept for continuity
   and later comparison; MCP is added to it only if a comparison needs it.
5. **Smoke run:** the PubMed fixture checklist on Claude, one session.

**Automatic gate:** the suite, with a test that starts and stops the server
and a fake session that calls it.

---

## Milestone 5: OpenAI Agents SDK host

**Leaves behind:** provider `openai-agents`: a plain `Agent`, our `Skill`
tool, our contract as the typed output, MCP when granted.

**Steps:**

1. **Exploration first,** in a script kept with the harness's docs, with
   findings written to a short note:
   - our JSON Schema contracts as `output_type` (the SDK takes Python types;
     a custom output schema class or a conversion is needed), including the
     contracts that are not strict-compatible;
   - `Skill` as a function tool that returns the skill's body, with the same
     description and catalogue as our loop;
   - images and PDFs in the opening message;
   - our PubMed server through `MCPServerStreamableHttp`, with `tool_filter`;
   - tracing off, reasoning effort, the turn ceiling, usage for cost;
   - errors: a refused answer, the turn ceiling, an MCP server that does not
     answer.
   Separately, once: harness mode (`SandboxAgent`) on a local sandbox, to
   see what the model does with skills as files and whether the sandbox can
   be read-only and offline. Recorded only.
2. **Gate 5A.** Findings and the smoke traces read by Thomas.
3. **The host:** builds the agent from the grant, translates the SDK's
   events into the records `run_session` reads, sends every tool call
   through the audit (and the approver, where the SDK allows a refusal), and
   computes cost from usage with the price table our loop already uses.
4. **Tests** with a fake at the SDK boundary, as for the other hosts; the
   contract test of Milestone 2.
5. **Smoke runs:** `fig-checklist` on the smoke figure, and the PubMed
   fixture; one session each.

**Automatic gate:** the suite.

---

## Milestone 6: Google ADK host

**Leaves behind:** provider `google-adk` on the Gemini API (AI Studio), ready
for Vertex AI by configuration.

**Steps:**

1. **Exploration first,** with the AI Studio test key, on public material
   only, with a current Gemini model available on the API before Neon:
   - `output_schema` with tools (the docs contradict each other);
   - the skill mechanism, both ways: our `Skill` function tool, and ADK's
     `SkillToolset` with our skills in its layout;
   - images and PDFs as Gemini parts (a `render_gemini` next to
     `render_anthropic` and `render_openai`);
   - our PubMed server through `McpToolset`;
   - the thinking setting, the turn ceiling, usage for cost; thought
     signatures carried across turns by ADK;
   - errors, as for OpenAI.
2. **Gate 6A.** Findings and traces; the skill mechanism decided.
3. **The host:** as for OpenAI. The platform (AI Studio now, Vertex AI
   later) is configuration, not code.
4. **Tests** with a fake at the SDK boundary; the contract test.
5. **Smoke runs** as for OpenAI. When Gemini 4 Neon is available through
   the API key, one smoke run on it.

**Automatic gate:** the suite.

---

## Milestone 7: Callers, documentation, release

**Leaves behind:** four providers usable from mmQC, documentation, a
release, and handover notes.

**Steps:**

1. **The mmQC runner** accepts the new providers, and `model-defaults.yaml`
   gains their keys. Sessions are safe at concurrency 38 on every host, with
   one PubMed server per run.
2. **The smoke matrix:** three hosts, each on the smoke figure and the
   PubMed fixture: a valid answer, a trace, an audit and a cost for each.
   It checks the plumbing; it measures nothing.
3. **Documentation:** `docs/guide.md` (hosts, grants, the PubMed server,
   per-host confinement), the README, `skill-invocation.md` (how `Skill`
   reaches the model on the two new hosts), the CHANGELOG.
4. **Handover to dagskill:** a note on moving from the private names it
   imports (`_claude_sdk_client`, runtime internals) to the public
   interface, on `pubmed` against `pubmed-anthropic`, and the new commit to
   pin.
5. **Gate 7A,** then a minor version and a tag.

**Automatic gate:** the suite in `mmqc_harness` and in mmQC.

---

## Risks

| Risk | Where it shows | Control |
|---|---|---|
| The three SDKs, or `mcp`, need incompatible dependencies | Milestone 0 | lock all extras together first; if needed, the Google host in its own extra installed separately |
| Our contracts do not fit `output_type` or `output_schema` | explorations 5 and 6 | read before the host is written; fall back to validating a final JSON answer ourselves, as `run_session` already does |
| ADK drops tools when `output_schema` is set | exploration 6 | test both ways; the decision at gate 6A |
| NCBI's rate limit at concurrency 38 | Milestones 3 and 4 | one server per run with one limiter; a cache of responses |
| dagskill breaks on a moved private name | Milestone 1 | re-exports, a test that imports each name dagskill uses, the handover note |
| A smoke run spends more than intended | Milestones 4 to 7 | one or two sessions on public material; larger runs only with agreement |
| Tracing sends sessions to OpenAI | Milestone 5 | disabled in the host, with a test that it is |

## Later phases

**Phase 2, web search and fetch.** A web MCP server: fetch first, then search
once the Google product is chosen (the Custom Search JSON API shuts down on
2027-01-01). OpenAI's hosted web search as a grant on `openai-agents`. Rules
on what a query may contain (no personally identifiable information, among
others), set by Thomas. `web=` reworked into named grants.

**Phase 3, EU platforms.** Claude on Bedrock with EU inference profiles; GPT
on an OpenAI project with EU data residency; Gemini (Neon, if offered) on
Vertex AI in an EU region. The platform becomes part of the run's
provenance. The residency checks listed in the design note come first.

**Then comparisons,** each preregistered as an experiment: our OpenAI loop
against the Agents SDK; `Skill` against harness mode; our PubMed server
against Anthropic's; the three systems side by side.

## Decisions recorded

None yet.
