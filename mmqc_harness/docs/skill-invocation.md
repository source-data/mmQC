# How a skill is invoked, on each provider

*For people who design or read mmQC experiments with the harness. State of the harness on branch `pan-provider-harness`, December 2026: `openai-agents` 0.27.0, `google-adk` 2.16.1, and Claude Code behaviour as observed with CLI versions 2.1.319–2.1.332. Section 2 was written for our own OpenAI loop (branch `harness-pdf-file-id`), whose tool the `openai-sdk` host keeps unchanged.*

The harness runs a session on one of three hosts: the OpenAI Agents SDK with our own `Skill` tool (`provider="openai-sdk"`), the Claude Code CLI through the Claude Agent SDK (`provider="claude-sdk"`), or Google's ADK with its own skill tools (`provider="google-sdk"`). All three record the same skill trace. Each decides by itself what the model reads before it loads a skill and what it gets back. Those differences are part of any comparison between providers, and are described below.

Until gate 2B (December 2026) the OpenAI runtime was our own loop on the Responses API (`provider="openai"`, kept by tag `mmqc-harness-v0.1.0`). The `openai-sdk` host replaced it and kept its tool, its catalogue and the way it returns a skill, so section 2 describes both.

## 1. What a tool call is

The model never runs anything. Every turn is one stateless API request:

1. The client sends the whole conversation so far, together with the tool definitions: a name, a description and a JSON schema for the arguments.
2. Instead of prose, the model can write a **tool call**. The provider's server turns it into a typed item, `function_call` on OpenAI or `tool_use` on Anthropic, and stops generating.
3. The client reads the item, runs the code behind the tool name, and adds the **result** to the conversation, linked to the call by an id.
4. The client sends the request again, now with the result in it. The model reads the result and continues.
5. The session ends at the first response that contains no tool call.

**The model chooses a skill with the string it writes into the call's argument**, for example `{"name": "figure-legend-check"}`. It picks that string from the names and descriptions it has read. The client looks the name up exactly, with no fuzzy matching.

**The skill is "injected" when its text is added to the conversation.** Each turn resends the whole conversation, so the skill's text stays in the model's context for the rest of the session.

## 2. The OpenAI host: our `Skill` tool on the Agents SDK

[`hosts/openai_sdk.py`](../src/mmqc_harness/hosts/openai_sdk.py) gives a plain Agents SDK `Agent` our `Skill` function tool, and the SDK runs the loop over the Responses API. The harness still writes every part of what the model reads. (Our earlier loop, `openai_session.py`, sent the same request itself.)

**The request.**

```text
instructions:  <CLAUDE.md>

               ## Skills available to you

               Invoke any of these with the `Skill` tool. Calling one returns
               its full instructions.

               - `classify-panels`: <description>
               - `figure-legend-check`: <description>
               ...
tools:         [Skill]           (plus our servers' tools, PubMed's or `ask_web`, when granted)
input:         [{"role": "user", "content": [<instruction>, <figure or PDF>]}]
store:         false
```

