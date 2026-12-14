# Changelog

All notable changes to this project will be documented here.

## [Unreleased]

### Changed (breaking)
- **Our OpenAI loop is removed** (pan-provider gate 2B, once `openai-sdk` passed its smoke run with a validated answer): `provider="openai"`, `mmqc_harness.openai_session` and `openai_client` are gone; `provider="openai-sdk"` replaces them. Tag `mmqc-harness-v0.1.0` keeps the loop, for reproducing exp-12 and dagskill's `openai-models` runs. `render_openai` stays (`openai-sdk` uses it). The base install no longer brings the `openai` client: every runtime comes with its extra (`openai-sdk` brings it).
- **No default provider.** `run_session(..., provider=)` and `session_client(provider)` require it; a missing or unknown one is a `ValueError` that lists `PROVIDERS`. `DEFAULT_PROVIDER` is removed. The example script's `--provider` is required.
- The runtimes are hosts in `mmqc_harness.hosts`, a registry by name (`HOSTS`, `get_host`) that replaces the `if` in `session_client`. Each carries its run function, its checks before sending, and whether it can carry a network grant.
- The Claude Agent SDK client moved to `mmqc_harness.hosts.claude_sdk.claude_sdk_client` (was `session._claude_sdk_client`), unchanged in what it sends; its document ceiling with it, `hosts.claude_sdk.MAX_DOCUMENT_BYTES` (was `session.MAX_DOCUMENT_BYTES`).
- `PROVIDER_OPENAI` and `PROVIDER_CLAUDE_SDK` are removed from `session`; the names are the strings `"openai"` and `"claude-sdk"`.

