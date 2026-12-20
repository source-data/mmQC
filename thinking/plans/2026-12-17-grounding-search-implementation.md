---
title: A grounding search for every host (pan-provider phase 2) — implementation plan
date: 2026-12-17
status: draft
---

# A grounding search for every host (pan-provider phase 2) — implementation plan

**Goal:** a session on any of the three hosts (`claude-sdk`, `openai-sdk`,
`google-sdk`) can check what it knows by asking a question of the web, and
gets back an answer whose statements carry the quotes they rest on. It is
one tool, `ask_web(question)`, on an MCP server of our own, run and granted
by the harness the way our PubMed server is.

**Background:** the reasons and the choices are in
[`2026-12-16-phase-2-web-search.md`](2026-12-16-phase-2-web-search.md):
what the search is for, the three backends compared, Google's terms, and
decisions G1 to G6. This plan is the schedule. Its draft steps there are
replaced by the milestones below. The demo behind G1 and G3 is
`notebooks/web-search-demo.ipynb` (parts 2, 5 and 6).

**Settled before this plan (Thomas, 2026-12-16):**

- The backend is Anthropic's web search on the Messages API, tool
  `web_search_20250305`. `_20260318` returned no citations in 6 answers of
  6 (demo, part 6).
- Literature stays with our PubMed server; this server does not search
  papers.
- The interface names no vendor, so OpenAI's `web_search` can be added
  behind it later (for instance if the search must run in the EU).

**Scope:** `mmqc_harness` in this repository: a new server package, the
harness's handling of our servers, the three hosts, the docs. When a
session asks is up to the callers' skills.

**Non-goals:**

- a fetch tool (G5: left out for now);
- OpenAI or Google as backends;
- a store of domain questions and its matching (parked: phase 2 plan,
  "Parked");
- EU processing of the search (not required: Thomas, 2026-12-18);
- measurements: the check in Milestone 2 is read with Thomas, not scored;
  anything larger is an experiment with its own preregistration.

## Delivery order

| # | Milestone | Leaves behind |
|---|---|---|
| 0 | Decisions and the question set | gate 0A passed; a question set with expected answers |
| 1 | The grounding server | `mmqc-grounding-server`: `ask_web` on Anthropic's web search, with records, a cache, blocked domains, the leakage check and a cap on calls; tested offline |
| 2 | The check on the question set | the server's answers read with Thomas; the default model settled (gate 2A: Sonnet 5.5) |
| 3 | Our servers, generalised | the harness runs any server of ours the way it runs PubMed, with PubMed's options and cache keys unchanged |
| 4 | Grounding on the three hosts | `"grounding"` granted by name on every host, with its built-in skill |
| 5 | Callers, documentation, release | mmqc-harness 0.3.0, `dagskill-upgrade.md`, the guide |

Milestone 3 does not depend on 1 and 2 and can be done beside them.
Milestone 4 needs 2 and 3.

## Gate protocol