- **`CLAUDE.md`** is read from the runtime and sent as the system `instructions` (`_system_prompt`, as the `Agent`'s `instructions`).
- **The skill catalogue** follows it in the same `instructions`: one line per assembled skill, giving its name and its description from the frontmatter. Nothing in it says which skills the entry point needs.
- **The `Skill` tool** (`_skill_tool_schema`) is a strict function tool:

  ```json
  {"type": "function", "name": "Skill",
   "description": "Invoke a skill by name and receive its instructions. Use this whenever the instructions you are following mention another skill.",
   "parameters": {"type": "object",
                  "properties": {"name": {"type": "string", "description": "The skill to invoke."}},
                  "required": ["name"], "additionalProperties": false},
   "strict": true}
  ```

  `name` is a free string, not an enum of skill names. A wrong name has to be possible, otherwise a right name says nothing about the model's choice.

**How the tool definition reaches the model.** The model reads only tokens, never JSON settings. OpenAI's server turns the `tools` list into text and places it in the model's context, before the conversation, next to the `instructions`. OpenAI does not publish this rendering for its hosted models. It does publish it for its open-weight models (gpt-oss, the "harmony" format), and there our request would look like this:

```text
<|start|>developer<|message|># Instructions
<CLAUDE.md>
## Skills available to you
Invoke any of these with the `Skill` tool. ...
- `classify-panels`: <description>
...

# Tools
## functions
namespace functions {
// Invoke a skill by name and receive its instructions. Use this whenever the instructions you are following mention another skill.
type Skill = (_: {
// The skill to invoke.
name: string,
}) => any;
} // namespace functions<|end|>
```

When the model calls the tool, it writes text in the format it was trained on:

```text
<|start|>assistant<|channel|>commentary to=functions.Skill <|constrain|>json<|message|>{"name":"figure-legend-check"}<|call|>
```

The server parses this text into the `function_call` item below. Because the tool is `strict`, the server constrains the arguments as they are generated, so they always match the schema. Our `function_call_output` comes back into the context the same way, as a message from `functions.Skill`.

What the model learned in training is **how to call tools in general**: read a list of functions written this way, decide when one fits, and write a call in the right syntax. It learned nothing about a tool called `Skill`. Everything specific to `Skill` comes from three pieces of our own text, which the model reads on every turn:

1. the tool's `description`, which tells the model when to call it ("Use this whenever the instructions you are following mention another skill");
2. the parameter's `description` ("The skill to invoke.");
3. the catalogue's preface in `instructions` ("Invoke any of these with the `Skill` tool. Calling one returns its full instructions.").

Claude in Claude Code is in a different position: its `Skill` tool and the text describing it belong to Claude Code, and Anthropic presumably trained Claude with that exact tool. That last point is our inference; we have not seen it documented.

**The call and its result.** The model answers with an output item:

```json
{"type": "function_call", "name": "Skill", "call_id": "call_abc",
 "arguments": "{\"name\": \"figure-legend-check\"}"}
```

The Agents SDK appends that item to the conversation, then appends the result our tool returns (`_invoke_skill`):

```json
{"type": "function_call_output", "call_id": "call_abc",
 "output": "<SKILL.md body, frontmatter removed>"}
```

`function_call_output` is how the Responses API takes back the result of any function tool, and it is required. Every `function_call` that is resent must have a `function_call_output` with the same `call_id`, or the request is refused. (Chat Completions does the same with a `role: "tool"` message.) The item has **no role**: the model sees it as the output of the tool it called, not as something the user said.

If the name matches no skill, the tool returns a text listing the available names instead of raising an error, so the session can carry on and the wrong attempt stays in the trace. A call the approver refuses returns `Denied: …` as the tool's output, and the skill is not returned.

## 3. The Claude runtime: Claude Code through the Agent SDK

`claude_sdk_client` in [`hosts/claude_sdk.py`](../src/mmqc_harness/hosts/claude_sdk.py) passes the options from `session_options()` ([`runtime.py`](../src/mmqc_harness/runtime.py)) to `claude_agent_sdk.query()`. The CLI runs the loop and supplies the `Skill` tool. The harness only limits the tool: `tools=["Skill"]`, `permission_mode="dontAsk"`, a long `disallowed_tools` list, and `skills=[<assembled names>]`, which keeps the skills bundled with the CLI out of the model's reach.

**The request.** The CLI builds it from the runtime directory:

- **`CLAUDE.md`** is found by the CLI (`setting_sources=["project"]`). It is added to the context as a user-side `<system-reminder>` under the CLI's own header ("Codebase and user instructions are shown below. Be sure to adhere to these instructions. IMPORTANT: These instructions OVERRIDE any default behavior…"). It sits below the CLI's own long system prompt, written for a coding agent.
- **The skill catalogue** is a `<system-reminder>` that begins "The following skills are available for use with the Skill tool:" and lists one `name: description` line per skill.
- **The `Skill` tool** is the CLI's built-in one. Its input is `{"skill": <name>, "args": <optional free text>}`. Its description is written by the CLI: the harness doesn't see it and can't change it, and it may change between CLI versions. Read in an interactive Claude Code 2.1.346 session, it frames a skill as something chosen once for the user's task: "A skill is a packaged set of instructions the user or project has set up for a particular kind of task … When the task at hand is one a listed skill covers, call this tool first — the skill's instructions load into the turn for you to follow in place of your default approach." It says nothing about calling a skill because another skill names it. The version the SDK bundles may differ slightly.

**The call and its result.** The model answers with a content block:

```json
{"type": "tool_use", "id": "toolu_01…", "name": "Skill", "input": {"skill": "dataviz"}}
```

The CLI answers with two blocks in the user turn:

```json
{"role": "user", "content": [
  {"type": "tool_result", "tool_use_id": "toolu_01…", "content": "Launching skill: dataviz"},
  {"type": "text", "text": "Base directory for this skill: /…/dataviz\n\n# Data Visualization\n…"}
]}
```

Anthropic's Messages API has only two roles, so every tool result travels in a `user` message as a `tool_result` block. That much is the API's convention. **Claude Code's own choice** is to put only a short acknowledgement in the tool result and deliver the skill's body as a separate, plain `text` block. That is the same kind of block a user's typed message arrives in, here headed by the skill's directory. The transcript flags it `isMeta`, so the Claude Code UI hides it.

**What decides it is whether the text is inside or outside the `tool_result` block, not whether it is in a list.** In a user message that carries tool results, the API puts the `tool_result` blocks first in the `content` list, and any text after them. That is how a client adds its own words next to a tool result. A `tool_result`'s own `content` can also be a list of `text` blocks, and those remain tool output:

```json
{"type": "tool_result", "tool_use_id": "toolu_01…",
 "content": [{"type": "text", "text": "<skill body>"}]}
```

A `text` block next to the `tool_result` in the user message is the user speaking; one inside the `tool_result` is the tool speaking.

**The `Base directory` header.** A Claude Code skill is a directory, not one file. Its `SKILL.md` can point by relative path to reference documents, templates or scripts that come with it, and the model reads those with `Read` or `Bash` only when it needs them. Anthropic calls this progressive disclosure. The session's working directory is the user's project, and skills can live in several places: the project's `.claude/skills/`, `~/.claude/skills/`, a plugin's folder, or the CLI's bundled set, which sits under a path with the CLI version and a hash in it (`/private/tmp/claude-503/bundled-skills/2.1.319/<hash>/dataviz`). The header gives the model the root that the relative paths start from. In mmQC it serves no purpose: the session has no file or shell tool, and no mmQC skill points to a supporting file. It tells the model about a directory it cannot open, which is one more piece of coding-agent framing that the OpenAI runtime doesn't have. It also carries the runtime's temporary path, so the text of the skill message is different on every session.

The transcript also records the two blocks as separate entries. Whether the CLI sends them as one message or as two user messages in a row, the model sees the same sequence. Claude Code's handling of a wrong or forbidden name is also different from ours: it returns a `<tool_use_error>`, for example "Skill code-review is not in this session's skills allowlist".

Claude Code does not explain why it splits the result. The first reason below follows Anthropic's published guidance; the others are our guesses:

1. **Authority.** Anthropic's guide on prompt injection says that "Claude is trained to treat instructions that appear inside tool results with appropriate skepticism". Under the heading "Don't put your own instructions in tool results", it warns that "instructions you place there might be ignored or flagged as a potential injection", and it advises: "Send your instructions in a `user` turn that follows the `tool_result` block." A skill is meant to be followed, and Claude Code delivers it exactly that way. Section 6 covers this in more detail.
2. **One path for user-typed and model-invoked skills.** A user who types `/skill-name` makes no tool call, and the skill's content is added as a user message. The `Skill` tool reuses that path, and its result only confirms the loading.
3. **Surviving context trimming.** In long sessions Claude Code shrinks old tool results. A skill's instructions apply for the rest of the task, so they are kept out of the content that gets trimmed.
4. **Display.** The `isMeta` body stays out of the user's view.

Only the first applies to mmQC sessions, which are short, unattended and never use slash commands.

## 4. The Google host: ADK's `SkillToolset`

[`hosts/google_sdk.py`](../src/mmqc_harness/hosts/google_sdk.py) uses Google's own mechanism, not our `Skill` tool (gate 1B: the unit under test is provider, model and harness together, so on Google the vendor's mechanism is the one measured). An ADK `LlmAgent` gets ADK's `SkillToolset`, which reads the runtime's `SKILL.md` files; its `run_skill_script` tool is filtered out, because confinement is the same on every host and our skills carry no scripts. ADK runs the loop. What follows is from ADK 2.16.1's source (`google/adk/tools/skill_toolset.py`) and the host's own code.

