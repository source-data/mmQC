---
title: exp-12 — the best of six models at three reasoning efforts, two providers, on the production checklist
date: 2026-11-26
status: planned        # draft | planned | running | done | abandoned
kind: experiment
extends: exp-07, exp-11
tags: [experiment, models, providers, openai, anthropic, full-checklist, panel-major, production]
---

# exp-12 — the best of six models at three reasoning efforts, two providers, on the production checklist

*A search for the best model among six, from two providers, on the
production checklist. exp-07's classification is kept — for each pair and
each primary endpoint, better, equivalent or undecided — and a rule on top of
it names the best model, or says that none is. The note is committed before
the run, so that the arms, the pins, the margin, the rule and the extension
are fixed before any number exists.*

> **Revision, 2026-12-08, before any run (decided with the author): an
> effort sweep.** Each of the six models runs at **`low`, `medium` and
> `high`** reasoning effort — **18 arms**, named `<model>@<effort>`. Every
> arm *requests* its effort, `medium` included, so no arm rests on a default.
> **The preregistered question, hypothesis and rule are unchanged and read
> the six `@medium` arms only** — `medium` is the level every model ran at
> by default (§ Design, Reasoning), so those six arms are the original
> experiment. **Added, descriptive:** the same rule over all 18 arms (the
> best *configuration*), and each model's three effort pairs. Changed below:
> Design (Reasoning, Arms, Replicates, Sessions), The comparison (§ Pairs,
> § Extension, § Effort, added), Threats, Preparation (P7), Runs.

## Question

On the production checklist — `fig-checklist`, all eleven checks,
panel-major (`do-fig-checklist-pm`), one session per figure, scored against
the latest gold, `gold-v7` — how do OpenAI's **GPT-6.1
Sol, GPT-6.1 Terra and GPT-6 Luna** compare with Anthropic's **Claude Opus
5.5, Sonnet 5.5 and Haiku 5.5** — and is there **at least one model that is
better than all the others**? Per check and layer, and at what cost and time?

## Hypothesis

Committed before the run (decided with the author, 2026-12-01): **at least
one of the six models is better than each of the other five**, by the rule
under *The comparison*. The hypothesis is about models, not providers: it
does not predict which provider, or which tier, the best model comes from,
and no provider-against-provider claim is made. It is wrong if, at five
replicates at most, no model meets the rule.

## Why

exp-07 settled the model within one provider and moved the baseline to Sonnet
5.5. The harness now routes `openai` through the same `session_client` as
`claude-sdk`, with the output schema enforced and `reasoning_effort` exposed
(`0d0eaa09e`, `8ad709f50`; [`openai-agentic-structured-output.md`](../openai-agentic-structured-output.md)
§ Resolution). Production runs on whichever provider it is configured for, so
whether the skills carry over from Claude to OpenAI models — written on one,
run on another — is now the open lever, and the cheapest one to answer with
the series' machinery.

**On production's configuration, not exp-07's** (decided with the author,
2026-12-01). exp-07 compared models on `fig-checklist-exp07`: check-major,
`do-fig-checklist-cm`, scored against `gold-v6`. Production has since moved
to panel-major (exp-10, 2026-10-22), to `gold-v7`, and to figures converted
as production converts them (exp-11, gate 4B). A model comparison is worth
most on what production runs, so exp-12 runs the current `fig-checklist`
against the current gold. Nothing of exp-07's output is reused, for any
model; exp-07 lends the design — arms, endpoints, margin, extension rule —
and not its data.

## Design

