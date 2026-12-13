---
title: Our own harness, Claude Code, or an open-source one (design note)
date: 2026-12-13
tags: [harness, providers, openai, anthropic, gemini, skills, web, pubmed, oss, performance]
status: open
sources:
  - ../mmqc_harness/docs/skill-invocation.md
  - experiments/exp-07-models.md
  - experiments/exp-11-input-parity.md
  - experiments/exp-12-providers.md
  - harness-web-access.md
  - https://agentskills.io
  - https://ai.google.dev/gemini-api/docs/tool-combination
  - https://ai.google.dev/gemini-api/docs/thought-signatures
  - https://developers.openai.com/api/docs/guides/tools-web-search
  - https://developers.openai.com/api/docs/guides/tools-connectors-mcp
---

# Our own harness, Claude Code, or an open-source one: design note

**Status:** open. Started 2026-12-13 and revised the same day, after Thomas
set performance as the priority. Nothing is decided and no code has changed.
This note collects the arguments and the measurements that would settle
them.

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
  peer review), and soda-curation (some checklists in production).
- **All of the tools are in scope:** `Skill`, web search, web fetch and
  PubMed.

## Three users, two kinds of task

| User | Task | Tools | What performance means | Measured today |
|---|---|---|---|---|
| mmQC | sealed structured checks on one example | `Skill` | scores against gold (layer S, layers 1 and 2), dispatch, cost | yes: the exp series |
| soda-curation | the same checks, in production | `Skill`; perhaps web later (for example [ref-checklist](ref-checklist-design.md)) | the same scores, plus cost, latency and reliability | through mmQC ([exp-11](experiments/exp-11-input-parity.md): production's input scores as well as the benchmark's) |
| dagskill | open-ended peer review of a manuscript | `Skill`, web search, web fetch, PubMed | the quality of the review | **no evaluation yet**, as far as this note knows |

The two kinds of task ask different things of a harness:

- **A structured check** is short, has one tool and ends in a schema. What
  matters is that the model invokes every skill it should and answers
  within the schema.
- **A review** is long, uses many tools and reads a lot. What matters is
  how searches and fetched pages are handled and how the context is managed
  over many turns.

The best harness may not be the same for both.

## What we know about performance today

**On checklists, dispatch is performance.** Sessions that invoke every check
score near the ceiling; the losses come from sessions that skip checks.

- [exp-07](experiments/exp-07-models.md), Claude Code, all eleven checks:
  sessions that invoked all eleven were 174/185 on Opus 5.5, 168/185 on
  Sonnet 5.5 and 156/184 on Haiku 5.5. Haiku's layer S is 0.966 overall
  and 0.993 on complete sessions. Its "deficit is mostly dispatch, not
  judgement". The new failure in every model was invoking the first check,
  then answering the other ten without them.
- [exp-11](experiments/exp-11-input-parity.md), Sonnet 5.5 on Claude Code:
  the difference between its two arms "is dispatch, not images"; complete
  sessions are level.
- **On OpenAI, through our own loop, dispatch was 100%** (Thomas, from the
  provider comparison; [exp-12](experiments/exp-12-providers.md)'s findings
  are not written up yet).

So on checklists the one measured weakness is partial dispatch, and it
appears on Claude Code. Section 6 of skill-invocation.md lists what differs
between the two routes besides the model: the `Skill` description, which on
Claude Code says to call a skill "when the task at hand is one a listed skill
covers"; where the catalogue and `CLAUDE.md` sit; and how the body is
delivered. This does not prove the harness is at fault, because the model
differs too. But **nothing measured so far shows Claude Code's harness
helping on checklists**, and the gap it may cause costs score.

**On reviews, nothing is measured.** The case for Claude Code there rests on
what [harness-web-access.md](harness-web-access.md) (decision 1) assumed:
the model is trained on Claude Code's `WebSearch` and `WebFetch`, and those
tools are tuned. That is plausible but not tested for peer review.

## Where a harness's performance comes from

