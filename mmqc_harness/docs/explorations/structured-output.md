# The answer constrained to the schema: exploration findings

Pan-provider plan, Milestone 2, step 3; read for gate 2A. Script:
[`structured_output.py`](structured_output.py), which runs one session
through `run_session`, so the outcome, trace and audit are those of a real
run. Run 2026-12-14, `openai-agents` 0.27.0 and `google-adk` 2.16.1 (AI
Studio key), one check of `fig-checklist` (`plot-axis-units`, which invokes
`classify-panels`) on the smoke figure. Public material only. One session per
row: these show what each mechanism does, not how often.

## Seen

| | `openai-sdk`, `output_type` | `google-sdk`, Gemini's `response_json_schema` | `google-sdk`, ADK's `output_schema` |
|---|---|---|---|
| Model | `gpt-6.1-sol` | `gemini-3.8-flash` | `gemini-3.8-flash` |
| Skills loaded first | `plot-axis-units`, `classify-panels` | `plot-axis-units`, `classify-panels` | `plot-axis-units`, `classify-panels` |
| Other tool calls | none | `load_skill_resource("references/")` | `load_skill_resource("references/my_doc.md")`, `set_model_response` |
| Turns, time | 3, 29 s | 4, 53 s | 5, 59 s |
| Tokens in / out (thinking) | 17.1k / 1.3k (0.03k) | 19.8k / 8.0k (6.4k) | 16.9k / 8.9k (7.9k) |
| Outcome | **answer**, valid | **answer**, valid | **invalid_answer** (`schema`): a `panels` key, no `outputs` |

## Findings

| Question | Finding |
|---|---|
| Our JSON Schema on the Agents SDK | `output_type` takes an `AgentOutputSchemaBase`: ours returns the JSON Schema as is, `strict` when the schema allows it, and passes the answer on as text, so `run_session` validates it as on every host. All 62 schemas in mmQC's checklists are strict-compatible (`_is_strict_compatible`), so the non-strict case does not arise today; the SDK would send `strict: false` (source). |
| Skills, then the answer (OpenAI) | The SDK keeps running tools while the model calls them and takes the first message without a tool call as the answer: the `Skill` calls came first, then the typed answer. |
| A refused answer (OpenAI) | Not seen live. The SDK raises `ModelRefusalError` (source, `run_internal/turn_resolution.py`). The host maps it to no answer, `terminal_reason: "refusal"`, with the refusal text as an event. |
| `output_schema` with tools on ADK | ADK pairs a schema with tools natively only on Vertex AI (`gemini_output_schema_and_tools`). On AI Studio it adds a `set_model_response` tool and an instruction of its own ("you must provide your final response using the set_model_response tool"). **With a JSON Schema given as a dict, that tool's parameter is an untyped `response: object`**: the model never sees our schema. Only a Pydantic model would give the tool typed parameters. Seen: the answer had the wrong shape. |
| Gemini's own constraint, beside tools | `GenerateContentConfig(response_mime_type="application/json", response_json_schema=schema)`, set by the host, not through `output_schema` (ADK refuses `response_schema` in the config but not `response_json_schema`). The model still called `load_skill` before answering, and the answer was valid JSON in the schema. On AI Studio, with `gemini-3.8-flash`. google-genai logs a harmless warning when a response holds function calls and no text. |
| Fallback (no constraint) | Not needed on either host. Without it, Milestone 1's smoke runs answered in the wrong shape on both, and Gemini fenced its JSON. |
| Stray `load_skill_resource` | Gemini twice asked for a resource our skills do not have: `references/`, and `references/my_doc.md`, the example path in ADK's own tool description. It cost a turn each time and changed nothing. |

## Proposal for gate 2A

- **`openai-sdk`:** the schema as `output_type` (`AgentOutputSchemaBase`,
  strict when possible), validated by `run_session`. A refusal is no answer
  with reason `refusal`.
- **`google-sdk`:** Gemini's `response_json_schema` in the generation
  config, beside the `SkillToolset`, not ADK's `output_schema`: ADK's route
  on AI Studio does not send the schema. The same setting works on Vertex
  AI, so the platform stays configuration.
- **No fallback** on either host for now. A schema either host cannot take
  would fail visibly (`invalid_answer`), not silently.
- **Open:** the stray `load_skill_resource` calls. They come from ADK's own
  tool description; the tool could be filtered out too (our skills have no
  resources), but gate 1B kept it, and the orientation names it.
