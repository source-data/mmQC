---
title: Three vendors' agent SDKs behind mmqc-harness, phase 1 — implementation plan
date: 2026-12-13
status: planned
---

# Three vendors' agent SDKs behind `mmqc-harness`, phase 1 — implementation plan

**Goal:** `mmqc-harness` runs a session on each of three vendors' agent SDKs,
named regularly:

| Provider | SDK | Model |
|---|---|---|
| `claude-sdk` | Claude Agent SDK (as today) | Claude |
| `openai-sdk` | OpenAI Agents SDK, a plain `Agent` with our `Skill` tool | GPT |
| `google-sdk` | Google Agent Development Kit (ADK) | Gemini |

First the basics on all three: the skills through `Skill`, and an answer
validated against the checklist's schema, with the same trace and audit.
Then PubMed, through a PubMed MCP server we run ourselves.

Our own loop on the OpenAI Responses API (provider `openai`, today's
default) is not carried forward: it is frozen as it is, and removed once
`openai-sdk` works (gate 1C).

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
contracts, our `Skill` tool and images and PDFs work together in one
session. So the first milestone builds the basics on all three SDKs at
once, each new one starting with an exploration whose findings are read
before its host is written. The shape the three hosts share comes out of
writing them, not out of refitting the code we have.

| # | Milestone | Leaves behind |
|---|---|---|
| 0 | Base and baseline | one base branch, the three SDKs locked together, smoke material, the records a session must produce |
| 1 | `Skill` and structured output on three SDKs | `claude-sdk`, `openai-sdk`, `google-sdk`; our OpenAI loop removed |
| 2 | Confinement as capabilities | one grant object; a contract test per host on what the model is offered |
| 3 | The PubMed MCP server | our server on E-utilities, with records, cache, date limits, tests |
| 4 | PubMed on the three hosts | one server per run, granted by name, on every host |
| 5 | Callers, documentation, release | the mmQC runner on the three providers; dagskill handover; a release |

Milestone 3 can be done in parallel with 1 and 2.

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
| 1A | the `openai-sdk` host | Exploration findings: do the plain `Agent`, `Skill`, `output_type` and the content work together? |
| 1B | the `google-sdk` host | Exploration findings, and the skill mechanism: our `Skill` tool or ADK's `SkillToolset`? |
| 1C | removing `openai` | `openai-sdk` passes its smoke runs: remove our loop, and which provider becomes the default? |
| 3A | writing the server's tools | Which tools, and do they keep the names of Anthropic's PubMed server? |
| 3B | using the search skill | Is the PubMed search skill's text right? (skills need human review) |
| 3C | Milestone 4 | Our server's answers next to Anthropic's on the same queries: anything missing? |
| 4A | granting servers | How does a caller grant PubMed, and what happens to `web=`? |
| 5A | the release | Is the public interface the one dagskill and soda-curation should depend on? |

---

## Milestone 0: Base and baseline

**Leaves behind:** one base branch, a lock file with the three SDKs, the
material every smoke run uses, and a written list of what a session must
record.

**Steps:**

1. **Base branch (gate 0A).** `pan-provider-harness` derives from `agentic`.
   `web=` (Claude Code's `WebSearch` and `WebFetch`, Anthropic's PubMed
   server) and the runner's provider fix are on `harness-web-access`, which
   dagskill pins (commit `656e042`). Recommended: merge `harness-web-access`
   into `agentic`, then rebase this branch on it, so that PubMed grants
   extend `web=` instead of colliding with it. `harness-pdf-file-id` adds only
   a design note and a probe and can follow later.
2. **Dependencies.** Extras `claude` (exists), `openai-sdk` (the Agents
   SDK), `google-sdk` (ADK) and `pubmed` (the `mcp` SDK, `httpx`), pinned
   exactly like the Claude Agent SDK and locked together. A conflict between
   them shows up here.
3. **Smoke material.**
   - One public figure from the benchmark with its caption, run through
     `fig-checklist`.
   - A test-only checklist under `tests/fixtures/` that needs PubMed (for
     example: given a citation, return its PMID and publication year). It is
     a fixture for the plumbing, not a skill for any user.
4. **What a session records.** Written down from what `run_session` reads
   today, so that each host is built to fill it: the `init` record (tools,
   skills, model, effort), each turn (tool calls with their inputs, usage,
   stop reason), the result, cost, and what the audit notes before sending
   (inputs, orientation, instruction).

