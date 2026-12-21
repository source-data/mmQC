# mmqc-harness — guide

The [README](../README.md) is the quick start. This guide explains what the harness does and why, so that you can run a checklist with confidence, diagnose a session that went wrong, and change the harness without breaking the property it exists for: **a benchmark score describes what production runs.**

1. [Concepts](#1-concepts)
2. [The life of one session](#2-the-life-of-one-session)
3. [Content: what the model is sent](#3-content-what-the-model-is-sent)
4. [Containment: what a session can do](#4-containment-what-a-session-can-do)
5. [Results: the answer, the trace, the audit](#5-results-the-answer-the-trace-the-audit)
6. [Running many examples](#6-running-many-examples)
7. [Publishing and pulling checklists](#7-publishing-and-pulling-checklists)
8. [Reference](#8-reference)

---

## 1. Concepts

### Skills

A **skill** is a Markdown file, `SKILL.md`, that an agent reads and follows. Its front matter names it and declares its edges:

```markdown
---
name: error-bars-defined
description: Check that error bars, and box or violin plot elements, are explained in the caption.
requires:
  - classify-panels
---

# error-bars-defined
...
Before you do anything else, invoke the `classify-panels` skill with the `Skill` tool ...
```

- `name` is the skill's identity, not its directory, so moving a directory changes nothing.
- `description` is what the agent sees before it opens the skill, so it is how the agent decides to use it.
- `requires` lists the skills this one calls. **The prose must call each of them with the `Skill` tool, and call no other.** Validation reads the prose and refuses a skill whose declared and written calls disagree. The prose is what runs; the front matter is what the harness can check.
- `produces` and `needs` are optional. `needs` may request a capability, but it cannot widen the session's permissions, with one exception: `needs: [pubmed]` grants our PubMed server, which comes with a built-in skill of its own (see [section 4](#4-containment-what-a-session-can-do)).

### Checklists

A **checklist** is a directory of skills, each in its own folder and each version in a sub-folder:

```text
fig-checklist/
├── version-manifest.yaml        # one version of every skill
├── model-defaults.yaml          # the model, and session knobs such as max_turns
├── do-fig-checklist-pm/         # the entry point
│   ├── schema.json              #   the answer's contract
│   └── v1/SKILL.md
├── classify-panels/             # a shared skill: no schema
│   └── v1/SKILL.md
├── micrograph-scale-bar/        # a check: it owns a schema
│   ├── schema.json
│   └── v2/SKILL.md
└── …
```

- **Versions.** A skill can have several versions (`v1`, `v2`, …). `version-manifest.yaml` pins exactly one of each, and must pin every skill, so a session is always built from a reviewed set of versions, never from whatever is newest on disk. A skill set's identity is the digest of its pinned versions' contents (`SkillSet.digest`), not their labels.
- **Contracts.** A skill that answers owns `schema.json`: a JSON Schema in the `{"format": {"type": "json_schema", "schema": …}}` envelope. The session's final answer is **constrained** to it by the API, not merely asked to follow it. mmQC adds `eval-manifest.json` and `benchmark.json` for scoring. The harness never reads them, and refuses to stage them into a runtime.
- **The entry point** is the skill a session is dispatched with. For `fig-checklist`, `do-fig-checklist-pm` invokes the eleven checks, each of which invokes `classify-panels`.
- **The call closure** of an entry point is every skill its pinned prose reaches, transitively. A session holds the closure and nothing else.

### Production checklists

A checklist published to production obeys three more rules (`publication.production_entry_point`):

1. **One entry point:** exactly one pinned skill is called by no other, and it owns `schema.json`.
2. **Nothing unreached:** every pinned skill is in the entry point's closure.
3. **One topology:** every version of a skill declares the same `requires`. Prose may vary between versions; the call graph may not.

A different arrangement of the skills is a different checklist.

---

## 2. The life of one session

```text
ExampleContent ──► assemble_runtime ──► session_options ──► run_session ──► answer, trace, audit
 (what to send)     (sealed directory)    (permissions)      (one agent)      (teardown follows)
```

**1. State the content.** An `ExampleContent` says what the example is, and nothing about where it came from:

```python
ExampleContent(
    source_root=Path(...),   # staged as the runtime's input/; may be empty
    parts=(...),             # what the model is sent, in order (section 3)
    files={...},             # supporting files by role, under source_root; listed, not sent
    label="figure-3",        # for logs and the layout
    exclude=("checks",),     # names left out of the staged copy
)
```

**2. Assemble the runtime.** `assemble_runtime(checklist_dir, entry, content, parent=...)`:
- validates the checklist (front matter, prose against `requires`, no cycles, a complete manifest), and refuses an entry point without `schema.json`;
- selects the pinned version of each skill, and keeps the entry point's closure (`assembly="all"` keeps every skill, for reproducing old experiments);
- builds the runtime in a staging directory under `parent`, then renames it into place, so a failed assembly leaves nothing behind. The runtime holds:
  - `.claude/skills/<name>/SKILL.md`, flattened from the version folders, each with its `schema.json` if it has one;
  - `input/`, the content staged from `source_root`, minus `exclude`, plus `inputs.json` naming the supporting files;
  - `CLAUDE.md`, the session's standing instructions. By default the harness's template, written for mmQC's checks: one tool, nothing to open, follow the skill you were dispatched with. The template depends on `provider=`, because it names the tools that load a skill: `Skill` (`CLAUDE.md`, the default when no provider is given) or, on `google-sdk`, ADK's `load_skill` and `load_skill_resource` (`CLAUDE-google-sdk.md`, source `"default:CLAUDE-google-sdk.md"`). When our servers are the session's only network grants, the template has a variant for them, one written file per combination (`CLAUDE-pubmed.md`, `CLAUDE-grounding.md`, `CLAUDE-pubmed-grounding.md`, and each one's `google-sdk` version): it names their tools, and its first step loads their built-in skills. `run_session` refuses a runtime whose default orientation was assembled for another provider. `orientation=Path(...)` copies the caller's file instead, verbatim; a missing file, a directory or a symbolic link is refused. Its source and SHA-256 are on the layout, in the audit (`orientation` in `tool_audit.json`) and in the cache key;
  - `agent-home/`, where the SDK keeps its transcript, so it never lands in your home directory;
  - `artifacts/`, where the answer and the sidecars are written;
- **refuses a runtime that leaks:** any `benchmark.json`, `eval-manifest.json`, `checks/` folder or symbolic link, wherever it sits.

`runtime_session(...)` does the same as a context manager, and removes the runtime on exit, including after an error. `keep=True` keeps it for inspection.

**3. Decide the session's options.** `session_options(layout)` is the permission profile (section 4). `effective_session_options(layout, skills, defaults=…)` adds the checklist's defaults, such as `max_turns` and `reasoning_effort` (`low`, `medium`, `high`: OpenAI's reasoning effort on `openai-sdk`, Gemini's thinking level on `google-sdk`) from `model-defaults.yaml`. Set `options["model"]` yourself, usually `load_model_defaults(checklist).model_for(provider)`. `run_session(..., provider=...)` names the runtime, always: there is no default, and a missing or unknown provider is a `ValueError` that lists the choices (`PROVIDERS`). `"claude-sdk"` is the Claude Agent SDK (the `claude` extra), `"openai-sdk"` the OpenAI Agents SDK (`openai-sdk`), `"google-sdk"` Google's ADK (`google-sdk`). Each is a host in `mmqc_harness.hosts`. Our own loop on the OpenAI Responses API (`"openai"`) was removed at gate 2B; tag `mmqc-harness-v0.1.0` keeps it. `provider` is required even when you pass a `client`: the [document ceiling](#documents) and the web grant ([section 4](#4-containment-what-a-session-can-do)) read it.

**4. Run it.** `run_session(layout, options=options, provider=...)` is a coroutine:
1. It records a fingerprint of every image it will send, before sending anything.
2. It sends one message: an instruction naming the entry point ("Apply the `do-fig-checklist-pm` check to the example below, and answer with the structured output you were given a schema for"), then the content parts. `assemble_runtime(..., instruction="...")` replaces that sentence with the caller's own, sent verbatim; its source and SHA-256 are on the layout, in the audit (`instruction`) and in the cache key.
3. It follows the session, recording every skill loaded (`Skill`, or `load_skill` on `google-sdk`) in the trace and every tool call, turn, event and token in the audit.
4. It parses the final structured result, writes it to `artifacts/prediction.json`, and validates it against the entry point's schema.

The instruction names only the entry point. Which skills run, and in what order, is the agent's doing, prompted by the skills' prose. That is the property mmQC's experiments measure, which is why the harness never preselects.

**5. Teardown.** Leaving `runtime_session` deletes the runtime. Copy `artifacts/intermediates/` out first if you keep the trace and audit files; the returned objects hold the same information.

---

## 3. Content: what the model is sent

### Parts

Content is a short list of provider-neutral **parts**:

| part | meaning |
|---|---|
| `{"kind": "text", "text": str}` | literal text |
| `{"kind": "image", "path": str}` | an image file, relative to `source_root`; it is staged, then read and encoded when the request is built |
| `{"kind": "image", "media_type": str, "data": bytes}` | an image carried as bytes; it travels in the request and is never written into the runtime |
| `{"kind": "document", "path": str}` | a PDF file, relative to `source_root`; staged like an image, and sent as the file itself |
| `{"kind": "document", "media_type": "application/pdf", "data": bytes}` | a PDF carried as bytes; like an inline image, it is never written into the runtime |

An image or document part names a file or carries bytes, exactly one of the two. `render.render_anthropic` and `render.render_openai` turn parts into each provider's content blocks; a document becomes an Anthropic `document` block, or an OpenAI file part (an `input_file` in the OpenAI session). Only PDF is a document, checked by media type and by the bytes' `%PDF-` header. The vocabulary is closed on purpose: a new kind is a deliberate change to the renderers.

### Figures

Build a figure's parts with **`figure_parts(source, caption)`**: the caption as text (`"Figure caption:\n…"`), then the figure as an image carrying its bytes.

The figure is converted **once**, by `mmqc_utils.convert_to_bounded_jpeg`:
- rasterized at 300 dpi (`FIGURE_RASTERIZATION_DPI`), for vector formats;
- transparency flattened onto white;
- longest side at most 2,048 px (`FIGURE_MAX_DIMENSION`);
- JPEG at quality 80 (`FIGURE_JPEG_QUALITY`).

Those bytes are what the model receives. **Do not decode and re-encode them:** every lossy pass adds artefacts, and fine text (axis labels, scale bars, panel letters) suffers first. mmQC's benchmark builds its figures with the same function. exp-11 showed that scores on figures converted this way are no worse than on the stored files the series used before.

The provider downscales further when an image exceeds its own limits. Sonnet 5.5 is in the high-resolution tier: at most 2,576 px on the long edge and 4,784 visual tokens of 28 × 28 px.

### Documents

A manuscript is sent either as text or as the PDF itself.

- **As text.** Convert it to HTML with `mmqc_utils.document_to_html` and send the HTML as a text part. The conversion removes images and empty elements, so the model sees the text, not embedded pictures.
- **As a PDF.** Send a `document` part. The provider extracts each page's text and renders each page as an image, and the model reads both; nothing is extracted or converted on this side. Use it when text extracted locally comes out garbled: in one application, 211 of 1,350 reviews written from locally extracted text complained about it. Expect more input tokens than for the text alone, since every page is also an image.

**Size.** A `claude-sdk` session that carries a document refuses, with a `ValueError` and before anything is sent, a message whose documents and images together are over `hosts.claude_sdk.MAX_DOCUMENT_BYTES` (18 MB). The Claude Code CLI under the Agent SDK drops the documents of a larger message without notice: the session runs, and the model answers that nothing was attached. This was measured with claude-agent-sdk 0.2.165 on padded one-page PDFs: one of 18.5 MB arrived, one of 19.5 MB did not, and two of 15 MB each in the same message were both dropped. Splitting a PDF therefore does not help. Images were not measured; they are counted as a precaution. The API itself takes more; this is the CLI's ceiling, so an OpenAI session is not held to it. The OpenAI API has limits of its own, not measured here; an HTTP API is expected to reject a request over them rather than drop part of it. The harness does not shrink a PDF: reduce a larger one, and check the copy, before sending it.

### Supporting files

Files a check might want but usually does not need (source-data spreadsheets, for instance) go in `files` and are listed in `input/inputs.json`. Today no session can open them: no host offers a tool that reads a file. File access will come with the first checklist that needs it.

---

## 4. Containment: what a session can do

A session **observes one example and answers**. It changes nothing, fetches nothing unless the caller grants the web (below), and leaves nothing behind.

**As capabilities, on every provider** (`mmqc_harness.grant`): reads only within the runtime (the skill closure and the inputs, which travel in the request); no writes (the answer comes back as the result); network only through what the caller grants; the skill closure and the orientation, nothing else; an answer held to the schema and validated by `run_session`; every tool call audited before it runs. Only the network is granted per session. `run_session` derives the session's `Grant` from the layout (skills, MCP servers and vendor tools granted, schema), records it under `grant` in the audit, refuses it before anything is sent if the provider cannot carry it, and hands it to the provider, which translates it:

| | tools the model is offered | refusing a call before it runs | network it can carry |
|---|---|---|---|
| `claude-sdk` | `Skill`, and the CLI's `StructuredOutput` for the answer; plus the granted vendor tools and MCP servers. The profile below is the translation, and the host refuses options that do not match the grant | the `PreToolUse` hook, for every tool (no matcher): a denial is the hook's `permissionDecision: "deny"` | `WebSearch`, `WebFetch`, Anthropic's PubMed server, our PubMed and grounding servers |
| `openai-sdk` | `Skill`, our function tool on a plain `Agent`; no hosted tool (the answer's schema is the agent's `output_type`, not a tool); plus our servers' tools when granted | inside our `Skill` tool, and inside a wrapper around each MCP tool, before it runs: a denial is the tool's output, `Denied: …` | our PubMed and grounding servers |
| `google-sdk` | `load_skill` and `load_skill_resource`, from ADK's `SkillToolset` (`run_skill_script` filtered out); no Google-hosted tool (the schema is Gemini's `response_json_schema`, not a tool); plus our servers' tools when granted | ADK's `before_tool_callback`, for every tool: a denial replaces the tool's result, `{"error": "Denied: …"}` | our PubMed and grounding servers |

On every provider the refusal goes through the same approver (`run_session(..., approver=)`), and the call is in the audit's `calls` with its decision. A tool for which a provider offers no way to refuse a call before it runs is not offered. The contract tests in `tests/test_harness.py`, `tests/test_pubmed_hosts.py` and `tests/test_grounding_hosts.py` hold each provider to this table.

**Where each host runs.** `claude-sdk` runs the Claude Code CLI as a subprocess with the runtime as its working directory; its transcript stays in `agent-home/`. `openai-sdk` and `google-sdk` run inside the caller's process and call their APIs directly: there is no CLI and no transcript on disk, and the model has no tool that touches the filesystem, so what it can reach is exactly the tools in the table. Their sessions are stateless on the provider's side (`store=False` on OpenAI; ADK's in-memory session on Google).

The `claude-sdk` profile:

| setting | value | why |
|---|---|---|
| `tools` | `["Skill"]` | what the session *has*; everything else is absent from its context |
| `allowed_tools` | `["Skill"]` | approved without prompting |
| `permission_mode` | `dontAsk` | anything that would prompt is denied: no one is there to answer |
| `disallowed_tools` | Bash, Agent, Task, WebFetch, WebSearch, SendMessage, … | removed by name, for the calls the SDK allows without asking. Each has its reason in `runtime.AGENTIC_FORBIDDEN_TOOLS` |
| `setting_sources` | `["project"]` | the operator's own skills and settings are not read |
| `skills` | the assembled names | only these are invocable; other installed skills are refused |
| `cwd` | the runtime root | skill discovery sees the assembled tree only |
| `env.CLAUDE_CONFIG_DIR` | `<runtime>/agent-home` | the transcript stays inside the runtime |
| `output_format` | the entry point's schema | the answer is constrained, not requested |

The profile is **not configurable**. A checklist's `model-defaults.yaml` may set the model and session knobs such as `max_turns`, but a key that touches permissions is refused with a warning. A skill's `needs` cannot widen the profile: `effective_session_options` logs any need that nothing grants. Widening it is a deliberate change to `runtime.py`, reviewed like one. The exceptions are the caller's network grant and `needs: [pubmed]`, below.

**The network, when the caller grants it.** `web=` on `runtime_session` and `assemble_runtime` is the one switch for everything that reaches the network. Every grant is named:

| `web=` names | the session gets | hosts |
|---|---|---|
| none (default) | no network at all | all |
| `"pubmed"` | our PubMed server (`mmqc_harness.mcp_servers.pubmed`), with its built-in skill | all three |
| `"grounding"` | our grounding server (`mmqc_harness.mcp_servers.grounding`): `ask_web`, with its built-in skill | all three |
| `"WebSearch"`, `"WebFetch"`, `"pubmed-anthropic"` | Claude Code's web tools, Anthropic's PubMed server | `claude-sdk` |

`web=True` was removed in 0.3.0 and raises. What it granted is `web=("WebSearch", "WebFetch", "pubmed-anthropic")`, with the same options and cache key.

A skill's `needs: [pubmed]` grants our PubMed server too: the one capability a skill can grant, because it comes with a built-in skill. `needs: [grounding]` does not: the works a session must not read are the caller's to name, and a grant made by a skill would come without them. Our PubMed server and Anthropic's are never granted together: when both are asked for (say `"pubmed-anthropic"` and a skill that needs `pubmed`), the session gets ours, and the audit's grant lists Anthropic's under `dropped`.

On `claude-sdk`, the web tools are added to `tools` and `allowed_tools` and dropped from `disallowed_tools`; a granted MCP server goes into `mcp_servers` (`runtime.mcp_server_configs()`, which a caller chooses from and cannot add to), its tools allowed by `mcp__<name>`. Both PubMed servers are named `pubmed` inside the session, so their tools have the same names. On `openai-sdk` and `google-sdk`, our servers' tools are offered under their own names (`search_articles` ..., `ask_web`), through each SDK's MCP client, filtered to the tools the registry (`mmqc_harness.servers`) lists. Nothing else in the profile changes, and a checklist's `model-defaults.yaml` can set neither `tools` nor `mcp_servers`. All domains are allowed for the web tools.

**Our PubMed server, in a session.**
- **One server per run.** NCBI's rate limit is per key, so a run opens one server and passes it to every session:

  ```python
  from mmqc_harness.mcp_servers.pubmed import pubmed_server

  with pubmed_server(cache_dir=Path("cache/pubmed")) as pubmed:
      ...  # await run_session(layout, provider=..., pubmed=pubmed)
  ```

  A session granted `pubmed` and given no server starts and stops one of its own (a single session needs no extra code). mmQC's runner starts one when the first session granted PubMed needs it, shares it between its workers and stops it at the end of the run. The key and the contact email come from `NCBI_API_KEY` and `NCBI_EMAIL` in the environment.
- **The date limit.** `assemble_runtime(..., date_limit="2019/08/22")`: no record that entered PubMed after that date reaches the session; the server holds it, every tool says so in its result. It is refused without a `pubmed` grant, and it is in the audit's grant and in the cache key.
- **The headers.** The host sends `Mmqc-Session` (the runtime's name) and `Mmqc-Date-Limit` with every request; the model never sees or sets them.
- **The built-in skill.** A `pubmed` grant stages `builtin-pubmed-search` beside the checklist's skills, so the model finds it in its catalogue. The audit's grant lists it under `builtin_skills` with its source (`server:pubmed`), version and SHA-256, and it is in the cache key. `server_skills=False` leaves it out. Checklist skills may not start with `builtin-`, and a skill whose text names `builtin-pubmed-search` must declare `needs: [pubmed]`. `server_skills("pubmed")` gives the names, versions and texts (dagskill shows them to its skill-writing agent, to name, not to rewrite).
- **The skill first, once.** With the skill staged, the session's first PubMed call made before the skill is loaded is refused, the refusal naming the skill and the tool that loads it (`Skill`, or `load_skill` on `google-sdk`). Every later call runs, loaded or not: one reminder, not a wall. The refusal is in the audit, `builtin_skill_first: "once"` in its grant, and the switch in the cache key; `builtin_skill_first=False` on `assemble_runtime` turns it off. A caller's own `approver` is still asked first.
- **The record.** The server's record of the session's calls, with every request it sent to NCBI, is copied to `artifacts/intermediates/pubmed.jsonl`.
- **One copy of each result.** The server's result carries the same compact JSON as text and as structured content; each host passes the model one of them (ADK would pass both: the host keeps the text).
**Our grounding server, in a session.** `ask_web` puts one question to a search model (Sonnet 5.5 by default) on Anthropic's web search, which answers sentence by sentence, each sentence with the pages and the quoted text it rests on, or marked `cited: false`.
- **One server per run.** It holds the run's limit on requests at once and its budget. A run opens one and passes it to every session, `run_session(..., servers={"grounding": grounding})`, beside PubMed's:

  ```python
  from mmqc_harness.mcp_servers.grounding import grounding_server

  with grounding_server(cache_dir=Path("cache/grounding"), run_budget_usd=5.0) as grounding:
      ...  # await run_session(layout, provider=..., servers={"grounding": grounding})
  ```

  A session given none starts one of its own. The key comes from `ANTHROPIC_API_KEY` (or an `ant auth login` profile) in the environment.
- **What it is searched with.** `assemble_runtime(..., grounding=GroundingSettings(...))`: the works the session must not read (`excluded_works`, each `{"title", "doi"}`) and whether an answer resting on one is withheld or flagged (`on_excluded`, required with them); blocked domains; the cap on questions (10 by default); and the server's model, effort, searches per question and prompt version. None of the controls is set by default. All of it is in the audit's grant (the excluded works in full) and in the cache key (the works by their hash). It is refused without a `grounding` grant. A server given to `run_session` that runs with other settings is refused; one a session starts gets the session's settings.
- **The headers.** The host sends the session's name and its controls (`Mmqc-Excluded-Works`, `Mmqc-On-Excluded`, `Mmqc-Blocked-Domains`, `Mmqc-Call-Cap`) with every request; the model never sees or sets them.
- **Leakage.** The server checks every source and quote against the excluded works, by DOI (also inside a URL, a version or a file extension after it) and by title, and withholds or flags the answer. A withheld answer says why and carries no text.
- **No date limit.** No web search holds one. With `pubmed` and `grounding` granted together, `date_limit` binds PubMed only: the web can still carry what came after the date.
- **The built-in skill, first, once.** A `grounding` grant stages `builtin-grounding-search` (when to ask, how to phrase a question, how to read and report the answer); the session's first `ask_web` call before it is loaded is refused once, as for PubMed.
- **The record.** Each call, with the API's responses, the controls and the cost, is copied to `artifacts/intermediates/grounding.jsonl`.

- **The session decides when to search.** The tools come with their descriptions; the orientation should say what the network is for, and must not say, as the default `CLAUDE.md` does, that `Skill` is the only tool. So a network grant without `orientation=` is refused, except a grant of our servers for which a default is written: `pubmed`, `grounding`, or both (`CLAUDE-pubmed.md`, `CLAUDE-grounding.md`, `CLAUDE-pubmed-grounding.md`, and each one's `google-sdk` version). Without a date limit, a search can find the manuscript under review itself: a search built from a figure's legend found the figure's own paper and its preprint in the smoke runs (`docs/explorations/smoke-matrix.md`).
- **`WebFetch` does not return the page.** The session writes a URL and a prompt; a small second model reads the page and answers the prompt, and that answer is what the session sees. Skills that need exact text should say what to ask for.
- **What is recorded.** Every query, URL, PubMed call and question is in the audit's `calls` (the `PreToolUse` hook sees them). For Claude Code's web tools and Anthropic's PubMed server, what came back is not recorded, and a session cannot be replayed. Our servers record each call with what they sent and got back (`pubmed.jsonl`, `grounding.jsonl`), and their caches replay them (`--offline`). The granted names are under `web` in the audit and in the cache key.
- **Refused where it cannot be carried.** `run_session` refuses a grant the provider cannot carry (`Host.servers`, `Host.vendor_tools`), before anything is sent, so name the provider even with a `client`.
- **Egress.** With the grant, text the model writes (a query, a URL, a question) leaves the process. Grant it only for content that may be sent to a search engine; with `grounding`, to Anthropic's API and its web search, which may run outside the EU.

**Where runtimes go.** Under `parent`, by default the system temp directory. Keep it off synced folders (iCloud, Dropbox, OneDrive and the like), because runtimes hold unpublished figures. Keep it outside any repository that holds skills: the Agent SDK discovers skills from parent directories, and the harness's containment assumes it finds none. The harness does not check either rule itself; mmQC's runner does, with `resolve_agentic_runtime_root`.

---

## 5. Results: the answer, the trace, the audit

`run_session` returns `(answer, trace, audit)`.

- **`answer`**: the parsed structured result, already valid against the entry point's schema. For `fig-checklist` it is panel-major: `{"outputs": [{"panel_label", "panel_classes", "<check>": {…}, …}]}`.
- **`trace`** (`SkillTraceRecorder`): `trace.invoked` is the list of skills the session called, in order. The trace is also written to `artifacts/intermediates/skill_trace.json`. A session that answered without invoking its checks shows up here, and nowhere else.
- **`audit`** (`ToolAuditLog`), also written to `artifacts/intermediates/tool_audit.json`:
  - `web`: the network capabilities the session was granted (empty for none);
  - `grant`: everything the session was given (skills, MCP servers, vendor tools, schema; with PubMed, its date limit, built-in skills and the once-per-session reminder), and what was `dropped`;
  - `orientation` and `instruction`: the source and SHA-256 of each;
  - `outcome`: `answer`, `no_answer` or `invalid_answer`, with the reason;
  - `inputs`: the fingerprint of every image and document sent (`kind`, `part`, `source`, `media_type`, `bytes`, `sha256`, and `dimensions` for an image);
  - `usage`: turns and token counts, from the SDK; cost in dollars on `claude-sdk` only (the other SDKs report none, and the harness keeps no price table);
  - `session`: what the SDK reported at start-up, including the tool set it actually granted;
  - `turns`: the model that wrote each message;
  - `events`: other system messages, truncated;
  - `calls`: every tool call attempted, and whether it was allowed.

**The fingerprint** lets you check later what the model saw without keeping the image: re-convert the source with `figure_image_part` and compare the SHA-256. A mismatch means the source or a library underneath (ImageMagick, the JPEG encoder) has changed. A document is sent unconverted, so its SHA-256 is the PDF file's own.

**Failures.** `run_session` raises `ValueError` when:
- `provider` is missing or unknown;
- the layout grants what the provider cannot carry, such as Claude Code's web tools or Anthropic's PubMed server off `claude-sdk` (checked before anything is sent);
- the layout carries another provider's default orientation;
- a `claude-sdk` session carries a document, and its documents and images together are over `MAX_DOCUMENT_BYTES` (checked before anything is sent; see [Documents](#documents));
- the session ends without an answer;
- the answer is not JSON, which is how a model declining to answer within the schema shows up;
- the answer does not satisfy the schema.

Errors from the SDK itself, such as a bad API key, no credit or a lost connection, propagate unchanged. mmQC's runner treats those as reasons to stop a whole batch, since every later session would fail the same way.

---

## 6. Running many examples

- **One session per example.** Sessions share nothing: each has its own runtime, its own SDK process and its own answer.
- **Run them concurrently.** A `fig-checklist` session, measured on one figure in December 2026 (`docs/explorations/smoke-matrix.md`): `claude-sdk` with Sonnet 5.5, 28 turns, about a minute, $0.18; `openai-sdk` with GPT-6.1 Sol, 24 turns, about three minutes, 393k input tokens (367k cached); `google-sdk` with Gemini 3.8 Flash, 14 turns, about three minutes, 136k input tokens. Only `claude-sdk` reports cost. mmQC runs 38 at a time in a thread pool, each thread running its session's event loop with `asyncio.run`. Sessions may start on several threads at once: a session imports its SDK under one lock the first time it is needed, because the MCP SDK cannot be imported by two threads at once. Code of your own that imports `mcp`, or an SDK that imports it, while sessions start can still collide with them: import it once in the main thread before starting the pool.
- **One PubMed server per run**, when the checklist uses PubMed (section 4).
- **Expect some partial dispatch.** In a few percent of sessions the agent answers some checks without invoking them. `trace.invoked` shows it. Decide per application whether to retry such a session.
- **Caching.** `session_cache_key(layout, model=…, options=…)` keys a session by everything that can change its answer: content, skill set, model, options, schema, the runtime's `CLAUDE.md` and the opening instruction. Never by its trace.

---

## 7. Publishing and pulling checklists

### The store

A prompt store (Langfuse) is the boundary between the repository a checklist is developed in and the application that runs it. **Only production is published:** the pinned version of each skill, one prompt per skill, named `skills/<checklist>/<skill>` and labelled `production`.

| part of the prompt | holds |
|---|---|
| text | the whole `SKILL.md`, front matter included |
| config `skill` | `checklist`, `name`, `version`, `role` (`entry`, `leaf` or `shared`), `content_hash`, `release` |
| config `schema`, `eval-manifest` | the skill's contracts, where it owns them |
| config `model-defaults` | on the entry point only |
| tags | the role |

`release` is the digest of the whole published skill set, so all of a release's prompts carry the same value.

### Publishing (mmQC)

`publication.skill_payloads(checklist_dir)` builds the payloads, after checking the production rules. mmQC's publisher, `.github/scripts/publish_langfuse_skills.py`:
- `--dry-run` writes the payloads, with no credentials needed;
- a real run skips a release the store already carries, otherwise publishes every skill, then loads the release back uncached and compares it with the repository.

### Pulling (applications)

`publication.load_published_checklist(client, checklist, entry, dest)`:
- fetches the entry point and follows each skill's `requires` to the next, which reaches exactly the published set, because nothing pinned is unreached;
- writes an ordinary checklist directory, so validation, assembly and sessions run on it unchanged;
- refuses skills from two releases (a publish in progress), and text that does not match its content hash.

On top of it, the `mmqc-skills` command and its functions:

| command | function | does |
|---|---|---|
| `pull` | `pull_checklist` | fetches the published release into a temporary directory, checks it (hashes, one release, the production rules, the entry point), writes `release.json`, then swaps it into place. A refused pull leaves the previous copy, and a current copy that verifies is left alone |
| `verify` | `verify_local_checklist` | offline: each `SKILL.md` against `release.json`, and the production rules |
| `status` | `published_release` | compares the local release with the published one; exit 1 when they differ |

`release.json`:

```json
{
  "checklist": "fig-checklist",
  "entry": "do-fig-checklist-pm",
  "label": "production",
  "release": "a3280625…",
  "fetched_at": "2026-10-24T13:51:02+00:00",
  "skills": {"classify-panels": {"version": "v1", "content_hash": "…"}, "…": "…"}
}
```

`SKILL.md` files come back byte-identical to the repository's. The contract files come back equal in content, rewritten from the prompt's config.

---

## 8. Reference

### Package `mmqc_harness`

The public interface is what this reference lists: the names below, and the modules `mmqc_harness.publication`, `mmqc_harness.render`, `mmqc_harness.mcp_servers.pubmed` and `mmqc_harness.mcp_servers.grounding`. The other modules (`session`, `runtime`, `skills`, `pinning`, `grant`, `hosts`) are internal: their own `__all__` lists serve mmQC, in the same repository, and can change in any release.

| name | signature, and what it does |
|---|---|
| `ExampleContent` | dataclass: `source_root`, `parts`, `files`, `label`, `exclude=()` |
| `RuntimeLayout` | dataclass: the assembled runtime's paths (`root`, `skills_root`, `input_root`, `artifacts_root`, `agent_home`, `orientation_path`, `schema_path`), `entry_point`, `example`, `input_parts`, `orientation_source` (a path, `"default"`, or `"default:<file>"` for another host's template), `orientation_sha256`, `instruction` (the text that opens the request), `instruction_source` (`"default"` or `"caller"`), `instruction_sha256` |
| `figure_parts` | `(source, caption) -> tuple of parts`: the caption, then the figure converted once |
| `figure_image_part` | `(source) -> part`: the figure converted once, as bytes |
| `assemble_runtime` | `(checklist_dir, check, content, *, root=None, parent=None, pins=None, assembly="closure", orientation=None, instruction=None, web=False, provider=None, date_limit=None, grounding=None, server_skills=True, builtin_skill_first=True) -> RuntimeLayout`. `web` names the network capabilities granted (section 4); `grounding` is a `GroundingSettings`, with `"grounding"` granted only. `orientation` is a file copied verbatim as the runtime's `CLAUDE.md`; `instruction` is the text that opens the request; `None` uses the harness's mmQC wording for either, the orientation's chosen by `provider` |
| `runtime_session` | the same as a context manager, `keep=False`; removes the runtime on exit |
| `session_options` | `(layout) -> dict`: the permission profile |
| `session_cache_key` | `(layout, *, model, options, skill_set=None) -> str`: a key for caching a session, from everything that can change its answer (section 6) |
| `effective_session_options` | `(layout, skills, *, defaults=None) -> dict`: plus the checklist's session defaults |
| `run_session` | `async (layout, *, client=None, options=None, trace_path=None, versions=None, audit_log=None, approver=None, provider, pubmed=None, servers=None) -> (answer, trace, audit)`. `client` replaces the SDK, for tests; `versions` labels the trace; `approver` asks a human before each tool call (interactive use only); `servers` are the run's servers of ours by name (`{"pubmed": ..., "grounding": ...}`), `pubmed=` a shorthand for the first; a granted server not given is started for the session |
| `GroundingSettings` | dataclass: what a session granted `grounding` is searched with: `excluded_works`, `on_excluded`, `blocked_domains`, `call_cap`, and the server's `model`, `effort`, `max_uses`, `prompt_version` (section 4) |
| `server_skills` | `(server) -> list of dicts`: the built-in skills a granted server brings (name, source, version, SHA-256, text) |
| `session_client` | `(provider) -> client`: the function that runs a session on `provider`, for wrapping (`run_session(..., client=)`) |
| `PROVIDERS` | the provider names: `("claude-sdk", "openai-sdk", "google-sdk")` |
| `AnswerFailure` | a `ValueError` raised when a session ends without a valid answer: `outcome` (`no_answer`, `invalid_answer`) and `reason` |
| `Grant`, `grant_for` | what a session may use (skills, MCP servers, vendor tools, schema, PubMed's date limit, grounding's settings and built-in skills); `grant_for(layout)` derives it, as `run_session` does |
| `validate_skills` | `(checklist_dir) -> {name: {version: Skill}}`, or `ValueError` naming every problem |
| `call_closure` | `(entry, selected) -> set of names` |
| `checklist_pins` | `(checklist_dir) -> {name: version}`, or `None` without a manifest |
| `load_model_defaults` | `(checklist_dir) -> ModelDefaults`, with `.model_for(provider)` and `.session` |
| `skill_content_hash` | `(skill) -> str`: SHA-256 of a `SKILL.md` |
| `Skill`, `SkillSet` | a skill version as read; a set of pinned versions, with `.digest` |

### Module `mmqc_harness.publication`

| name | signature |
|---|---|
| `production_entry_point` | `(checklist_dir) -> str`, or `ValueError` naming every broken rule |
| `skill_payloads` | `(checklist_dir) -> list of {name, prompt, config, labels, tags, type}` |
| `load_published_checklist` | `(client, checklist, entry, dest, *, label="production") -> Path` |
| `pull_checklist` | `(client, checklist, entry, dest, *, label="production") -> release record + changed` |
| `verify_local_checklist` | `(path) -> release record`, or `ValueError` |
| `published_release` | `(client, checklist, entry, *, label="production") -> str` |
| `prompt_name` | `(checklist, skill) -> "skills/<checklist>/<skill>"` |

A `client` needs only `get_prompt(name, label=...)`, returning an object with `prompt` and `config`, as Langfuse's does. Publishing also needs `create_prompt(**payload)`.

### Module `mmqc_harness.mcp_servers.pubmed`

PubMed as an MCP server of our own, on NCBI's E-utilities (`pip install "mmqc-harness[pubmed-server]"`). Sessions get it with `web=("pubmed",)` or a skill's `needs: [pubmed]` (section 4); `pubmed_server(...)` runs it for a run (`PubMedServer`: started on a free loopback port, checked to answer, stopped at the end). It also runs on its own:

```
mmqc-pubmed-server --transport streamable-http --port 8791 --cache-dir cache/pubmed --record-dir runs/x
```

| tool | NCBI | under a date limit |
|---|---|---|
| `search_articles(query, max_results=20, retstart=0, sort="pub_date", date_from, date_to, datetype)` | ESearch, then ESummary | the query is ANDed with the limit on entry date (EDAT); results checked again |
| `get_article_metadata(pmids)` | EFetch (PubMed XML) | later articles withheld; comments, corrections and the publication types a later retraction adds left out |
| `find_related_articles(pmids, link_type, max_results=20)` | ELink (+ ESummary) | `pubmed_pubmed` limited by ELink's dates and checked; a later input withheld; `pubmed_gene`, `pubmed_protein`, `pubmed_nucleotide` refused |
| `convert_article_ids(ids, id_type)` | PMC ID Converter, ESearch for DOIs outside PMC | later articles withheld |
| `lookup_article_by_citation(citations)` | ECitMatch (+ ESummary) | a later match is `withheld` |
| `get_full_text_article(pmc_ids)` | EFetch (PMC JATS) | checked on PMC's ESummary before fetching: a later text is never requested |
| `lookup_mesh(term, max_results=10)` | ESearch and ESummary on MeSH | headings introduced after the limit's year withheld |

The names and parameters are those of Anthropic's PubMed server where the function is the same; `lookup_mesh` is ours. One default differs: searches sort by publication date, most recent first, where Anthropic's sort by relevance. PubMed's relevance order changes from one identical request to the next; its date order does not. Full text comes only from PMC's open-access subset and author manuscripts; other articles come back with `available: false`.

**Results.** Each tool declares its result (`mmqc_harness.mcp_servers.pubmed.models`, `SCHEMA_VERSION` 1): the MCP SDK publishes it as the tool's `outputSchema`, and the server checks every result against it: a result that does not match fails the call ("did not match its schema"), and the record keeps the schema errors. The checked result is written out once, without fields left at their defaults (no nulls, no empty lists, except the list the result is about, such as `articles`), and that one JSON is both the result's text and its structured content: whichever a host passes to the model, the model reads the same thing. Shared pieces have one form in every tool: an author always has a `name` ("Christopher MA"), a journal is an object, dates are YYYY/MM/DD, and `entry_date` is when the record entered PubMed. A citation match nests its article under `article`.

**Its skill.** `builtin-pubmed-search` lives in the package (`mcp_servers/pubmed/skills/`), changes only with a release, and is also offered as the server's MCP prompt of that name, for clients that do not stage it. The server's instructions and `search_articles`'s description name it.

**Sessions.** One server serves every session of a run. A session names itself, and its date limit, in two HTTP headers its host sends: `Mmqc-Session` (a relative path) and `Mmqc-Date-Limit` (YYYY/MM/DD). The model never sees or sets them. The server's `--date-limit` is a ceiling a session cannot lift. Over stdio, `--session` and `--date-limit` give both.

**Records.** Each call is appended to `<record dir>/<session>/pubmed.jsonl`. A record holds:
- the tool and its input;
- the limit applied;
- every request sent to NCBI, with its parameters, whether it was served from the cache, and its cache key;
- the result, or the failure the model read.

The API key and the contact email are never recorded or cached. NCBI's answers can echo them (the PMC ID Converter does), so every answer has them replaced by placeholders as it arrives.

**NCBI's terms.**
- The `tool` parameter is `mmqc-harness-pubmed`.
- The API key comes from `NCBI_API_KEY`, never from the command line.
- The contact email comes from `NCBI_EMAIL` or `--email`.
- One rate limiter per process allows 10 requests a second with a key, 3 without.
- Timeouts, HTTP 429 and 5xx, and NCBI's "rate limit exceeded" answer are retried with exponential backoff. The model gets a readable error after the last attempt.

**Cache.** `--cache-dir` keeps every response by request, without the identification, so a later run replays what an earlier one fetched. `--offline` serves only from the cache.

### Module `mmqc_harness.mcp_servers.grounding`

A web search for checking facts, as an MCP server of our own, on Anthropic's web search (`pip install "mmqc-harness[grounding-server]"`). Sessions get it with `web=("grounding",)` and `grounding=GroundingSettings(...)` (section 4); `grounding_server(...)` runs it for a run (`GroundingServer`: `model`, `effort`, `max_uses`, `prompt_version`, `concurrency`, `call_cap`, `run_budget_usd`, `cache_dir`, `record_dir`, `offline`). One tool, `ask_web(question)`; its result (`models.AskResult`, `SCHEMA_VERSION` 1) is the answer in sentences, each `cited` or not with its citations (URL, title, quote), the sources and searches, and `withheld`, `excluded_works_found` and `calls_left` when they apply. Its skill, `builtin-grounding-search`, is also its MCP prompt. The server's controls, records and cache: its [README](../src/mmqc_harness/mcp_servers/grounding/README.md).

### Module `mmqc_harness.render`

`render_anthropic(parts, root)`, `render_openai(parts, root)`, `image_bytes(part, root)`, `document_bytes(part, root)`, `image_fingerprints(parts, root)` (images and documents alike).

### Environment

| variable | used by |
|---|---|
| `OPENAI_API_KEY` | sessions with `provider="openai-sdk"` |
| `ANTHROPIC_API_KEY` | sessions with `provider="claude-sdk"`; our grounding server, whatever the session's provider (or an `ant auth login` profile) |
| `GEMINI_API_KEY` | sessions with `provider="google-sdk"` |
| `MAGICK_HOME` | figure conversion, when ImageMagick is not on the library path (macOS + Homebrew: `/opt/homebrew/opt/imagemagick`) |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` (or `LANGFUSE_HOST`) | `mmqc-skills pull` and `status`, and publishing |
| `NCBI_API_KEY`, `NCBI_EMAIL` | our PubMed server, in a session or as `mmqc-pubmed-server`: NCBI's API key (10 requests a second instead of 3) and the contact email NCBI asks for |
| `MMQC_PUBMED_LIVE=1` | runs the PubMed server's live tests (`tests/test_pubmed_live.py`) against NCBI |
| `MMQC_GROUNDING_LIVE=1` | runs the grounding server's live test (`tests/test_grounding_live.py`) against Anthropic's API |

The harness library reads no `.env` file and configures no logging handlers. The `mmqc-skills` command does, for the Langfuse credentials only: any not set in the environment is taken from the nearest `.env` from the working directory upwards; the environment wins. It logs under `mmqc_harness`.

### Versions

Every runtime's SDK is pinned exactly in its extra: the Claude Agent SDK (`claude`), the OpenAI Agents SDK (`openai-sdk`) and ADK (`google-sdk`). A new SDK can change how a session behaves, so bumping it is a release of the harness, and mmQC re-benchmarks under the new pin before production adopts it.