### Added
- `provider="openai-sdk"`: a session on the OpenAI Agents SDK (`pip install "mmqc-harness[openai-sdk]"`), `mmqc_harness.hosts.openai_sdk.openai_sdk_client`. A plain `Agent` with our `Skill` function tool (the same tool, description and catalogue as `provider="openai"`); the SDK's sandbox "harness mode" is not used. Every tool call goes through the `PreToolUse` hooks before the skill is returned, and a denial is the tool's output. `store=False` with encrypted reasoning carried back; tracing off; one API client per session, closed at its end. Records turns with the model that answered and their tokens; cost is left out. The answer is constrained to the entry point's schema as the agent's `output_type` (strict when the schema allows it) and validated by `run_session`; a refusal is no answer (`terminal_reason: "refusal"`, the refusal text as an event). No network grant.
- `provider="google-sdk"`: a session on Google's Agent Development Kit (`pip install "mmqc-harness[google-sdk]"`, `GEMINI_API_KEY`), `mmqc_harness.hosts.google_sdk.google_sdk_client`. Skills through ADK's own `SkillToolset` (eager catalogue in the instruction, ADK's guidance text), offering `load_skill` and `load_skill_resource`, not `run_skill_script`. The orientation is sent literally (`static_instruction`). Every tool call goes through the `PreToolUse` hooks in `before_tool_callback`; a denial replaces the tool's result. `max_turns` is ADK's `max_llm_calls`; `reasoning_effort` is sent as Gemini's `thinking_level`. Turns record the model that answered (`model_version`) and their tokens (`output_tokens` includes thinking, as on OpenAI); ADK's own error reports are events; cost is left out. The answer is constrained with Gemini's own `response_json_schema` beside the tools, not ADK's `output_schema`, which on AI Studio does not send a JSON Schema to the model (gate 2A); `run_session` validates it. No network grant.
- `Host.skill_tools` and `SkillTraceRecorder(..., skill_tools=)`: the tool names that load a skill, recorded in the skill trace (`Skill` by default; `load_skill` on `google-sdk`).
- A default orientation per provider (Thomas, 2026-12-14): `assemble_runtime(..., provider=)` and `runtime_session(..., provider=)` pick the harness's template that names the provider's skill tools. `CLAUDE.md` (`Skill`) for `claude-sdk`, `openai` and `openai-sdk`, unchanged, with source `"default"`; `CLAUDE-google-sdk.md` (`load_skill`, `load_skill_resource`) for `google-sdk`, source `"default:CLAUDE-google-sdk.md"`. `default_orientation(provider)` and `Host.orientation`. Without `provider=` the default is `CLAUDE.md`, as before; `run_session` refuses a runtime carrying another provider's default orientation.
- Every host ends the same way (pan-provider Milestone 2, step 1): an answer, no answer, or an answer that is not what the schema asks. `AnswerFailure` (a `ValueError`, so existing handlers still catch it) carries `outcome` (`no_answer`, `invalid_answer`) and `reason` (the terminal reason; `not_json`, `schema` or `constraint`). The audit records it under `outcome`, `"answer"` included; its `usage` keeps the end record's `subtype`.
- `claude-sdk`: a session that ran out of turns or whose structured output gave up (`error_max_structured_output_retries`) is an outcome, not the SDK's `ResultError`; API errors are still raised.
- Confinement as capabilities (pan-provider Milestone 3): `mmqc_harness.grant` (`Grant`, `grant_for`) holds what a session may use: its skills, the MCP servers and vendor tools granted, the answer's schema. `run_session` records it in the audit (`grant`), refuses it before anything is sent if the provider cannot carry it, and hands it to the provider. `Host.tools` (what the model is offered before any grant), `Host.servers` and `Host.vendor_tools` (what it can be granted), `Host.check_grant`; `Host.network` is now derived from them. `claude-sdk` refuses options that do not match the grant (`hosts.claude_sdk.check_translation`); `openai-sdk` and `google-sdk` read their skills and schema from it. Contract tests hold each provider to its tools, and to auditing every call. The guide's section 4 lists each provider's tools and how it refuses a call.
- PubMed as an MCP server of our own (pan-provider Milestone 4): `mmqc_harness.mcp_servers.pubmed`, console script `mmqc-pubmed-server` (stdio or streamable HTTP), on NCBI's E-utilities.
  - **Tools.** Seven, named as on Anthropic's server where the function is the same: `search_articles`, `get_article_metadata`, `find_related_articles`, `convert_article_ids`, `lookup_article_by_citation`, `get_full_text_article`; `lookup_mesh` is ours.
  - **Date limit.** Enforced by the server on the date records entered PubMed, in every tool.
  - **Sessions.** One server serves every session of a run: each names itself and its limit in the `Mmqc-Session` and `Mmqc-Date-Limit` headers, and the server's own limit is a ceiling.
  - **Records and cache.** Each call is recorded under the session, and responses are cached by request (`--offline` replays the cache).
  - **NCBI's terms.** A generic `tool` name; the key from `NCBI_API_KEY`, the contact email from `NCBI_EMAIL`, neither recorded. One rate limiter, retries with backoff.
  - **Tests:** offline on recorded responses; live against NCBI with `MMQC_PUBMED_LIVE=1` (`tests/test_pubmed_live.py`).
  - **Inputs:** numbers are accepted where text is expected (a citation's `year`, PMIDs), as dagskill's sessions send them.
  - **Skill:** `builtin-pubmed-search` v1, shipped beside the server.
  - **Sort:** searches default to publication date, most recent first (Anthropic's server defaults to relevance, which PubMed orders differently from one identical request to the next).
  - **Scrubbing:** the key and email are replaced in every NCBI answer as it arrives; the PMC ID Converter echoes them.
  - **Output schemas:** every tool declares its result (`models`, `SCHEMA_VERSION` 1), checked on every call (a mismatch fails the call, with the schema errors in the record). The text and the structured content of each result are the same compact JSON. Authors, journals and dates have one form in every tool; a citation match nests its article.
  - **Not yet granted** to sessions.
- The audit's session info keeps the init record's `source`: `"configured"` when a host reports what it set up because its SDK cannot report what the session got.
- `mmqc_harness.hosts`; `docs/session-records.md`, what every host must yield.
- Optional extras for the runtimes being built, each pinned exactly like `claude`: `openai-sdk` (`openai-agents==0.27.0`, the OpenAI Agents SDK), `google-sdk` (`google-adk[mcp]==2.16.1`, Google's Agent Development Kit with its MCP client) and `pubmed-server` (`mcp==2.3.0`, the MCP Python SDK, and `httpx`, for our own PubMed MCP server). All extras resolve together.

## [0.1.0] - 2026-12-13

Tagged `mmqc-harness-v0.1.0`: the last state with our OpenAI Responses loop (`provider="openai"`, the default) and today's interface, pinned by dagskill.

### Added
- `web=` on `assemble_runtime` and `runtime_session`: network access for a `claude-sdk` session, one switch for all of it. `True` grants every capability in `runtime.AGENTIC_NETWORK_CAPABILITIES`: Claude Code's `WebSearch` and `WebFetch` (added to `tools` and `allowed_tools`, dropped from `disallowed_tools`) and Anthropic's PubMed MCP server (`runtime.AGENTIC_MCP_SERVERS`, passed as `mcp_servers`, allowed by `mcp__pubmed`). A collection of names grants a subset; `False`, the default, none, so sessions and their cache keys are as before. Unknown names are refused. Needs `orientation=` (the default `CLAUDE.md` says `Skill` is the only tool); `run_session` refuses it on any other provider before anything is sent. `RuntimeLayout.web` (the granted names); the audit records them under `web`, and `session_cache_key` adds them when granted.
- `model-defaults.yaml` may not set `tools` or `mcp_servers` either: `load_model_defaults` refuses them like the other permission keys, and `effective_session_options` ignores them with a warning.
- `orientation=` on `assemble_runtime` and `runtime_session`: a file copied verbatim as the runtime's `CLAUDE.md`, in place of the harness's mmQC template, for applications whose sessions do something else. A missing file, a directory or a symbolic link is refused. Without it, the runtime is as before.
- `RuntimeLayout.orientation_source` and `.orientation_sha256`; the audit (`tool_audit.json`) records both under `orientation`.
- `instruction=` on `assemble_runtime` and `runtime_session`: the text that opens the session's request, in place of mmQC's "Apply the `<entry>` check …". It is sent verbatim; an empty one is refused. `RuntimeLayout.instruction`, `.instruction_source` and `.instruction_sha256`; the audit records source and hash under `instruction`.
- `mmqc_harness.openai_session.openai_client`: an OpenAI runtime for `run_session`. It uses the Responses API, statelessly (`store=False`, encrypted reasoning sent back each turn): Chat Completions refuses function tools together with reasoning on newer models. Same sealed runtime and contract as the Agent SDK path: skills discovered from `.claude/skills`, one `Skill` tool, operator hooks honoured, the entry point's schema as strict structured output, `max_turns` enforced, and turns and token usage recorded (cost is left unreported, not zero).
- `reasoning_effort` in the OpenAI session's options (from the caller or `model-defaults.yaml`'s `session`): sent as the Responses API's `reasoning.effort` and recorded in the audit's session info. Absent, the model's default applies.
- `session_client(provider)`, `PROVIDERS`, `DEFAULT_PROVIDER`, and `provider=` on `run_session`.
- Each turn in the audit (`tool_audit.json` `turns`) carries its own token `usage` where the runtime reports it (the OpenAI runtime does), so a context's growth over a session can be plotted.
- A `document` part: a PDF sent as the file itself, named (`{"kind": "document", "path": str}`) or carried (`{"kind": "document", "media_type": "application/pdf", "data": bytes}`). `render_anthropic` sends it as a `document` block and `render_openai` as a `file` part (an `input_file` in the OpenAI session), so the provider extracts each page's text and renders each page. Only PDF is accepted, checked by media type and by the bytes' `%PDF-` header. `render.document_bytes` returns what is sent.
- `session.MAX_DOCUMENT_BYTES` (18 MB): `run_session` refuses a `claude-sdk` session carrying a document whose documents and images together are over it, before anything is sent, because the Claude Code CLI under the Agent SDK drops the documents of a larger message without notice (measured: one PDF of 18.5 MB arrives, one of 19.5 MB does not, two of 15 MB in one message are both dropped; images unmeasured, counted as a precaution). An OpenAI session is not held to it; the OpenAI API's own limits are not measured.

### Changed
- `mmqc-skills pull` and `status` take Langfuse credentials missing from the environment from the nearest `.env` (working directory upwards); the environment still wins. The `langfuse` extra brings `python-dotenv`.
- **The default provider is `openai`.** The Claude Agent SDK moved to the optional extra `claude` (`pip install "mmqc-harness[claude]"`, `provider="claude-sdk"`), still pinned exactly; `openai>=1.68.0` is a dependency. The SDK client is `session._claude_sdk_client` (was `_default_client`).
- `image_fingerprints` also records document parts, and every entry now has a `kind` (`image` or `document`); `dimensions` is recorded for images only. The audit's `inputs` change accordingly.
- `session_cache_key` adds `inline_documents`, the SHA-256 of each PDF carried in the request, when there is one; keys for examples without one are unchanged.
- `session_cache_key` includes the SHA-256 of the runtime's `CLAUDE.md` and of the opening instruction. Keys computed before this change no longer match, including for runs on the default template.

## [0.1.0] - Unreleased

First version, separated from mmQC (`soda_mmqc.agentic`), where it was developed and benchmarked.

### Added
- Skills and their call graph (`skills`): reading versioned `SKILL.md` files, validating the graph their prose declares, call closure.
- Version pinning and model defaults (`pinning`): `version-manifest.yaml`, `model-defaults.yaml`, skill sets identified by a content digest.
- Sealed runtime assembly (`runtime`) from an `ExampleContent`, and the session's permission profile: one tool, `Skill`.
- Running a session (`session`): `run_session` returns the answer validated against the entry point's schema, the skill trace, and an audit of tool calls, cost and a fingerprint of every image sent.
- Rendering content for Anthropic and OpenAI (`render`); image parts name a file or carry their bytes.
- Figures as the model receives them (`content`): `figure_parts` / `figure_image_part` convert once with `mmqc_utils.convert_to_bounded_jpeg` (300 dpi, 2,048 px, JPEG 80).
- Publishing a production checklist to a prompt store and loading it back (`publication`), with the production rules; the `mmqc-skills` command (`pull`, `verify`, `status`).
- Documentation: `docs/guide.md`, `docs/soda-curation-integration.md`, and `examples/run_figure_checklist.py` (with `--mock`).
