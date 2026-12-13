---
title: Our own harness, Claude Code, or an open-source one (design note)
date: 2026-12-13
tags: [harness, providers, openai, anthropic, gemini, skills, web, pubmed, oss, inspect, performance, eu, data-residency]
status: open
sources:
  - ../mmqc_harness/docs/skill-invocation.md
  - experiments/exp-07-models.md
  - experiments/exp-11-input-parity.md
  - experiments/exp-12-providers.md (findings on branch exp-12-providers)
  - harness-web-access.md
  - dagskill: experiments/openai-models/, thinking/log.md (2026-11-08, 2026-12-07)
  - https://inspect.aisi.org.uk
  - https://meridianlabs-ai.github.io/inspect_swe
  - https://ai.google.dev/gemini-api/docs/tool-combination
  - https://developers.openai.com/api/docs/guides/tools-web-search
---

# Our own harness, Claude Code, or an open-source one: design note

**Status:** open. Started 2026-12-13 and revised three times that day:
after Thomas made performance the priority; with dagskill's evaluations,
exp-12's findings and a closer look at Inspect AI; and with the constraints
of processing in the EU. Nothing is decided and no
code has changed. This note collects the arguments and the measurements that
would settle them.

**Wiki:** catalog [`index.md`](index.md). Background:
[skill-invocation.md](../mmqc_harness/docs/skill-invocation.md) (how `Skill`
works on each provider; section numbers below refer to it) and
[harness-web-access.md](harness-web-access.md) (`web=`, Claude Code's web
tools, PubMed).

## The goal

From Thomas, 2026-12-13:

- **Performance comes first.** The aim is the best-performing agent.
- **Side-by-side comparison of providers is worth having.** It is a strong
  argument for a harness we understand that supports OpenAI, Anthropic and
  Gemini, but not if it costs performance. Wrapping Claude Code through the
  Agent SDK was an instinct about performance, not a measured choice.
- **One package, three users:** mmQC's benchmark, dagskill (now focused on
  peer review, and already built on `mmqc-harness`), and soda-curation (some
  checklists in production).
- **All of the tools are in scope:** `Skill`, web search, web fetch and
  PubMed.

## Three users, two kinds of task

| User | Task | Tools | What performance means | How it is measured |
|---|---|---|---|---|
| mmQC | sealed structured checks on one example | `Skill` | scores against gold (layer S, layers 1 and 2), dispatch, cost | the exp series |
| soda-curation | the same checks, in production | `Skill`; perhaps web later (for example [ref-checklist](ref-checklist-design.md)) | the same scores, plus cost, latency and reliability | through mmQC ([exp-11](experiments/exp-11-input-parity.md): production's input scores as well as the benchmark's) |
| dagskill | open-ended peer review of a preprint | `Skill`, web search, web fetch, PubMed | the quality of the review | the review's major points matched against the referees' (recall, precision, F1, lenient and strict; leave one referee out), a review judge reading the paper (an exploration), and Thomas's pair verification of the measure |

The two kinds of task ask different things of a harness:

- **A structured check** is short, has one tool and ends in a schema. What
  matters is that the model invokes every skill it should and answers
  within the schema.
- **A review** is long, uses many tools and reads a whole paper. What
  matters is how searches and fetched pages are handled and how the context
  is managed over many turns.

The best harness may not be the same for both.

## What the comparisons so far show

Two comparisons have been run. In both, the provider and the harness changed
together: Claude ran on Claude Code, GPT on our own loop. Neither can say
which of the two made the difference. Thomas's caveat on the second applies
to both: information, not ground truth.

### Checklists: exp-12

From [exp-12](experiments/exp-12-providers.md)'s findings on branch
`exp-12-providers` (interim, three replicates, 2026-12-08; not on
`agentic-openai`): six models, all eleven checks, 37 figures.

- **Dispatch of all eleven checks:** the OpenAI models 111/111 in all nine
  of their arms (three models at low, medium and high effort). Claude at
  low, medium and high effort: Opus 1, 105 and 109 of 111; Sonnet 58, 101
  and 110; Haiku 76, 84 and 91. Opus at low effort invoked no check in 110
  of 111 sessions and answered directly.
- **Scores:** no best model. At medium effort the preregistered rule gives
  a top set of {GPT-6 Luna, Opus 5.5, Sonnet 5.5}, undecided between them.
  Over all 18 arms, the best configurations are equivalent within ±0.02 on
  layer S and layer 1: Terra at low effort, Luna at every effort, and Opus
  at medium and high.