| Part | Claude Code (`claude-sdk`) | Our own loop |
|---|---|---|
| Tool design | Claude Code's `Skill`, `WebSearch` and `WebFetch`, with descriptions we cannot see | ours for `Skill`; the vendor's own hosted tools for search, fetch and MCP (next section) |
| System prompt | Claude Code's, written for coding, with our `CLAUDE.md` added as a user-side reminder | only ours, written for the task |
| How the answer is enforced | a `StructuredOutput` tool the SDK adds ([harness-web-access.md](harness-web-access.md), live check) | the API's own structured output (`output_config.format`, `text.format` strict, a Gemini response schema) |
| Context over long sessions | Claude Code's: `WebFetch` returns a small model's answer about a page, not the page; tool results are truncated; compaction | ours to build, or the vendor's server-side features (Anthropic's web tools filter results with code before they reach the context) |
| Robustness | the CLI's retries; but it silently strips inline PDFs over about 19 MB ([harness-pdf-file-id.md](harness-pdf-file-id.md)) | ours: retries, rate limits, server-side model fallback on Anthropic, PDFs by Files API |
| Changes over time | Anthropic tunes it with each CLI release; we pin to control drift (2.1.294 to 2.1.346 during this work) | only what we change |

## Web search, web fetch and PubMed on each route

Leaving Claude Code does not mean giving up the vendors' web tools. Each API
offers hosted tools of its own, which the vendor runs.

| | Claude Code | Anthropic Messages API | OpenAI Responses API | Gemini API |
|---|---|---|---|---|
| `Skill` | built in; not our description | our function tool | our function tool (today) | our function tool |
| Web search | `WebSearch`, run by Anthropic, $10 per 1,000 searches | `web_search_20260318`, server-side, with dynamic filtering | hosted `web_search` | `google_search`; combined with function tools only on Gemini 3, in Preview |
| Web fetch | `WebFetch`: fetched from our machine; a small second model answers a prompt about the page; the session sees only that answer | `web_fetch_20260318`: full page text fetched server-side; Claude can filter it with code before it reaches the context | no separate fetch tool; `web_search` reports `open_page` and `find_in_page` actions (docs disagree on whether outside Deep Research) | `url_context` (listed as combinable with function tools on Gemini 3) |
| PubMed | Anthropic's PubMed MCP server, through the CLI (checked live, 2026-11-30) | MCP connector (beta `mcp-client-2025-11-20`); Anthropic connects to the server | remote MCP tool (`type: "mcp"`, `server_url`); not tried with Anthropic's PubMed server, whose terms for other vendors are unknown | an MCP client in our loop, or a PubMed tool of our own over NCBI's E-utilities |
| Structured answer | `StructuredOutput` tool | `output_config.format` | `text.format`, strict | response schema |

What this shows:

- **Search** is a hosted, vendor-run tool on every route.
- **Fetch differs the most.** Claude Code fetches from our machine and
  summarizes with a second model. Anthropic's API fetches server-side,
  returns the page and lets Claude filter it with code. OpenAI has no
  separate fetch tool. Which works better for a reviewer reading
  publisher pages (the 2026-11-30 check hit a 403 at science.org) has to be
  measured; it may differ between our machine and the vendor's servers.
- **PubMed** is an MCP server. Anthropic's API and OpenAI's can both
  connect to remote MCP servers server-side. Whether Anthropic's hosted
  server may be used from other vendors needs checking. A small PubMed
  tool of our own on E-utilities would work everywhere.
- **None of these is replayable** on any route, Claude Code included
  (harness-web-access.md, Known limits).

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
| D | Inspect AI as the runner around any of the above | Inspect | — | — |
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
measured path.

## Arguments, by what they do to performance

### For our own loop (B, B+)

- **The measured weakness is ours to fix.** Partial dispatch on Claude may
  come from Claude Code's `Skill` description and delivery (sections 6 and
  7). We can change ours and measure the effect; we cannot change Claude
  Code's.
- **Each adapter can follow its vendor's advice.** For performance, the
  Anthropic adapter delivers a skill body the way Anthropic recommends
  (after the `tool_result`, section 5), and the OpenAI adapter the way that
  works there. Byte-identical delivery becomes an arm for the paper rather
  than the default. As with every default instruction, the switch is made
  through an experiment arm.
