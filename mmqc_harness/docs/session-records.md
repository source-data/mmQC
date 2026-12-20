# What a session records

What `run_session` records today, written down so that each host (`claude-sdk`,
`openai-sdk`, `google-sdk`) is built to fill it. Taken from `session.py` and
`openai_session.py` at tag `mmqc-harness-v0.1.0`; the pan-provider plan's
Milestone 0, step 4. The "our OpenAI loop" columns describe that loop, the
model for `openai-sdk`; it was removed at gate 2B.

A host's run function yields records; `run_session` reads them with the
`_extract_*` functions and writes three files under the runtime's artifacts
directory. A host may yield its SDK's own objects or plain dicts, as the
extractors accept both.

## The three files

| File | Written by | When |
|---|---|---|
| `intermediates/skill_trace.json` | `SkillTraceRecorder` | at each `Skill` call, flushed at once, so a failed session still leaves its trace |
| `intermediates/tool_audit.json` | `ToolAuditLog` | before anything is sent (inputs, orientation, instruction, web), then at each record and each tool call |
| `prediction.json` | `run_session` | after the session, then validated against the entry point's schema |

Beside them, a session granted one of our MCP servers gets that server's own
record of its calls, copied at the end of the session:
`intermediates/pubmed.jsonl` (each call with its requests to NCBI) and
`intermediates/grounding.jsonl` (each question with the controls applied, the
API's responses, the answer as the session read it, whether it came from the
cache, and its estimated cost). Each server's README describes its record.

## Before anything is sent

Written by `run_session` itself, from the runtime, the same on every host.

| Field in `tool_audit.json` | Content |
|---|---|
| `inputs` | a fingerprint of each image or document sent: kind, part index, source, media type, bytes, SHA-256, and dimensions for images |
| `orientation` | source and SHA-256 of the runtime's `CLAUDE.md` |
| `instruction` | source and SHA-256 of the opening instruction |
| `web` | the network capabilities granted (empty: none) |

Checks before sending stay per host. Today there are two: the Claude CLI's
document ceiling (`MAX_DOCUMENT_BYTES`), and the refusal of `web=` on any
provider but `claude-sdk`, which Milestone 5 replaces with a grant per host.

## What the host must yield

### 1. The start of the session

One record with `subtype: "init"`, the tools and skills the session actually
got, read back from the runtime where it reports them, not copied from what
was asked for.

| Key | Content | `claude-sdk` | our OpenAI loop |
|---|---|---|---|
| `tools` | tool names the model is offered | from the CLI | `["Skill"]`, set by us |
| `skills` | skill names in the catalogue | from the CLI | from `.claude/skills` |
| `model` | the model requested | from the CLI | from options |
| `reasoning_effort` | the effort sent, if any | — | from options |
| `permissionMode`, `cwd` | Claude Code's | from the CLI | — |
| `source` | `"configured"` when the host reports what it set up, not what the SDK read back | — | — (`openai-sdk`: `"configured"`) |

Goes to `tool_audit.json` `session`. It is the evidence of what the model was
shown, and the contract test of Milestone 3 reads it.

### 2. Each turn

One record per model response that has `content` and a `model`, without
`subtype`.

| Key | Content |
|---|---|
| `model` | the model that answered this turn (may differ from the one requested: Claude Code falls back on some refusals) |
| `content` | blocks; each tool call a block with `name`, `input`, `id` |
| `stop_reason` | why the turn ended |
| `usage` | this turn's tokens, where the SDK reports them |
| `parent_tool_use_id`, `message_id` | where the SDK has them (subagents) |
| `error` | an error the SDK attached to the turn |

Goes to `tool_audit.json` `turns`. Every tool-call block also goes to the
skill trace if its name is one of the host's `skill_tools` (`Skill`;
`load_skill` on `google-sdk`). The trace takes the skill's name from the
input's `name`, `skill`, `skill_name` or `command` key, in that order.

### 3. Each tool call, before it runs

The host calls the `PreToolUse` hook it finds in `options["hooks"]` before it
executes any tool. The hook records the call in `tool_audit.json` `calls`
(tool, input, id, decision, reason, time) and may deny it. A denied call is
not executed, and its reason goes back to the model as the tool's result.
`claude-sdk` gets this from the SDK. Our OpenAI loop calls the hook itself;
`openai-sdk` calls it inside our `Skill` tool, with the call's id from the SDK.

### 4. Other events

Records with a `subtype` other than `init` and `data`, without a cost: kept
in `events`, cut to 500 characters. Only `claude-sdk` sends them today.

### 5. The end of the session

One record with the final answer and the totals.

| Key | Content | `claude-sdk` | our OpenAI loop |
|---|---|---|---|
| `result` | the final answer, as a JSON string | yes | yes |
| `num_turns` | turns taken | yes | yes |
| `usage` | total tokens | yes | yes |
| `model_usage` | tokens per model that answered | yes | yes |
| `stop_reason` | of the last turn | yes | yes |
| `terminal_reason` | why the session ended (`completed`, `max_turns`, …) | yes | yes |
| `total_cost_usd` | cost | from the CLI | not reported (left out, never zero) |
| `duration_ms` | wall time | yes | — |
| `subtype` | how it ended, in the Claude Agent SDK's words: `success`, `error_max_turns`, `error_max_structured_output_retries` (the SDK's own structured output gave up) | yes | — |

Goes to `tool_audit.json` `usage`. A host whose SDK constrains the answer and
gives up reports `subtype: "error_max_structured_output_retries"`, whatever
its SDK calls it.

### 6. The outcome

`run_session` decides it from the end record, the same way on every host, and
records it in `tool_audit.json` under `outcome` (`outcome`, `reason`,
`detail`):

| `outcome` | `reason` | when |
|---|---|---|
| `answer` | — | JSON that satisfies the entry point's schema |
| `no_answer` | the host's `terminal_reason` (`max_turns`, …) | no `result` |
| `invalid_answer` | `constraint` | `subtype` is `error_max_structured_output_retries` |
| `invalid_answer` | `not_json` | a `result` that is not JSON (prose, a fenced block) |
| `invalid_answer` | `schema` | JSON that fails the schema; written to `prediction.json` first, so it can be inspected |

Both failures raise `AnswerFailure`, a `ValueError` carrying `outcome` and
`reason`. On `claude-sdk` the CLI's non-zero exit after `error_max_turns` or
`error_max_structured_output_retries` is not raised: the end record already
says it. Other errors (an API error) are raised as before.

## Open for the new hosts

- **Cost.** Neither the Agents SDK nor ADK reports a price. As in our OpenAI
  loop, cost is left out rather than set to zero, until a price table is
  decided.
- **The final answer** (Milestone 2, gate 2A): `claude-sdk` constrains it
  with `output_format`; `openai-sdk` with the agent's `output_type` (strict
  when the schema allows it); `google-sdk` with Gemini's
  `response_json_schema` beside the tools. Each yields it as `result`, and
  `run_session` validates it the same way (section 6).
- **Init read back.** Where an SDK cannot report the tools and skills a
  session got, the host reports what it configured and says so in the
  record, so a reader can tell the two apart.