- **Cost per figure at medium effort:** Luna $0.005, Terra $0.060, Sol
  $0.156; Haiku $0.016, Sonnet $0.154, Opus $0.338 (Claude's from the CLI's
  estimates, OpenAI's from API usage at list price).

Earlier, on Claude Code alone, [exp-07](experiments/exp-07-models.md) and
[exp-11](experiments/exp-11-input-parity.md) found that sessions invoking
every check score near the ceiling, and that the losses come from sessions
that skip checks: Haiku's "deficit is mostly dispatch, not judgement".

**Reading.** Perfect dispatch on OpenAI does not give a higher score than
Claude's best arms. When Claude dispatches, its judgement makes up the
difference. But Claude's dispatch depends on effort and is never complete,
and on this task the cheapest OpenAI model is as good as the best Claude
arms at a thirtieth of Sonnet's cost. Whether Claude's partial dispatch
comes from the model or from Claude Code's `Skill` (sections 6 and 7) is
open.

### Reviews: dagskill's `openai-models`

dagskill, `experiments/openai-models/`, 2026-12-07, exploratory. Sonnet 5.5
on Claude Code against `gpt-6.2-astra` and `gpt-6.2-sol` on our OpenAI
loop. Skill set 0, the 40 held-out preprints, effort high.

- **Matched against referees:** Astra − Sonnet, F1 lenient −0.107 (worse),
  strict −0.025 (inconclusive); Sol − Sonnet, lenient −0.064 (worse),
  strict −0.013 (equivalent). Recall is worse for both; strict precision is
  about 0.04 to 0.05 higher. Leave one referee out, F1 lenient: referees
  0.33, Sonnet 0.60, Astra 0.51, Sol 0.53.
- **The reviews differ in length:** about 1,200 words and 7 major points on
  OpenAI, against 3,900 words and 11 on Sonnet.
- **Dispatch was not the problem:** all 14 skills in 79 of 80 OpenAI
  sessions. No refusals.
- **The two models agree:** 99 to 100% of the OpenAI models' points are
  also in Sonnet's review.
- **Skills rewritten by Astra** for Astra (`rc-v2-dag-astra-1`) did not
  improve its scores.
- **Cost per session:** Astra about $1.20, Sol $0.32, Sonnet $0.57.

**What else differed besides the provider:** the harness; the orientation
(Sonnet ran with v4 and PubMed available, though it made no PubMed call;
OpenAI with `v6-no-tools` and no network); and the skills and review format,
which were developed on Claude. Review length moves recall by itself.

**Reading.** On reviews the evidence leans towards Claude on Claude Code,
mostly through recall. It cannot tell whether the model, Claude Code or the
length of the reviews is responsible.

### The arm both comparisons lack

In both, the missing arm is **Claude on our own loop** (or, the other way
round, GPT on Claude Code). Without it, "Claude Code performs better" and
"Claude performs better" cannot be told apart.

## Where a harness's performance comes from

| Part | Claude Code (`claude-sdk`) | Our own loop |
|---|---|---|
| Tool design | Claude Code's `Skill`, `WebSearch` and `WebFetch`, with descriptions we cannot see | ours for `Skill`; the vendor's own hosted tools for search, fetch and MCP (next section) |
| System prompt | Claude Code's, written for coding, with our `CLAUDE.md` added as a user-side reminder | only ours, written for the task |
| How the answer is enforced | a `StructuredOutput` tool the SDK adds; exp-07 and exp-12 lost Haiku sessions that answered in prose instead | the API's own structured output (`output_config.format`, `text.format` strict, a Gemini response schema) |
| Context over long sessions | Claude Code's: `WebFetch` returns a small model's answer about a page, not the page; tool results are truncated; compaction | ours to build, or the vendor's server-side features (Anthropic's web tools filter results with code before they reach the context) |
| Robustness | the CLI's retries; it silently strips inline PDFs over about 19 MB ([harness-pdf-file-id.md](harness-pdf-file-id.md)) | ours: retries, rate limits, server-side model fallback on Anthropic, PDFs through the Files API |
| Where it can run | on Anthropic's API, or on Bedrock or Vertex in the EU; on Bedrock its client-side tools (`WebFetch`, MCP) work and `WebSearch` does not (dagskill, 2026-11-08) | on any platform that serves the model; client-side tools work everywhere, hosted tools only where the platform offers them (next sections) |
| Changes over time | Anthropic tunes it with each CLI release; we pin to control drift (2.1.294 to 2.1.346 during this work) | only what we change |

## Web search, web fetch and PubMed on each route

Leaving Claude Code does not mean giving up the vendors' web tools. Each API
offers hosted tools of its own, which the vendor runs.