| | |
|---|---|
| Checklist | **`fig-checklist`**, the production checklist, as of the run's commit: its pins (`do-fig-checklist-pm` v1, `classify-panels` v1, the eleven checks v2), its contracts and wording, including the `Skill`-tool naming. Not `fig-checklist-exp07` |
| Shape | **panel-major**: one row per panel, `panel_label` and the unscored `panel_classes` once, each check's fields under its name (exp-10) |
| Entry skill | `do-fig-checklist-pm` v1, the eleven checks in production's order |
| Contract | `fig-checklist`'s own, not rebuilt |
| Gold | **`gold-v7`**, the latest: the panel-major merged gold of `do-fig-checklist-pm` (exp-10, exp-11) |
| Images | as `FigureExample` sends them since gate 4B: converted once (300 dpi, 2,048 px, JPEG 80), to both providers |
| Figures | exp-07's 37 |
| Harness | `mmqc_harness.session_client`, both providers, from branch `agentic-openai` at one commit (≥ `8ad709f50`; see below); `claude-sdk` arms on exp-07's `claude-agent-sdk` 0.2.165, CLI 2.1.294, or the version the run records |
| Models, OpenAI | **`gpt-6.1-sol`, `gpt-6.1-terra`, `gpt-6-luna`**, provider `openai` |
| Models, Anthropic | **`claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`**, provider `claude-sdk` |
| Reasoning | **Revised 2026-12-08: `low`, `medium` and `high`, each requested of every model** — `reasoning: {effort}` on every OpenAI Responses call, the SDK's `effort` option for Claude (`run_check_live(effort=…)`, `agentic-openai` `0927ec689`). All six models accept all three levels (probe 2026-12-08: the OpenAI API reported back each level it was sent; the Claude CLI ran each without error). Each session's audit records the requested level and, for OpenAI, the level applied; for Claude, the requested level is the level run at **only if** the audit lists no other override, and is recorded as `requested`. The smoke report and the notebook stop on any session whose requested or recorded level is not its arm's. *Before the revision:* each model's default, none requested. **Recorded per session** (`tool_audit.json`, harness `e37939279`): the requested effort (`None`), and the level run at. OpenAI reports the level it applied on every response: **`medium`** for all three (probe 2026-12-08, and per session in the run). The Claude CLI reports none, so the audit lists whatever could override the default (`CLAUDE_CODE_EFFORT_LEVEL`, the `effort` option, project settings, skill frontmatter). With none listed, the level is the documented default, **`medium`** for Opus, Sonnet and Haiku 5.5 (code.claude.com/docs/en/model-config, "Adjust effort level", read 2026-12-08). `run.py` refuses to start with `CLAUDE_CODE_EFFORT_LEVEL` set; the notebook stops on any session that asked for an effort or ran at one not known to be the default |
| Assembly | closure |
| Arms | **18**: each model × {`low`, `medium`, `high`}, `<model>@<effort>`, run model-major (sol low, medium, high; terra …), one after another; leaves `runs/exp-12-providers/<model>/effort-<level>/pinned/rep-NN/` |
| Replicates | **3**, extended to **5** for the six `@medium` arms by the rule below (the author may extend all 18) |
| Concurrency | 50; the models run one after another, not side by side |
| Sessions | 18 arms × 37 figures × 3 replicates = **1,998**; +444 if the six `@medium` arms are extended (2,442), +1,332 if all 18 are (3,330). *Before the revision:* 666, 1,110 |
| Turn limit | `fig-checklist`'s `model-defaults.yaml`, `max_turns: 40`, for both providers. Its `models` entries are not used: `run.py` names every model |

### One branch, one commit, both providers

Claude runs have been made on `agentic`, GPT runs on `agentic-openai`. The
two are not separate code lines: `agentic-openai` is `agentic` plus four
commits and nothing behind it (2026-11-26, merge base `64764e3cc`):

| commit | change |
|---|---|
| `46c5928b1` | harness sessions on the OpenAI API by default; Claude Agent SDK as the `[claude]` extra |
| `2e50ecee0` | `soda_mmqc` kept on the Claude Agent SDK under the new harness |
| `0d0eaa09e` | `openai` routed through `session_client`; `openai_driver` retired |
| `8ad709f50` | `reasoning_effort` on the OpenAI session |

On `agentic-openai`, `mmqc_harness.session_client(provider)` returns the
OpenAI client for `openai` and the Claude Agent SDK client for `claude-sdk`,
and `soda_mmqc.agentic.runner` takes `provider` per call. So **all six arms run
from one checkout of `agentic-openai`, at one recorded commit**, with the
provider set per model in `run.py`. No second worktree, no cherry-picks, no
run split across branches:

- **Environment.** One venv with `mmqc-harness[claude]` installed, so that
  both clients import; `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` both set. The
  smoke test fails fast if either client cannot start.