As in phase 1
([2026-12-13](2026-12-13-pan-provider-harness.md#gate-protocol)):

- Every milestone ends with an automatic gate: the full suite,
  `uv run pytest`, in `mmqc_harness` and in mmQC.
- A human gate is a stop point. It names a **decision**, an **artifact**
  handed over to decide it, and what it **blocks**.
- Each decision is recorded under its milestone as it happens.
- A live call spends money. Each milestone says what it expects to spend;
  more needs Thomas's agreement first.

| Gate | Sits before | Decision |
|---|---|---|
| 0A | any code | Passed 2026-12-18: G2, G3, G5 to G10 decided, G4 deferred, residency confirmed |
| 1A | the server's first live call | The inner model's prompt (a prompt the sessions depend on, reviewed as a skill is) |
| 2A | Milestone 4 | Passed 2026-12-20: Sonnet 5.5 at medium effort by default (G2 revised); the leakage check accepted; quotes passed on as they come; prompt v2; `max_uses` 5; no retry on refusal; records committed, cache not |
| 4A | any session using the skill | Passed 2026-12-20: `builtin-grounding-search` v1, the grounding orientation files, `GroundingSettings` |
| 4B | the release | Passed 2026-12-20: a first `ask_web` call is refused until the skill is loaded, once per session, as for PubMed |
| 5A | the release | Is the public interface the one dagskill should move to? |

---

## Milestone 0: Decisions and the question set

**Leaves behind:** the decisions that the server's code depends on, and the
questions it is checked on.

**Steps:**

1. **Gate 0A: decisions** G2 to G10 of the phase 2 plan, "Decisions for
   Thomas". Decided (2026-12-17 and 18), in short:
   - G2: Haiku 5.5 inside the tool by default, configurable;
   - G3: blocked domains, excluded works and withhold-or-flag all set by
     the caller, none by default, all in the grant record;
   - G4: deferred; questions and their rules come from dagskill;
   - G5: no fetch tool for now;
   - G7: the grant is `"grounding"`;
   - G8: excluded works named by title and DOI by any caller, through
     `assemble_runtime` (name to confirm), sent as a header, recorded with
     the grant and in the cache key;
   - G9: the cap set by the caller, per session and per run;
   - G10: no date limit for `grounding`; `date_limit` stays PubMed's.
   - G6: `web=True` removed (Milestone 5);
   - residency: the search need not run in the EU.
2. **The question set.**
   - dagskill's factual web queries (plan, "What dagskill's sessions
     searched for"), rewritten as questions;
   - a small list of domain questions, the pitfalls a reviewer would
     check (drafted; test material only);
   - 3 to 5 questions whose answer is in a known preprint or its published
     version, with the title and DOIs to exclude, to test leakage;
   - each with an expected answer where one is known.

   About 30 to 40 questions, kept as a file under
   `mmqc_harness/docs/explorations/grounding-check/`.

**Spend:** none.

---

## Milestone 1: The grounding server

**Leaves behind:** a grounding MCP server of our own, tested offline, with
one live test opt-in.

**Steps:**

1. **Where it lives.** `mmqc_harness.mcp_servers.grounding`, installed
   with a `grounding-server` extra (`mcp`, `anthropic`), runnable as
   `mmqc-grounding-server`. Laid out as the PubMed server is: `server.py`,
   `models.py`, `manager.py`, a `skills/` folder, `README.md`.
2. **The backend interface.** One method: a question and the session's
   settings in, a result out (below). The only implementation, `anthropic`,
   makes one Messages API call:
   - tool `web_search_20250305`, a small `max_uses` (proposed 3), the
     session's blocked domains;
   - the inner model's system prompt (gate 1A), and the question. No
     manuscript, no skills, no other tools: the barrier against prompt
     injection;
   - the model set by the caller (`--model`, Haiku 5.5 by default, G2; Sonnet 5.5 since gate 2A),
     with its `effort`;
   - `stop_reason: "pause_turn"` continued until the turn ends;
     `"refusal"` returned to the session as a failure it can read, and
     recorded.
3. **The result,** declared in `models.py` (`SCHEMA_VERSION` 1), with its
   text and structured copies identical, as PubMed's:
   - the answer in segments, one per sentence. The API cuts its answer at
     each cited phrase; the pieces are joined back into sentences, each with
     the citations of its pieces (URL, title, quote), or marked as having
     none (Thomas, 2026-12-18: "try and then we see if it is better"). The
     record keeps the pieces;
   - every source returned (URL, title, `page_age`);
   - the queries the inner model sent;
   - the backend, model and tool version;
   - whether the answer was withheld, and why.

   Quotes are passed on as they come, markdown and all. Whether to strip it
   is decided at gate 2A, from what the sessions do with it.
4. **Blocked domains (G3).** Only those the caller gives, from the
   session's header; none by default. The package offers a named list of
   preprint servers and review sites for a caller to pass. They are sent
   to the API, and the returned sources are checked against them
   afterwards too: a cited page on a blocked domain withholds the answer
   (the caller asked for the block), an uncited one is dropped from the
   sources, and both are recorded.
5. **The leakage check (G3, G8).** Each source's title and URL, and each
   quote, are compared with the session's excluded works: their DOIs (in a
   URL, a `doi.org` link or a quote) and their titles (normalised, fuzzy).
   It runs only when the caller names excluded works. On a match the
   answer is withheld or flagged, as the caller set (no default), and the
   match is recorded. A withheld answer reaches the session as a result
   saying a source was an excluded work; a flagged one carries the flag.
6. **Session headers,** as PubMed's: `Mmqc-Session` (where its record
   goes), plus the excluded works (G8), the blocked domains and the cap
   (G9); no date limit (G10). The model sees none of them.
