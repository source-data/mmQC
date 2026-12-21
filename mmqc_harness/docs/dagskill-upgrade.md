# Moving dagskill to the pan-provider harness

*For dagskill's maintainers and its coding agent. mmQC, December 2026. dagskill pins mmQC `656e042` (`mmqc-harness[claude]`, branch `harness-web-access`). Tag `mmqc-harness-v0.1.0` (`ca94c9c28`) is that commit merged into `agentic` with one runner fix, and it stays available. Move to 0.2.1, tag `mmqc-harness-v0.2.1`: 0.2.0 with the fix for sessions started on several threads at once (dagskill's import-race note), after which `dagskill.run.import_host` is no longer needed. Then to 0.3.0, tag `mmqc-harness-v0.3.0` (section 0).*

The harness now runs a session on three hosts (Claude Code, the OpenAI Agents SDK, Google's ADK), has a PubMed server of its own, and names its public interface. dagskill's next experiments use this release; dagskill changes to fit it, not the other way round. This note lists what dagskill has to change, what is still private, what switching PubMed servers changes for an experiment, and what dagskill can now do.

## 0. Moving to 0.3.0: grounding, and `web=True` removed

*Tag `mmqc-harness-v0.3.0`. Everything below section 0 is the move to 0.2.1, done first.*

**What breaks.** `web=True` raises. Write `web=("WebSearch", "WebFetch", "pubmed-anthropic")` where dagskill means it: the same tools, the same options and the same cache key, so a running series continues. Every grant is now a name.

**Granting the grounding search.** `web=("grounding",)`, alone or with `"pubmed"`, gives a session `ask_web` on all three hosts, through our grounding server (extra `grounding-server`, `ANTHROPIC_API_KEY`). One server per run, as for PubMed:

```python
from mmqc_harness import GroundingSettings
from mmqc_harness.mcp_servers.grounding import grounding_server

with grounding_server(cache_dir=Path("cache/grounding"), run_budget_usd=5.0) as grounding:
    with runtime_session(checklist, entry, content, web=("pubmed", "grounding"), provider=provider,
                         date_limit="2024/03/20",
                         grounding=GroundingSettings(excluded_works=({"title": title, "doi": doi},),
                                                     on_excluded="withhold")) as layout:
        answer, trace, audit = await run_session(layout, provider=provider,
                                                 servers={"pubmed": pubmed, "grounding": grounding})
```

- **Name the manuscript under review** in `excluded_works`, by title and DOI, and its preprint if it has one. Nothing is excluded by default: the harness does not know what the manuscript is. An answer resting on an excluded work is withheld (`on_excluded="withhold"`) or returned with the match named (`"flag"`); either way the record says which work, where.
- **The date limit binds PubMed only.** No web search holds one: with both granted, the web can still carry what came after `date_limit`.
- **What leaves.** Each question goes to Anthropic's API and its web search, which may run outside the EU. What a question may contain is dagskill's rule to set (G4): the built-in skill asks for one self-contained fact and no text from the manuscript, and the record keeps every question sent.
- **A skill's `needs: [grounding]` does not grant it**, unlike `needs: [pubmed]`: the excluded works are the caller's, and a grant made by a skill would come without them. Grant it in `web=`.
- **Records.** `intermediates/grounding.jsonl`: each question, the controls applied, the API's responses, the answer the session read, whether it was cached, and its cost. `recording_web` is not needed for it.
- **Tool names.** `mcp__grounding__ask_web` on `claude-sdk`; `ask_web` on the other two.

**Writing skills that invite its use.** The grant stages `builtin-grounding-search`, and the default orientation tells the session to load it first; a first `ask_web` before it is refused once. dagskill's own skills should say *what* to check on the web, not how to search:

- name the fact the check needs ("whether the two cell lines come from different donors"), not a query;
- say what to do when it is not found: not found is not false;
- ask for the page and the quote behind each fact the answer uses, so a reviewer can check it;
- a skill that names `builtin-grounding-search` must declare `needs: [grounding]`, as for PubMed's skill (`validate_skills` refuses it otherwise). Here the declaration grants nothing: grant `"grounding"` in `web=`.

`docs/explorations/grounding-smoke.md` shows the four smoke sessions, one per host and one with PubMed, on a fixture that needs one fact checked; `docs/explorations/grounding-check.md`, the server on 23 questions, including leakage.

## 1. What breaks, and the change

| dagskill today | in the new release | change |
|---|---|---|
| `provider="openai"` (`run.py`'s `run_one`; `stage_set` writes `models: {"openai": …}`) | our OpenAI loop is removed | `provider="openai-sdk"`, and stage `models: {"openai-sdk": …}`. Same `Skill` tool, catalogue and skill delivery, on the OpenAI Agents SDK; `reasoning_effort` as before. Extra `openai-sdk`. |
| `from mmqc_harness.session import _claude_sdk_client`, wrapped by `stopping_on_refusal` and `recording_web`; tests patch `session._claude_sdk_client` | moved | `session_client("claude-sdk")` (public) returns it; it is also `mmqc_harness.hosts.claude_sdk.claude_sdk_client`. Same signature, `(parts, options)`, so both wrappers work unchanged. Tests patch `mmqc_harness.hosts.claude_sdk.claude_sdk_client` (looked up when a session starts), or pass the fake as `client=`. |
| `web=("pubmed",)` for Anthropic's PubMed server (`run.py`'s docstring, `tests/test_web.py`) | `"pubmed"` is now our server | `web=("pubmed-anthropic",)` keeps Anthropic's. `web=True` is unchanged in 0.2: `WebSearch`, `WebFetch` and Anthropic's server, with the same options (0.3.0 removes it: section 0). |
| `mmqc-harness[claude]` | each host is an extra | `mmqc-harness[claude,openai-sdk,google-sdk,pubmed-server]`, or the subset used. |

`provider=` is required on every `run_session`, with no default; dagskill already passes it.

## 2. Private names to stop using

dagskill also imports names outside the public interface (what the guide's reference lists). They stay internal, and a release can change them without notice:

- `mmqc_harness.session.ToolAuditLog` and `make_pretooluse_hook` (`tests/test_web.py`). Test through `run_session(..., approver=, client=fake)` instead: a refused call is in the audit's `calls` with its reason.
- `mmqc_harness.runtime.AGENTIC_FORBIDDEN_TOOLS`, `AGENTIC_MAX_BUFFER_BYTES`, `AGENTIC_PERMISSION_MODE` and `AGENTIC_SETTING_SOURCES` (`dialogue/runtime.py`). They describe the harness's sealed session, not dagskill's dialogue: copy the values the dialogue runtime needs into dagskill and own them there.

`mmqc_harness.render.render_anthropic` is documented in the guide's reference, so it is public.

## 3. Our PubMed server in place of Anthropic's

`web=("pubmed",)`, or `needs: [pubmed]` in a skill's front matter, gives a session our server, on all three hosts.

- **The date limit is the server's.** `runtime_session(..., web=("pubmed",), date_limit="2024/03/20")`. Every tool holds back records that entered PubMed after the limit: searches, metadata, related articles, citations, full text and MeSH. `web.pubmed_approver` checks only the search's dates, and is no longer needed for this. Keep `block_preprint_servers` for `WebFetch`.
- **A built-in skill comes with it.** `builtin-pubmed-search` (how to write queries, read results and cite them) is staged beside dagskill's skills. The session's first PubMed call made before the skill is loaded is refused once, with a reminder; later calls run. `builtin_skill_first=False` turns the reminder off, and `server_skills=False` leaves the skill out. dagskill's skills may not be named `builtin-…`, and a skill that names `builtin-pubmed-search` must declare `needs: [pubmed]`. `server_skills("pubmed")` returns the skill's text, for dagskill's rewrite agent to name but not rewrite.
- **Its results are different.**
  - Each tool returns compact JSON with a declared schema (`mcp_servers/pubmed/models.py`).
  - `publication_date` is a string, `"YYYY/MM/DD"`. `web.pubmed_ids` reads the year from a `publication_date` dict, so it would drop it; `pmid`, `pmcid`, `doi` and `title` are found as before.
  - Searches sort by publication date unless `sort="relevance"` is asked for. Anthropic's server defaults to relevance, whose order changes between identical requests.
  - Related articles come back as 20 scored records within the limit, where Anthropic's returns 100 raw links. No result carries Anthropic's "Important Legal Requirement" citation text; the built-in skill asks for attribution instead.
  - `docs/explorations/pubmed-side-by-side.md` compares the two servers on eleven of dagskill's own calls.
- **Records and replay.** Each session's calls, with every request sent to NCBI, are in `intermediates/pubmed.jsonl`. `recording_web` is then needed only for `WebSearch` and `WebFetch`. Answers are cached by request (`cache_dir=`), and an offline server replays them.
- **One server per run:** `with pubmed_server(cache_dir=..., record_dir=...) as pubmed:`, then `run_session(..., pubmed=pubmed)` for each session. A session given none starts its own. NCBI's key and contact email come from `NCBI_API_KEY` and `NCBI_EMAIL`.
- **Tool names.** On `claude-sdk` both servers are named `pubmed`, so `mcp__pubmed__*` and `web.PUBMED_PREFIX` still hold. On `openai-sdk` and `google-sdk` the tools have their own names (`search_articles`, …).
- **The audit's `grant`** records which server ran, its date limit, and the built-in skill's version and SHA-256. The session cache key does too.

**For a running series:** a session on our server is a different treatment from one on Anthropic's: different results, sort order, built-in skill and reminder. Finish a series ("search how", for example) on the server it started with (`"pubmed-anthropic"`), or compare the two in an arm of its own.

## 4. What dagskill can now do

- **Run its skill sets on GPT and Gemini**, with the same `ExampleContent`, PDFs included. `provider="openai-sdk"` resumes the `openai-models` plan on a supported host. On `provider="google-sdk"`, skills reach the model through ADK's own `load_skill`, with ADK's own instruction text, which is a different mechanism (`docs/skill-invocation.md`, section 4). dagskill's orientations name `Skill`, so a Gemini session needs a variant that names `load_skill`. The 18 MB document ceiling applies on `claude-sdk` only.
- **PubMed on all three hosts**, date-limited in every tool, recorded and replayable: the knowledge-search arms can run on GPT and Gemini, and a run's PubMed answers can be replayed.
- **Name the built-in search skill** in skills the rewrite agent writes, with `needs: [pubmed]`.
- **Read why a session failed** from `AnswerFailure.outcome` (`no_answer`, `invalid_answer`) and the audit's `outcome`, rather than from a `ValueError`'s text. `AnswerFailure` is a `ValueError`, so `run_one`'s handler still catches it.
- **Know exactly what a session had** from the audit's `grant`: skills, servers, vendor tools, date limit, built-in skills, and anything dropped (Anthropic's server, when ours is granted too).
- **Compare tokens across hosts.** Each turn records its model and tokens on every host; cost in dollars is on `claude-sdk` only.

## 5. Unchanged

`orientation=` and `instruction=`, `document` parts, `web=True` (until 0.3.0: section 0), the refusal-fallback events and the document ceiling on `claude-sdk`, the skill trace, and `validate_skills`, `load_model_defaults`, `effective_session_options` and `runtime_session`.

## 6. Suggested order

1. Move the pin to the tag `mmqc-harness-v0.2.1`. Rename the provider, replace `_claude_sdk_client`, set the extras, write `"pubmed-anthropic"` where Anthropic's server is meant, and move off the private names (section 2). Run dagskill's tests.
2. Run one smoke session per host dagskill will use, as mmQC did (`docs/explorations/smoke-matrix.md`).
3. Decide, experiment by experiment, whether to move to our PubMed server; a new arm is the place to start.