- **The vendors' hosted tools are available,** as the table above shows.
  Anthropic's server-side fetch returns the page itself, not a second
  model's summary, which matters when a review needs an exact title or
  quotation (harness-web-access.md, "What dagskill has to do", item 3).
- **Native structured output** instead of an extra tool call.
- **No CLI failures:** the PDF strip, a ~200 MB bundled binary in
  soda-curation's production install, CLI updates we have to pin against.
- **A prompt written for the task,** not a coding agent's.
- **Three providers, side by side,** once the adapters exist.

### For keeping Claude Code (A, B+)

- **Anthropic tunes it continuously** for long, tool-heavy sessions:
  context management, tool-result truncation, `WebFetch`'s summaries that
  keep pages out of the context. A review is that kind of session.
- **The model may be trained on its tool forms** (harness-web-access.md,
  decision 1). For `Skill` on checklists, the evidence so far does not show
  that helping. For web tools on reviews, it is untested.
- **No loop to maintain on the Claude side,** and new Claude Code features
  arrive without our work.
- **Continuity:** past `claude-sdk` runs stay comparable, and the backend is
  needed to reproduce them anyway.

### Against our own loop

- **Three fast-moving APIs to follow.** Anthropic alone changed thinking
  configuration, forced `tool_choice`, structured-output parameters and
  Files API namespaces during 2025 and 2026.
- **Context management for long reviews is real work** if the vendors'
  server-side features are not enough.
- **Retries, rate limits, caching and PDF handling** per vendor are ours.

### Against keeping Claude Code

- **We cannot see or change** its system prompt, its tool descriptions or
  how it delivers a skill body.
- **Claude only:** no side-by-side comparison on the same harness.
- **Its failures are ours too:** partial dispatch (possibly), the PDF strip
  (certainly).

### Open-source frameworks (C, D)

They offer adapters for many vendors, someone else following API changes,
and tracing integrations (we already use Langfuse). Inspect AI is built for
evaluations and was already suggested as an outer runner
([evaluation-json-vs-open-source.md](evaluation-json-vs-open-source.md)).

But they do not help where performance is decided here. Each brings its own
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
framework's. For web tools, a framework passes the vendor's hosted tools
through or offers its own, so it adds nothing there either.

If a framework is used at all, it is for the loop and the adapters, with
`Skill` written by us as a plain function tool. Pydantic AI is the one worth
a spike: it has native adapters per vendor, and its `ToolReturn.content`
sends content "as a separate user message (rather than in the tool result)",
which may give Anthropic's recommended delivery. Its ordering with other
tool results is not documented (issue #2500 reports a wrong order in one
case).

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
   one that measures best on its task.
2. **Build the Anthropic Messages backend first:** our `Skill`, delivered as
   Anthropic recommends; `web_search` and `web_fetch` as server tools;
   PubMed through the MCP connector; native structured output. It tests the
   instinct directly, on the same model.
3. **Then OpenAI's hosted web tools and MCP** in the existing loop. Gemini
   after that.
4. **No translation layer** on the measured path. **A framework** only if
   the adapters prove costly, Pydantic AI first.
5. **Keep `claude-sdk`** for reproducing past runs, and as the review
   backend if it wins there.

## What would settle it