| | Claude Code | Anthropic Messages API | OpenAI Responses API | Gemini API |
|---|---|---|---|---|
| `Skill` | built in; not our description | our function tool | our function tool (today) | our function tool |
| Web search | `WebSearch`, run by Anthropic, $10 per 1,000 searches; permission rules cannot block domains | `web_search_20260318`, server-side, dynamic filtering; allowed and blocked domain lists | hosted `web_search`; an allowed-domains filter (to confirm) | `google_search`; combined with function tools only on Gemini 3, in Preview |
| Web fetch | `WebFetch`: fetched from our machine; a small second model answers a prompt about the page; the session sees only that answer | `web_fetch_20260318`: the full page fetched server-side; Claude can filter it with code before it reaches the context | no separate fetch tool; `web_search` reports `open_page` and `find_in_page` actions (docs disagree on whether outside Deep Research) | `url_context` (listed as combinable with function tools on Gemini 3) |
| PubMed | Anthropic's PubMed MCP server, through the CLI (checked live, 2026-11-30) | MCP connector (beta `mcp-client-2025-11-20`); Anthropic connects to the server | remote MCP tool (`type: "mcp"`, `server_url`); not tried with Anthropic's PubMed server, whose terms for other vendors are unknown | an MCP client in our loop, or a PubMed tool of our own over NCBI's E-utilities |
| Structured answer | `StructuredOutput` tool | `output_config.format` | `text.format`, strict | response schema |

What this shows:

- **Search** is a hosted, vendor-run tool on every route. Domain blocking
  is possible on the APIs' tools and not on Claude Code's `WebSearch`.
  dagskill wanted it for its review dialogue tool, which therefore uses a
  search function of its own (2026-11-08), and monitors leakage in its
  knowledge-search arm instead (2026-12-10).
- **Fetch differs the most.** Claude Code fetches from our machine and
  summarizes with a second model. Anthropic's API fetches server-side and
  returns the page. OpenAI has no separate fetch tool. Which works better
  on publisher pages (the 2026-11-30 check hit a 403 at science.org) has to
  be measured.
- **PubMed** is an MCP server. Anthropic's API and OpenAI's can both
  connect to remote MCP servers server-side. A small PubMed tool of our own
  on E-utilities would work everywhere, Bedrock included.
- **None of these is replayable** on any route, Claude Code included
  (harness-web-access.md, Known limits).

## EU processing: constraints for unpublished manuscripts

Reviews of unpublished manuscripts and production checks on submissions may
have to be processed in the EU. This section is about where each route
processes data. Read through search and one page fetch on 2026-12-13; none
of it was checked with the vendors.

### Client-side and hosted tools

The difference that matters is not Claude Code against our own loop, but
where a tool runs:

- **A client-side tool** runs on our machine: Claude Code's `WebFetch`
  (our machine fetches the page; the small model that summarizes it is
  called on the same platform as the session), an MCP server the CLI
  connects to, or any tool of our own. It works whatever platform serves
  the model.
- **A hosted tool** runs on the vendor's infrastructure: Claude Code's
  `WebSearch`, Anthropic's `web_search`, `web_fetch` and MCP connector,
  OpenAI's hosted tools, Gemini's grounding. It exists only where the
  platform offers it.

So Claude Code on Bedrock keeps `WebFetch` and loses `WebSearch`, and our
own loop on Bedrock would be in the same position: no hosted search or
fetch, any client-side tool we write.

### What each platform offers

**Anthropic**

- **Anthropic's own API:** the only geography setting, `inference_geo`,
  takes `"global"` (the default) or `"us"`. No EU option, hosted tools or
  not. dagskill's sessions run this way today (`ANTHROPIC_API_KEY`).
- **Amazon Bedrock:** the EU cross-region inference profile keeps
  processing within EU regions, with data stored in the source region;
  single-region options exist for some models. None of Anthropic's hosted
  tools: no web search, web fetch, MCP connector or Files API (Claude API
  guide, platform table). Unanswered on AWS's forum: whether the EU
  profile sends any prompt to Anthropic.
- **Vertex AI:** an EU multi-region endpoint (Belgium and the Netherlands)
  and regional endpoints keep processing in the EU, at a 10% premium. Web
  search in its basic version only (`web_search_20250305`, no dynamic
  filtering); no web fetch, MCP connector or Files API. Not found: whether
  that search stays in the EU.
- **Claude Platform on AWS** (Anthropic-operated, regional AWS endpoints)
  has the hosted tools, but documents only `"global"` and `"us"` for
  `inference_geo`. EU processing is not documented.