**Automatic gate:** the suite passes with all extras installed.

---

## Milestone 1: `Skill` and structured output on three SDKs

**Leaves behind:** three providers, `claude-sdk`, `openai-sdk` and
`google-sdk`, each running `fig-checklist` on the smoke figure with a
validated answer, a trace of its `Skill` calls, an audit and a cost. Our
OpenAI loop removed.

**Steps:**

1. **The shape the hosts share.** A host is a name, a function that builds
   its session from the runtime (skills, orientation, schema, model,
   effort), and a run function that yields the records of Milestone 0, step
   4. A registry of hosts replaces the `if` in `session_client`. Validation,
   the trace, the audit, the content builders and pinning stay shared, as
   today. Each host keeps its own checks before sending (the Claude CLI's
   document ceiling moves into `claude-sdk`).
2. **`claude-sdk`:** today's adapter, moved under `mmqc_harness/hosts/`,
   unchanged in what it sends. Old import paths stay as re-exports:
   dagskill imports `session._claude_sdk_client`, `render.render_anthropic`,
   `session.ToolAuditLog`, `session.make_pretooluse_hook` and runtime
   internals.
3. **`openai-sdk`, exploration first,** in a script kept with the harness's
   docs, with findings in a short note:
   - our JSON Schema contracts as `output_type` (the SDK takes Python types;
     a custom output schema class or a conversion is needed), including the
     contracts that are not strict-compatible;
   - `Skill` as a function tool that returns the skill's body, with the same
     description and catalogue as our loop today (skill-invocation.md §2);
   - images and PDFs in the opening message;
   - tracing off, reasoning effort, the turn ceiling, usage for cost;
   - errors: a refused answer, the turn ceiling.
   Separately, once: harness mode (`SandboxAgent`) on a local sandbox, to
   see what the model does with skills as files and whether the sandbox can
   be read-only and offline. Recorded only.
4. **Gate 1A,** then the `openai-sdk` host: builds the agent, translates
   the SDK's events into the records, sends every tool call through the
   audit (and the approver, where the SDK allows a refusal), and computes
   cost from usage with the price table our loop uses today.
5. **`google-sdk`, exploration first,** with the AI Studio test key, on
   public material only, with a current Gemini model available on the API
   before Neon:
   - `output_schema` with tools (the docs contradict each other);
   - the skill mechanism, both ways: our `Skill` function tool, and ADK's
     `SkillToolset` with our skills in its layout;
   - images and PDFs as Gemini parts (a `render_gemini` next to
     `render_anthropic`);
   - the thinking setting, the turn ceiling, usage for cost; thought
     signatures carried across turns by ADK;
   - errors, as for OpenAI.
6. **Gate 1B,** then the `google-sdk` host, as for OpenAI. The platform (AI
   Studio now, Vertex AI later) is configuration, not code.
7. **Tests** for each host with a fake at the SDK boundary, as the current
   tests do for the two existing clients.
8. **Smoke runs:** `fig-checklist` on the smoke figure, one session per
   host. When Gemini 4 Neon is available through the API key, one more on
   it.
9. **Gate 1C: removing our OpenAI loop.** Once `openai-sdk` passes its
   smoke run: delete `openai_session.py`, `render_openai` and the `openai`
   provider; tag the last commit that has them, so exp-12 and dagskill's
   `openai-models` runs can be reproduced from it. Decide the default
   provider (today `openai`); recommended: no default, the provider named
   by the caller or by `model-defaults.yaml`.

**Automatic gate:** the suite.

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

**Automatic gate:** the suite, with the three contract tests.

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

## Milestone 4: PubMed on the three hosts

**Leaves behind:** the PubMed server started and stopped with a run, granted
to a session by name, on every host.

**Steps:**