- **Provider is mandatory, everywhere (P0b).** Today the provider has a
  default, and two different ones (2026-12-01, `agentic-openai`):

  | where | default |
  |---|---|
  | `mmqc_harness.session`: `DEFAULT_PROVIDER`, used by `session_client()` and `run_session()` | `openai` (since `46c5928b1`; before, sessions were Claude) |
  | `mmqc_harness/examples/run_figure_checklist.py`, `--provider` | `openai`, from `DEFAULT_PROVIDER` |
  | `soda_mmqc.agentic.runner.run_example` | `claude-sdk` |
  | `soda_mmqc/cli.py`, `--provider` on both agentic commands | `claude-sdk` |
  | `soda_mmqc.core.gold_drafts` | `claude-sdk` |

  The danger: a caller that omits `provider` gets a runtime chosen by which
  layer it calls, and the harness's default changed silently in
  `46c5928b1`. Production code written against the harness when sessions were
  Claude would now run on OpenAI, with a model resolved from
  `model-defaults.yaml` for the other provider (`gpt-5-mini`), and nothing
  would fail: the answer is schema-valid either way. In exp-12, an arm that
  dropped its provider would run the wrong runtime and still score.

  So, decided with the author (2026-12-01), **no provider default anywhere**:
  `DEFAULT_PROVIDER` is removed; `provider` becomes a required argument of
  `session_client`, `run_session`, `run_example` and `gold_drafts`; every
  `--provider` flag becomes `required=True`; a missing or unknown provider is
  an error before any request. Callers and tests that relied on a default
  are updated to name theirs. This is a harness change for production as much
  as for exp-12, made before the run so that the run uses it. Each session's
  audit records provider, requested model and answering model, and the
  notebook checks each arm's provider against its model.
- **One commit.** The run is made from a clean tree; `run.py` records
  `git rev-parse HEAD` in the run manifest and refuses a dirty tree. Both
  providers' sessions share that commit.
- **Claude parity (P0).** Because the Claude arms now run on a branch whose
  harness changed, exp-07's three smoke figures are run on `claude-sonnet-5-5`,
  on `fig-checklist`,
  from `agentic` and from `agentic-openai`, one replicate each, before the
  run: same dispatch, a valid answer each, and turns and cost in the same
  range. A difference stops the run and the author decides. The
  comparison with exp-11's converted arm (below) is the full-scale version of
  this check.

### A branch of its own (done 2026-12-04)

exp-12 runs from branch `exp-12-providers`, cut from `agentic-openai` at
`e054dbe1b` (Task 3's commit `1d23c37e`, plus the plan's progress update)
rather than `ae1f0a117`. It therefore carries the revised preregistration
(`c840b4350`), P0b and P2. The preregistration precedes every runs commit.

- **Name**: `exp-12-providers`.
- **Cut from** `agentic-openai` at `e054dbe1b` (proposed: `ae1f0a117`, the
  commit that preregistered this note). The hypothesis precedes every runs
  commit in the branch's history.
- **What goes there**: every exp-12 change (the run script, recording in
  `openai` sessions, the price table, the notebook, the runs and findings),
  so that work continuing on `agentic` or `agentic-openai` cannot change
  what exp-12 ran.
- **Guard**: `run.py` records the branch and HEAD and refuses a dirty tree or
  any other branch.
- **Fixes from elsewhere**: a harness fix the run needs is made on
  `agentic-openai`, cherry-picked before the run, and recorded in Runs.
  Nothing is picked up once the run has started.
- **P0 parity**: compares `agentic` with `exp-12-providers` instead of
  `agentic-openai`.
- **Push** to `origin`. **After the run**, whether to merge, and into which
  branch, is the author's call; the branch is kept as the record of what ran.

### Pins

Every model is named exactly; no alias. The OpenAI line-up is the one
OpenAI's GPT-6 guide recommends per tier (developers.openai.com, "Using
GPT-6", read 2026-11-26): 6.1 Sol for complex work, 6.1 Terra for visual
reasoning and writing, 6 Luna for focused, high-volume tasks. The tiers are
therefore not one generation: Luna is 6, not 6.1, because no `gpt-6.1-luna`
exists. As in exp-07, each session records the model that answered; a session
whose answering model differs from its pin is reported per arm, not dropped.

### Anthropic arms: rerun, not reused

No earlier session is reused, for any model. exp-07's Anthropic sessions ran
another checklist (check-major, `fig-checklist-exp07`) against another gold
(`gold-v6`) on stored images; they are not comparable and are not an arm.
All six models run afresh on `fig-checklist`, from one harness and one
commit, on the same days.

exp-11's converted arm is the one earlier run on this configuration:
`claude-sonnet-5-5`, `fig-checklist` panel-major, `gold-v7`, converted
figures, 3 replicates (E1 1.000 and E2 0.986 on complete sessions). It is a
check on the Sonnet rerun, not an arm: if Sonnet's E1 or E2 moves by more than
0.02 from it, that is reported. exp-07's numbers are cited only for context,
as a different configuration.