**OpenAI**

- **EU data residency** (EEA and Switzerland) through `eu.api.openai.com`,
  chosen per project when the project is created, 10% surcharge on recent
  models. Europe is listed with regional processing, and the table lists
  `/v1/responses` with **web search, file search, Code Interpreter and the
  remote MCP tool** under Europe's processing. The gpt-6.x models are
  eligible.
- Caveats on the page: "Data residency does not apply to system data";
  data sent to an MCP server is subject to that server's own residency
  policies; eligibility may need approval (not checked).
- **OpenAI through Microsoft Foundry is different:** its web search runs on
  Web IQ, and "Data might be sent outside the Azure compliance boundary."

**Google**

- **Vertex AI** runs Gemini in EU regions.
- **Grounding with Google Search is global.** Google's Gemini Enterprise
  docs (no Vertex page found that says it directly) list it only in the
  global region, say ML processing for web grounding "is conducted
  globally", and say grounding temporarily logs some customer data.
- **The Gemini Developer API** offers no residency.

### Summary

| Route, with the model in the EU | Model call in the EU | Search | Fetch | PubMed |
|---|---|---|---|---|
| Claude on Bedrock EU, Claude Code or our loop | yes | none hosted; a provider of our own | client-side | MCP from our side (server location unknown), or our own tool |
| Claude on Vertex EU | yes | basic hosted search (EU unstated) | client-side only | as above |
| Anthropic's own API | no (`"global"` or `"us"`) | hosted | hosted | MCP connector |
| OpenAI with EU residency | yes | hosted, listed as processed in the EU | through search only | remote MCP (the server's own policy) |
| Gemini on Vertex EU | yes | global | `url_context` (EU unknown) | ours |

What follows:

1. **Checks without web access** (soda-curation's production checklists):
   Claude on Bedrock or Vertex in the EU, OpenAI with EU residency and
   Gemini on Vertex all keep the model call in the EU. Anthropic's own API
   does not. The harness would need a Bedrock or Vertex backend for Claude:
   Claude Code supports both, and so does the `anthropic` SDK for our own
   loop.
2. **Reviews with web access:** on what was found, OpenAI with EU residency
   is the only route with hosted search documented as processed in the EU.
   With Claude in the EU, fetch runs on our side and search needs a
   provider we choose. This favours the client-side tools that work on any
   platform: a fetch tool and a PubMed tool on E-utilities of our own, and
   a search provider chosen for its terms. Claude Code's `WebFetch` is
   already one of these.
3. **Residency covers where the vendor processes data, not what the model
   sends out.** A search query or a URL is text the model writes from the
   manuscript, and it reaches a search engine or a website on every route.
   That is the egress question of harness-web-access.md (Known limits); it
   needs its own policy for confidential manuscripts, separate from the
   choice of platform.

To check before any compliance decision: whether Bedrock's EU profile sends
prompts to Anthropic; whether Claude's web search on Vertex stays in the EU;
what OpenAI's EU projects require (approval, zero data retention); where
Anthropic's PubMed MCP server runs.

## Two kinds of comparison

- **Systems:** each vendor at its best, with its own harness or its own
  tools tuned. This answers which system production and dagskill should
  use, and it is the comparison performance asks for.
- **Models:** one harness, the same skills and tools. This answers the
  paper's question and separates skill design from the vendor.

If our own loop, with each vendor's hosted tools and our `Skill`, performs as
well as Claude Code on Claude, the two comparisons become the same, and
three providers come at no cost in performance. That is what has to be
measured.

## Options

| | Option | Loop | `Skill` | Web and PubMed |
|---|---|---|---|---|
| A | As today | Claude Code (Claude); ours (OpenAI) | Claude Code's; ours | Claude Code's tools; none on OpenAI |
| B | Our own loop on every vendor's own SDK | ours | ours | each vendor's hosted tools; MCP server-side where offered |
| B+ | B, with Claude Code kept as a second backend, chosen per task by measurement | ours or Claude Code | as B, or Claude Code's | as B, or Claude Code's |
| C | An agent framework (Pydantic AI, OpenAI Agents SDK, Google ADK, LangChain Deep Agents, Microsoft Agent Framework) | the framework | the framework's, or ours as a function tool | passed through, or the framework's |
| D | Inspect AI as the host: our agent on its native providers, and Claude Code, Codex CLI or Gemini CLI as agents beside it (next section) | ours, Inspect's `react()`, or a vendor CLI | ours as an Inspect tool, or Inspect's `skill()` | Inspect's `web_search()` (each vendor's own search) and its MCP support |
| E | Our loop on a translation library (LiteLLM, any-llm) | ours | ours | whatever the library translates |
| F | Each vendor's own agent harness (Claude Agent SDK, OpenAI's Codex, Gemini CLI), or Anthropic's hosted Managed Agents | the vendor's | the vendor's | the vendor's |