1. **One server per run.** NCBI's limit is per key, and mmQC runs 38
   sessions at a time, so the server runs once per run as a local Streamable
   HTTP process, not once per session over stdio. A small manager starts
   it, checks that it answers, gives each session its own address (which
   carries the session's date limit and where its records go), and stops it
   at the end. A single session (dagskill, the example script) gets a server
   of its own the same way.
2. **The grant (gate 4A).** Today `web=True` grants Claude Code's web tools
   and Anthropic's PubMed server together. Recommended: grant by name, with
   `pubmed` meaning our server and `pubmed-anthropic` kept for reproducing
   dagskill's runs; `web=True` keeps its current meaning until phase 2
   replaces the web tools.
3. **On each host:** `claude-sdk` declares an HTTP MCP server and allows
   `mcp__pubmed`; `openai-sdk` uses `MCPServerStreamableHttp` with
   `tool_filter`; `google-sdk` uses `McpToolset` with `tool_filter`. The
   trace and the audit record the calls as any tool call. The contract tests
   of Milestone 2 cover the granted case.
4. **Smoke runs:** the PubMed fixture checklist, one session per host.

**Automatic gate:** the suite, with a test that starts and stops the server
and a fake session that calls it.

---

## Milestone 5: Callers, documentation, release

**Leaves behind:** the three providers usable from mmQC, documentation, a
release, and handover notes.

**Steps:**

1. **The mmQC runner** accepts the three providers, and
   `model-defaults.yaml` gains their keys. Sessions are safe at concurrency
   38 on every host, with one PubMed server per run.
2. **The smoke matrix:** three hosts, each on the smoke figure and the
   PubMed fixture: a valid answer, a trace, an audit and a cost for each.
   It checks the plumbing; it measures nothing.
3. **Documentation:** `docs/guide.md` (hosts, grants, the PubMed server,
   per-host confinement), the README, `skill-invocation.md` (how `Skill`
   reaches the model on the two new hosts; our loop's section kept as
   history), the CHANGELOG.
4. **Handover to dagskill:** a note on moving from the private names it
   imports (`_claude_sdk_client`, runtime internals) to the public
   interface, on `openai` giving way to `openai-sdk`, on `pubmed` against
   `pubmed-anthropic`, and the new commit to pin. A note for soda-curation
   on the provider names and the default.
5. **Gate 5A,** then a new minor version and a tag (removing a provider
   makes it a breaking change, which the CHANGELOG says).

**Automatic gate:** the suite in `mmqc_harness` and in mmQC.

---

## Risks

| Risk | Where it shows | Control |
|---|---|---|
| The three SDKs, or `mcp`, need incompatible dependencies | Milestone 0 | lock all extras together first; if needed, a host in its own extra installed separately |
| Our contracts do not fit `output_type` or `output_schema` | Milestone 1 explorations | read before the host is written; fall back to validating a final JSON answer ourselves, as `run_session` already does |
| ADK drops tools when `output_schema` is set | Milestone 1, `google-sdk` exploration | test both ways; the decision at gate 1B |
| Removing `openai` breaks a caller | gate 1C | a tag with the last loop; handover notes; the mmQC runner switched in the same change |
| NCBI's rate limit at concurrency 38 | Milestones 3 and 4 | one server per run with one limiter; a cache of responses |
| dagskill breaks on a moved private name | Milestone 1 | re-exports, a test that imports each name dagskill uses, the handover note |
| A smoke run spends more than intended | Milestones 1, 4, 5 | one or two sessions on public material; larger runs only with agreement |
| Tracing sends sessions to OpenAI | Milestone 1 | disabled in the host, with a test that it is |

## Later phases

**Phase 2, web search and fetch.** A web MCP server: fetch first, then search
once the Google product is chosen (the Custom Search JSON API shuts down on
2027-01-01). OpenAI's hosted web search as a grant on `openai-sdk`. Rules on
what a query may contain (no personally identifiable information, among
others), set by Thomas. `web=` reworked into named grants.

**Phase 3, EU platforms.** Claude on Bedrock with EU inference profiles; GPT
on an OpenAI project with EU data residency; Gemini (Neon, if offered) on
Vertex AI in an EU region. The platform becomes part of the run's
provenance. The residency checks listed in the design note come first.

**Then comparisons,** each preregistered as an experiment: `Skill` against
harness mode on `openai-sdk`; our PubMed server against Anthropic's; the
three systems side by side; our former OpenAI loop, from its tag, against
`openai-sdk` if the question ever matters.

## Decisions recorded

- **2026-12-13 (Thomas):** no refit of the current two hosts behind an
  interface first; build `Skill` and structured output on the three SDKs
  directly. Our OpenAI loop is legacy and goes once `openai-sdk` works.
  Providers named `claude-sdk`, `openai-sdk`, `google-sdk`.
