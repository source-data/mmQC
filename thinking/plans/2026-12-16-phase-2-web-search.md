---
title: A grounding search for every host (pan-provider phase 2) — plan, draft
date: 2026-12-16
status: draft
---

# A grounding search for every host (pan-provider phase 2) — plan, draft

**Status:** a draft for thinking, not yet a schedule. The vendor facts
below were read from the vendors' own documentation and terms on
2026-12-16. They have not been tried with a key, and none of it is legal
advice.

**What the search is for (Thomas, 2026-12-16).** Agents should use web
search much more than they do, to ground what they know. dagskill may store
domain-specific *questions* to ask an agent, to tap its knowledge, and the
answers then need checking with a targeted search. The tool's job is to
check knowledge: a question goes in, and an answer comes out with the
sources it rests on.

**Settled (Thomas, 2026-12-16):**

- **Literature search is our PubMed MCP server** (phase 1, `"pubmed"`).
  It is not part of this phase.
- **Grounding search is a dedicated MCP server of our own.** It is
  available to the harness whichever provider drives the session, and is
  the same on every host. The hosts' built-in tools are not used for this
  (Claude Code's `WebSearch` included).
- **The services compared as its backend:** Anthropic's web search,
  OpenAI's `web_search`, and Google's Grounding with Google Search (table
  below).
- **The backend is Anthropic's web search (Messages API)** (Thomas,
  2026-12-16, "because it gives us some snippets that make the answer more
  or less trustable"). Each citation carries up to 150 characters of text
  from the page, and the answer comes in blocks with or without citations,
  so an unsupported statement can be told apart. OpenAI returns no text
  from the page, and Google's terms forbid the records. Google and OpenAI
  are out of this phase. `ask_web` keeps an interface that names no
  vendor, so OpenAI can be added later (for instance if the search must
  run in the EU). A quote shows what the page says, not that the page is
  right.
- **EU processing is not a requirement of the search backend.** Confirmed
  (Thomas, 2026-12-18): "residency outside EU is fine for search".
  Residency never covered the text a query carries anyway. A question
  written in a session may draw on the manuscript; what it may contain is
  the caller's rule (G4).
  The EU constraint on the model that drives the session (Claude on
  Bedrock, and the rest of phase 3) is unchanged. Because this search runs
  from our side, it works on those routes too.
- **Google is dropped as a provider of plain search results**: the Custom
  Search JSON API shuts down on 2027-01-01, and Vertex AI Search covers
  only sites we list (about 50 URL patterns for third-party sites). The
  earlier draft of this plan (same file, same day) has the details.

**Background:** phase 1 is
[`2026-12-13-pan-provider-harness.md`](2026-12-13-pan-provider-harness.md)
(mmqc-harness 0.2.1). The routes are discussed in
[`harness-own-vs-open-source.md`](../harness-own-vs-open-source.md).
Today's `web=True` is described in
[`harness-web-access.md`](../harness-web-access.md).

## What dagskill's sessions searched for

These counts are read from dagskill's session audits on 2026-12-16: 1,120
sessions with `WebSearch` granted, almost all in `set0-tools`.

- **Usage:** 41 `WebSearch` calls and 11 `WebFetch` calls, against 4,095
  PubMed searches. Agents rarely search the web unless a skill tells them
  to.
- **Most queries look for a paper,** often a preprint or a recent one.
  PubMed covers that need.
- **Some check a fact, which is this tool's job:**
  - AlphaFold's ipTM threshold;
  - whether HCT-15 and DLD-1 come from one patient;
  - a compound's off-target effects;
  - a gene's genome location;
  - a plasmid;
  - Review Commons' guidelines.
- **Every flagged web search found the preprint itself,** or its
  published version or its review page.

## The tool

- **One MCP server**, run by the harness like the PubMed server: one
  server per run, records in `intermediates/grounding.jsonl` (to the extent
  the backend's terms allow, see below), and a cache by request.
- **One tool**, `ask_web(question)`, returning:
  - the answer, in segments as the backend returns them, each with its
    citations (URL, title, quoted text), and the segments with no citation
    marked as such;
  - every source consulted (URL, title, a date where given);
  - the backend and model that answered, and the queries they issued.

  The session sees an answer with sources, not a list of hits. A second
  model writes that answer: a vendor model sits inside the tool, as in
  Claude Code's `WebFetch`. This is accepted: the tool's purpose is to
  check knowledge, and every backend compared works this way.
- **A barrier against prompt injection.** The inner model reads the pages.
  It is given only the question: no manuscript, no skills, and no tools
  beyond the search. The session never sees page text, only the inner
  model's answer and citations, plus at most 150 verbatim characters per
  citation with Anthropic. An injected page can still mislead the answer,
  but it cannot reach the session's tools or context directly.
- **Controls in our code, the same for every backend,** each applied only
  when the caller sets it (G3):
  - blocked domains, sent to the backend where it accepts them;
  - a check of the returned sources against the excluded works' titles and
    DOIs (G8), the answer withheld or flagged as the caller says (G3);
  - no date limit: no backend accepts one (see below), so none is set or
    recorded for grounding (Thomas, 2026-12-18); `date_limit` stays
    PubMed's;
  - none on what a question contains: that is the caller's (G4).
- **A built-in skill**, `builtin-grounding-search`, like
  `builtin-pubmed-search`. It covers when a web search helps (a fact the
  agent is unsure of or needs to check) and how to phrase a question.
- **Grant:** `"grounding"` in `web=` (G7), on every host.

## The three backends

This comparison led to the choice of Anthropic (see Settled above). It is
kept as the record of why.

| | Anthropic web search | OpenAI `web_search` | Google Grounding with Google Search |
|---|---|---|---|
| Called as | Messages API, tool `web_search_20260318` (or `_20250305` for the basic version), a Claude model answering | Responses API, tool `web_search`, a GPT model answering (reasoning models can also open pages and search within them) | Gemini on Vertex AI or the Gemini API, tool `googleSearch` |
| Domain control | `allowed_domains` **or** `blocked_domains` | `filters.allowed_domains` or `blocked_domains`, up to 100 (the TypeScript SDK omits `blocked_domains`) | `exclude_domains`, up to 2,000 per request; a stateful blocklist for more |
| Date filter | none stated | none stated | none stated |
| What we get back | answer with citations (URL, title, cited text up to 150 characters, verbatim from the page); results with URL, title, `page_age` and `encrypted_content`, which only Anthropic's API can read: Claude reads the page, the caller cannot, and the blob must be passed back unchanged in later turns | answer with `url_citation` annotations (URL, title, and the span of the answer each one supports, with no text from the page); the queries issued; every source consulted on request (`include: ["web_search_call.action.sources"]`); page text not returned (not stated otherwise); `external_web_access: false` for cache-only | answer with grounding metadata and Search Suggestions |
| Cost | $10 per 1,000 searches plus result tokens | $10 per 1,000 calls plus search tokens at the model's rate | Vertex pricing: to read; Web Grounding for Enterprise $45 per 1,000 prompts |
| Where it runs | Claude API, Claude Platform on AWS, Claude on Google Cloud (Anthropic-managed: all versions; Google-managed: basic version only); residency not stated | EU-region projects: processed in the EU (EEA and Switzerland) | EU residency for grounding: not confirmed (not read) |
| Display rules | "When displaying API outputs directly to end users, citations must be included" | "When your interface displays web results [...], you must show inline citations as prominent, clickable links" | display only with Search Suggestions, to the End User who submitted the prompt (an omission option exists under pricing conditions) |
| **Storage and reuse** | no restriction stated | no restriction stated | **restricted, see below** |

### Google's terms on storing and reusing grounded results

This comes from Google Cloud's Service Specific Terms, AI/ML section 20(k).
The Gemini API's Additional Terms say the same in substance.

- **No caching, analysis or learning.** Customer will not "cache, frame,
  syndicate, resell, analyze, train on, or otherwise learn from" Grounded
  Results or Search Suggestions.
- **No storing, with two exceptions.** No copying or storing, except for
  "up to two (2) years" to evaluate and optimise their *display*, or in an
  end user's chat history; or for the minimum time the law requires.
- **No modifying.** No modifying them or interspersing other content
  without Google's written permission.
- **Who may see them.** They are displayed only "to the End User who
  submitted the prompt", with Search Suggestions. Customers may choose not
  to display Search Suggestions under a pricing condition (standard
  pricing, under a million grounding prompts a day).
- **The terms survive termination.** Web Grounding for Enterprise
  (section 20(l)) has the same restrictions; only Google's 3-day logging
  clause is removed.

**Whether an agent is an "End User": the terms do not say.** They do not
mention automated or agentic use, and "display" is not defined.

On a plain reading, three things we need collide with the text, whoever
counts as the user:

- recording results for audit and replay is storing;
- a review built on them modifies and intersperses them;
- an agent reasoning over them is close to "analyze".

The 2-year exception is for display, not records. Using it would need a
written answer from Google, and even then the records and replay this
harness keeps on every tool would be at risk.

Anthropic's and OpenAI's documentation states no comparable restriction.
Their only rule is to show citations when outputs are displayed to end
users. Their usage policies and commercial terms have not been read for
this.

## Decisions for Thomas

- **G1. Backend. Decided (Thomas, 2026-12-16): Anthropic's web search.**
  Google and OpenAI are out of this phase (see Settled). Asking Google's
  account team about agent use with records is no longer needed for now.
  Still to check, on the question set (step 3):
  - **The quotes are on the pages.** Each citation's quoted text is found
    in the text of the page it cites, fetched separately. First tried on
    2026-12-17 (`notebooks/web-search-demo.ipynb`, part 6, three
    questions): every quote on a page we could read was on it, give or
    take the index's markdown (bold, escapes, `·` between fields, `...`
    where cut). 5 of 12 could not be checked (PubMed, NCBI Gene and OMIM
    refuse a script; pages built by JavaScript); those need the sources'
    APIs. A quote cut at 150 characters can stop before the words that
    support the claim. In one answer the quote showed a hedge the answer
    had dropped ("strongly suggest").
  - **The tool version.** Use `web_search_20250305`. On 2026-12-17,
    `_20260318` (which filters results by running code first) returned no
    citations, so no quotes, in 6 answers out of 6 (part 6, two runs).
  - **Residency. Confirmed (Thomas, 2026-12-18): "residency outside EU is
    fine for search".** The search runs on Anthropic's API, not in the EU
    (Bedrock has no web search).
- **G2. Which model answers inside the tool? Decided (Thomas,
  2026-12-18): "Haiku 5.5 configurable". Revised at gate 2A (Thomas,
  2026-12-20): Sonnet 5.5 by default, "not haiku and not opus", at
  effort medium.**
  - Gate 2A, after the check on the question set
    (`mmqc_harness/docs/explorations/grounding-check.md`): Haiku 5.5 and
    Opus 5.5 were both right on every question with a known answer, Opus
    at about 6 times the cost. Sonnet 5.5 is the default; it was not in
    the check, and runs `web_search_20250305` (live test, 2026-12-20).
  - Haiku 5.5 by default; the caller can name another model. The model is
    recorded with the grant and in the cache key.
  - The model named here is the one that runs the search: web search is a
    tool the API runs inside that model's call, so the model must accept
    `web_search_20250305`. The documentation lists no model it excludes,
    and Haiku 5.5 ran `web_fetch` in the demo's part 6; one call in
    Milestone 1 confirms it.
  - Cost: the demo, with Opus 5.5, read about 13,000 input tokens per
    search (about $0.05, plus $0.01 for the search). With Haiku 5.5 the
    tokens cost about $0.001, and the search fee dominates.
  - The check on the question set (implementation plan, Milestone 2)
    compares Haiku 5.5 with Opus 5.5, to confirm the default.
- **G3. Leakage, given no date filter anywhere. Decided (Thomas,
  2026-12-18): optional, configurable and explicit** ("Otherwise there
  are too many internal processing that happen in the dark").
  - Nothing is applied unless the caller sets it. No list or check is
    built into the server.
  - **Blocked domains:** the caller's list. The harness offers a named
    list of preprint servers and review sites (bioRxiv, medRxiv, Review
    Commons, Sciety, PubPeer and the like) for a caller to pass; it is
    never applied by default.
  - **Excluded works:** the caller's, by title and DOI (G8).
  - **On a match:** withhold the answer or flag it, as the caller says.
    No default: a caller who names excluded works also says which.
  - Every setting is in the grant record, so the audit shows each control
    a session ran under, and the absence of one.
  - Tried on 2026-12-16 (`notebooks/web-search-demo.ipynb`, part 5).
    Blocking domains removed every URL of the blocked sites on both APIs.
    Paths: OpenAI rejects them (`400 Invalid domain`). Anthropic excluded
    the blocked URL, but the same page came back under an older URL. So
    the check on sources must match by title or DOI, not by URL.
- **G4. What a question may contain. Deferred (Thomas, 2026-12-18).**
  - The questions come from dagskill: a test built on dagskill's gap
    analysis is to capture questions on domain-specific issues. Rules on
    what they may contain are dagskill's, as the caller.
  - The harness's part: send the question as given and record it in
    `grounding.jsonl`.
  - For now, a small list of such questions goes into the question set,
    as test material. Revisit when dagskill is further along.
  - A store of questions matched to the moment they apply is parked (see
    Parked).
- **G5. Fetch. Decided (Thomas, 2026-12-18): left out for now.** dagskill
  made 11 fetches in 1,120 sessions.
- **G6. `web=True` after this. Decided (Thomas, 2026-12-18): "remove
  web=True".** Every grant is named (`"pubmed"`, `"grounding"`,
  `"pubmed-anthropic"` while it lasts).
  - What it granted stays grantable by name: Claude Code's `WebSearch` and
    `WebFetch`, and `"pubmed-anthropic"`.
  - `web=True` raises, with a message naming those three, so a caller
    moves on purpose. A breaking change: release 0.3.0, and
    `dagskill-upgrade.md` says so.
  - The same grant by name keeps the options and cache keys `web=True`
    had (pinned by a test before the change).

G7 to G10 came up while writing the implementation plan (2026-12-17).

- **G7. The grant's name. Decided (Thomas, 2026-12-17): `"grounding"`**
  in `web=`, and `needs: [grounding]` in a skill (as `pubmed`).
- **G8. The works whose appearance withholds an answer,** for the leakage
  check (G3). **Decided (Thomas, 2026-12-17):** "use title and doi, maybe
  not the authors. Audit mechanism should remain general. Not only
  dagskill will use this."
  - By title and DOI, not by authors.
  - General, not dagskill's: any caller (mmQC, soda-curation, dagskill)
    names any number of works, such as a manuscript, its preprint and its
    published version, with
    `assemble_runtime(exclude_works=[{"title": ..., "doi": ...}])` (name to
    confirm).
  - Sent as a header the model never sees (as `Mmqc-Date-Limit`), and
    recorded through the same grant record and cache key as every other
    grant setting.
  - Without them, no leakage check runs, and the audit says so.
- **G9. The cap on calls. Decided (Thomas, 2026-12-17): "cap
  configurable".**
  - Set by the caller, per session (calls) and per run (a budget in
    dollars that stops the server answering), recorded with the grant and
    in the cache key.
  - Each call costs about $0.01 to $0.06. The defaults are set in the
    implementation plan's Milestone 1 (proposed: 10 calls a session, no
    run budget unless one is set).
  - Over the cap, the model reads that it is over.