B+ is close to how the package already works: one contract,
`client(parts, options)`, with `openai` and `claude-sdk` behind it. The
question is which backends to support and which each user runs by default.

F compares systems by construction, but means three integrations we do not
control. Managed Agents is Claude-only, in beta, and keeps session history
at Anthropic until deleted, which matters for unpublished manuscripts.

E puts a layer between us and what the model receives. That layer is where
vendor-specific state gets lost: Gemini 3 thought signatures, Anthropic
thinking blocks, OpenAI encrypted reasoning. LiteLLM has fixes for each and
third-party reports of each breaking. We have seen what a silent difference
between provider paths does
([openai-agentic-structured-output.md](openai-agentic-structured-output.md)):
it made every comparison across providers uninterpretable. E is out for the
measured path. (dagskill already has a small translation of this kind,
`dagskill.openai_calls`, for its single calls: Messages requests sent to the
Responses API. A pan-provider package could own single calls too.)

## Inspect AI

Inspect (UK AI Security Institute) was set aside in the first draft as "a
runner around the harness". It covers more than that now. From its docs
and inspect_swe's, read through search on 2026-12-13; nothing was tried:

- **Native providers:** OpenAI, Anthropic, Google and others through its own
  adapters, not through LiteLLM.
- **Agents:** a general `react()` agent, described as a baseline, and
  custom agents we write ourselves.
- **Tools:** a `skill()` tool for Agent Skills (it copies skill files into
  a sandbox directory), a `web_search()` that uses each vendor's own search
  (on Claude 4.6 and later, Anthropic's dynamic-filtering web search and web
  fetch), and MCP servers attached to an agent with `mcp_tools()`.
- **inspect_swe:** Claude Code (`claude_code()`), Codex CLI (`codex_cli()`)
  and Gemini CLI (`gemini_cli()`) as Inspect agents. Each runs in an Inspect
  sandbox, and its model calls are proxied back through Inspect's model
  provider.
- **Evaluation machinery:** logs of every message, a log viewer, scorers,
  epochs (our replicates), parallel runs.

**Why it matters here.** Inspect could hold every arm of the comparison
this note needs in one place, with one log format:

