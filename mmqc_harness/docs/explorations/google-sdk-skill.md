# Skills on Google's ADK: exploration findings

Pan-provider plan, Milestone 1, step 6; read for gate 1B. Script:
[`google_sdk_skill.py`](google_sdk_skill.py). Run 2026-12-13, `google-adk`
2.16.1, AI Studio key, `gemini-3.8-flash` at `thinking_level="low"`, one
check of `fig-checklist` (`micrograph-scale-bar`, which invokes
`classify-panels`) on the smoke figure. Public material only.

**Google's API was overloaded throughout:** most calls took 30 to 90 s, and
many ended in `503 UNAVAILABLE` ("high demand"), on 3.6, 3.7 and 3.8 Flash
alike, even for a one-line text request. One session ran to its end; the
others were cut short by a 503 after their first one or two calls. What
follows separates what was seen from what is read from the source.

## Both mechanisms

| | Our `Skill` tool | ADK's `SkillToolset` |
|---|---|---|
| What the model is offered | one tool, `Skill(name)`, our description; our catalogue in the system instruction | `load_skill(skill_name)`, `load_skill_resource`, `run_skill_script` (eager mode; lazy adds `list_skills`); ADK's own guidance appended to the instruction ("you MUST use the `load_skill` tool …"), with the catalogue as XML |
| Seen | `micrograph-scale-bar`, then `classify-panels`, then a 503 on the third call | `micrograph-scale-bar`, then `classify-panels`, then the answer (3 calls, 193 s) |
| Loads our skills | yes, from the runtime, as our loop does | yes: `load_skill_from_dir` reads our `SKILL.md` (extra frontmatter such as `requires` is allowed) |
| Final answer | — (cut short) | YAML in a code fence, where the skill's prose asks for the schema's fields |

Both dispatched the same way here. They are not the same treatment:
different tool names and parameters, extra tools (`run_skill_script` is
offered even though our skills have no scripts; `tool_filter` can remove
it), and ADK's instruction text in place of ours. `skill-invocation.md`
found the mechanism to be part of the treatment, so choosing ADK's would
change what is measured on Gemini compared with the other two providers.

## Findings

| Question | Finding |
|---|---|
| Orientation as instruction | `static_instruction` (sent literally). Not `instruction`: ADK substitutes `{name}` placeholders in it from session state, so braces in an orientation or a catalogue would be altered or fail. |
| Images and PDFs | `types.Part.from_bytes(data, mime_type)`: the figure (JPEG, 1,102 image tokens) and the PDF probe (word read correctly) both work. A `render_gemini` beside `render_anthropic` is a short function. |
| Thinking | `GenerateContentConfig(thinking_config=ThinkingConfig(thinking_level=…))`; also `thinking_budget`, `include_thoughts`. |
| Thought signatures | Every model event carried one; ADK sent them back itself (the second turn went through). Nothing for the host to do. |
| A tool call before it runs | `before_tool_callback(tool, args, tool_context)`, with the call's id (`tool_context.function_call_id`, the same id as the model's call). A dict returned from it replaces the tool's result and skips the tool (ADK docstring): the place for the audit, the approver and a denial. A denial was not seen live (503). |
| Turn ceiling | `RunConfig(max_llm_calls=N)`, raising `LlmCallsLimitExceededError` (source). Not seen live (503). `ADK_MAX_LLM_CALLS` in the environment overrides the default. |
| Usage | Per model event, `usage_metadata`: prompt, candidates, thoughts and cached tokens, split by modality (text, image), and the service tier. |
| Which model answered | Per model event, `model_version`. It matters: asked for `gemini-3.7-flash`, the API answered as `gemini-3.8-flash`; asked for `3.5-flash`, as `3.6-flash`. |
| Cost | Not reported. |
| Errors | A 503 arrives as an event with `error_message`, then the run raises `ServerError`. google-genai retries a 503 itself (calls of 50 to 170 s before failing); the host needs its own policy on top, as mmQC's runner has for transient failures. |

## Also found

- **Gemini 4 Neon** is listed on the key but answered `429
  RESOURCE_EXHAUSTED` ("exceeded your current quota"): the key's tier gives
  it no quota. `gemini-2.5-flash` is withdrawn (404).
- **Model names are not stable.** Since some names are answered by newer
  models, the host records `model_version` in each turn record, and a run
  should name an exact model.

## Proposed for gate 1B

**Gate 1B (2026-12-13, Thomas):** the mechanism is ADK's `SkillToolset`
without `run_skill_script`, as proposed below.

- **Mechanism:** ADK's `SkillToolset`, Google's own way of giving skills,
  with its instruction text. The unit under test is provider, model and
  harness together, so the vendor's mechanism is the one to use; that its
  tools and instruction differ from the other providers' is part of what
  is compared. Its `run_skill_script` is removed with `tool_filter`:
  confinement is fixed across providers, and our skills have no scripts.
  `load_skill(skill_name)` is recorded in the trace as that skill invoked.
  Our `Skill` tool on ADK (a `BaseTool` subclass) stays in this note as an
  exploration.
- The `google-sdk` host: `LlmAgent` with `static_instruction`, the toolset, the
  PreToolUse hooks in `before_tool_callback`, `max_llm_calls` from the
  options, thinking level from the options; records from ADK's events
  (`model_version`, `usage_metadata`, function calls); a 503 recorded as a
  transient failure.
- **Before the smoke runs:** check this key's tier (its responses say
  `service_tier: standard`), and consider a paid tier or a Vertex AI project:
  with today's capacity and no Neon quota, even smoke runs are unreliable.