7. **Records and cache.**
   - Each call goes to `<record dir>/<session>/grounding.jsonl`. It holds
     the question, the full API response less the `encrypted_content`
     blobs (which only Anthropic can read), the result, the leakage
     verdict, tokens, searches and cost. No key.
   - A cache keyed on the question, model, tool version, prompt version and
     blocked domains. `--offline` serves only the cache.
   - The cache stores the search's answer before the checks, which run on
     every call: one cached answer serves sessions with different excluded
     works, and the excluded works are not in its key.
8. **The cap (G9),** counted per session and per run in the server.
   Requests to the API are limited in number at once (proposed 8), so a
   run of 38 sessions queues instead of hitting rate limits.
9. **Failures** come back to the model as results it can read: over the
   cap, withheld, API errors after retries with backoff (429, 5xx,
   overloaded), refusals.
10. **Tests.**
    - Offline, on recorded API responses (`tests/fixtures/grounding/`,
      recorded by a script as PubMed's are), with no key in them. They
      cover segments and citations, the leakage check (a match withholds;
      removing the check makes a test fail), blocked domains, the cap,
      `pause_turn`, a refusal, the cache, and the record.
    - An HTTP round trip that carries the session headers.
    - One live test, opt-in (`MMQC_GROUNDING_LIVE=1`): one question, one
      search.
11. **Gate 1A: the inner model's prompt.** Drafted with the server and
    handed to Thomas before the first live call. It says: answer from the
    search results only; cite every statement; say when the results do not
    settle the question; no advice beyond the question.

**Automatic gate:** the suite, offline.

**Spend:** recording the fixtures and the live test, under $1.

---

## Milestone 2: The check on the question set

**Leaves behind:** the server's answers on the question set, read with
Thomas, and the decisions they settle.

**Steps:**

1. **Run the server directly** on the question set, through MCP, with no
   session around it: one pass with Haiku 5.5 (the default, G2) and one
   with Opus 5.5 inside the tool. That Haiku 5.5 accepts web search is
   confirmed in Milestone 1's live test.
2. **The quote check** of the demo's part 6, on every cited page we can
   fetch, to see if the quotes hold beyond three questions.
3. **The leakage questions** run with and without their excluded works,
   so that a leak the check catches shows up.
4. **The write-up,** `docs/explorations/grounding-check.md`, with its
   script. For each question it shows the answer, its segments and quotes,
   the expected answer, and leakage. Per model: tokens, cost and latency.
5. **Gate 2A.**
   - Is Haiku 5.5 the right default inside the tool, and at what `effort`?
   - Does the leakage check catch what it should, and withhold nothing
     else?
   - Are the quotes passed on as they come, or with the markdown removed?

   Passed 2026-12-20; decisions under "Decisions recorded".
6. **After the gate:** prompt v2 (a short answer; no advice; no claims
   beyond the sources), reviewed by Thomas before any live call, as at
   gate 1A; then the question set run again on Sonnet 5.5 with it.

   Done 2026-12-20 (Thomas: "approved, run the rerun on Sonnet"): v2 is
   the server's prompt; the rerun is in the write-up's last section.

**Spend:** about 40 questions on two models, roughly $3 to $5. Spent:
about $5.75 in all ($3.90 for the two passes, $0.07 live test, $1.29 for
the rerun on Sonnet 5.5, $0.44 for answers asked again by mistake).

---

## Milestone 3: Our servers, generalised

**Leaves behind:** the harness runs any MCP server of ours the way it runs
PubMed. PubMed's behaviour, options and cache keys do not change.

PubMed is wired in by name today:

- `LOCAL_PUBMED_URL`, `PUBMED_TOOLS`, `GRANTABLE_NEEDS` and
  `EXCLUSIVE_CAPABILITIES` in `runtime.py`;
- `run_session(pubmed=)` and `PUBMED_RECORD_FILENAME` in `session.py`;
- the PubMed toolsets in each host;
- the PubMed calls the built-in-skill approver recognises;
- the `pubmed` part of the cache key;
- the orientation variants `CLAUDE-pubmed.md` and
  `CLAUDE-google-sdk-pubmed.md`.

**Steps:**

1. **A registry of our servers.** Each entry gives:
   - its name;
   - its manager;
   - its tools;
   - its session headers;
   - its record file;
   - its built-in skills;
   - its part of the cache key;
   - whether a skill's `needs` may grant it.

   PubMed becomes the first entry. One placeholder URL per server
   (`<mmqc-pubmed-server>`, `<mmqc-grounding-server>`).
2. **One manager base.** The process start, the readiness check, the
   headers, the copy of the record and the stop move into a shared base
   class. `PubMedServer` keeps its name and its interface (public since
   0.2.0).
3. **`run_session`** takes the run's servers by name
   (`servers={"pubmed": ..., "grounding": ...}`). `pubmed=` stays, as a
   shorthand for the one entry.
4. **Hosts.** Each host's PubMed toolset becomes a toolset for any granted
   server of ours:
   - on `openai-sdk`, the audit wrapper;
   - on `google-sdk`, the callback that keeps one copy of the result;
   - on `claude-sdk`, `mcp__<name>`.
5. **The built-in-skill approver** works per server: a server's first call
   is refused until that server's skill is loaded, if its switch is on.
6. **Orientation.** The variants for "our servers only" name the granted
   servers in place of a file per combination, or one file per server
   joined. To decide in this step; the text is shown to Thomas before it
   ships.

   Decided 2026-12-20 (Thomas: "yes, one file per combination"): a file per
   combination, written whole and reviewed, found by the granted servers'
   names in registry order (`CLAUDE[-<host>]-<name>[-<name>...].md`). A
   combination without a file needs the caller's orientation, as any
   network grant other than PubMed alone did. Composing from per-server
   parts was tried: PubMed alone came out byte-identical on `claude-sdk`,
   not on `google-sdk` (hand-wrapped lines), and two servers joined read
   badly ("the `Skill` tool and PubMed's tools and the web search tool",
   two steps that both "Start by"). No new text in this milestone; the
   grounding files come with Milestone 4, beside its skill (gate 4A).

   The grounding files' "What you have" wording, approved 2026-12-20
   (Thomas: "yes, use that wording"; it names the tool the session sees,
   and says it cannot open pages itself). Grounding alone:

   > You have the `Skill` tool and `ask_web`, and no way to read files,
   > run commands, or list directories. You cannot open web pages
   > yourself: the only way to use the web is `ask_web`. You ask it one
   > question; it searches the web and answers with quotes from the pages
   > it read. Use it when a skill asks you to check something on the web.
   > If something was not sent to you and `ask_web` cannot find it, it is
   > not available.

   With PubMed:

   > You have the `Skill` tool, PubMed's tools and `ask_web`, and no way
   > to read files, run commands, or list directories. PubMed's tools
   > search the published literature: use them when a skill asks you to
   > look something up there. You cannot open web pages yourself: the only
   > way to use the web is `ask_web`. You ask it one question; it searches
   > the web and answers with quotes from the pages it read. Use it when a
   > skill asks you to check something on the web. If something was not
   > sent to you, is not in PubMed and `ask_web` cannot find it, it is not
   > available.

   On `google-sdk`, `load_skill` and `load_skill_resource` in place of
   the `Skill` tool. PubMed's own files keep "browse the web".
7. **Tests.** PubMed's tests pass unchanged. A test pins the options and
   cache keys of a `pubmed` session and of a `web=True` session to the
   values before this milestone (the `web=True` one is granted by name
   once G6 lands, with the same key). A fake second server granted on each host
   is offered its tools only, and audited.

**Automatic gate:** the suite, offline, with the pinned keys unchanged.

Passed 2026-12-20: `mmqc_harness` 263 passed, 2 skipped, and the 3 tests
that need ImageMagick's library failing as before; mmQC 982 passed. The six
pins (no network, `pubmed`, `web=True`, `needs`, and PubMed's default
orientation on `claude-sdk` and `google-sdk`) unchanged. The fake second
server (`tests/fixtures/echo/server.py`, registered in the tests only) is
offered its listed tool only on `openai-sdk` and `google-sdk`, audited,
its record copied. On `claude-sdk` the grant is `mcp__<name>`, the whole
server, as for PubMed: a server of ours must serve only its listed tools.

**Spend:** none.

---

## Milestone 4: Grounding on the three hosts

**Leaves behind:** `"grounding"` granted by name on every host, with its
built-in skill and its record beside the trace.

**Steps:**

1. **The registry entry.** `grounding` takes:
   - its manager (`grounding_server(...)` / `GroundingServer`);
   - its tool (`ask_web`);
   - its headers;
   - `grounding.jsonl`;
   - `builtin-grounding-search`;
   - a cache key part (schema version, model, tool version, prompt
     version, blocked domains, the excluded works' hash, withhold or
     flag, the cap).
2. **`assemble_runtime`** takes the blocked domains and the
   withhold-or-flag choice (G3), the excluded works (G8), the model (G2)
   and the cap (G9), each only if the caller gives it,
   recorded on the layout, in the audit and in the cache key. It refuses
   them without a `grounding` grant, as `date_limit` without `pubmed`.
3. **The built-in skill (gate 4A).** `builtin-grounding-search`, drafted
   and handed to Thomas before any session uses it. It covers:
   - when to ask: a fact the session is unsure of or needs to check (a
     cell line, a reagent, a method, a threshold);
   - how to phrase a question: one fact, self-contained (what a question
     may contain is the caller's rule, G4);
   - how to read the answer: segments without a quote are unsupported; a
     quote shows where a claim comes from, not that it is right;
   - how to report a source.
4. **Smoke runs:** one session per host on a fixture checklist that needs
   a fact checked (public material), with `web=("grounding",)`. One
   session with `("pubmed", "grounding")`, to see the two together.
5. **Gate 4B.** From the smoke runs' skill traces: do models load the skill
   unprompted? Is a first `ask_web` call refused until it is loaded, once
   per session, as for PubMed?

**Progress (2026-12-20):** steps 1 and 2 done, offline; step 3 drafted for
gate 4A. Choices made in them, for Thomas to confirm:

- the settings are one argument, `assemble_runtime(grounding=GroundingSettings(...))`
  (G8's "name to confirm"), refused without the grant; granted without it,
  the server's defaults;
- the server's own settings (model, effort, searches per question, prompt
  version and its SHA-256, tool) are on the layout and in the key, beside
  the plan's list; a server given to `run_session` that runs otherwise is
  refused, and one a session starts is started with them;
- the cap is always sent (10 unless set), so the key does not depend on
  the server's own default;
- the excluded works are in the audit's grant in full and in the key by
  their hash;
- a skill's `needs: [grounding]` does not grant it: the excluded works are
  the caller's, and a grant made by a skill would come without them;
- four orientation files (`grounding` and `pubmed-grounding`, each on the
  `Skill` hosts and `google-sdk`), with the wording approved at Milestone 3;
- the server names `builtin-grounding-search` in its instructions and in
  `ask_web`'s description, and offers it as an MCP prompt, as PubMed's does.

Gate 4A passed 2026-12-20 (Thomas: "yes, approved, run the smoke runs"):
the skill, the orientation files and the choices above. Step 4 done the
same day: four smoke sessions, each right, each loading the skill before
its first question (so the reminder never fired); about $0.30
([`grounding-smoke.md`](../../mmqc_harness/docs/explorations/grounding-smoke.md)).
Gate 4B passed 2026-12-20 (Thomas: "yes"): a first `ask_web` call made
before `builtin-grounding-search` is loaded is refused with a reminder, once
per session, as for PubMed; the switch is on by default
(`builtin_skill_first`). Milestone 4 done.

**Automatic gate:** the suite, with each host calling a local grounding
server offline (from the cache).

**Spend:** four smoke sessions, about $2.

---

## Milestone 5: Callers, documentation, release

**Leaves behind:** mmqc-harness 0.3.0, which dagskill can move to.

**Steps:**

1. **The mmQC runner** can grant `grounding` and pass the manuscript's
   title and DOI as excluded works, from the example's metadata.
2. **G6: `web=True` removed.** It raises, naming what it granted
   (`WebSearch`, `WebFetch`, `"pubmed-anthropic"`), each still grantable by
   name with the same cache key. mmQC's callers moved to names; the
   breaking change in the CHANGELOG and `dagskill-upgrade.md`.
3. **Documentation:**
   - the guide, section 4 (what a `grounding` grant brings and what is
     recorded; that it has no date limit, so with `pubmed` the limit binds
     PubMed only and the web can still carry what came after the date);
   - `session-records.md` (`grounding.jsonl`);
   - the server's `README.md`;
   - `dagskill-upgrade.md`, on granting `grounding` and writing skills
     that invite its use.
**Progress (2026-12-20):** steps 1 to 3 done.
- Step 1: the excluded works come from a file the caller passes (Thomas:
  "Caller passes a file"), `soda_mmqc run --web grounding --excluded-works
  works.yaml --on-excluded withhold`: each example, or its manuscript
  folder, mapped to its works, an empty list for none on purpose. A run
  with an example missing from it is refused before any session starts.
  One grounding server per run, as for PubMed.
- Step 2: `web=True` raises, naming its three names; the pinned key holds
  with the names.
- Step 3: the guide (sections 4 and 8), the README, `session-records.md`,
  the server's README, the CHANGELOG (under Unreleased) and
  `dagskill-upgrade.md` (a section 0 for 0.3.0).

4. **Gate 5A.** The public interface: `grounding_server`,
   `GroundingServer`, `servers=` and the registry's public names, in
   `mmqc_harness.__all__`.
5. **Release** 0.3.0: tag, push, and the soda-curation brief updated.

**Done (2026-12-20).** Gate 5A passed (Thomas: "yes, approve 5A, commit, tag and push 0.3.0"): public are `GroundingSettings` (in `mmqc_harness.__all__`), `grounding=` on `assemble_runtime` and `runtime_session`, `run_session(servers=)` with `pubmed=` kept, and `mmqc_harness.mcp_servers.grounding` (`grounding_server`, `GroundingServer`, `ask_web`, `models.AskResult`); the registry (`mmqc_harness.servers`), `LocalServer` and `default_orientation` stay internal. `WebSearch`, `WebFetch` and `pubmed-anthropic` stay grantable by name (G6). Released as 0.3.0, tag `mmqc-harness-v0.3.0`; the soda-curation brief names it.

**Automatic gate:** the suite.

---

## Risks

| Risk | Where it shows | What we do |
|---|---|---|
| The default model does not support web search, or answers badly | each change of default: the live test; Milestone 2 | another model by `--model` (gate 2A moved the default to Sonnet 5.5) |
| Quotes stop holding beyond the demo's three questions | Milestone 2 | the write-up says so; the skill tells sessions a quote is a hint |
| The leakage check withholds too much (a common title) or too little (a source under another title) | Milestone 2 | its threshold set from the leakage questions; withheld answers recorded, so they can be read |
| Sessions call `ask_web` far more than expected | Milestone 4 smoke runs | the cap (G9); its value revisited from the smoke runs |
| Anthropic's rate limits at concurrency 38 | Milestone 4, later runs | the limit on requests at once in the server; the cache |
| A question carries confidential text to Anthropic | every session | the caller's rules (G4, deferred to dagskill); the record shows every question sent |
| Generalising the servers changes PubMed's cache keys | Milestone 3 | pinned keys in a test before the refactor starts |
| Anthropic changes `web_search_20250305` or retires it | any time | the tool version is in the cache key and the record; the interface names no vendor |

## Decisions recorded

- **Gate 0A passed (Thomas, 2026-12-17 and 2026-12-18).** G2, G3 and G5
  to G10 decided, G4 deferred, residency confirmed. Thomas's words and
  the reasons are in the phase 2 plan, "Decisions for Thomas".
- **Gate 2A passed (Thomas, 2026-12-20).** "I accept all seven except the
  model: we should use sonnet 5.5, not haiku and not opus." From the check
  (`mmqc_harness/docs/explorations/grounding-check.md`):
  1. Sonnet 5.5 inside the tool by default (G2 revised), any model by
     setting; `effort` medium by default ("Thinking effort `medium` for
     Sonnet"; Sonnet 5.5's own default is high).
  2. The leakage check accepted as built.
  3. Quotes passed on and recorded as they come, markdown included.
  4. Prompt v2: a short answer, no advice, no claims beyond the sources
     (step 6).
  5. `max_uses` 5 (3 left f07, a four-part question, incomplete).
  6. A refusal is not retried: it reaches the assistant as a failure, with
     its `stop_details` recorded.
  7. The check's records committed; its cache not.