**The request.**

```text
system instruction:  <CLAUDE-google-sdk.md>     (static_instruction, sent literally)
                     <ADK's skill guidance>
                     <the catalogue: each skill's name and description, as XML>
tools:               [load_skill, load_skill_resource]   (plus our servers' tools, PubMed's or `ask_web`, when granted)
contents:            user: [<instruction>, <figure or PDF>]
response:            application/json, response_json_schema = the entry point's schema
```

- **`CLAUDE-google-sdk.md`** is the orientation, naming `load_skill` and `load_skill_resource` where the other hosts' name `Skill`. It is sent as `static_instruction`: ADK would substitute `{name}` placeholders in an ordinary `instruction`.
- **ADK's guidance** comes with the toolset, written by Google, not by us. It opens "You can use specialized 'skills' to help you with complex tasks. You MUST use the skill tools to interact with these skills", describes a skill as a folder with `SKILL.md`, `references/`, `assets/` and `scripts/`, and lists rules, among them: "If a skill seems relevant to the current user query, you MUST use the `load_skill` tool … to read its full instructions before proceeding", "Once you have read the instructions, follow them exactly as documented before replying to the user", and "Loading a skill only retrieves its instructions; it does NOT complete your turn".
- **`load_skill`**: description "Loads the SKILL.md instructions for a given skill.", one argument `skill_name` ("The name of the skill to load."), not strict. `load_skill_resource` reads a file inside a skill's folder; our skills have none.