### What has to hold for OpenAI

- **The `Skill` tool.** The skills say "invoke … with the `Skill` tool". The
  `openai` session exposes skills as tools of its own; its tool name and
  invocation are what the run measures as dispatch. If the smoke test shows
  that OpenAI models do not dispatch under `fig-checklist`'s wording, the run stops
  and the author decides; the wording is not changed for one provider.
- **Images.** Figures are sent as `FigureExample` sends them since gate 4B
  (300 dpi, 2,048 px, JPEG 80), to both providers; every session records
  each image's fingerprint, and the notebook checks that all six arms sent
  identical bytes. Each provider resizes on its side; that is part of the
  provider, and not equalized.
- **Panel-major answer.** The OpenAI models must answer `do-fig-checklist-pm`'s
  schema: one row per panel, each check's fields under its name. The schema
  is enforced; whether the rows are complete is what layer S measures.
- **Structured output.** The `openai` session enforces the schema; a session
  that ends without a valid answer is a failure, as in exp-07.

## What is measured

As exp-07, per model, with percentile bootstrap intervals over the 37
figures, replicates averaged per figure first: dispatch (all eleven, partial,
first-only, none); failures and empty answers; layer S and panels across the
eleven lists; layer 1 per check; layer 2 per check and property; the eleven
decisions; cost, tokens (including reasoning tokens), turns and time per
figure; the model that answered; fallbacks and refusals.

Cost for OpenAI is computed from the API's reported usage at list prices read
on the day of the run; for Claude it is the CLI's estimate, as exp-07. The
two are reported side by side with their source.

## The comparison

### Endpoints

Exp-07's, per figure, replicates averaged. E1 and E2 decide (below); E3 is
reported:

| | endpoint | how many |
|---|---|---|
| E1 | layer S, `correct / (correct + missing + spurious)`, pooled over the eleven checks | 1 |
| E2 | layer 1, correct applicability calls / all, pooled over the eleven checks | 1 |
| E3 | each check's decision, `mean_score` on applicable instances | 11 |

### Pairs

*Revision 2026-12-08: "the six models" here and in § The best model and
§ Extension means the six `@medium` arms. Their bootstrap is its own
(seed as preregistered), so adding arms cannot move it.*

**All fifteen pairs** of the six models, each classified like any other. No
pair is privileged: not by provider, not by tier, not against production's
Sonnet 5.5. The three Anthropic pairs are **re-run, not carried over**
(decided with the author, 2026-12-01): exp-07 answered them check-major,
against `gold-v6`, and that classification does not transfer to panel-major;
exp-07's are cited only as context.

For each pair and each endpoint, the paired difference over figures with a
95% percentile bootstrap interval:

- **better**: the interval excludes 0;
- **equivalent**: the interval lies within **±0.02** (exp-07's margin);
- **undecided**: neither.

### The best model

The decision is made on **E1 and E2**. E3 is reported per check — with, for
each check, the models no other model is better than — but does not decide:
eleven decisions on as few as 13 applicable figures would leave almost any
rule undecided.

A model **M is best** if, against **each** of the other five models N:

- M − N is **better** (the interval excludes 0, in M's favour) on at least one
  of E1 and E2; and
- N − M is better on **neither** of E1 and E2.

At most one model can meet this. The outcomes, fixed now:

| outcome | meaning | hypothesis |
|---|---|---|
| **one best model** | a model meets the rule | supported |
| **top set, equivalent** | no model meets it; the models no other is better than on E1 or E2 (the *top set*) are pairwise equivalent on both | not supported: several models are as good, within the margin |
| **top set, undecided** | no model meets it; some pair in the top set is undecided on E1 or E2 | inconclusive at five replicates |

*Deviation, 2026-12-08, before any main-run data: two cases the table does
not name.* An **empty top set** (every model beaten by another, a cycle) and
a **single unbeaten model that is not best** because it is undecided against
a rival it does not beat are both **top set, undecided**, and the extension
rule below proposes five replicates for them. A lone top model equivalent
within the margin to every rival it does not beat stays **top set,
equivalent**. The undecided state is what more replicates could settle;
labelling it "equivalent" would claim an equivalence that was never measured.
(`analysis.outcome` and `should_extend`; pinned in `tests/test_exp12_analysis.py`.)

The top set is reported in every outcome. Cost, time and dispatch are
reported for its members side by side; they do not enter the rule, and which
model production uses is the author's call afterwards.

### Extension to five replicates

After three replicates, the run is extended to five — for all six models —
if no model is best and the top set has **more than one model, with at least
one pair undecided on E1 or E2**. If a model is best, or the top set is a
single model or pairwise equivalent, the run stops at three. *Deviation,
2026-12-08 (§ The best model): extend on every* top set, undecided *outcome,
including an empty top set and a lone top model undecided against a rival.*

As in exp-07, the rule says whether to extend and **the author decides**.
**Five replicates is the ceiling** (decided with the author, 2026-12-01): it
is decided once, there is no third round, and if extended every number uses
all five replicates. Whatever stands at five is the result.

*Revision 2026-12-08:* the rule reads the six `@medium` arms and, if it says
extend, proposes extending those six
(`run.py --extend --effort medium`, +444 sessions); the author decides,
and may extend all 18 instead (`run.py --extend`). Either way the decision
is made once.

### Effort (added 2026-12-08, descriptive)

Two analyses over the 18 arms, from the same per-figure endpoints, with a
bootstrap of their own (seed + 1). Neither touches the hypothesis.

- **The best configuration**: § The best model's rule and outcomes applied to
  all 18 arms (153 pairs), with its top set.
- **Effort within each model**: low − medium, high − medium and high − low
  on E1 and E2, classified as above. The question: does more effort help
  that model, and at what cost?

Cost, tokens (reasoning included), turns and time are reported per arm.

## Threats to validity

- **The skills were written with Claude.** Every skill was drafted and tuned
  on Sonnet models, and the wording names Claude Code's `Skill` tool. Any
  OpenAI deficit may be the skills' and not the model's; dispatch is read
  first to separate the two.
- **Not a provider comparison.** Three models per provider is not a sample
  of either provider; a best model says nothing about the provider it comes
  from. Luna is a generation older than Sol and Terra.
- **Two runtimes.** Claude runs in the Claude Agent SDK's CLI, OpenAI in the
  harness's own loop. Tool presentation, context handling and image resizing
  differ; the comparison is of each provider as the harness runs it.
- **Effort levels are not comparable across providers.** `low`, `medium`
  and `high` are each provider's own names for its own budgets; an OpenAI
  `high` and a Claude `high` need not spend alike. Reasoning tokens are
  reported per arm. Claude's applied level is not reported by its CLI: it is
  known from the request and the absence of any override.
- **Cost from two sources.** CLI estimates and API usage at list price are not
  the same measurement.
- **Many intervals.** The rule reads 2 endpoints × 15 pairs = 30 intervals at
  95%. A best model needs five favourable intervals at once and none against
  it, which chance alone rarely produces; but one spurious interval can still
  move a model in or out of the top set. E3 adds 165 more, reported, not used
  by the rule.
  The effort sweep adds 153 pairs × 2 = 306 intervals: at 95% each, some
  "better" verdicts among them are expected by chance, and the best
  configuration's rule is correspondingly fragile. It is descriptive for
  that reason.
- **Conditional extension, 37 figures, fixed order** — as exp-07.
- **Not comparable with exp-07.** Checklist shape, gold and images all differ
  from exp-07's; a model's movement from exp-07 cannot be attributed to any
  one of them. The only like-for-like reference is exp-11's Sonnet arm.
- **`fig-checklist` moves.** It is the production checklist and may change;
  the run's commit pins what ran, and `run.py` refuses a dirty tree.

## Preparation

| # | step | done |
|---|---|---|
| P0 | Claude parity: `claude-sonnet-5-5` on the three smoke figures from `agentic` and from `agentic-openai`; one venv with `mmqc-harness[claude]` and both API keys | 2026-12-07, agentic `05fd9d049` vs exp-12-providers `9d0c80c3c`: 11/11 checks dispatched and an answer on all 3 figures on both sides; orientation, instruction and image sha256 identical; turns 28/28/28 vs 28/26/26; cost $0.175–0.260 vs $0.153–0.231. Sonnet skipped `classify-panels` on figures 2 and 3 on the branch side (called once on each `agentic` figure): sampling, not code — the inputs are byte-identical |
| P0b | Provider mandatory: remove `DEFAULT_PROVIDER` and every provider default (harness, runner, `soda_mmqc` CLI, `gold_drafts`, the example); `--provider` required; callers and tests name theirs; full test suite green | 2026-12-04, `e433be4f`, `7518c280` |
| P1 | `experiments/exp-12-providers/run.py`, from exp-07's and exp-11's: `fig-checklist` with entry `do-fig-checklist-pm`, six models in turn, provider per model, replicates 3, `--extend` to 5, concurrency 50, `GOLD_TAG = "gold-v7"`; stops on connection errors; explicit `provider` per model; records the commit and refuses a dirty tree | 2026-12-07, `8c3dc00c7` |
| P2 | Each `openai` session records the model that answered, usage including reasoning tokens, and the skills it invoked, in `tool_audit.json`, as `claude-sdk` does | 2026-12-04, `e433be4f` (request), `1d23c37e` (duration) |
| P3 | Price table for the three OpenAI models, with the date read | 2026-12-07, `prices.json` (`778ffdce3`): Standard, short context; cache writes (default 30 min, 1.25x input) billed in place of input, so the table has `cache_write` |
| P4 | Smoke test: each of the six models on exp-07's three smoke figures, one replicate; dispatch read before the run | 2026-12-07, 18/18 sessions 11/11 in order, answer and image ok, answered by the pin (Claude also by its background Haiku). Per model (figures 1–3): **gpt-6.1-sol** 24 turns, `classify-panels` x11 (once per check, as each check's wording says), $0.17–0.23, 150–235 s, reasoning 76–426; **gpt-6.1-terra** 24 turns, classify x11, $0.07–0.09, 235–269 s, reasoning 133–480; **gpt-6-luna** 3–14 turns (parallel calls), classify x1, $0.005–0.009, 38–78 s, reasoning 1.2–2.2k; **claude-opus-5-5** 28 turns, classify x1, $0.38–0.54, 84–130 s; **claude-sonnet-5-5** 28 turns, classify x1, $0.18–0.26, 50–86 s; **claude-haiku-5-5** 28 turns, classify x1, $0.015–0.024, 78–123 s, reasoning 7–15k |
| P5 | Notebook `notebooks/experiments/exp-12-providers.ipynb`, from exp-07's and exp-11's (panel-major scoring): readings per model, image fingerprints per arm, classification of all fifteen pairs, the best-model rule and top set, the extension rule, and the check against exp-11's converted Sonnet arm | 2026-12-07, runs end to end on the smoke output (`EXP12_ROOT=…/smoke`): image bytes identical across arms on all 3 figures, provider and requested model as pinned in 18/18, no session answered by another model, fifteen pairs classified, rule and extension verdict printed; Sonnet vs exp-11 converted moved by ≤0.02 (E1 1.000 vs 0.997, E2 0.986 vs 0.984). Cost per figure reported with its source (Claude CLI estimate; OpenAI usage × list price) |
| P7 | The effort sweep (revision, decided with the author 2026-12-08): `run_check_live(effort=…)` on `agentic-openai` (`0927ec689`), cherry-picked as `386de57bf`; `run.py` 18 arms, `--model`/`--effort` filters, the manifest records each arm's effort, the smoke report checks each session's against its arm's; notebook conditions `<model>@<effort>`, the preregistered rule on `@medium`, the best configuration and the within-model pairs | 2026-12-08: probe, all six models at `low` and `high` ($0.14); dry run 18 arms, 1,998 sessions; notebook end to end on a scratch copy of the smoke run into all 18 arm directories. **Smoke, 18 arms × 3 figures (2026-12-08, `58a5eecdf`), $7.63:** 54/54 sessions answered, image ok, answered by the pin, and **every session at its arm's effort** (OpenAI as reported by the API; Claude as requested, no other override). Dispatch 11/11 in order in all OpenAI arms and in Opus @medium/@high and Sonnet at every level. **`claude-opus-5-5@low` dispatched no check in 3/3**: it loaded `do-fig-checklist-pm` and answered through `StructuredOutput` directly, in 4 turns (others: 24–30), $0.22–0.37. Haiku missed one check in 4/9 sessions (`single-channel-for-overlay` ×3, `panel-image-matches-caption` ×1), across levels. Reasoning tokens rise with effort in every OpenAI arm (sol 0–115 → 595–2.4k; luna 54–151 → 2.0–5.4k); Claude's less regularly. Cost per figure, low/medium/high: sol $0.165/0.187/0.203, terra $0.079/0.081/0.083, luna $0.005/0.007/0.008, opus $0.274/0.378/0.422, sonnet $0.189/0.182/0.219, haiku $0.020/0.021/0.020. Main run estimated at **$282** (the six `@medium` arms $95) |
| P6 | Reasoning effort recorded per session, requested and run at, for both providers (decided with the author, 2026-12-08: the default stays, and is recorded and documented per run and model) | 2026-12-08: harness `e37939279` on `agentic-openai`, cherry-picked as `1c4a41025`; `usage.session_effort`, `run.py` refuses `CLAUDE_CODE_EFFORT_LEVEL`, notebook table and guard. Probe with effort unset: the API applied `medium` to gpt-6.1-sol, gpt-6.1-terra and gpt-6-luna. Live check, one figure each: gpt-6-luna `medium` (reported by the API), claude-haiku-5-5 no override, so `medium` (documented default). Smoke audits predate it: `not recorded` |

## Runs

Each row states the reasoning effort per model as the notebook's effort
table reads it from that run's audits (requested, run at, and how known).

| date | arm | command | cost | output |
|------|-----|---------|------|--------|
| 2026-12-07 | parity (Sonnet 5.5, 3 figures, both branches) | `run.py --parity`; `mmqc run fig-checklist --check do-fig-checklist-pm --provider claude-sdk --model claude-sonnet-5-5 --limit 3 --concurrency 3 --force` (from `agentic`) | $1.17 ($0.62 agentic, $0.55 branch; CLI estimates) | `experiments/runs/exp-12-providers/parity/` |
| 2026-12-07 | smoke (six models, 3 figures, 1 replicate) | `run.py --smoke` | $2.81 (OpenAI $0.83 from API usage x list price; Claude $1.98 CLI estimate) | `experiments/runs/exp-12-providers/smoke/` |
| 2026-12-08 | smoke, effort sweep (18 arms, 3 figures, 1 replicate); effort per arm as requested, all 54 sessions: OpenAI `reported by the API`, Claude `requested` | `run.py --smoke` at `58a5eecdf` | $7.63 (CLI estimates and API usage x list price) | `experiments/runs/exp-12-providers/smoke/<model>/effort-<level>/` |
| 2026-12-08 | main run, six `@medium` arms × 37 figures × 3 replicates; **effort `medium` in all 666 sessions** (OpenAI `reported by the API` 333/333, Claude `requested`, no override, 333/333) | `run.py --effort medium` at `7078329d4`; 663/666 ran, 3 failed (Haiku answered in prose, not `StructuredOutput`: `s44318-026-00715-1/7` rep-00, `emboj.2009.312/1` rep-00, `s44319-025-00631-1/1` rep-01) | $81.07: sol $17.37, terra $6.71, luna $0.55 (API usage x list price); opus $37.55, sonnet $17.11, haiku $1.79 (CLI estimates) | `experiments/runs/exp-12-providers/<model>/effort-medium/`, log `run-3-medium.log`, runs `8fc688913` |
| 2026-12-08 | **exp-12-full**: 18 arms (six models × low/medium/high) × 37 figures × 3 replicates; **every session at its arm's effort** (OpenAI `reported by the API` 999/999, Claude `requested`, no override, 999/999) | `run_full.py` at `507b4166f`; 1,988/1,998 ran, 10 failed, all answered outside `StructuredOutput` (Haiku low 2, medium 3, high 3; Sol medium 1, high 1) | $227.24 (OpenAI API usage x list price $71.72; Claude CLI estimates $155.52) | `experiments/runs/exp-12-full/`, log `run-3.log`, runs `9dbe5f7f4` |

## Findings

*Interim, three replicates, six `@medium` arms (2026-12-08,
`exp-12-providers-medium.ipynb` at `8fc688913`; every guard passed: images,
providers, effort, six arms, 37 paired figures per E1/E2 interval).*

- **Outcome: top set, undecided** (hypothesis inconclusive). No best model.
  Top set **{gpt-6-luna, claude-opus-5-5}**, undecided on E1 (layer S);
  equivalent on E2. **The extension rule says extend to five**; the author
  decides.
- **E2 (layer 1):** Opus is better than Sol, Terra, Sonnet and Haiku, each
  difference within ±0.02 ("better and equivalent"); Sonnet better than
  Haiku, likewise; every other pair equivalent. Opus vs Luna equivalent.
- **E1 (layer S):** no pair is better. Equivalent: Sol–Terra, Sol–Opus,
  Sol–Sonnet, Terra–Opus, Terra–Sonnet, Opus–Sonnet. Undecided: every pair
  with Luna or Haiku.
- **Dispatch, all eleven checks:** OpenAI 111/111 in each arm; Opus 108,
  Sonnet 99, Haiku 80 (Haiku's partial sessions mostly 1 check, or 10).
  No fallback to another model in any arm.
- **Per figure (mean):** cost sol $0.156, terra $0.060, luna $0.005, opus
  $0.338, sonnet $0.154, haiku $0.016; time 196 / 165 / 53 / 91 / 54 / 105 s;
  turns 24 / 24 / 6.9 / 27.5 / 25.2 / 24.9; reasoning tokens 214 / 204 /
  1.5k / 821 / 1.2k / 7.2k.
- Extending the six `@medium` arms (`run.py --extend --effort medium`) is
  +444 sessions, about $54 at these per-figure costs.

*exp-12-full, three replicates, 18 arms (2026-12-08, `exp-12-full.ipynb` at
`9dbe5f7f4`; every guard passed, including 37 paired figures for all 153
pairs).*

- **Preregistered rule on its six `@medium` arms: top set, undecided** —
  top set **{gpt-6-luna, claude-opus-5-5, claude-sonnet-5-5}**; undecided
  Luna–Sonnet (E1, E2) and Opus–Sonnet (E1). The rule says extend. A second,
  independent sample of the same six arms: it agrees with the medium-only run
  on Luna and Opus, and adds Sonnet.
- **Best configuration over 18 arms (descriptive): top set, equivalent** —
  {terra@low, luna@low, luna@medium, luna@high, opus@medium, opus@high},
  pairwise equivalent within ±0.02 on E1 and E2.
- **Effort within each model:** it matters for the Claude models at `low`.
  Opus high − low, E1 +0.050 [0.008, 0.103], E2 +0.028 [0.007, 0.056]:
  **`claude-opus-5-5@low` dispatched no check in 110/111 sessions** and
  answered `StructuredOutput` directly in about 4 turns, as in the smoke.
  Sonnet low − medium, E2 −0.014 [−0.030, −0.004]: no check in 45/111 at
  `low`. Medium → high changes nothing measurable for any model (every
  difference ≤ 0.014). Effort barely moves the OpenAI models (|difference|
  ≤ 0.006); they dispatch 11/11 at every level.
- **Dispatch, all eleven:** OpenAI 111/111 in all nine arms; Opus 1 / 105 /
  109 (low/medium/high), Sonnet 58 / 101 / 110, Haiku 76 / 84 / 91.
- **Cost per figure, low/medium/high:** sol $0.118/0.156/0.170, terra
  $0.054/0.061/0.072, luna $0.004/0.005/0.007, opus $0.185/0.332/0.352,
  sonnet $0.139/0.153/0.190, haiku $0.015/0.016/0.019 (Claude: CLI
  estimates). Reasoning tokens rise with effort in every arm (e.g. luna 158 →
  1.5k → 4.1k, sol 59 → 224 → 1.4k).
- Extending exp-12-full's six `@medium` arms is
  `run_full.py --extend --effort medium` (+444 sessions); all 18,
  `run_full.py --extend` (+1,332). The author decides, once per run.

## Gold this is scored against

**`gold-v7`**, the latest tag, with the panel-major merged gold of
`do-fig-checklist-pm`.

## Status and next

Planned, 2026-11-26; revised 2026-12-08 (effort sweep). Smoke of the 18 arms
done (P7). Two notebooks (2026-12-08, with the author):
`notebooks/experiments/exp-12-providers-medium.ipynb` reads only the six
`@medium` arms (`run.py --effort medium`, 666 sessions, about $95), every
model pinned to `medium`, requested explicitly and checked per session;
`exp-12-full.ipynb` (renamed from `exp-12-providers.ipynb`) reads all 18
(about $282) and needs every arm. Both
run end to end on the smoke run and give the same preregistered result. Main
run of the six `@medium` arms done (2026-12-08, § Runs, § Findings): top set,
undecided, and the rule says extend. Next: the author decides on
`run.py --extend --effort medium`; then re-execute the notebook and finish
§ Findings.

**exp-12-full** (2026-12-08, the author's go): all 18 arms, 37 figures, 3
replicates, as a separate run with its own root, `experiments/runs/exp-12-full/`
(manifest, arms, log), so it is never mixed with the medium-only run.
`run_full.py` is `run.py` with only its root changed; `run.py` is untouched,
so the medium-only run's code guard still holds. Read with
`exp-12-full.ipynb`. Its `@medium` arms are a second, independent sample of
the six models at `medium`, not the same sessions. Run 2026-12-08 (§ Runs, § Findings): the
rule says extend; the author decides.
