---
title: Which agent harness: each vendor's agent SDK behind one host (design note)
date: 2026-12-13
tags: [harness, providers, openai, anthropic, gemini, agents-sdk, adk, skills, web, pubmed, mcp, eu, data-residency, performance]
status: open
sources:
  - ../mmqc_harness/docs/skill-invocation.md
  - experiments/exp-07-models.md
  - experiments/exp-11-input-parity.md
  - experiments/exp-12-providers.md (findings on branch exp-12-providers)
  - harness-web-access.md
  - dagskill: experiments/openai-models/, thinking/log.md (2026-11-08, 2026-12-07)
  - https://code.claude.com/docs/en/agent-sdk/overview
  - https://openai.github.io/openai-agents-python/
  - https://adk.dev/
---

# Which agent harness: each vendor's agent SDK behind one host

**Status:** open; direction agreed; next is infrastructure and
pre-explorations, not measurements. Started 2026-12-13 as "our own harness,
Claude Code, or an open-source one" and revised the same day as the
discussion moved (log entries of 2026-12-13). Nothing in the code has
changed.

**Wiki:** catalog [`index.md`](index.md). Background:
[skill-invocation.md](../mmqc_harness/docs/skill-invocation.md) (how `Skill`
works on our OpenAI loop and on Claude Code; section numbers below refer to
it) and [harness-web-access.md](harness-web-access.md) (on branch
`harness-web-access`: `web=`, Claude Code's web tools, PubMed).

## Direction (Thomas, 2026-12-13)

1. **Performance comes first.** The interaction between a model and its
   harness matters for performance. Separating the harness's contribution
   from the model's is of marginal interest. Each model gets the harness its
   vendor built for it.
2. **Each vendor's general agent SDK, not its coding CLI:**
   - **Anthropic:** the Claude Agent SDK (Claude Code's harness), as today;
     on Amazon Bedrock in the EU when ready.
   - **OpenAI:** the OpenAI Agents SDK, as a plain `Agent` with our `Skill`
     tool (our current mechanism inside the SDK); GPT on OpenAI's EU data
     residency. Its sandbox "harness mode" is an exploration, not the
     default (below).
   - **Google:** the Agent Development Kit (ADK); Gemini on Vertex AI in the
     EU when ready. Antigravity CLI stays a candidate for later (below).
3. **What stays fixed is the runtime confinement,** not the loop.
4. **Our own MCP servers** for PubMed (NCBI E-utilities with an API key, the
   tools we need, and a local skill that helps with searches) and for web
   search and fetch wherever the vendor's own search cannot be used.
5. **mmqc-harness becomes a host:** it builds the runtime, runs the MCP
   servers, and hosts the three vendor SDKs; it still validates the answer
   and keeps the trace and the audit.
6. **Infrastructure first, with pre-explorations; no measurements yet.**
   Structured output and MCP support were checked from the docs (below);
   the next step is a robust host with small explorations of each SDK
   ([Plan](#plan-infrastructure-and-pre-explorations)). None of the
   comparisons so far, dagskill's included, is robust enough to orient
   infrastructure decisions.
7. **Confidential manuscripts are processed in the EU.** Limits on what a
   search query may contain (for example no personally identifiable
   information) will be specified later.
8. **Production checklists need web access,** at least PubMed.

The rest of this note records why, what each SDK offers, what mmqc-harness
becomes, the EU constraints, and the alternatives set aside.

## Three users, two kinds of task

| User | Task | Tools | What performance means | How it is measured |
|---|---|---|---|---|
| mmQC | sealed structured checks on one example | `Skill` | scores against gold (layer S, layers 1 and 2), dispatch, cost | the exp series |
| soda-curation | the same checks, in production | `Skill`; PubMed at least (Thomas, 2026-12-13); perhaps web search and fetch (for example [ref-checklist](ref-checklist-design.md)) | the same scores, plus cost, latency and reliability | through mmQC ([exp-11](experiments/exp-11-input-parity.md): production's input scores as well as the benchmark's) |
| dagskill (already built on `mmqc-harness`) | open-ended peer review of a preprint | `Skill`, web search, web fetch, PubMed | the quality of the review | the review's major points matched against the referees' (recall, precision, F1, lenient and strict; leave one referee out), a review judge reading the paper (an exploration), and Thomas's pair verification of the measure |

A structured check is short, has one tool and ends in a schema; what
matters is that the model invokes every skill it should. A review is long,
uses many tools and reads a whole paper; what matters is how searches,
fetched pages and the context are handled over many turns.

## What the comparisons so far show

Two comparisons have been run. In both, the provider and the harness changed
together: Claude on Claude Code, GPT on our own loop
([`openai_session.py`](../mmqc_harness/src/mmqc_harness/openai_session.py)).
Thomas's caveat applies to both: information, not ground truth.

### Checklists: exp-12

[exp-12](experiments/exp-12-providers.md), findings on branch
`exp-12-providers` (interim, three replicates, 2026-12-08): six models, all
eleven checks, 37 figures.

- **Dispatch of all eleven checks:** the OpenAI models 111/111 in all nine
  of their arms (three models at low, medium and high effort). Claude at
  low, medium and high effort: Opus 1, 105 and 109 of 111; Sonnet 58, 101
  and 110; Haiku 76, 84 and 91. Opus at low effort invoked no check in 110
  of 111 sessions.
- **Scores:** no best model. At medium effort the preregistered rule gives
  a top set of {GPT-6 Luna, Opus 5.5, Sonnet 5.5}, undecided between them.
  Over all 18 arms, the best configurations are equivalent within ±0.02 on
  layer S and layer 1.
- **Cost per figure at medium effort:** Luna $0.005, Terra $0.060, Sol
  $0.156; Haiku $0.016, Sonnet $0.154, Opus $0.338 (Claude's from the CLI's
  estimates, OpenAI's from API usage at list price).

On Claude Code alone, [exp-07](experiments/exp-07-models.md) and
[exp-11](experiments/exp-11-input-parity.md) found that complete sessions
score near the ceiling and the losses come from skipped checks.

**Reading.** Perfect dispatch on OpenAI does not give a higher score than
Claude's best arms; when Claude dispatches, its judgement makes up the
difference. On this task the cheapest OpenAI model, on our own one-tool
loop, is as good as the best Claude arms at a thirtieth of Sonnet's cost.
**So on checklists our bespoke loop did not hurt GPT,** which is the one
data point against the premise that a vendor harness is needed.

### Reviews: dagskill's `openai-models`

dagskill, `experiments/openai-models/`, 2026-12-07, exploratory: Sonnet 5.5
on Claude Code against `gpt-6.2-astra` and `gpt-6.2-sol` on our OpenAI loop;
skill set 0, the 40 held-out preprints, effort high.

- **Matched against referees:** Astra − Sonnet, F1 lenient −0.107 (worse),
  strict −0.025 (inconclusive); Sol − Sonnet, lenient −0.064 (worse),
  strict −0.013 (equivalent). Recall worse for both; strict precision about
  0.04 to 0.05 higher. Leave one referee out, F1 lenient: referees 0.33,
  Sonnet 0.60, Astra 0.51, Sol 0.53.
- **Length:** about 1,200 words and 7 major points on OpenAI, against 3,900
  and 11 on Sonnet. All 14 skills dispatched in 79 of 80 OpenAI sessions.
- **Cost per session:** Astra about $1.20, Sol $0.32, Sonnet $0.57.
- **Also different:** the orientation (Sonnet v4 with PubMed available,
  unused; OpenAI `v6-no-tools`), and skills and review format developed on
  Claude. Length moves recall by itself.

**Reading.** On reviews the evidence leans towards Claude on Claude Code,
mostly through recall, without telling model, harness and length apart. It
is consistent with the premise that GPT may do better in a harness built
for it, which a later comparison can test once the infrastructure is in
place.

## Why each vendor's agent SDK

- **Models and harnesses are tuned together.** OpenAI says GPT-5-Codex was
  "purpose-built" for the Codex harness; Cursor reports that each model
  "requires specific instructions and tweaks to our agent harness". OpenAI
  calls the Agents SDK's 2026 harness "model-native", "built correctly for
  OpenAI models", "aligning execution with the way those models perform
  best".
- **But not the coding CLIs.** Claude Code, Codex and Antigravity CLI are
  tuned for agentic coding, and OpenAI advised using GPT-5-Codex only for
  coding. Our tasks are review and quality control. Each vendor's general
  agent SDK is the better match. For Claude the two are the same harness.
- **Caveat from exp-12:** on a sealed one-tool checklist, GPT on our own
  loop dispatched every check and scored level with Claude. The Agents SDK
  host keeps that mechanism (our `Skill` tool); the loop itself is retired
  once the Agents SDK host works (Thomas, 2026-12-13), and a tag keeps it
  for reproducing earlier runs.

## The three SDKs

From the official docs, read on 2026-12-13 (nothing tried yet, except the
Claude Agent SDK, which the harness already runs).

| | Claude Agent SDK | OpenAI Agents SDK | Google ADK |
|---|---|---|---|
| What it is | Claude Code's harness as a library (it runs the CLI binary) | OpenAI's open-source agent framework; since 2026-04-15 a "model-native harness" mode with sandbox agents | Google's open-source agent framework, "can work with almost any generative AI model" |
| Languages | Python, TypeScript | Python (harness mode first), TypeScript | Python, TypeScript, Go, Java, Kotlin |
| Tuned to the vendor's models | it is the vendor's harness | stated for harness mode, the optional sandbox layer | not stated |
| How a skill reaches the model | the `Skill` tool; the body follows "Launching skill" as a text block | our choice: our `Skill` function tool on a plain `Agent` (default); or, in harness mode, the sandbox `skills` capability (skills mounted under `.agents`, listed in the instructions; the model calls `load_skill`, then reads `SKILL.md`) | `SkillToolset`: a default system instruction and a "Load Skill" tool that returns the instructions, plus tools for a skill's files (Python v1.25.0+) |
| Structured output | `output_format` (JSON Schema, draft-07); enforced by a `StructuredOutput` tool the SDK adds, retried on mismatch | `output_type` on the agent, strict JSON schema by default; tools run first, the typed answer is the final output | `output_schema` on the agent; in Python "the tools stay available ... and the schema applies only to the final response" |
| MCP | stdio, HTTP, SSE, in-process SDK servers | stdio, Streamable HTTP, SSE (deprecated), hosted MCP; `tool_filter` | `McpToolset`: stdio, SSE, Streamable HTTP; `tool_filter` |
| EU platform | Amazon Bedrock (or Vertex AI) | OpenAI EU data residency, through a custom client `base_url` or `OPENAI_BASE_URL` | Vertex AI: `GOOGLE_GENAI_USE_ENTERPRISE=TRUE` (formerly `..._VERTEXAI`), `GOOGLE_CLOUD_LOCATION` |
| Vendor search | `WebSearch` (not on Bedrock) | hosted web search, listed as processed in the EU | `google_search`: Gemini only, grounding processed globally |
| Data to watch | the CLI's settings (already isolated per session) | tracing to OpenAI on by default; must be disabled | not checked |

### Claude Agent SDK

- **Structured output:** the SDK adds a `StructuredOutput` tool; a mismatch
  returns `is_error` and the agent calls it again; failure subtype
  `error_max_structured_output_retries`. Schemas are validated as JSON
  Schema draft-07; `format` is not enforced. The docs say to treat a missing
  `structured_output` as failure even when the subtype is `success`. exp-07
  and exp-12 lost Haiku sessions that answered in prose instead.
- **MCP:** stdio, HTTP, SSE and in-process servers; tools named
  `mcp__<server>__<tool>`; `allowedTools` approves, it does not filter;
  tool search is on by default. The PubMed server was checked live
  (harness-web-access.md).
- **Bedrock:** documented for the Claude Code CLI (`CLAUDE_CODE_USE_BEDROCK`);
  the SDK runs that binary, and dagskill reported it working, skills
  included (2026-11-08). Documented limit: "The WebSearch tool is not
  available on Amazon Bedrock." Structured output and MCP run on our side
  and should not depend on the platform; not yet checked on Bedrock.

### OpenAI Agents SDK

- **Structured output:** `output_type` takes a Python type (anything a
  Pydantic `TypeAdapter` can wrap); `AgentOutputSchema(...,
  strict_json_schema=True)` is the default. The default tool behaviour runs
  tools and lets the model produce the final, typed answer. Our contracts
  are JSON Schema documents, not Python types: passing one directly is not
  documented, so a conversion or a custom output schema class is needed
  (to check).
- **MCP:** `MCPServerStdio`, `MCPServerStreamableHttp`, `MCPServerSse`
  (deprecated by the MCP project) and `HostedMCPTool` (run by the Responses
  API); static or dynamic `tool_filter`; per-tool approval.
- **Two levels.** The core is a plain `Agent` with function tools, the
  SDK's quickstart usage. Our `Skill(name)` becomes one of its function
  tools and returns the skill's body as the tool output, as in our own loop
  today; the SDK runs the loop, enforces `output_type`, connects the MCP
  servers and carries OpenAI's reasoning state between turns. Both the SDK
  and our loop drive the Responses API. **This is the default for the
  OpenAI host (Thomas, 2026-12-13).** Reasons: our mechanism dispatched all
  eleven checks in every OpenAI session of exp-12; it follows OpenAI's
  Model Spec (the system instructions delegate authority to what `Skill`
  returns, skill-invocation.md §5); and with no sandbox, confinement stays
  as it is today: one tool, no shell, nothing sent to a third-party
  workspace.
- **Harness mode (`SandboxAgent`),** an optional layer added on 2026-04-15,
  is where OpenAI's tuning claim applies. It is an exploration: run once,
  locally, to see what the model does with skills as files and whether the
  sandbox can be made read-only and offline; adopted later only if a
  comparison gives a reason (most likely for long reviews, where reading
  files and managing context over many turns matter). What it offers:
  shell, `apply_patch` and Codex-like
  filesystem tools in a sandbox: our own, local (`UnixLocalSandboxClient`)
  or hosted (Blaxel, Cloudflare, Daytona, E2B, Modal, Runloop, Vercel).
  Skills are a sandbox capability. Not stated: whether `output_type` and
  MCP work in this mode (the docs say `SandboxAgent` "builds on the same
  ideas" as `Agent`), and whether the sandbox can be read-only with no
  network.
- **Regional endpoint:** `set_default_openai_client(AsyncOpenAI(base_url=...))`
  or `OPENAI_BASE_URL`; `eu.api.openai.com` itself is not mentioned.
- **Tracing** goes to OpenAI by default and is "unavailable" under zero data
  retention: disable it (`OPENAI_AGENTS_DISABLE_TRACING=1`,
  `set_tracing_disabled(True)` or `RunConfig.tracing_disabled`).

### Google ADK

- **Structured output with tools:** supported in Python, the schema applying
  to the final response. The docs contradict themselves in places (a
  TypeScript comment "Cannot use tools effectively here", a Python example
  comment "using output_schema prevents tool use"), and for non-Gemini
  models ADK adds a `set_model_response` tool that "may not work reliably".
  To check first.
- **MCP:** `McpToolset` with stdio, SSE or Streamable HTTP connection
  parameters; `tool_filter` with a list of names.
- **Vertex AI:** `GOOGLE_GENAI_USE_ENTERPRISE=TRUE`, `GOOGLE_CLOUD_PROJECT`,
  `GOOGLE_CLOUD_LOCATION`. Region pinning beyond that is not documented on
  the pages read.
- **Skills:** `SkillToolset(skills=[...])`; a subdirectory with a
  `SKILL.md` is a skill; directory and frontmatter names must match;
  experimental in TypeScript and Kotlin.
- **Built-in `google_search`:** Gemini only; once limited to one tool per
  agent (a bypass flag since v1.16). Its grounding is processed globally,
  so for EU runs our web server replaces it.
- **Gemini 4 Neon** (released 2026-11-18, mid-tier, agentic coding and
  reasoning; $4 / $20 per million tokens) is in the Gemini API and Gemini
  for business. Not found: whether it is on Vertex AI in EU regions. AI
  Studio has no data residency.

### Antigravity CLI, a later candidate

Google replaced Gemini CLI with Antigravity CLI (announced 2026-05-19;
Gemini CLI stopped serving consumer requests on 2026-06-18 and remains
available with paid API keys). Google evaluates Neon there ("lowest
fabrication rate in internal Antigravity testing") and pairs Neon with
Hydrogen subagents (the Orchestrator), the strongest sign of model and
harness tuned together. Against it, for now: it is a coding harness; its
headless mode hangs without a terminal (issue #318); it needs credentials
cached from an interactive login or a Gemini API key; no documentation was
found for a schema-bound answer, MCP or Vertex AI in the CLI. Revisit when
the Google host is built: Neon on ADK against Neon on Antigravity, on
dagskill's review comparison.

## What mmqc-harness becomes

**A host for the vendors' agent SDKs.** Keep the name `mmqc-harness`
(dagskill depends on it; the soda-curation brief uses it) and fix the
vocabulary: the Claude Agent SDK, the OpenAI Agents SDK and ADK are *agent
harnesses*; mmqc-harness *hosts* them in a sealed runtime. "Meta-harness"
would be accurate, but a rename costs more than it clarifies.

Its parts:

1. **Runtime manager.** Builds the per-session runtime in each vendor's
   layout: skills in `.claude/skills` (Claude), the sandbox's `.agents`
   (OpenAI), a skills directory for `SkillToolset` (ADK); the orientation as
   `CLAUDE.md`, the agent's instructions, or the ADK agent's instruction.
   Deletes it after the session, as today.
2. **Confinement, defined as capabilities** that each host enforces its own
   way (next section).
3. **MCP server manager.** Starts the PubMed and web servers for a session
   when the caller grants them (`web=`), with the session's limits (date
   limits, domain lists), and records their calls.
4. **Hosts.** One per SDK: send the opening message and content, run the
   session, collect each tool call and the final answer, and report usage
   and cost.
5. **What stays shared:** validation of the answer against the contract, the
   skill trace, the audit, the content builders (figures and PDFs), and the
   run's provenance.
6. **Platform configuration:** Anthropic's API or Bedrock for Claude;
   OpenAI's standard or EU endpoint; AI Studio or Vertex AI for Gemini.

Providers: `claude-sdk`, `openai-sdk`, `google-sdk` (Thomas, 2026-12-13).
Our current OpenAI loop (`openai`) is not carried forward: frozen, then
removed once `openai-sdk` works, with a tag for reproducing earlier runs.

### Confinement as capabilities

Today confinement means removing tools from Claude Code until only `Skill`
remains. That does not carry over to every SDK: ADK loads skills through
its own tool, and OpenAI's harness mode, if ever adopted, reads them through
file tools in a sandbox. So the invariant is stated as capabilities:

- **reads** only within the runtime (the skill closure and the inputs);
- **no writes** outside a scratch directory, if any;
- **network** only through the granted MCP servers or the vendor's own
  search, when granted;
- **the skill closure and the orientation,** nothing else;
- **a schema-bound answer,** validated by us;
- **every tool call audited.**

| Capability | Claude Agent SDK | OpenAI Agents SDK | ADK |
|---|---|---|---|
| Tools | allowlist (`tools`, `allowed_tools`, `disallowed_tools`), `dontAsk` | the agent's tool list: `Skill`, plus granted servers (harness mode: the sandbox's tools) | the agent's tool list |
| Files | no file tools | no file tools (harness mode: read-only sandbox, to check) | no file tools beyond `SkillToolset`'s |
| Network | none unless `web=` | MCP and hosted search when granted (harness mode: sandbox network, to check) | MCP when granted |
| Settings | isolated `CLAUDE_CONFIG_DIR`, project settings only | tracing disabled | to check |

### The trace in each SDK

Dispatch stays a count of tool calls, but each SDK has its own call:

- Claude: a `Skill` tool call;
- OpenAI: a `Skill` function call, as in our loop today (harness mode: a
  `load_skill` call, then reads of `SKILL.md`);
- ADK: a "Load Skill" call.

What dispatch means therefore differs per vendor. Since separating harness
from model is not the aim, this is accepted; the paper reports dispatch per
system.

## Tools: PubMed and the web

| | Claude Agent SDK | OpenAI Agents SDK | ADK |
|---|---|---|---|
| PubMed | our MCP server | our MCP server | our MCP server |
| Web search | `WebSearch` on Anthropic's API; **our server** on Bedrock | hosted web search (EU-processed); our server where leakage control matters | **our server** (Google's grounding is global) |
| Web fetch | `WebFetch` (runs on our side, works on Bedrock) | to decide: no fetch tool beyond what web search does; our server | `url_context` (EU unknown) or **our server** |

**Our PubMed MCP server**, on NCBI's E-utilities with an API key (10
requests a second instead of 3):

- tools as needed: search, summaries, abstracts, related articles, ID
  conversion, citation matching, PMC open-access full text;
- date limits per session, which dagskill needs to control leakage;
- a record of what each call returned, which no hosted tool gives, so runs
  can be replayed;
- runs where we choose, the same on every host;
- a local skill on how to search, which fits dagskill's search-how work.

It replaces Anthropic's PubMed server, used in dagskill's knowledge-search
arms: compare the two once before switching.

**Our web server**, search and fetch:

- serves Claude on Bedrock and Gemini, and OpenAI where leakage control
  matters (a choice between the tuned native tool and the control);
- date limits and domain lists for every host; Claude Code's `WebSearch`
  cannot block domains, which is why dagskill's review dialogue tool already
  uses a search function of its own (2026-11-08);
- the search provider: **Google** (Thomas, 2026-12-13), which needs a
  product. The Custom Search JSON API is closed to new customers and shuts
  down on 2027-01-01. Google's named replacement, Vertex AI Search (being
  renamed Agent Search), covers up to 50 domains, not the whole web; for
  whole-web search Google asks customers to contact it. Grounding with
  Google Search answers through Gemini rather than returning results, and
  is processed globally. To explore: what Google offers for whole-web
  search through our server, its terms, and where it processes queries;
  a non-Google search API as fallback.
- queries carry manuscript content: the rules on what they may contain
  come later (Direction, point 7).

## EU processing: constraints for unpublished manuscripts

Read through search and page fetches on 2026-12-13; none of it was checked
with the vendors.

### Client-side and hosted tools

What matters is where a tool runs:

- **A client-side tool** runs on our machine: Claude Code's `WebFetch` (our
  machine fetches the page; the small model that summarizes it is called on
  the session's platform), an MCP server we run, any tool of our own. It
  works whatever platform serves the model.
- **A hosted tool** runs on the vendor's infrastructure: Claude Code's
  `WebSearch`, Anthropic's `web_search`, `web_fetch` and MCP connector,
  OpenAI's hosted tools, Gemini's grounding. It exists only where the
  platform offers it.

### What each platform offers

**Anthropic**

- **Anthropic's own API:** `inference_geo` takes `"global"` (the default) or
  `"us"`; no EU option. dagskill's sessions run this way today
  (`ANTHROPIC_API_KEY`).
- **Amazon Bedrock:** the EU cross-region inference profile keeps processing
  within EU regions, with data stored in the source region; single-region
  options for some models. None of Anthropic's hosted tools (web search,
  web fetch, MCP connector, Files API). Unanswered on AWS's forum: whether
  the EU profile sends any prompt to Anthropic.
- **Vertex AI:** an EU multi-region endpoint (Belgium and the Netherlands)
  and regional endpoints, 10% premium. Basic web search only
  (`web_search_20250305`); no web fetch, MCP connector or Files API. Not
  found: whether that search stays in the EU.
- **Claude Platform on AWS:** the hosted tools, but only `"global"` and
  `"us"` for `inference_geo`; EU processing not documented.

**OpenAI**

- **EU data residency** (EEA and Switzerland) through `eu.api.openai.com`,
  per project, chosen at creation, 10% surcharge on recent models. Europe
  has regional processing; the table lists `/v1/responses` with web search,
  file search, Code Interpreter and the remote MCP tool under it; the
  gpt-6.x models are eligible.
- Caveats: "Data residency does not apply to system data"; an MCP server's
  own residency policy applies to what is sent to it; eligibility may need
  approval (not checked).
- **Through Microsoft Foundry** web search runs on Web IQ, and "Data might
  be sent outside the Azure compliance boundary."

**Google**

- **Vertex AI** runs Gemini in EU regions.
- **Grounding with Google Search is global:** Google's Gemini Enterprise
  docs list it only in the global region, say ML processing for web
  grounding "is conducted globally", and say it temporarily logs some
  customer data.
- **The Gemini Developer API (AI Studio)** offers no residency.

### Summary for the chosen SDKs

| Route, model in the EU | Model call in the EU | Search | Fetch | PubMed |
|---|---|---|---|---|
| Claude Agent SDK on Bedrock EU | yes | our server | `WebFetch` (client-side) or our server | our server |
| OpenAI Agents SDK, EU residency | yes | hosted, listed as processed in the EU | our server, or via search | our server |
| ADK on Vertex EU | yes (Neon on Vertex EU unconfirmed) | our server | our server | our server |
| (Anthropic's own API, for comparison) | no (`"global"` or `"us"`) | hosted | hosted | MCP connector |

1. **Checks without web access** keep the model call in the EU on all three
   chosen routes.
2. **Reviews with web access** rely on our own servers everywhere except
   OpenAI's hosted search.
3. **Residency covers where the vendor processes data, not what the model
   sends out.** A search query or URL is text the model writes from the
   manuscript, and it reaches a search engine or a website on every route.
   That egress needs its own policy for confidential manuscripts
   (harness-web-access.md, Known limits): Thomas, 2026-12-13, rules such
   as no personally identifiable information, to be specified later.

To check before any compliance decision: whether Bedrock's EU profile sends
prompts to Anthropic; whether Neon is on Vertex AI in EU regions; what
OpenAI's EU projects require; the search provider's terms.

## Plan: infrastructure and pre-explorations

Schedule for phase 1 (`Skill`, our PubMed server and structured output on
the three SDKs): [plans/2026-12-13-pan-provider-harness.md](plans/2026-12-13-pan-provider-harness.md).

No measurements at this stage. The aim is a robust host, and small
explorations that show how each SDK behaves before code depends on it.
Each exploration: one figure or one public preprint, our contract, a look
at the trace; findings recorded, not scored.

**Pre-explorations, one per SDK:**

1. **Claude Agent SDK:** already hosted. On Bedrock EU when an account is
   ready: structured output, MCP and skills (expected to work, since they
   run on our side).
2. **OpenAI Agents SDK:** a plain `Agent` with our `Skill` tool and MCP;
   our JSON Schema contracts as `output_type`; images and PDFs in the
   opening message; tracing off; the EU endpoint. Separately, harness mode
   once, on a local sandbox: what the model does with skills as files, and
   whether the sandbox can be read-only and offline.
3. **Google ADK:** start with a current Gemini model on the AI Studio test
   key (public material only) to build the host; `output_schema` with tools;
   `SkillToolset` with our skills; `McpToolset`; images and PDFs. Then Neon,
   on Vertex AI in an EU region if it is offered there.

**Infrastructure, in order:**

1. **`Skill` and structured output on the three SDKs,** written directly
   against the shape they share (runtime, content, contract in; answer,
   trace, usage out), with validation, trace and audit shared; not a refit
   of the two current hosts first (Thomas, 2026-12-13).
2. **The runtime manager:** per-vendor layouts of the skill closure and
   orientation; confinement as capabilities, enforced and tested per host.
3. **The PubMed MCP server:** E-utilities with an API key, date limits,
   recorded results; production needs it (Direction, point 8).
4. **The web MCP server:** fetch first; search once the Google product is
   chosen.
5. **EU platforms:** Bedrock, OpenAI's EU project, Vertex AI, as accounts
   become available.

**Comparisons, later,** once the hosts are stable: the Agents SDK with our `Skill` tool against harness mode;
our PubMed server against Anthropic's; fetch tools head to
head; the three systems side by side; Neon on Antigravity CLI against Neon
on ADK. They inform choices but are not robust enough to decide the
infrastructure.

## Alternatives set aside

| | Option | Why set aside |
|---|---|---|
| A | As before: Claude Code for Claude, our own loop for OpenAI | our loop's `Skill` mechanism moves into the Agents SDK host; the loop itself is retired, kept at a tag |
| B, B+ | One loop of our own on every vendor's SDK, with Claude Code as a second backend | puts our harness between each model and the one it is tuned for; the main argument was comparability, now secondary |
| C | A framework (Pydantic AI, Microsoft Agent Framework, LangChain Deep Agents) | each brings its own skill mechanism and its own harness, tuned for no model |
| D | Inspect AI as host (native providers, `web_search()`, MCP, `skill()`, Claude Code and Codex through inspect_swe) | a harness of its own around each model; still useful as an experiment runner (logs, replicates, scoring), as [evaluation-json-vs-open-source.md](evaluation-json-vs-open-source.md) suggested |
| E | Our loop on a translation library (LiteLLM, any-llm) | loses vendor-specific state (Gemini thought signatures, Anthropic thinking blocks, OpenAI encrypted reasoning); a silent difference between provider paths already made one comparison uninterpretable ([openai-agentic-structured-output.md](openai-agentic-structured-output.md)) |
| F (coding) | Each vendor's coding CLI (Claude Code, Codex, Antigravity CLI) | tuned for coding; Claude Code is kept because it is also Anthropic's agent SDK; Antigravity CLI stays a later candidate for Gemini |
| — | Anthropic's Managed Agents | Claude only, beta, keeps session history at Anthropic |

How a skill reaches the model in each framework considered (search
summaries and docs, 2026-12-13):

| Framework | Mechanism |
|---|---|
| Claude Agent SDK | `Skill` tool; body as a text block after "Launching skill" |
| OpenAI Agents SDK (harness mode) | catalogue in the instructions; `load_skill`, then the model reads `SKILL.md` |
| OpenAI's shell tool, Codex | catalogue in user context; the model reads `SKILL.md` with a shell call |
| Google ADK | "Load Skill" tool returns the instructions |
| Gemini CLI | `activate_skill` (its `name` an enum), permission asked at each activation |
| Pydantic AI Harness | a deferred capability loaded with `load_capability` |
| LangChain Deep Agents | catalogue in the system prompt; the model reads `SKILL.md` with a file tool |
| Microsoft Agent Framework | a `load_skill` tool returns the body |
| Inspect AI | `skill()` copies skill files into a sandbox |
| Our OpenAI loop | catalogue in the instructions; `Skill(name)` returns the body as the tool output |

Agent Skills is an open standard for the file format, not for how a model
calls a skill.

## Open questions

**Settled by Thomas, 2026-12-13:**

- **dagskill's measures** do not decide between systems: none is robust
  enough to orient infrastructure.
- **Confidential manuscripts are processed in the EU;** rules on what a
  query may contain come later.
- **Cost and latency in soda-curation:** later, not the focus here.
- **Production checklists need web access,** at least PubMed.
- **Search provider:** Google, product to find (Tools). *Reversed 2026-12-16 (Thomas): no Google product fits; see [plans/2026-12-16-phase-2-web-search.md](plans/2026-12-16-phase-2-web-search.md).*
- **Gemini:** Neon on Vertex AI if possible; infrastructure first with a
  current, earlier Gemini model.

**Still open:**

- ~~**The Google search product** for our web server, and where it processes
  queries.~~ Superseded 2026-12-16: the search backend is now open among
  EU-processable options ([plans/2026-12-16-phase-2-web-search.md](plans/2026-12-16-phase-2-web-search.md)).
- **Neon on Vertex AI in EU regions.**
- **OpenAI's harness mode, if ever adopted** (no longer blocking: the
  OpenAI host uses a plain `Agent` with our `Skill` tool). In harness mode
  (`SandboxAgent`) the model gets a shell and file tools and reads the
  skills as files in a workspace, the sandbox. Two things would need
  answers. Where the sandbox runs: on our machine
  (`UnixLocalSandboxClient`), or with a hosted provider (E2B, Modal,
  Daytona and others), which would send manuscript content to a third
  party, outside the EU constraint. And whether it can be confined: with a
  shell, the model could write files or reach the network (for example
  `curl`) unless the sandbox is read-only and offline, which the docs do
  not say is possible.
- **What a query may contain** (later).

## Sources

- In this repo: [skill-invocation.md](../mmqc_harness/docs/skill-invocation.md);
  [exp-07](experiments/exp-07-models.md), [exp-11](experiments/exp-11-input-parity.md),
  [exp-12](experiments/exp-12-providers.md) (findings on branch
  `exp-12-providers`, commits `335413a89` and `3661a2c6e`);
  [harness-web-access.md](harness-web-access.md);
  [harness-pdf-file-id.md](harness-pdf-file-id.md).
- dagskill: `experiments/openai-models/`; `thinking/log.md`, 2026-11-08
  (Agent SDK, Bedrock, own search tool) and 2026-12-07 (OpenAI models,
  reference set); `thinking/experiments/exploration-review-judge.md`;
  `thinking/checking-the-measure.md`.
- Claude Agent SDK: [overview](https://code.claude.com/docs/en/agent-sdk/overview);
  [structured outputs](https://code.claude.com/docs/en/agent-sdk/structured-outputs);
  [MCP](https://code.claude.com/docs/en/agent-sdk/mcp);
  [Claude Code on Amazon Bedrock](https://code.claude.com/docs/en/amazon-bedrock).
- OpenAI Agents SDK: [docs](https://openai.github.io/openai-agents-python/);
  [agents](https://openai.github.io/openai-agents-python/agents/);
  [results](https://openai.github.io/openai-agents-python/results/);
  [`AgentOutputSchema`](https://openai.github.io/openai-agents-python/ref/agent_output/);
  [MCP](https://openai.github.io/openai-agents-python/mcp/);
  [configuration](https://openai.github.io/openai-agents-python/config/);
  [sandbox agents](https://openai.github.io/openai-agents-python/sandbox_agents/);
  [skills capability](https://openai.github.io/openai-agents-python/ref/sandbox/capabilities/skills/);
  [tracing](https://openai.github.io/openai-agents-python/tracing/);
  [the next evolution of the Agents SDK](https://openai.com/index/the-next-evolution-of-the-agents-sdk/);
  [skills guide](https://developers.openai.com/api/docs/guides/tools-skills).
- Google ADK: [overview](https://adk.dev/);
  [LLM agents (`output_schema`)](https://adk.dev/agents/llm-agents/);
  [MCP tools](https://adk.dev/tools-custom/mcp-tools/);
  [Google Cloud setup](https://adk.dev/get-started/google-cloud/);
  [Gemini models](https://adk.dev/agents/models/google-gemini/);
  [skills](https://adk.dev/skills/);
  [tool limitations](https://adk.dev/tools/limitations/).
- Gemini 4 Neon and Antigravity: [Google, introducing Gemini 4 Neon](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-4-neon/);
  [9to5Google](https://9to5google.com/2026/11/18/gemini-4-neon-announcement/);
  [Neon in Antigravity](https://antigravity.google/blog/gemini-4-neon-in-google-antigravity/);
  [transitioning Gemini CLI to Antigravity CLI](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/);
  [Antigravity CLI headless mode](https://antigravity.google/docs/cli/headless);
  [antigravity-cli #318](https://github.com/google-antigravity/antigravity-cli/issues/318).
- Harness tuning: [OpenAI, introducing upgrades to Codex](https://openai.com/index/introducing-upgrades-to-codex/);
  [Cursor, Codex model harness](https://cursor.com/blog/codex-model-harness).
- Coding CLIs: [Codex skills](https://developers.openai.com/codex/skills);
  [Codex configuration](https://developers.openai.com/codex/config-reference);
  [openai/codex #24135](https://github.com/openai/codex/issues/24135);
  [Gemini CLI skills](https://geminicli.com/docs/cli/skills/);
  [`activate_skill`](https://geminicli.com/docs/tools/activate-skill).
- EU processing: the Claude API guide bundled with Claude Code 2.1.346
  (`shared/platform-availability.md`, `shared/managed-agents-core.md`);
  [OpenAI data residency](https://developers.openai.com/api/docs/guides/data-residency);
  [OpenAI web search](https://developers.openai.com/api/docs/guides/tools-web-search);
  [Microsoft Foundry web search](https://learn.microsoft.com/azure/foundry/openai/how-to/web-search);
  [AWS, geographic cross-Region inference](https://docs.aws.amazon.com/bedrock/latest/userguide/geographic-cross-region-inference.html);
  [AWS blog, EU cross-region inference](https://aws.amazon.com/blogs/machine-learning/unlocking-ai-flexibility-in-europe-a-guide-to-cross-region-inference-for-eu-data-processing-and-model-access/);
  [AWS blog, single-Region Claude Code on Bedrock](https://aws.amazon.com/blogs/machine-learning/enforcing-data-residency-with-single-region-claude-code-on-amazon-bedrock);
  [AWS re:Post question on the EU profile](https://www.repost.aws/questions/QUvnvmamjuS1mRd1k8mhyhXQ/amazon-bedrock-does-the-eu-anthropic-claude-sonnet-5-inference-profile-send-prompts-to-anthropic);
  [Google Cloud blog, multi-region endpoints for Claude](https://cloud.google.com/blog/products/ai-machine-learning/multi-region-endpoints-for-claude-available-on-vertex-ai);
  [Vertex AI data residency](https://cloud.google.com/vertex-ai/generative-ai/docs/learn/data-residency);
  [Gemini Enterprise locations](https://docs.cloud.google.com/gemini/enterprise/docs/locations);
  [Anthropic, Claude on Google Cloud](https://platform.claude.com/docs/build-with-claude/claude-on-vertex-ai).
- Google search: [Custom Search JSON API overview](https://developers.google.com/custom-search/v1/overview)
  (closed to new customers, shuts down 2027-01-01; replacement and the
  50-domain limit as quoted in [Brave's summary](https://brave.com/learn/google-api-shutdown/)
  and [joinmassive](https://www.joinmassive.com/blog/google-custom-search-api-alternative),
  vendor blogs, not checked against Google's pricing).
- Alternatives: [Inspect AI](https://inspect.aisi.org.uk), [inspect_swe](https://meridianlabs-ai.github.io/inspect_swe);
  [Pydantic AI Harness, Skills](https://pydantic.dev/docs/ai/harness/skills/);
  [LangChain Deep Agents, skills](https://docs.langchain.com/oss/python/deepagents/skills);
  [Microsoft Agent Framework, skills](https://learn.microsoft.com/agent-framework/agents/skills);
  [Agent Skills](https://agentskills.io); LiteLLM
  [reasoning content](https://docs.litellm.ai/docs/reasoning_content) and
  [Gemini 3 support](https://docs.litellm.ai/blog/gemini_3);
  [Gemini thought signatures](https://ai.google.dev/gemini-api/docs/thought-signatures).
