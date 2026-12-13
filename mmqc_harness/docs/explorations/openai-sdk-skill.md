# `Skill` on the OpenAI Agents SDK: exploration findings

Pan-provider plan, Milestone 1, step 4; read for gate 1A. Script:
[`openai_sdk_skill.py`](openai_sdk_skill.py). Run 2026-12-13, `openai-agents`
0.27.0, `gpt-6-luna` at reasoning effort `low`, one check of `fig-checklist`
(`micrograph-scale-bar`, which invokes `classify-panels`) on the smoke figure
(Figure 1 of `10.1038_s44318-026-00715-1`). Four sessions in all, under
$0.05.

## What was offered

As in our own OpenAI loop: one `FunctionTool` named `Skill` with our
description and a free-form `name` (strict schema); the orientation and the
catalogue of skills as the agent's `instructions`; the opening message as
Responses input content (instruction, caption, figure).

## Findings

| Question | Finding |
|---|---|
| Does our `Skill` tool work on a plain `Agent`? | Yes. The model invoked `micrograph-scale-bar`, then `classify-panels` (twice), then answered: 4 model calls, 4.5 s. The tool's own `on_invoke_tool` returns the skill's body, exactly as our loop does. |
| Orientation as instructions | `Agent(instructions=…)`: sent as the Responses `instructions`, as our loop sends it. |
| Images and PDFs in the opening message | Both work in our loop's input format (`input_image`, `input_file` with `file_data`): the figure was read; the PDF probe read the word drawn on its page correctly. |
| Tracing | Off with `RunConfig(tracing_disabled=True)`; the script also sets `OPENAI_AGENTS_DISABLE_TRACING=1` before importing the SDK. Not checked on the network. |
| Stateless sessions | `ModelSettings(store=False, response_include=["reasoning.encrypted_content"])`: four turns ran, with a reasoning item on the last, so reasoning travels back without anything stored. |
| Reasoning effort | `ModelSettings(reasoning=Reasoning(effort=…))`. Sent; not read back from the responses (the SDK's `ModelResponse` does not keep it). |
| Turn ceiling | `Runner.run(max_turns=N)` raises `MaxTurnsExceeded`; the calls made before it are already recorded by the hooks, so a host can keep the trace of a session cut short. |
| Usage | Per model call (`RunHooks.on_llm_end`: `response.usage`) and in total (`result.context_wrapper.usage`, with one entry per request): input, output, cached and cache-written tokens, reasoning tokens. |
| Which model answered | **Not reported.** `ModelResponse` has no model field (output, usage, response id, request id). The host records the requested model, and says so. |
| Cost | **Not reported** by the SDK, and **our loop has no price table either**: it records tokens and leaves cost out. The plan's step 5 says the host "computes cost with the price table our loop uses today"; there is none. A price table is a decision for gate 1A, or cost stays out as now. |
| A tool call before it runs | Seen twice, with the call's id and arguments: `RunHooks.on_tool_start`, then our own `on_invoke_tool`. Since `Skill` is our function, the PreToolUse hook (audit and approver) runs inside it, before the skill is returned, as in our loop. The SDK also offers `needs_approval` (pauses the run for approval) and `tool_input_guardrails`; neither is needed for this. |
| A refusal | Returning "Denied: …" from the tool: the model went on without `classify-panels` and answered. Same behaviour as our loop. |
| The final answer | `result.final_output`, the model's last text. Here a JSON array or object, as the skill's prose asks, unvalidated (structured output is Milestone 2). |

## Also found

- **`gpt-5-mini` is withdrawn.** `fig-checklist`'s `model-defaults.yaml`
  names it for `openai`, and the API now answers 404 ("deprecated"). Any
  `openai` run on `fig-checklist` without `--model` fails today. The key's
  model list has `gpt-6-luna`, `gpt-6.1-terra`, `gpt-6.1-sol` and others;
  exp-12 used those three. What `fig-checklist` should name is a decision.
- **One event loop.** The SDK's default OpenAI client is bound to the event
  loop that first used it; a second `asyncio.run` in the same process fails
  ("Event loop is closed"). A host runs inside the caller's loop, so this
  only matters for scripts.

## Harness mode (`SandboxAgent`), from the source only

Not run. From `agents/sandbox/sandboxes/unix_local.py` (0.27.0):

- The local backend runs the model's shell commands **on the host**. On macOS
  it restricts the filesystem with `sandbox-exec` and **does not isolate the
  network**; on Linux it adds no confinement. Its docstring says to use
  Docker or a hosted backend for "commands influenced by untrusted inputs"
  (a manuscript is one).
- The Docker backend accepts `network_mode="none"`: offline is possible
  there. Docker (Rancher Desktop) was not running on this machine.
- Skills come in through a `Skills` capability that mounts `SKILL.md` files
  into the workspace; the default capabilities are filesystem, shell and
  compaction.

So the local run the plan foresaw would give a model a shell on this
machine, with the network open, driven by manuscript content. Whether to run
it once in Docker with the network off is for gate 1A.

**Gate 1A (2026-12-13, Thomas):** harness mode is not used, and not run.
The host is a plain `Agent` with our `Skill` function tool.

## Proposed for the `openai-sdk` host

- A plain `Agent` with our `Skill` `FunctionTool`; the PreToolUse hooks run
  inside the tool, before the skill is returned; a denial is returned as the
  tool's output.
- `store=False` with encrypted reasoning, tracing off in the run
  configuration and the environment, `max_turns` from the options with
  `MaxTurnsExceeded` turned into the end record (`terminal_reason:
  max_turns`), effort from the options.
- Records from `RunHooks`: `on_llm_end` gives each turn (usage, response id,
  tool calls from the output); the init record is what was configured, marked
  as such; the end record carries tokens, and cost stays out until a price
  table is decided.
