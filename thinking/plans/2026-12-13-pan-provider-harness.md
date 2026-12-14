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

Three capabilities, built one at a time on all three SDKs: the skills
through `Skill`; an answer validated against the checklist's schema; PubMed,
through a PubMed MCP server we run ourselves. The trace and the audit are
the same on all three.

**The provider is always named by the caller.** There is no default: a
session whose provider is not stated does not start. A default would let a
run go to a vendor nobody chose, and nothing in the results would show it.

**Legacy.** Our own loop on the OpenAI Responses API (provider `openai`,
today's default) is not carried forward: frozen, and removed once
`openai-sdk` works (gate 2B). soda-curation has not adopted the harness, so
nothing outside this repository depends on today's interface except
dagskill, which pins a tag of today's state (Milestone 0) and moves to the
new interface when it is ready. dagskill is experimental, and part of the
aim of this work is to help it progress, so its needs count as requirements
here, not as compatibility constraints.

**Background:** the reasoning is in
[`harness-own-vs-open-source.md`](../harness-own-vs-open-source.md). This
plan is the schedule, and the note gives the reasons. Read it before starting
a milestone.

**Scope:** `mmqc_harness` in this repository, and the mmQC runner's choice
of provider.

**Non-goals (later phases, sketched at the end):**

- web search and web fetch through our own server;
- EU platforms (Bedrock, OpenAI's EU project, Vertex AI in the EU);
- measurements and comparisons between hosts or models; live runs here are
  smoke runs of one or two sessions, and anything larger is an experiment
  with its own preregistration;
- OpenAI's harness mode as a host (one exploration only);
- Antigravity CLI.

## Delivery order

`Skill` and structured output are separate concerns and are built
separately. `Skill` comes first because it decides how a session runs at
all: the tool the model is offered, how a skill's body comes back, and what
the trace counts. Structured output then decides how the session ends. Each
new SDK starts each of the two milestones with an exploration whose findings
are read before code depends on them.

| # | Milestone | Leaves behind |
|---|---|---|
| 0 | Base and baseline | one base branch, a tag of today's state for dagskill, the three SDKs locked together, smoke material |
| 1 | `Skill` on three SDKs | `claude-sdk`, `openai-sdk`, `google-sdk` run a checklist and record its trace; the provider always explicit |
| 2 | Structured output on three SDKs | a validated answer on every host; our OpenAI loop removed |
| 3 | Confinement as capabilities | one grant object; a contract test per host on what the model is offered |
| 4 | The PubMed MCP server | our server on E-utilities, with records, cache, date limits, tests |
| 5 | PubMed on the three hosts | one server per run, granted by name, on every host |
| 6 | Callers, documentation, release | the mmQC runner on the three providers; a release dagskill can move to |

Milestone 4 can be done in parallel with 1 to 3.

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
| 0A | any code | Which base branch, and which commit is tagged for dagskill? |
| 1A | the `openai-sdk` host | `Skill` exploration: does our function tool, with its catalogue and the content, work on a plain `Agent`? |
| 1B | the `google-sdk` host | `Skill` exploration, and the mechanism: our `Skill` tool or ADK's `SkillToolset`? |
| 2A | structured output on the new hosts | Exploration: do our contracts work as `output_type` and as `output_schema` with tools, or do we validate a final JSON answer ourselves? |
| 2B | removing `openai` | `openai-sdk` passes its smoke run with `Skill` and a validated answer: remove our loop? |
| 4A | writing the server's tools | Which tools, and do they keep the names of Anthropic's PubMed server? |
| 4B | using the search skill | Is the PubMed search skill's text right? (skills need human review) |
| 4C | Milestone 5 | Our server's answers next to Anthropic's on the same queries: anything missing? |
| 5A | granting servers | How does a caller grant PubMed, and what happens to `web=`? |
| 6A | the release | Is the public interface the one dagskill should move to? |

---

## Milestone 0: Base and baseline

**Leaves behind:** one base branch, a tag of today's harness, a lock file
with the three SDKs, the material every smoke run uses, and a written list
of what a session must record.

**Steps:**

1. **Base branch and tag (gate 0A).** `pan-provider-harness` derives from
   `agentic`. `web=` (Claude Code's `WebSearch` and `WebFetch`, Anthropic's
   PubMed server) and the runner's provider fix are on `harness-web-access`,
   which dagskill pins (commit `656e042`). Recommended: merge
   `harness-web-access` into `agentic`, tag the result (for example
   `mmqc-harness-v0.1.0`, the package's current version) as the last state
   with our OpenAI loop and today's interface, and rebase this branch on it.
   dagskill pins the tag until it moves. `harness-pdf-file-id` adds only a
   design note and a probe and can follow later.
2. **Dependencies.** Extras `claude` (exists), `openai-sdk` (the Agents
   SDK), `google-sdk` (ADK) and `pubmed-server` (the `mcp` SDK, `httpx`), pinned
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
   stop reason), the final answer, cost, and what the audit notes before
   sending (inputs, orientation, instruction).

**Automatic gate:** the suite passes with all extras installed.

**Decisions:**

- **Gate 0A (Thomas, 2026-12-13):** as recommended. `harness-web-access`
  merged into `agentic` (merge commit `ca94c9c28`), tagged
  `mmqc-harness-v0.1.0` for dagskill. `pan-provider-harness` takes the new
  `agentic` by a merge rather than a rebase, because its commits were
  already pushed. On the merged tree: 92 harness tests, 976 mmQC tests
  pass. The three ImageMagick tests in the harness need `MAGICK_HOME` set
  (Homebrew: `/opt/homebrew`), on every branch.
- **Step 2 (2026-12-13):** extras `openai-sdk` (`openai-agents==0.27.0`),
  `google-sdk` (`google-adk[mcp]==2.16.1`: ADK's MCP client needs its own
  extra) and `pubmed-server` (`mcp==2.3.0`, `httpx>=0.28.0`; renamed from
  `pubmed` so it does not read as a server installed). All extras resolve
  together, and the SDKs and both MCP clients import. `uv.lock` is
  gitignored in this repository, so the exact pins are what reproduces a
  runtime. `mcp` 2.x renames `FastMCP` to `MCPServer` (Milestone 4).
- **Step 3 (2026-12-13):** the smoke figure is Figure 1 of
  `10.1038_s44318-026-00715-1` (published; the example script's figure),
  run through `fig-checklist`. The PubMed fixture is
  `mmqc_harness/tests/fixtures/pubmed-lookup/`: entry point
  `do-citation-lookup` (PMID and year of one citation, `found` false when
  nothing matches) and `cases.json`, one real citation (AlphaFold, Nature
  2021, PMID 34265844, checked against PubMed) and one invented. The
  fixture's `SKILL.md` awaits Thomas's review.
- **Step 4 (2026-12-13):** written down in
  [`mmqc_harness/docs/session-records.md`](../../mmqc_harness/docs/session-records.md).

---

## Milestone 1: `Skill` on three SDKs

**Leaves behind:** three providers, each running `fig-checklist` on the smoke
figure with a trace of its `Skill` calls, an audit and a cost. The provider
always named by the caller.

Until Milestone 2, a session on a new host ends with the model's final text,
recorded but not validated; what this milestone checks is the trace.

**Steps:**

1. **The provider is required.** `run_session`, `session_client`, the
   example script and the mmQC runner's `--provider` take no default;
   `DEFAULT_PROVIDER` goes. A missing provider is an error that names the
   choices.
2. **The shape the hosts share.** A host is a name, a function that builds
   its session from the runtime (skills, orientation, model, effort), and a
   run function that yields the records of Milestone 0, step 4. A registry
   of hosts replaces the `if` in `session_client`. The trace, the audit, the
   content builders and pinning stay shared. Each host keeps its own checks
   before sending (the Claude CLI's document ceiling moves into
   `claude-sdk`).
3. **`claude-sdk`:** today's adapter, moved under `mmqc_harness/hosts/`,
   unchanged in what it sends.
4. **`openai-sdk`, exploration first,** in a script kept with the harness's
   docs, with findings in a short note:
   - `Skill` as a function tool that returns the skill's body, with the same
     description and catalogue as our loop today (skill-invocation.md §2);
   - the orientation as the agent's instructions;
   - images and PDFs in the opening message;
   - tracing off, reasoning effort, the turn ceiling, usage for cost;
   - how a tool call is seen before it runs (for the audit and the
     approver).
   Separately, once: harness mode (`SandboxAgent`) on a local sandbox, to
   see what the model does with skills as files and whether the sandbox can
   be read-only and offline. Recorded only.
5. **Gate 1A,** then the `openai-sdk` host: builds the agent, translates
   the SDK's events into the records, sends every tool call through the
   audit (and the approver, where the SDK allows a refusal), and computes
   cost from usage with the price table our loop uses today.
6. **`google-sdk`, exploration first,** with the AI Studio test key, on
   public material only, with a current Gemini model available on the API
   before Neon:
   - the skill mechanism, both ways: our `Skill` function tool, and ADK's
     `SkillToolset` with our skills in its layout;
   - the orientation as the agent's instruction;
   - images and PDFs as Gemini parts (a `render_gemini` next to
     `render_anthropic`);
   - the thinking setting, the turn ceiling, usage for cost; thought
     signatures carried across turns by ADK;
   - how a tool call is seen before it runs.
7. **Gate 1B,** then the `google-sdk` host, as for OpenAI. The platform (AI
   Studio now, Vertex AI later) is configuration, not code.
8. **Tests** for each host with a fake at the SDK boundary, as the current
   tests do for the two existing clients.
9. **Smoke runs:** `fig-checklist` on the smoke figure, one session per
   host; the trace read for which checks were invoked. When Gemini 4 Neon is
   available through the API key, one more on it.

**Automatic gate:** the suite.

**Decisions:**

- **Steps 1 to 3 (2026-12-13):** done. The provider is required; hosts are a
  registry in `mmqc_harness.hosts`; `claude-sdk` moved to
  `hosts/claude_sdk.py` unchanged. Each registry entry has no separate
  options builder: the shared options from `session_options` describe the
  session, and each host translates them.
- **Steps 4 and 6 (2026-12-13):** explorations done, findings in
  `mmqc_harness/docs/explorations/openai-sdk-skill.md` and
  `google-sdk-skill.md`. Gates 1A and 1B await Thomas. Correction to step 5:
  our OpenAI loop has no price table; it records tokens and leaves cost out.
- **`fig-checklist`'s OpenAI model (2026-12-13, Thomas):** `gpt-6.1-sol`,
  replacing the withdrawn `gpt-5-mini` in `model-defaults.yaml`.
- **Gate 1A (2026-12-13, Thomas):** `openai-sdk` is a plain `Agent` with our
  `Skill` function tool. Harness mode (`SandboxAgent`) is not used, and the
  one-off harness-mode run in step 4 is dropped. Cost: still open; until
  decided the host records tokens and leaves cost out, as our loop does.
- **Gate 1B (2026-12-13, Thomas):** `google-sdk` uses ADK's `SkillToolset`,
  Google's own mechanism with its own instruction text, without
  `run_skill_script` (removed with `tool_filter`; confinement is fixed
  across providers). The unit under test is provider, model and harness
  together, so each vendor's skill mechanism is used where the SDK has one
  without a shell; on OpenAI it has none, so the function is ours. Key tier
  for the smoke runs: still open.
- **Step 5 (2026-12-13):** `openai-sdk` host built
  (`hosts/openai_sdk.py`), with step 8's tests for it (fake `AsyncOpenAI`
  under the real SDK: discovery, denial with the call id, turn ceiling,
  effort, no tracing, a client per session). The model that answered is
  read from the API response, which the SDK's `ModelResponse` drops. Init
  record marked `source: configured`. `fig-checklist` names `gpt-6.1-sol`
  for `openai-sdk` too. No live run yet (step 9).
- **Step 7 (2026-12-13):** `google-sdk` host built (`hosts/google_sdk.py`),
  with its tests (a scripted `BaseLlm` under the real runner and
  `SkillToolset`: loading skills, denial, call ceiling, thinking level, the
  orientation sent literally). Choices made in building it, open to review:
  eager discovery (the catalogue in the instruction, as on the other hosts;
  ADK's default is lazy, which adds `list_skills` and a turn); `output_tokens`
  includes thinking tokens, as OpenAI's does; ADK's error reports (the call
  ceiling, API errors) recorded as events, not turns. Hosts declare the tool
  names that load a skill (`skill_tools`), so the trace records `load_skill`.
  Not yet decided: `fig-checklist` names no `google-sdk` model, so a run
  needs `--model`; our orientation says `Skill` is the only tool, which is
  not true on `google-sdk`. No live run yet (step 9).
- **Orientation and Google model (2026-12-14, Thomas):** the orientation is
  provider-dependent: `Skill` for Anthropic and OpenAI (the benchmarked
  `CLAUDE.md`, unchanged), `load_skill` and `load_skill_resource` for Google
  (`CLAUDE-google-sdk.md`, the same text otherwise). `assemble_runtime` and
  `runtime_session` take `provider=`; `run_session` refuses another
  provider's default. `fig-checklist` names `gemini-3.8-flash` for
  `google-sdk`. The Google key is paid (EUR 5); Gemini 4 Neon is parked, as
  it costs more.
- **Step 9 (2026-12-14):** smoke runs, one `fig-checklist` session each on
  the smoke figure, at commit `24bacb568`:
  - `openai-sdk`, `gpt-6.1-sol`: 24 turns, 140 s, every one of the eleven
    checks invoked, each followed by `classify-panels` (23 `Skill` calls, as
    the skills prescribe); 332k input tokens (309k cached), 6.6k output.
    The answer is JSON but not the schema's shape: one key per check and a
    `panel_classification`, no `outputs` array.
  - `google-sdk`, `gemini-3.8-flash`: 15 turns, 155 s, every check invoked,
    `classify-panels` once and reused (14 `load_skill` calls); 145k input
    (98k cached), 22.8k output of which 14.0k thinking. The answer is in a
    ```` ```json ```` fence and also not the schema's shape (one key per
    check, underscored).
  - Both: the model that answered is the one requested; the orientation
    recorded matches the host (`default`, `default:CLAUDE-google-sdk.md`);
    no denials, no ADK error events, cost left out. Neither answer
    validates: neither host sends the schema yet, which is Milestone 2. The
    plumbing (skills, trace, turns, tokens, audit) works on both.
    Gate 2B's condition, a validated answer on `openai-sdk`, waits for
    Milestone 2.

---

## Milestone 2: Structured output on three SDKs

**Leaves behind:** on every host, an answer constrained to the checklist's
schema where the SDK can do it, validated by us in all cases, with the same
failure reports. Our OpenAI loop removed.

**Steps:**

1. **One validation, one set of failures.** `run_session` validates the
   answer against the entry point's schema, as today, whatever the host. A
   host reports one of three outcomes the same way: an answer, no answer
   (the session ended without one), or an answer that is not JSON or does
   not satisfy the schema (the model answered in prose, or the SDK's
   constraint failed).
2. **`claude-sdk`:** `output_format` with the JSON Schema, as today; the
   SDK's own failure (`error_max_structured_output_retries`) mapped to the
   shared outcomes.
3. **Exploration on the two new SDKs** (gate 2A), with findings in the same
   note as Milestone 1's:
   - `openai-sdk`: our JSON Schema contracts as `output_type` (the SDK takes
     Python types; a custom output schema class or a conversion is needed),
     including the contracts that are not strict-compatible; a refused
     answer; the interplay with `Skill` (tools first, the typed answer
     last);
   - `google-sdk`: `output_schema` together with tools (the docs contradict
     each other), and what happens to the `Skill` calls when it is set;
   - for each, the fallback if the constraint cannot be used: the model
     asked for a final JSON answer, which we validate.
4. **The two hosts** take the constraint (or the fallback) from the
   findings.
5. **Tests:** each host's three outcomes, with fakes at the SDK boundary.
6. **Smoke runs:** `fig-checklist` on the smoke figure, one session per
   host, now with a validated answer.
7. **Gate 2B: removing our OpenAI loop.** Once `openai-sdk` passes its smoke
   run: delete `openai_session.py`, `render_openai` and the `openai`
   provider. The tag of Milestone 0 keeps them for reproducing exp-12 and
   dagskill's `openai-models` runs.

**Automatic gate:** the suite.

**Decisions:**

- **Steps 1 and 2 (2026-12-14):** done (`56348fd2e`). `run_session` decides
  the outcome from the end record on every host: `answer`, `no_answer`
  (reason: the terminal reason) or `invalid_answer` (`not_json`, `schema`,
  `constraint`). `AnswerFailure` is a `ValueError` carrying both; the audit
  records `outcome`, mmQC's `failure.json` keeps it. On `claude-sdk`,
  `error_max_turns` and `error_max_structured_output_retries` are outcomes,
  not `ResultError`; API errors are still raised.
- **Step 3 (2026-12-14):** explored
  (`mmqc_harness/docs/explorations/structured-output.md`), one
  `plot-axis-units` session per mechanism. `openai-sdk` with the schema as
  `output_type`: skills, then a valid answer. `google-sdk` with Gemini's
  `response_json_schema` beside the `SkillToolset`: skills, then a valid
  answer, on AI Studio. ADK's `output_schema`: on AI Studio it becomes a
  `set_model_response` tool whose parameter is an untyped object for a
  dict schema, so the model never sees the schema; the answer had the
  wrong shape. Built in the hosts for the exploration, with
  `google_sdk._ANSWER_MODE` choosing the Google mechanism (default
  `native`).
- **Gate 2A (2026-12-14, Thomas):** `openai-sdk`: the schema as the
  agent's `output_type`, strict when possible. `google-sdk`: keep the AI
  Studio route, Gemini's `response_json_schema` set by the host beside the
  `SkillToolset`. Google documents structured output with function calling
  for Gemini 3 and 4 on the Gemini API (preview); ADK's Vertex-only rule
  predates it. On Vertex AI (a project with the `eu` endpoint, later),
  ADK's own `output_schema` would send the schema natively: to be tried
  with one session once the project exists. No fallback. `load_skill_resource`
  stays (gate 1B).
- **Steps 4 and 5 (2026-12-14):** done. The exploration switch removed;
  tests cover each host's answer, no answer and invalid answer. Note for
  step 7: `render_openai` stays, since `openai-sdk` builds its request
  content with it.
- **Step 6 (2026-12-14):** smoke runs, `fig-checklist` on the smoke figure,
  at `955138f9d`:
  - `openai-sdk`, `gpt-6.1-sol`: **valid answer**; 24 turns, 197 s, every
    check, `classify-panels` after each; 393k input (367k cached), 7.2k
    output.
  - `google-sdk`, `gemini-3.8-flash`: **valid answer**; 14 turns, 120 s,
    every check, `classify-panels` once; 125k input (100k cached), 18.1k
    output (9.3k thinking).
  - `claude-sdk`, `claude-sonnet-5-5`: not run. The Anthropic API refused
    the first call: the account's usage limit is reached until 2027-01-01.
    The error was raised as an API error, as designed.
  - `claude-sdk`, rerun once the API was reloaded (2026-12-14, at
    `49e928191`): **valid answer**; 26 turns, 57 s, $0.17 (the CLI's
    figure); every check invoked, but **`classify-panels` not once** (the
    other two hosts loaded it); `Skill` and `StructuredOutput` the only
    tools; the CLI also used `claude-haiku-5-5` for 1.8k input tokens.
- **Step 7, gate 2B (2026-12-14):** `openai-sdk` passed its smoke run, the
  condition decided on 2026-12-13; our OpenAI loop removed
  (`openai_session.py`, the `openai` provider, `openai_client`). Its
  `Skill` tool helpers moved into `hosts/openai_sdk.py`. `render_openai`
  stays (the plan said to delete it, but `openai-sdk` uses it). The base
  install no longer brings `openai`. `fig-checklist`'s `openai` model entry
  removed (`fig-checklist-exp11` keeps its own, as a record). Tag
  `mmqc-harness-v0.1.0` keeps the loop.

---

## Milestone 3: Confinement as capabilities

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

**Decisions:**

- **Steps 1 to 3 (2026-12-14):** done.
  - The grant: `mmqc_harness.grant.Grant` (skills, MCP servers and vendor
    tools granted, schema), derived from the layout by `grant_for`, recorded
    in the audit under `grant`, refused before anything is sent if the
    provider cannot carry it (`Host.servers`, `Host.vendor_tools`,
    `Host.check_grant`), and passed to the host in the options, by
    `run_session` only, so `session_options` and its cache keys are
    unchanged.
  - Translation: on `claude-sdk`, `session_options` stays the translation
    (the profile gate 3B reviewed), and the host checks it against the
    grant (`check_translation`), refusing options that offer more or less.
    `openai-sdk` and `google-sdk` read their skills and schema from the
    grant and refuse any network grant.
  - Contract tests, one per host: the tools offered are exactly
    `Host.tools` plus the grant's (`Skill`, plus the CLI's
    `StructuredOutput`, on Claude; `Skill` on OpenAI; `load_skill` and
    `load_skill_resource` on Google), no file, shell or web tool, no
    vendor-hosted tool, and every tool call (not only skill loads) in the
    audit before it runs. A Google-hosted tool added to the agent makes the
    Google test fail (checked).
  - The deny path per host is in `docs/guide.md`, section 4: Claude's
    `PreToolUse` hook, our `Skill` tool on OpenAI, ADK's
    `before_tool_callback` on Google, all through the same approver.
  - Not changed: Claude's `skills` `needs` are still only logged, never
    granted. ADK did not declare `run_skill_script` even without the
    filter, our skills having no scripts; the filter stays (gate 1B).

---

## Milestone 4: The PubMed MCP server

**Leaves behind:** a PubMed MCP server of our own, on NCBI's E-utilities,
tested offline.

Can start after Milestone 0, in parallel with 1 to 3.

**Steps:**

1. **Tools (gate 4A).** Covering what dagskill uses on Anthropic's server
   today: search, article metadata, abstracts, related articles, ID
   conversion, lookup by citation, and full text from PubMed Central's open
   access subset. Recommended: keep the names of Anthropic's tools where the
   function is the same, so dagskill's skills and orientations carry over.
2. **Where it lives.** A module of `mmqc-harness`
   (`mmqc_harness.mcp_servers.pubmed`), installed with the `pubmed-server` extra,
   runnable as a console script.
3. **NCBI's terms.** The API key comes from `NCBI_API_KEY`. The `tool`
   parameter is a generic name, and the contact `email` comes from
   configuration, never from the code. One rate limiter enforces 10 requests
   a second per key, across every session of a run (see Milestone 5 for why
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
8. **The search skill (gate 4B).** One `SKILL.md` on how to search PubMed
   (query syntax, MeSH, date limits, when to look up related articles),
   drafted and handed to Thomas before any session uses it.
9. **Side by side (gate 4C).** Ten or so queries from dagskill's sessions,
   sent to our server and to Anthropic's; the answers put next to each other
   for Thomas to read. Not scored.

**Automatic gate:** the suite, offline.

**Decisions:**

- **Gate 4A (Thomas, 2026-12-14).** Compared first: Thomas's
  `my-agent/agent_ref/lib/pubmed/pubmed.py` (a search client, not a server;
  its article record kept, its bugs fixed), `@cyanheads/pubmed-mcp-server`
  2.7.1 (TypeScript on Bun, `pubmed_`-prefixed names, no server-side date
  ceiling, no per-session configuration) and `pubmed-search-mcp` (46 tools
  over many services beyond NCBI). Built our own. Agreed:
  1. six tools, Anthropic's `get_copyright_status` dropped (the licence
     comes with the full text);
  2. Anthropic's tool and parameter names;
  3. the server enforces the date limit and says so, instead of refusing
     calls as dagskill's approver had to;
  4. related articles allowed under a limit, checked on what comes back;
  5. `spell_check` and `lookup_mesh` added.
- **Steps 2 to 7 (2026-12-14):** done, in
  `mmqc_harness.mcp_servers.pubmed` (`mmqc-pubmed-server`).
  - **Not built: `spell_check`.** NCBI's ESpell answers only an error for
    both PubMed and PMC ("Couldn't resolve #PubmedSpellSrv, the address
    table is empty", 2026-12-14). There are seven tools.
  - **The limit.**
    - Search: the query is ANDed with `("1800/01/01"[edat] : "<limit>"[edat])`.
    - Related articles: limited by ELink's own `datetype=edat`,
      `mindate`, `maxdate`. Checked live: nothing past the limit came back.
    - Everything returned is checked again on its entry date.
    - Gene, protein and nucleotide links are refused under a limit (their
      records have no entry date).
    - A later full text is never fetched: PMC's ESummary is checked first.
    - MeSH headings introduced after the limit's year are withheld.
    - Under a limit, an article record leaves out comments and corrections
      and the publication types added by a later retraction.
  - **One server per run.** A session names itself and its limit in two
    HTTP headers (`Mmqc-Session`, `Mmqc-Date-Limit`) that its host sends
    and the model never sees.
    - The server's own `--date-limit` is a ceiling.
    - Records go to `<record dir>/<session>/pubmed.jsonl`, without the key
      or the email.
    - Over stdio, the command line gives both.
  - **NCBI's terms.**
    - The key comes from `NCBI_API_KEY`, the email from `NCBI_EMAIL` or
      `--email`; neither is set in `.env` yet.
    - The `tool` parameter is `mmqc-harness-pubmed`.
    - One rate limiter per process: 10 requests a second with a key, 3
      without.
    - Retries with backoff on timeouts, 429, 5xx and NCBI's "rate limit
      exceeded" answer.
    - Responses are cached by request, without the identification;
      `--offline` serves only the cache.
  - **Tests.**
    - 31 offline tests, on responses recorded by
      `tests/fixtures/pubmed/record_fixtures.py` (dagskill's date-check
      case, 308 KB).
    - They include an HTTP round trip that carries the session headers.
    - Removing the search limit or the full-text check makes them fail
      (checked).
    - Live tests, opt-in (`MMQC_PUBMED_LIVE=1`, `tests/test_pubmed_live.py`,
      with Thomas's key and email): 17, every tool with and without the
      limit, the key and the rate under 30 simultaneous requests, and one
      call through MCP over HTTP. All passed, 19 s (2026-12-14).
- **Gate 4B (2026-12-14):** the search skill drafted, revised with Thomas
  (`[TA]` with a wildcard, truncation and its four-letter minimum, dates as
  parameters of `search_articles` rather than `[PDAT]` in the query; every tag
  checked live against PubMed's translation) and renamed
  `builtin-pubmed-search` (see Milestone 5). Approved by Thomas and
  committed (2026-12-14).
- **Gate 4C (2026-12-14):** eleven calls from dagskill's sessions, verbatim,
  sent to both servers
  ([`pubmed-side-by-side.md`](../../mmqc_harness/docs/explorations/pubmed-side-by-side.md),
  with its script).
  - **The same answers:** searches that rank few results, citations,
    article records and full text.
  - **Where the order differs, PubMed's own ranking is the cause:** six
    identical relevance requests gave three orders.
  - **Related articles:** Anthropic's server returns 100 raw links,
    including later work. Ours returns 20 scored records within the limit.
  - **Instructions to the model:** Anthropic's article records and full
    text carry an "Important Legal Requirement" telling the model how to
    cite. Ours carry none.
  - **One fix:** numbers are now accepted where text is expected.
    dagskill's sessions send a citation's `year` as a number, which our
    server had rejected.
  - **Possible improvement:** keep superscripts in abstracts, as
    Anthropic's server does.
- **After gate 4C (Thomas, 2026-12-14):**
  - **Default sort:** searches sort by publication date, most recent first,
    in the server and in the skill. Six identical requests gave one order
    by date, against three by relevance. The parameter keeps Anthropic's
    name; only its default differs.
  - **Attribution:** the skill asks the model to say the information comes
    from PubMed, and to cite each article used with its DOI as a link (its
    PubMed page if it has no DOI). Anthropic's server injects this
    instruction into its results; ours puts it in the skill, where it can
    be seen and reviewed.
  - **v1 edited in place:** no session or benchmark has used v1 yet.
  - **Credential leak, found while re-recording and fixed before any
    commit:**
    - The PMC ID Converter echoes the request, NCBI key and email included,
      and the cache stored answers as received.
    - Every answer now has the key and email replaced by placeholders as it
      arrives, before it is cached, recorded or read by a tool. A test
      covers this, and it fails without the scrub.
    - The recordings were re-recorded and checked clean.
    - Committed files never held the key.
- **Author names in the skill (Thomas, 2026-12-14),** checked live:
  - the full first name is best (`Smith Jim[LASTAU]`);
  - two initials for someone with a middle initial (`Smith JC[LASTAU]`), which
    also find papers from before 2002;
  - a single initial floods common names (Smith J: 10,259 records, against
    41 for Smith Jim);
  - never the first name first, which PubMed searches in every field.
- **Output schemas (Thomas, 2026-12-14):** done.
  - Each tool declares its result in `mcp_servers/pubmed/models.py`
    (`SCHEMA_VERSION` 1). The MCP SDK publishes it as the tool's
    `outputSchema` and refuses a result that does not match.
  - **Both copies identical (Thomas, 2026-12-14).** An MCP result carries
    a text copy and a structured copy; the SDK made them differently (the
    text from the tool's dict, the structured copy from the model with
    every null and default). Now the server validates the result, writes
    it out once without fields left at their defaults, and puts that same
    JSON in both. The list a result is about (`articles`, `results`,
    `records`, `headings`) has no default, so an empty answer keeps it. A
    result off its schema fails the call with a readable error, recorded
    with the schema errors.
  - Shared pieces now have one form in every tool: an author always has a
    `name`; a journal is an object; dates are YYYY/MM/DD; a citation match
    nests its article.
  - Tests: every recorded call is validated through MCP, with its two
    copies identical and no nulls; every live result against its model.
- **Open, for decision: a shared `pubmed_reference` for answers** (option
  (b), Thomas less sure, 2026-12-14).
  - A JSON Schema piece shipped with `builtin-pubmed-search`: PMID, DOI,
    title, first author, year, and the query that found the article.
  - A checklist's `schema.json` could reference it wherever an answer cites
    literature.
  - The harness could then check each cited PMID against the session's
    PubMed records, which would catch invented references.
  - Against it: answer schemas belong to the checklist, and Data4Rev reads
    them.
  - Not planned; to decide if a checklist needs cited literature.

---

## Milestone 5: PubMed on the three hosts

**Leaves behind:** the PubMed server started and stopped with a run, granted
to a session by name, on every host.

**Steps:**

1. **One server per run.** NCBI's limit is per key, and mmQC runs 38
   sessions at a time, so the server runs once per run as a local Streamable
   HTTP process, not once per session over stdio. A small manager starts
   it, checks that it answers, gives each session the two headers its host
   sends (`Mmqc-Session`, where its records go, and `Mmqc-Date-Limit`; built
   in Milestone 4), and stops it at the end. A single session (dagskill, the
   example script) gets a server of its own the same way.
2. **The grant (gate 5A).** Today `web=True` grants Claude Code's web tools
   and Anthropic's PubMed server together. Recommended: grant by name, with
   `pubmed` meaning our server and `pubmed-anthropic` kept while dagskill
   compares the two; `web=True` keeps its current meaning until phase 2
   replaces the web tools.
3. **On each host:** `claude-sdk` declares an HTTP MCP server and allows
   `mcp__pubmed`; `openai-sdk` uses `MCPServerStreamableHttp` with
   `tool_filter`; `google-sdk` uses `McpToolset` with `tool_filter`. The
   trace and the audit record the calls as any tool call. The contract tests
   of Milestone 3 cover the granted case. The model reads one copy of each
   result (the server's two are identical): the OpenAI Agents SDK passes
   the text; ADK's `McpTool` passes the whole result, both copies, so the
   host keeps only one; what the Claude Agent SDK passes is to be checked.
4. **The server's skill comes with the grant** (decided 2026-12-14, below).
   A `pubmed` grant stages `builtin-pubmed-search` beside the checklist's
   skills, records it, and lets checklists name it through `needs`.
5. **Smoke runs:** the PubMed fixture checklist, one session per host. The
   skill trace shows whether each model loads `builtin-pubmed-search`
   unprompted; that decides whether the enforcement switch is turned on.

**Automatic gate:** the suite, with a test that starts and stops the server
and a fake session that calls it.

**Done (2026-12-14), steps 1 to 4:**

- **Step 1:** `mcp_servers/pubmed/manager.py`, `pubmed_server(...)` /
  `PubMedServer`. It starts `mmqc-pubmed-server` on a free loopback port
  (the key and email from the inherited environment), waits for an MCP
  `initialize` answer, stops it at the end. `run_session(..., pubmed=)`
  connects a session; a session given none starts its own. The server's
  record of the session is copied to `intermediates/pubmed.jsonl`.
- **Step 2:** the grant as gate 5A decided. Both PubMed servers are `pubmed`
  inside a session (they are never granted together and share their tool
  names), so `web=True` keeps byte-identical options and cache keys. Ours
  sits in the options as a placeholder URL, filled in at run time, so the
  port is not in the key; the key adds the server's `SCHEMA_VERSION` and
  the date limit. `needs` grants `pubmed` only (`GRANTABLE_NEEDS`).
- **Step 3, a change from the plan's wording:** the SDKs' own MCP clients
  are used, as planned, but neither offers what the audit needs on its own.
  - `openai-sdk`: the Agents SDK has no pre-call hook for MCP tools, so
    each tool (`MCPUtil.to_function_tool`) is wrapped to run the
    `PreToolUse` hooks first; the SDK passes the model the text copy.
  - `google-sdk`: ADK's `before_tool_callback` audits MCP tools as any
    other; an `after_tool_callback` replaces ADK's whole dumped result
    with its text.
  - Tool names: `mcp__pubmed__<tool>` on `claude-sdk` (the CLI's), the
    bare names on the other two.
- **Step 4:** the built-in skill staged with a `pubmed` grant and recorded;
  the `builtin-` prefix reserved; `needs` required for a skill that names
  a built-in skill; `server_skills()`; the skill as the server's MCP
  prompt; `search_articles` and the server's instructions name it.
- Tests: `tests/test_pubmed_manager.py` (5), `tests/test_pubmed_hosts.py`
  (16), each host calling a real local server offline; mutation-checked
  (without the audit wrapper on `openai-sdk` or the one-copy callback on
  `google-sdk`, the host tests fail). Harness 188 passed, mmQC 979.

**Step 5, smoke runs (2026-12-14):** `docs/explorations/pubmed-smoke.md`.
One session per host on the fixture's AlphaFold citation, `web=("pubmed",)`,
one server for the three. All three answered correctly with one
`lookup_article_by_citation` call each. The Claude CLI gives the model the
result's text, so every host passes one copy. `builtin-pubmed-search` was
loaded unprompted by `gpt-6.1-sol` only, not by `claude-sonnet-5-5` or
`gemini-3.8-flash`.

**The enforcement switch (Thomas, 2026-12-14): on, once per session.** "Yes,
at least once per session. If an agent wants to ignore it, maybe not worth
making fail every time." The first PubMed call before the skill is loaded
is refused with a reminder naming the skill and the tool that loads it;
every later call runs. Built as an approver in front of the caller's
(`session.builtin_skill_first_approver`), on by default
(`assemble_runtime(builtin_skill_first=True)`), recorded in the grant
(`"builtin_skill_first": "once"`) and the cache key. Milestone 5 is done.
Rerun with the switch on (`claude-sdk`, `google-sdk`): both loaded the skill
after the reminder and repeated the call, which ran; both answered
correctly, at two to three more turns.

**Decisions:**

- **Gate 5A (Thomas, 2026-12-14).**
  - **Grant by name in `web=`.** `"pubmed"` means our server, on every
    host; `"pubmed-anthropic"` is Anthropic's, on `claude-sdk` only, kept
    while dagskill compares the two. The cache key records which server
    ran.
  - **`web=True` keeps today's set:** `WebSearch`, `WebFetch` and
    Anthropic's server (`claude-sdk` only). Our server is granted only by
    name: `"pubmed"` in `web=`, or a checklist's `needs: [pubmed]`.
  - **The two PubMed servers are mutually exclusive, ours winning.** When
    both are granted (for example `web=True` and a `pubmed` need), the
    session gets ours only, and the audit records that Anthropic's was
    dropped.
  - **The date limit:** `assemble_runtime(date_limit="YYYY/MM/DD")`, on the
    layout beside the grant, in the audit and the cache key, sent to the
    server as `Mmqc-Date-Limit`. Refused without a `pubmed` grant. It
    replaces dagskill's PubMed approver.
  - **Lifetime:** a run opens `with pubmed_server(cache_dir=...,
    record_dir=...) as pubmed:` and passes it to each `run_session`; a
    session given none starts and stops a server of its own.
- **Built-in skills (Thomas, 2026-12-14).** A capability is its tools and
  its skill, granted together and shown wherever the session is recorded.
  - **The skill belongs to the server.** It lives in the server package
    (`mcp_servers/pubmed/skills/builtin-pubmed-search/v<n>/SKILL.md`). It
    changes only with a harness release.
  - **The server also offers it over MCP, as a prompt,** for other clients
    such as Claude Code. Our hosts take the file from the package, not
    over MCP.
  - **A `pubmed` grant brings the skill.** The harness stages it beside
    the checklist's skills, so the model sees it in its catalogue.
    Turning it off is explicit and recorded (for example
    `server_skills=False`).
  - **It is shown wherever the session is recorded:**
    - the grant in `tool_audit.json` lists each skill with its source (the
      checklist, or `server:pubmed`), its version and its SHA-256;
    - the cache key includes the skill's hash;
    - `search_articles`'s description and the server's instructions name
      the skill;
    - the skill trace shows whether the model loaded it;
    - the guide, section 4, says what a `pubmed` grant brings.
  - **Naming.** Built-in skills are named `builtin-<server>-<what>`: this
    one is `builtin-pubmed-search`. They use hyphens, because Claude allows
    only lowercase letters, digits and hyphens in skill names and ADK
    requires kebab-case by default. The `builtin-` prefix is reserved: the
    harness refuses any checklist skill whose name starts with it, so a
    checklist cannot shadow a built-in skill.
  - **In a checklist, the DAG stays the checklist's.** `requires` names
    only the checklist's skills, as now. `needs` names capabilities, such as
    `needs: [pubmed]`, and is now granted, no longer only logged. The text
    mentions a built-in skill by its name ("search PubMed with the
    `builtin-pubmed-search` skill"). The checks require a capability in
    `needs` for every `builtin-…` skill the text mentions. A published
    checklist records the version of each built-in skill it was benchmarked
    with.
  - **dagskill.** `server_skills("pubmed")` gives the names, versions and
    texts. dagskill shows them to its skill-writing agent as fixed parts of
    the platform: it can name them, not rewrite them.
  - **Use by default.** Two levels are on by default:
    - the skill is in the catalogue, and the tool descriptions point to it;
    - calling skills name it at their search step.

    A third level is a switch, recorded in the grant: the approver refuses
    PubMed calls until the skill has been loaded, saying why. The smoke runs
    decide whether to turn it on.

---

## Milestone 6: Callers, documentation, release

**Leaves behind:** the three providers usable from mmQC, documentation, and
a release dagskill can move to.

**Steps:**

1. **The mmQC runner** requires `--provider`, accepts the three providers,
   and `model-defaults.yaml` gains their keys. Sessions are safe at
   concurrency 38 on every host, with one PubMed server per run.
2. **The smoke matrix:** three hosts, each on the smoke figure and the
   PubMed fixture: a valid answer, a trace, an audit and a cost for each.
   It checks the plumbing; it measures nothing.
3. **Documentation:** `docs/guide.md` (hosts, the explicit provider,
   grants, the PubMed server, per-host confinement), the README,
   `skill-invocation.md` (how `Skill` reaches the model on the two new
   hosts; our loop's section kept as history), the CHANGELOG, and the
   soda-curation integration brief brought up to date for when it adopts
   the harness.
4. **dagskill:** a short note on what changed for it (the explicit
   provider, the public interface in place of the private names it imports
   today, `openai-sdk` and `google-sdk`, our PubMed server) and what it can
   now do that it could not, to support its next experiments.
5. **Gate 6A,** then a new minor version and a tag. The CHANGELOG says what
   breaks: no default provider, `openai` removed.

**Automatic gate:** the suite in `mmqc_harness` and in mmQC.

**Decisions:**

- **Milestone 6 start (Thomas, 2026-12-14).**
  - **PubMed in mmQC's runner: a harness default orientation.** When our
    PubMed server is granted and no orientation is given, the harness uses
    a PubMed variant of its default orientation (per host's skill tools)
    instead of refusing. New benchmarked text: drafted, then reviewed by
    Thomas before it ships.
  - **Review of that orientation (Thomas, 2026-12-14): load the skill
    unconditionally.** Step 1 of "How to work" is now "Start by loading the
    `builtin-pubmed-search` skill", not "before your first PubMed call": a
    session gets PubMed only when its check may need it, and a conditional
    pre-step is the one models skipped. The once-per-session gate stays as
    the backstop for callers' own orientations. Files:
    `CLAUDE-pubmed.md`, `CLAUDE-google-sdk-pubmed.md`.
  - **The smoke matrix: all six sessions** (three hosts, the smoke figure
    and the PubMed fixture), fresh, on the final code.
  - **Cost: tokens only** on `openai-sdk` and `google-sdk`. No price table
    in the harness; dollars are computed outside it when needed.

**Done:**

- **Step 1 (2026-12-14, `326ef712d`):** mmQC's runner starts one PubMed
  server per run (`_RunPubMed`: lazy, shared by the workers, stopped in a
  `finally`; NCBI's cache in `CACHE_DIR/pubmed`), each example keeps its
  `pubmed.jsonl`; the harness's PubMed default orientation. `--provider`
  and the three hosts' keys in `model-defaults.yaml` were already in place.
- **Step 2, the smoke matrix (2026-12-14):**
  `mmqc_harness/docs/explorations/smoke-matrix.md`. Six sessions, six valid
  answers.
  - Smoke figure, mmQC's runner: `claude-sdk` 28 turns, 61 s, $0.18;
    `openai-sdk` 24 turns, 167 s, 393k in (367k cached) / 7.2k out;
    `google-sdk` 14 turns, 189 s, 136k in (111k cached) / 16.9k out. Every
    check invoked on each host; no PubMed server started (none granted).
  - PubMed fixture, the harness's PubMed default orientation: all three
    correct (34265844, 2021), each loading `builtin-pubmed-search` first and
    making one PubMed call; the reminder never fired. `claude-sdk` 7 turns,
    $0.03; `openai-sdk` 4 turns, 12.1k / 0.1k; `google-sdk` 3 turns,
    32.6k / 0.7k.
  - The runner's PubMed path, live (2026-12-14, Thomas asked for it):
    `smoke-pubmed-checklist` (`do-pubmed-legend-search`, `needs: [pubmed]`,
    SKILL.md reviewed, relevance order Thomas's change), three sessions on
    the smoke figure, three valid answers, each host loading the built-in
    skill first and searching once; `claude-sdk` $0.05. All three found the
    same three articles, two of them the figure's own paper and its
    preprint: no date limit. A false "refusing to widen it: pubmed" warning
    in `effective_session_options` fixed.
- **Step 3, documentation (2026-12-14):** the guide (each host's tools,
  refusal and network; where each host runs; `needs: [pubmed]` as the one
  widening need; the PubMed default orientation; the audit's keys; measured
  session times; `GEMINI_API_KEY`), the README and its overview figure
  (three hosts; the figure redrawn from `draw_harness_overview.py`),
  `skill-invocation.md` (a new section 4 on ADK's `SkillToolset`, from its
  source; section 2 now the `openai-sdk` host, whose tool is our old loop's;
  the comparison table in three columns; built-in skills), the CHANGELOG
  (PubMed default orientation, the `needs` fix, documentation), and the
  soda-curation brief (provider choice, pinning a release, session time and
  tokens on `openai-sdk`, `AnswerFailure`, PubMed not used by
  `fig-checklist`).
- **Step 4, the dagskill note (2026-12-14):**
  `mmqc_harness/docs/dagskill-upgrade.md`, from dagskill's code at
  `83cd18c98` (read only). Breaking for dagskill: `provider="openai"`
  (also the key `stage_set` writes in `model-defaults.yaml`),
  `session._claude_sdk_client` (now `session_client("claude-sdk")`), and
  `web=("pubmed",)` meaning Anthropic's server (now `"pubmed-anthropic"`).
  Still private, used by dagskill: `ToolAuditLog`, `make_pretooluse_hook`
  (tests) and four `runtime.AGENTIC_*` constants (its dialogue runtime).
  **Decided (Thomas, 2026-12-14): they stay private.** "It is ok that
  things are broken for dagskill and dagskill will have to be updated. The
  new harness should be the one used by dagskill on next experiments." The
  note tells dagskill to test through `run_session(approver=, client=)` and
  to copy the constants into its dialogue runtime. Found:
  dagskill's `web.pubmed_ids` reads the year from a `publication_date`
  dict and would drop our server's string date.
- **Gate 6A (Thomas, 2026-12-14): approved.** The public interface is what
  the guide's reference lists: `mmqc_harness.__all__`, plus
  `publication`, `render` and `mcp_servers.pubmed`; the other modules are
  internal (their `__all__` lists serve mmQC). `session_cache_key` added
  to the package's exports, and `pubmed_server`/`PubMedServer` to the
  PubMed package's (missing before). The automatic gate passed: harness
  201, mmQC 982.
- **Step 5, the release (2026-12-14):** version 0.2.0; the CHANGELOG's
  `[0.2.0]` section (and the two `0.1.0` sections folded into one);
  `agentic` fast-forwarded to this branch, tagged `mmqc-harness-v0.2.0`,
  pushed with the branch (Thomas: "yes and yes"). The dagskill note and
  the soda-curation brief name the release. Milestone 6 done.

---

## Risks

| Risk | Where it shows | Control |
|---|---|---|
| The three SDKs, or `mcp`, need incompatible dependencies | Milestone 0 | lock all extras together first; if needed, a host in its own extra installed separately |
| A new SDK cannot deliver `Skill` as we do | Milestone 1 explorations | read before the host is written; ADK's `SkillToolset` as an alternative on Google |
| Our contracts do not fit `output_type` or `output_schema` | Milestone 2 exploration | the fallback: a final JSON answer, validated as `run_session` already does |
| ADK drops tools when `output_schema` is set | Milestone 2, `google-sdk` | tested both ways; decided at gate 2A |
| A caller relied on the default provider | Milestone 1 | an error that names the choices; the mmQC runner and the example script changed in the same step |
| NCBI's rate limit at concurrency 38 | Milestones 4 and 5 | one server per run with one limiter; a cache of responses |
| A smoke run spends more than intended | Milestones 1, 2, 5, 6 | one or two sessions on public material; larger runs only with agreement |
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
  interface first; build on the three SDKs directly. Providers named
  `claude-sdk`, `openai-sdk`, `google-sdk`. Our OpenAI loop is legacy and
  goes once `openai-sdk` works.
- **2026-12-13 (Thomas):** `Skill` and structured output are separate
  milestones.
- **2026-12-13 (Thomas):** no default provider; the caller always names it,
  to avoid silent mistakes.
- **2026-12-13 (Thomas):** no compatibility constraints from outside: soda-
  curation has not adopted the harness; dagskill pins a tag of today's state
  and moves when ready. Helping dagskill progress is part of the aim.