- **G10. The date limit. Decided (Thomas, 2026-12-18): "record no date
  limit for grounding".**
  - **Why:** no backend filters by date, so a limit on grounding would be
    recorded but not held, and an audit showing it would mislead ("it is
    misleading to have a date limit for search since it cannot implement
    it").
  - **PubMed unchanged.** `date_limit` is the caller's choice per session
    (none by default), plus an optional ceiling for the run
    (`PubMedServer(date_limit=)`); the model can neither see nor lift it.
    It stays in PubMed's grant record and cache key, so no PubMed cache
    key changes. `assemble_runtime` keeps refusing it without `pubmed`.
  - **Both granted.** Allowed: the limit binds PubMed only, and the
    grounding grant record has no `date_limit`. Each result says which
    server it came from (tool name, separate records), so a caller can
    weigh PubMed-backed and web-backed claims apart, if its output ties
    claims to sources.
  - **Not covered: leakage.** A web answer can carry what came after the
    date (the published paper, later commentary), and it shapes the whole
    session once read; filtering the output afterwards cannot remove that.
    The excluded works (G8) block the works named only. The guide says so;
    a caller whose experiment needs "nothing after the date" does not
    grant `grounding`.
  - **Kept:** each source's `page_age` in `grounding.jsonl`, as source
    data, not as a limit.

## Parked

- **A store of domain questions (Thomas, 2026-12-18): parked.** The idea:
  dagskill keeps domain questions, and each is asked when a session's
  context matches it. Discussed: the questions are separate from the
  grounding server; the agent uses `ask_web` when it needs to, invited by
  skills. A skill can carry tens of questions, not thousands, so a large
  store would need retrieval (a lookup tool for the agent, or matching on
  the manuscript's entities before the session). Pre-answering the
  questions once and storing checked answers would make it a knowledge
  base: "we will not manage to maintain this. This is an entire knowledge
  base. It is too much for us." Parked; "we will return to it maybe in a
  different manner."

## Steps (draft)

*Superseded 2026-12-17 by the implementation plan,
[`2026-12-17-grounding-search-implementation.md`](2026-12-17-grounding-search-implementation.md).
Kept as the first sketch.*

0. **Gate 2-0:** decisions G2 to G6 (G1 is decided).
1. **Question set for the check.**
   - dagskill's factual web queries, rewritten as questions;
   - a first batch of the stored domain questions dagskill wants to ask
     (from dagskill, with Thomas);
   - a few questions whose answer depends on the preprint itself, to test
     leakage;
   - each with an expected answer where one is known.
2. **Backend interface and the Anthropic backend.** `ask_web` on the MCP
   server, with an interface that names no vendor and Anthropic's web
   search behind it. It records the question, answer segments, citations
   with their quotes, sources, queries, model, tokens and cost. Blocked
   domains are sent; the sources are checked against the manuscript.
3. **Check on the question set**, one pass, under a fixed budget, in the
   manner of gate 4C for PubMed, with Haiku 5.5 and Opus 5.5 inside the
   tool. Read for:
   - whether the answer is right;
   - whether the quotes support it, and are found on the pages cited (the
     cited pages fetched separately);
   - which statements have no citation;
   - leakage, before and after blocking;
   - latency and cost.

   The answers are read with Thomas; this is not a measurement.
4. **Gate 2-A:** the model inside the tool, and whether Anthropic's search
   holds up (if not, OpenAI behind the same interface).
5. **Grant and hosts.** `"grounding"` in `web=` on all three hosts. Built-in
   skill `builtin-grounding-search`, drafted for review. Audit, cache key,
   and offline replay from the records.
6. **Smoke matrix** on the three hosts (as in phase 1, Milestone 6). Then
   docs, `dagskill-upgrade.md`, and the release.

## Sources (read 2026-12-16)

- Anthropic, [web search tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool)
  and [web fetch tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-fetch-tool).
- OpenAI, [web search](https://developers.openai.com/api/docs/guides/tools-web-search),
  [data residency](https://developers.openai.com/api/docs/guides/data-residency),
  [pricing](https://developers.openai.com/api/docs/pricing).
- Google, [Service Specific Terms](https://cloud.google.com/terms/service-terms) (AI/ML 20(k), 20(l));
  [Gemini API Additional Terms](https://aistudio.google.com/docs/terms) (effective 2026-03-23);
  [Grounding with Google Search](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/grounding/grounding-with-google-search);
  [Vertex generative AI pricing](https://cloud.google.com/vertex-ai/generative-ai/pricing);
  [domain verification for website data stores](https://docs.cloud.google.com/generative-ai-app-builder/docs/domain-verification).
- Not read: Google's data-residency list, the stateful domain blocklist,
  OpenAI's ZDR page, Anthropic's and OpenAI's commercial terms.