**The call and its result.** The model writes a function call, `load_skill(skill_name="classify-panels")`. ADK runs the tool and returns its result to the model as the function's response, a dict:

```json
{"skill_name": "classify-panels",
 "instructions": "<SKILL.md body, frontmatter removed>",
 "frontmatter": {"name": "classify-panels", "description": "…"}}
```

**The skill body is inside the tool's result**, as on the OpenAI host, with the skill's front matter beside it. A name that matches no skill returns `{"error": "Skill '<name>' not found.", "error_code": "SKILL_NOT_FOUND"}`, without the list of valid names. A call the approver refuses never reaches the tool: `before_tool_callback` returns `{"error": "Denied: …"}` in its place. The skill trace records `load_skill(skill_name=…)` as that skill invoked.

So on Google the tool's names and description, the guidance around it, the catalogue's form and the shape of its result all differ from the other two hosts. That difference is part of what a comparison with Gemini measures.

## 5. The differences side by side

| | `openai-sdk` (our tool) | `claude-sdk` (Claude Code) | `google-sdk` (ADK) |
|---|---|---|---|
| Who runs the loop | the Agents SDK, with our tool and text | the CLI | ADK |
| `CLAUDE.md` | system `instructions` | user-side `<system-reminder>`, under the CLI's own system prompt and header | system instruction (`static_instruction`) |
| Skill catalogue | in the system `instructions`, after `CLAUDE.md`, with our preface | a user-side `<system-reminder>` written by the CLI | in the system instruction, as XML, with ADK's guidance |
| The tool and its description | `Skill`, ours: "…Use this whenever the instructions you are following mention another skill." | `Skill`, the CLI's, not visible to the harness: call it "when the task at hand is one a listed skill covers" | `load_skill`, ADK's: "Loads the SKILL.md instructions for a given skill.", with guidance to load a skill that "seems relevant to the current user query" and follow it exactly |
| Argument | `name` | `skill`, plus optional `args` | `skill_name` |
| The call | `function_call` with `call_id` | `tool_use` with `id` | a function call, with ADK's `function_call_id` |
| Where the skill body goes | in the tool result: `function_call_output`, which has no role | after the tool result: a plain `text` block in the user turn, headed `Base directory for this skill:` | in the tool result: the function's response, under `instructions` |
| What the tool result says | the body | `Launching skill: <name>` | `skill_name`, `instructions`, `frontmatter` |
| Header on the skill body | none | `Base directory for this skill: <runtime path>`, a path the session cannot open | none |
| Wrong or forbidden name | a text listing the valid names; the session continues | a `<tool_use_error>` | `SKILL_NOT_FOUND`, without the valid names |
| Final answer | text constrained by `text.format` json_schema (the agent's `output_type`) | constrained by `output_format`; the SDK delivers it as a tool call | text constrained by Gemini's `response_json_schema`, beside the tools |

**Built-in skills.** A grant of one of our servers stages its built-in skill beside the checklist's skills: `builtin-pubmed-search` for `pubmed`, `builtin-grounding-search` for `grounding`. It is in the catalogue and loads with the same tool as any skill, on every host. The session's first call to that server made before its skill is loaded is refused once, with a reminder naming the host's loading tool; later calls run (the guide, section 4).

The skill trace, the audit and validation are shared code. `SkillTraceRecorder` accepts the skill name under `name`, `skill` or `skill_name`, from the tools that load a skill (`Host.skill_tools`: `Skill`, or `load_skill` on `google-sdk`). The trace is built from the calls (the row "The call" above), never from the results: see section 7.

## 6. How each vendor treats instructions in tool outputs

Both vendors train their models to treat instructions found in tool outputs as information, not commands. This is the defence against prompt injection: a web page or file a tool returns must not be able to take control of the model. They differ in what a developer can do about it.

**OpenAI** ranks the sources of instructions as system > developer > user > tool. The Model Spec (version of 29 October 2026) gives "assistant and tool messages" "no authority by default" and says instructions inside tool outputs "MUST be treated as information rather than instructions to follow". **But higher-level instructions can grant authority to a tool's output:** "Instructions may delegate some of their authority to quoted text, tool outputs, or multimodal data". The delegation can be implicit, as when a coding agent follows the instructions in `AGENTS` or `README` files. The model should follow instructions in a tool output that are "clearly intended and low risk", and ignore those that are "clearly unrelated to the task". OpenAI's IH-Challenge work (March 2026) reports models trained to be "more robust to prompt-injection attacks embedded in tool outputs". Those results are for research models; the post does not say which deployed models include this training.

**Anthropic** trains Claude to treat instructions in tool results "with appropriate skepticism". Its guidance describes no way to grant them authority. Instead, it tells developers to keep their own instructions out of tool results and to send them in a user turn after the `tool_result` block (section 3).

**Google.** We have not found Google guidance, comparable to the two above, on how Gemini weighs instructions inside a function's response. ADK's own skill mechanism puts the skill body there, and tells the model in the system instruction to follow a loaded skill "exactly as documented": in the Model Spec's terms, explicit delegation. The `google-sdk` host uses it as Google ships it (section 4).

**For our three hosts:**

- **The OpenAI host follows OpenAI's rules.** `CLAUDE.md`, sent as system `instructions`, says "Follow the skill you were dispatched with… invoke that skill with the `Skill` tool", and the tool's description says it returns the skill's instructions. In the Model Spec's terms, that is explicit delegation: a higher level has told the model to follow what `Skill` returns. A skill body inside `function_call_output` is therefore something an OpenAI model is expected to follow.
- **Claude Code follows Anthropic's rules.** The skill body arrives as user text after the tool result.
- **The Google host follows ADK's design.** The skill body is inside the function's response, under a system instruction that delegates to it.
- **An Anthropic-API provider modelled on the OpenAI host would break them.** If the body went inside `tool_result`, it would sit where Anthropic says instructions "might be ignored or flagged", and Claude's dispatch could fall for reasons that have nothing to do with its ability. **Such a provider should follow Anthropic's guidance by default:** an acknowledgement inside the `tool_result`, and the skill body in a `text` block after it in the same `content` list. The body-inside-the-tool-result version belongs in an experiment arm.

## 7. Why this may matter: dispatch

### What dispatch measures

**Dispatch counts the tool calls the model writes: the `function_call` items on OpenAI and the `tool_use` blocks on Claude.** It does not look at the results, `function_call_output` or `tool_result`, and nothing in the trace records whether the model used what came back.

- **Where it is recorded.** `run_session` ([`session.py`](../src/mmqc_harness/session.py)) passes every message of the session through `_extract_tool_calls`, which keeps the blocks that carry a tool `name`. On OpenAI these are the `function_call` items the host forwards for each turn. On Claude they are the `tool_use` blocks in the SDK's assistant messages. On Google they are the function calls in ADK's events. A `function_call_output` or `tool_result` has no `name`, so it is never picked up. For each call to a skill tool (`Skill`, or `load_skill` on Google), `SkillTraceRecorder` writes the skill's name, its pinned version, the input and the call id to `skill_trace.json`.
- **How it is computed.** The experiment runners read only the names from `skill_trace.json`, keep those that are checks of the checklist, and remove repeats (for example `exp-11-input-parity/run.py`). "11/11" means the model asked for each of the eleven checks at least once.
- **A call counts whatever came back.** The call is recorded before its result exists. A call refused by an approver hook or by Claude Code's allowlist would still be in the trace. A misspelled name is recorded too, but it matches no check and so is not counted.
- **There is no event for "accepting" a result.** The model does not acknowledge a tool output. Whether it used one shows only in what it does next:
  - **Later calls.** The checks are dispatched because the **entry point's body**, delivered as the result of an earlier `Skill` call, lists them. A dispatch count is therefore indirect evidence that the model followed that one result. In the same way, "reach" (a check calling `classify-panels`) is evidence that it followed the check's body.
  - **The answer.** Whether it applied a check's criteria is measured by scoring the answer, not by dispatch.
- **A complete answer does not mean the check was dispatched.** A session can fill in a check's fields from the schema alone, without calling the check (the failure mode exp-03 names). Dispatch catches this because it counts calls, not answers.

### The gap between providers

In our comparisons so far, OpenAI models invoked every check a checklist names, and Claude sometimes skipped some (the partial dispatch seen in exp-08 and exp-11). In the terms above: on Claude, some checks listed in the entry point's body never got a `tool_use` block. The two runtimes differ in the model **and** in each row of the table in section 5, so a comparison between them can't attribute the gap to the model. Gemini through ADK has not been measured yet: in the smoke runs of December 2026, one `fig-checklist` session per host, all three hosts invoked all eleven checks, and only `openai-sdk` reloaded `classify-panels` after every check (`docs/explorations/smoke-matrix.md`). One session per host is not a measurement.

**Where the skill body goes is unlikely to explain the gap.** A check that is skipped is a call the model did not write after reading the **entry point's** body. It happens before any check's body is delivered, so how check bodies are delivered cannot cause it. How the entry point's body is delivered could matter, but each runtime delivers it the way its vendor's rules expect (section 6): OpenAI under explicit delegation from the system instructions, Claude Code in a user turn. Neither should be discounting its skills. Better candidates are what the model reads before it calls:

1. **The `Skill` description.** Ours tells the model to call `Skill` whenever a skill is mentioned, and the model reads it on every turn. Claude Code's tells it to pick one skill for the user's task (section 3). A checklist needs the opposite: eleven calls, each prompted by another skill. Section 8 develops this.
2. **The catalogue's position and preface.** Ours is in the system instructions and says a call returns the skill's full instructions. Claude Code's is a reminder in the user turn, under a system prompt written for a coding agent.
3. **Where `CLAUDE.md` sits.** It is system instructions on OpenAI and a user-side reminder on Claude Code.
4. **The model itself**, which is what a comparison between providers sets out to measure.

**How to separate them.** Run Claude in our own loop: an Anthropic-API provider that mirrors the `openai-sdk` host's tool, with the same catalogue, tool description and `CLAUDE.md`, and with the skill body delivered as Anthropic advises (section 6). Then:

- Claude in our loop against Claude in Claude Code holds the model fixed and measures the runtime.
- Claude in our loop against OpenAI in our loop holds the runtime fixed and measures the model. The one remaining difference, where the body goes, follows each vendor's own rules, as described in section 6.
- In our loop, the skill body inside the tool result can be tested against the body as a separate user message, on each provider, with nothing else changed. On Claude this tests Anthropic's warning directly.

A cheaper first step is to give the OpenAI host a neutral `Skill` description and see whether OpenAI's dispatch drops below 100%. Each of these changes what is measured, so it belongs in an experiment arm, not in the defaults.

## 8. A custom `Skill` tool for Claude

Claude Code's built-in `Skill` seems to be picked up less than our custom tool is by OpenAI models. That is less paradoxical than it looks: the two tools are described for different jobs.

### On the Messages API

An Anthropic-API provider would define `Skill` as a custom tool, just as the `openai-sdk` host does, and answer the call as Anthropic advises (section 6):

```python
response = client.messages.create(
    model="claude-sonnet-5-5",
    max_tokens=16000,
    system=CLAUDE_MD + "\n\n## Skills available to you\n\nInvoke any of these with the `Skill` tool. ...\n- `classify-panels`: ...",
    tools=[{
        "name": "Skill",
        "description": "Invoke a skill by name and receive its instructions. Use this whenever "
                       "the instructions you are following mention another skill.",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "The skill to invoke."}},
            "required": ["name"],
            "additionalProperties": False,
        },
        "strict": True,  # the input is guaranteed to match the schema
    }],
    tool_choice={"type": "auto"},
    output_config={"format": {"type": "json_schema", "schema": LEAF_SCHEMA}},
    messages=conversation,
)
```

- **The call:** `{"type": "tool_use", "id": "toolu_…", "name": "Skill", "input": {"name": "figure-legend-check"}}`, with `stop_reason: "tool_use"`.
- **The answer:** `{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_…", "content": "Loaded skill: figure-legend-check"}, {"type": "text", "text": "<SKILL.md body>"}]}`.
- **How Claude sees the tool:** Anthropic builds a special system prompt from the tool definitions and the `system` text. Its wording is not published, as with OpenAI's hosted models (section 2).
- **`tool_choice` cannot force the call.** Claude Sonnet 5.5 and Opus 5.5 reject `any` and `tool` with a 400, so `auto` is the only setting. Forcing would make dispatch meaningless as a measurement anyway.

### Why it may be picked up more reliably

1. **Anthropic recommends descriptions that say when to call a tool.** Its guidance on tool definitions (the Claude API skill bundled with Claude Code 2.1.346, `shared/tool-use-concepts.md`) says to "be prescriptive about *when* to call it", and adds: "On recent Opus models, which reach for tools more conservatively, trigger conditions in the description give measurable lift in should-call rate." Our description does exactly that.
2. **The built-in description points elsewhere.** It tells the model to pick a skill when "the task at hand" matches one (section 3). That is one choice per user task. A checklist needs eleven calls, each prompted because another skill names a skill, and in Claude Code that instruction comes only from `CLAUDE.md`, in a user-side reminder.
3. **No competing framing.** In our own loop the system prompt is our text, not a long prompt written for a coding agent.

So the built-in tool is tuned to choose one skill per task, and our custom tool is described for chaining skills together. That difference alone could explain part of the gap in section 7.

### Inside Claude Code: possible, with a catch

The Agent SDK can serve a custom tool from the harness's own process, through an in-process MCP server (`@tool` and `create_sdk_mcp_server` in `claude_agent_sdk`), with the built-in `Skill` removed. Two catches:

- The tool's name becomes `mcp__<server>__<tool>`, so `SkillTraceRecorder`, which matches `Skill`, would have to change.
- An MCP tool can only answer with a tool result, so the skill body would arrive **inside** `tool_result`, where Anthropic says instructions "might be ignored or flagged". This would fix the description and break the delivery.

The Messages-API provider has neither problem: it controls both the description and the delivery.

### What would settle it

Claude on the Messages API with our description, against Claude in Claude Code with the same skills. The model stays fixed, and only the tool's description and the framing around it change. A custom tool is likely, not certain, to be called more reliably: the model is still a variable, and `auto` guarantees nothing.

## 9. Seeing what a session received

The harness never sees Claude Code's messages. The CLI writes its transcript under `CLAUDE_CONFIG_DIR`, which `session_options()` points inside the runtime, and the runtime is deleted at teardown. To read what a `claude-sdk` session got, keep the runtime (`runtime_session(..., keep=True)`) and open the `.jsonl` transcript under its agent home. The blocks shown in section 3 are copied from such transcripts.

The other two hosts keep no transcript on disk. On `openai-sdk` the request is ours (`_system_prompt`, `_skill_tool_schema`), so its text can be read in the code. On `google-sdk` ADK adds its guidance and catalogue when the request is built; section 4 quotes them from its source.

## Sources

- Anthropic, [Mitigate jailbreaks and prompt injections](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/mitigate-jailbreaks)
- OpenAI, [Model Spec, version of 29 October 2026](https://model-spec.openai.com/2026-10-29.html), "Follow all applicable instructions" and "Ignore untrusted data by default"
- OpenAI, [Improving instruction hierarchy in frontier LLMs (IH-Challenge)](https://openai.com/index/instruction-hierarchy-challenge), 10 March 2026
- Wallace et al., [The Instruction Hierarchy: Training LLMs to Prioritize Privileged Instructions](https://arxiv.org/abs/2404.13208), 2024
- OpenAI, [harmony response format](https://cookbook.openai.com/articles/openai-harmony), for the rendering of function tools in section 2
- Anthropic, the Claude API skill bundled with Claude Code 2.1.346 (`shared/tool-use-concepts.md`), for tool descriptions and `tool_choice` in section 8
- Claude Code 2.1.346, the built-in `Skill` tool's description, as shown to the model in an interactive session (sections 3 and 8)
- Google, Agent Development Kit 2.16.1, `google/adk/tools/skill_toolset.py` (`_build_skill_system_instruction`, `LoadSkillTool`), for section 4