- Claude Code as an agent (option A's Claude side);
- our own loop with our `Skill` on each native provider (option B);
- the vendors' hosted search and MCP for PubMed.

Because inspect_swe proxies a CLI's model calls through Inspect's provider,
Claude Code could in principle run on a GPT model and our loop on Claude.
That would be the full two-by-two of harness and model that both
comparisons above lack. Whether Claude Code works well on another vendor's
model through the bridge is unknown.

**What has to be checked before relying on it:**

- that its message representation keeps each vendor's state: Anthropic
  thinking blocks, OpenAI encrypted reasoning with nothing stored, Gemini
  thought signatures. Inspect translates between its own messages and each
  vendor's, so the concern about option E applies to it as well, although
  its adapters are native;
- that our `Skill` can be a plain Inspect tool whose output we place
  ourselves, inside the `tool_result` or after it;
- that strict structured output is supported on each provider;
- that an agent can run outside an evaluation, as soda-curation needs in
  production, and what the dependency costs there;
- that inspect_swe's sandbox (Docker or similar) is acceptable for Claude
  Code runs, and what it changes compared with our current containment.

**Two roles to keep apart:** Inspect as the host of the agents (option D)
and Inspect as the runner of experiments (logging, replicates, scoring).
The second is useful even if the first is rejected, as
[evaluation-json-vs-open-source.md](evaluation-json-vs-open-source.md)
already suggested.

## Arguments, by what they do to performance

### For our own loop (B, B+, or inside Inspect)

- **The weaknesses measured on Claude Code are ours to fix:** partial
  dispatch that depends on effort, and sessions that answer in prose
  instead of the `StructuredOutput` tool. We can change our `Skill` and use
  native structured output; we cannot change Claude Code.
- **Each adapter can follow its vendor's advice.** For performance, the
  Anthropic adapter delivers a skill body the way Anthropic recommends
  (after the `tool_result`, section 5), and the OpenAI adapter the way that
  works there. Byte-identical delivery becomes an arm for the paper rather
  than the default. As with every default instruction, the switch is made
  through an experiment arm.
- **The vendors' hosted tools are available,** with domain lists, and
  Anthropic's fetch returns the page itself rather than a second model's
  summary, which matters when a review needs an exact title or quotation
  (harness-web-access.md, "What dagskill has to do", item 3).
- **No CLI failures:** the PDF strip, a ~200 MB bundled binary in
  soda-curation's production install, CLI updates we have to pin against.
- **A prompt written for the task,** not a coding agent's.
- **Three providers side by side,** and on checklists the cheapest models
  already match the best (exp-12).

### For keeping Claude Code (A, B+)

- **The one review comparison favours it** (dagskill's `openai-models`),
  though with the model, orientation and review length confounded.
- **Anthropic tunes it continuously** for long, tool-heavy sessions:
  context management, tool-result truncation, `WebFetch`'s summaries that
  keep pages out of the context. A review is that kind of session.
- **The model may be trained on its tool forms** (harness-web-access.md,
  decision 1).
- **It runs on Bedrock in the EU with its client-side tools,** `WebFetch`
  and MCP servers included, though without `WebSearch`. Our own loop could
  run there too, but would need a fetch tool of its own. See [EU
  processing](#eu-processing-constraints-for-unpublished-manuscripts).
- **dagskill's tool work is built on it:** the review dialogue tool (decided
  2026-11-08: "the Agent SDK, opened step by step, as in mmQC") and the
  knowledge-search and search-how experiments of 2026-12-10 to 12.
  Moving would mean running those again.
- **Continuity:** past `claude-sdk` runs stay comparable, and the backend is
  needed to reproduce them anyway.

### Against our own loop

- **Three fast-moving APIs to follow.** Anthropic alone changed thinking
  configuration, forced `tool_choice`, structured-output parameters and
  Files API namespaces during 2025 and 2026.
- **Context management for long reviews is real work** if the vendors'
  server-side features are not enough.
- **Retries, rate limits, caching and PDF handling** per vendor are ours.
- **Anthropic's hosted tools are not on Bedrock** and have no EU option on
  Anthropic's own API. With Claude in the EU, our loop needs client-side
  tools of its own for fetch, search and PubMed.

### Against keeping Claude Code

- **We cannot see or change** its system prompt, its tool descriptions or
  how it delivers a skill body.
- **Claude only,** unless run through Inspect's bridge.
- **Its failures are ours too:** partial dispatch (possibly), prose answers
  outside `StructuredOutput`, the PDF strip (certainly), no domain blocking
  for `WebSearch`.

### Other open-source frameworks (C)

They offer adapters for many vendors, someone else following API changes,
and tracing integrations (we already use Langfuse). But each brings its own
skill mechanism. From a search on 2026-12-13 (read through search summaries;
none was tried):

| Framework | How a skill reaches the model |
|---|---|
| Pydantic AI Harness, `Skills` | a deferred capability loaded with `load_capability`; the deferral cannot be configured |
| `pydantic-ai-skills` (community) | tools to list and load skills, read resources, run scripts |
| Google ADK, `SkillToolset` | `list_skills`, `load_skill`, `load_skill_resource`; every official example uses Gemini |
| LangChain Deep Agents | catalogue in the system prompt; the model reads `SKILL.md` with a file tool |
| Microsoft Agent Framework | a `load_skill` tool returns the body |
| Inspect AI, `skill()` | copies skill files into a sandbox directory |
| OpenAI's own (shell tool, Codex) | catalogue in user context; the model reads `SKILL.md` with a shell call (section 2) |

Agent Skills is an open standard for the file format, not for how a model
calls a skill. Each row would replace Claude Code's confound with the
framework's. If a framework is used at all, `Skill` is written by us as a
plain function tool. Among these, Pydantic AI is the one worth a look after
Inspect: native adapters per vendor, and a `ToolReturn.content` that sends
content "as a separate user message (rather than in the tool result)",
which may give Anthropic's recommended delivery (ordering with other tool
results undocumented; issue #2500).

## Gemini, if we add it

From Google's docs:

- the model writes `functionCall` parts and we answer with
  `functionResponse` parts in a turn with role `user`;
- **thought signatures:** on Gemini 3 every signature from the current turn
  must be sent back or the request fails with a 400. A message holding only
  a `functionResponse` does not start a new turn, so in our loop the whole
  session is one turn and every signature must be kept;
- **combining** `google_search` or `url_context` with our function tools is
  in Preview and only on Gemini 3, in `validated` mode (not `auto`).

Still to check: how strict Gemini's schema support is, whether a forced
answer schema and function calling work in one request, and Gemini's
data-retention terms.

## Leaning, to be tested

Not a decision.

1. **Decide by measurement, per kind of task.** Keep one package and one
   contract with several backends (B+). Each user's default backend is the
   one that measures best on its task, using the measures each already has.
2. **Run the missing arm first: Claude on our own loop.** An Anthropic
   Messages backend with our `Skill` (delivered as Anthropic recommends),
   `web_search` and `web_fetch` as server tools, PubMed through the MCP
   connector, and native structured output. It tests the instinct directly,
   on the same model.
3. **Spike Inspect AI as the place to run all arms**, before writing much
   of our own: if it preserves each vendor's state and lets us own `Skill`,
   it gives native adapters, vendor search, MCP, Claude Code beside our loop,
   and the two-by-two of harness and model. If not, write the adapters on
   the vendors' own SDKs behind our contract.
4. **No translation layer** on the measured path.
5. **Keep `claude-sdk`** for reproducing past runs, and as dagskill's backend
   if it wins on reviews.

## What would settle it

1. **Checklists:** `claude-sdk` against Claude on our own loop, Sonnet 5.5
   (production's model), exp-12's configuration and gold, at medium and low
   effort (where Claude Code's dispatch fails most). Dispatch first, then
   layer S, layers 1 and 2, cost and time. Two arms on our loop: the skill
   body inside the `tool_result`, and after it (skill-invocation.md
   section 7). Preregistered as an `exp-NN`.
2. **Reviews:** dagskill's `openai-models` design with the missing arm:
   Sonnet 5.5 on our loop, the same orientation as the Claude Code arm (one
   orientation for every arm), the same skill set and held-out 40, scored
   with dagskill's matching against referees and, if ready, the review
   judge. Report review length beside F1, since length moves recall.
3. **Fetch head to head:** the same list of publisher, preprint and database
   URLs through Claude Code's `WebFetch` and through the API's `web_fetch`.
   Count pages read, 403s and whether exact titles survive.
4. **The other half of the two-by-two,** if Inspect's bridge allows: GPT on
   Claude Code.
5. **Then side by side across vendors** (OpenAI, then Gemini) on whichever
   design won.

Outcomes:

- **Our loop is at least as good on both tasks:** our own harness
  everywhere, with three providers side by side for free.
- **Claude Code wins on reviews only:** B+, with Claude Code as dagskill's
  backend and our loop for checks.
- **Claude Code wins on checks:** find out why before anything else.

## Open questions

- Which of dagskill's measures decides between harnesses: lenient or strict
  F1, the judge, or Thomas's reading? And how is review length handled?
- Must confidential manuscripts be processed in the EU? If so, Anthropic's
  own API is out for them; Claude runs on Bedrock or Vertex with
  client-side tools, or OpenAI with EU residency with its hosted tools (see
  [EU processing](#eu-processing-constraints-for-unpublished-manuscripts)).
  And what may a search query or URL written from a confidential
  manuscript contain, wherever it is processed?
- Do cost and latency count as performance for soda-curation, and with what
  weight? On checklists, exp-12 puts Luna level with Sonnet at a thirtieth
  of the cost.
- Will production checklists need web access (for example the reference
  checklist)?
- May Anthropic's PubMed MCP server be used from OpenAI and Gemini, or do we
  write our own PubMed tool?
- Is Gemini needed for the paper, for production, or only for breadth?
- Data policy: the egress of server-side fetch for confidential
  submissions; Files API and Gemini retention terms (unchecked).

## Sources

- In this repo: [skill-invocation.md](../mmqc_harness/docs/skill-invocation.md);
  [exp-07](experiments/exp-07-models.md), [exp-11](experiments/exp-11-input-parity.md),
  [exp-12](experiments/exp-12-providers.md) (findings on branch
  `exp-12-providers`, commits `335413a89` and `3661a2c6e`);
  [harness-web-access.md](harness-web-access.md);
  [harness-pdf-file-id.md](harness-pdf-file-id.md).
- dagskill: `experiments/openai-models/` (`run.py`, `analysis.ipynb`,
  `agreement.py`, `astra-l1.ipynb`); `thinking/log.md`, entries of
  2026-11-08 (Agent SDK, Bedrock, own search tool) and 2026-12-07 (OpenAI
  models, reference set); `thinking/experiments/exploration-review-judge.md`;
  `thinking/checking-the-measure.md`.
- Anthropic server tools and MCP connector: the Claude API guide bundled with
  Claude Code 2.1.346 (`shared/tool-use-concepts.md`); [web fetch tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-fetch-tool).
- Claude Code's `WebFetch` internals (third-party analysis; Claude Code's
  source is not public): [Inside Claude Code's web tools](https://mikhail.io/2025/10/claude-code-web-tools/).
- OpenAI: [web search](https://developers.openai.com/api/docs/guides/tools-web-search);
  [MCP servers](https://developers.openai.com/api/docs/guides/tools-connectors-mcp);
  [web search (Microsoft Foundry)](https://learn.microsoft.com/azure/foundry/openai/how-to/web-search);
  [data residency](https://developers.openai.com/api/docs/guides/data-residency).
- EU processing: the Claude API guide bundled with Claude Code 2.1.346
  (`shared/platform-availability.md`, `shared/managed-agents-core.md` on
  `inference_geo`);
  [AWS, geographic cross-Region inference](https://docs.aws.amazon.com/bedrock/latest/userguide/geographic-cross-region-inference.html);
  [AWS blog, EU cross-region inference](https://aws.amazon.com/blogs/machine-learning/unlocking-ai-flexibility-in-europe-a-guide-to-cross-region-inference-for-eu-data-processing-and-model-access/);
  [AWS blog, single-Region Claude Code on Bedrock](https://aws.amazon.com/blogs/machine-learning/enforcing-data-residency-with-single-region-claude-code-on-amazon-bedrock);
  [AWS re:Post question on the EU profile](https://www.repost.aws/questions/QUvnvmamjuS1mRd1k8mhyhXQ/amazon-bedrock-does-the-eu-anthropic-claude-sonnet-5-inference-profile-send-prompts-to-anthropic);
  [Google Cloud blog, multi-region endpoints for Claude](https://cloud.google.com/blog/products/ai-machine-learning/multi-region-endpoints-for-claude-available-on-vertex-ai);
  [Vertex AI data residency](https://cloud.google.com/vertex-ai/generative-ai/docs/learn/data-residency);
  [Gemini Enterprise locations](https://docs.cloud.google.com/gemini/enterprise/docs/locations);
  [Anthropic, Claude on Google Cloud](https://platform.claude.com/docs/build-with-claude/claude-on-vertex-ai).
- Gemini: [combining built-in tools and function calling](https://ai.google.dev/gemini-api/docs/tool-combination);
  [thought signatures](https://ai.google.dev/gemini-api/docs/thought-signatures).
- Inspect AI: [standard tools (`web_search()`)](https://inspect.aisi.org.uk/tools-standard.html);
  [MCP](https://inspect.aisi.org.uk/tools-mcp.html);
  [ReAct agent](https://inspect.aisi.org.uk/react-agent.html);
  [agent bridge](https://inspect.aisi.org.uk/agent-bridge.html);
  [`inspect_ai.tool` reference (`skill()`)](https://inspect.aisi.org.uk/reference/inspect_ai.tool.html);
  [inspect_swe](https://meridianlabs-ai.github.io/inspect_swe),
  [its Claude Code agent](https://meridianlabs-ai.github.io/inspect_swe/claude_code.html),
  [changelog](https://meridianlabs-ai.github.io/inspect_swe/CHANGELOG.html).
- Agent Skills: [agentskills.io](https://agentskills.io);
  [Anthropic, donating Agent Skills to the Agentic AI Foundation](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation).
- Other frameworks: [Pydantic AI Harness, Skills](https://pydantic.dev/docs/ai/harness/skills/);
  [Pydantic AI, `ToolReturn`](https://pydantic.dev/docs/ai/tools-toolsets/tools-advanced/);
  [pydantic-ai #2500](https://github.com/pydantic/pydantic-ai/issues/2500);
  [pydantic-ai-skills](https://pypi.org/project/pydantic-ai-skills/);
  [Google ADK, skills](https://adk.dev/skills/);
  [LangChain Deep Agents, skills](https://docs.langchain.com/oss/python/deepagents/skills);
  [Microsoft Agent Framework, skills](https://learn.microsoft.com/agent-framework/agents/skills);
  [OpenAI Agents SDK, LiteLLM models](https://openai.github.io/openai-agents-python/models/litellm).
- Translation layers: LiteLLM [reasoning content](https://docs.litellm.ai/docs/reasoning_content),
  [Gemini 3 support](https://docs.litellm.ai/blog/gemini_3),
  [PR #17106](https://github.com/BerriAI/litellm/pull/17106); third-party
  reports of dropped signatures:
  [ADORSYS ai-helm #75](https://github.com/ADORSYS-GIS/ai-helm/issues/75),
  [OmniRoute #2504](https://github.com/diegosouzapw/OmniRoute/issues/2504).