1. **Checklists:** `claude-sdk` against the Anthropic backend on Sonnet 5.5
   (production's model), exp-07's configuration and gold, dispatch first,
   then layer S, layers 1 and 2, cost and time. Two Anthropic-backend arms:
   the body inside the `tool_result`, and after it. This is also the
   experiment in skill-invocation.md section 7. It would be preregistered as
   an `exp-NN`.
2. **Reviews:** first an evaluation for dagskill. Without one, any claim
   about review performance remains an instinct. Options: blind pairwise
   preference by an editor, an LLM judge checked against editors on a few
   manuscripts, or checkable sub-tasks (did it find the key related papers,
   were its citations real). Then `claude-sdk` against the Anthropic backend
   with web tools, on the same manuscripts, counting searches, fetches,
   failed fetches and cost.
3. **Fetch head to head:** the same list of publisher, preprint and database
   URLs through Claude Code's `WebFetch` and through the API's `web_fetch`.
   Count pages read, 403s and whether exact titles survive.
4. **Then side by side across vendors** (OpenAI, then Gemini) on whichever
   backend design won.

Outcomes:

- **Our backend is at least as good on both tasks:** our own harness
  everywhere, with three providers side by side for free.
- **Claude Code wins on reviews only:** B+, with Claude Code as dagskill's
  backend and our loop for checks.
- **Claude Code wins on checks:** find out why before anything else; it
  would contradict the dispatch evidence.

## Open questions

- **How do we measure a review's quality?** Who judges, on which
  manuscripts? This blocks every performance claim for dagskill.
- Do cost and latency count as performance for soda-curation, and with what
  weight against accuracy?
- Will production checklists need web access (for example the reference
  checklist)? If so, soda-curation needs the web tools as well.
- May Anthropic's PubMed MCP server be used from OpenAI and Gemini, or do we
  write our own PubMed tool?
- Is Gemini needed for the paper, for production, or only for breadth?
- Data policy: the egress of server-side fetch for confidential
  submissions; Files API and Gemini retention terms (unchecked).

## Sources

- In this repo: [skill-invocation.md](../mmqc_harness/docs/skill-invocation.md);
  [exp-07](experiments/exp-07-models.md), [exp-11](experiments/exp-11-input-parity.md),
  [exp-12](experiments/exp-12-providers.md);
  [harness-web-access.md](harness-web-access.md);
  [harness-pdf-file-id.md](harness-pdf-file-id.md).
- Anthropic server tools and MCP connector: the Claude API guide bundled with
  Claude Code 2.1.346 (`shared/tool-use-concepts.md`, "Server-Side Tools: Web
  Search and Web Fetch" and "MCP Connector (Beta)"); [web fetch tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-fetch-tool).
- Claude Code's `WebFetch` internals (third-party analysis; Claude Code's
  source is not public): [Inside Claude Code's web tools](https://mikhail.io/2025/10/claude-code-web-tools/).
- OpenAI: [web search](https://developers.openai.com/api/docs/guides/tools-web-search);
  [MCP servers](https://developers.openai.com/api/docs/guides/tools-connectors-mcp);
  Azure's page describing `open_page` and `find_in_page` as Deep Research only:
  [web search (Microsoft Foundry)](https://learn.microsoft.com/azure/foundry/openai/how-to/web-search).
- Gemini: [combining built-in tools and function calling](https://ai.google.dev/gemini-api/docs/tool-combination);
  [thought signatures](https://ai.google.dev/gemini-api/docs/thought-signatures).
- Agent Skills: [agentskills.io](https://agentskills.io);
  [Anthropic, donating Agent Skills to the Agentic AI Foundation](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation).
- Frameworks: [Pydantic AI Harness, Skills](https://pydantic.dev/docs/ai/harness/skills/);
  [Pydantic AI, `ToolReturn`](https://pydantic.dev/docs/ai/tools-toolsets/tools-advanced/);
  [pydantic-ai #2500](https://github.com/pydantic/pydantic-ai/issues/2500);
  [pydantic-ai-skills](https://pypi.org/project/pydantic-ai-skills/);
  [Google ADK, skills](https://adk.dev/skills/);
  [LangChain Deep Agents, skills](https://docs.langchain.com/oss/python/deepagents/skills);
  [Microsoft Agent Framework, skills](https://learn.microsoft.com/agent-framework/agents/skills);
  [Inspect AI, `inspect_ai.tool`](https://inspect.aisi.org.uk/reference/inspect_ai.tool.html);
  [OpenAI Agents SDK, LiteLLM models](https://openai.github.io/openai-agents-python/models/litellm).
- Translation layers: LiteLLM [reasoning content](https://docs.litellm.ai/docs/reasoning_content),
  [Gemini 3 support](https://docs.litellm.ai/blog/gemini_3),
  [PR #17106](https://github.com/BerriAI/litellm/pull/17106); third-party
  reports of dropped signatures:
  [ADORSYS ai-helm #75](https://github.com/ADORSYS-GIS/ai-helm/issues/75),
  [OmniRoute #2504](https://github.com/diegosouzapw/OmniRoute/issues/2504).
