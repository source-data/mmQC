---
title: exp-12 — two providers, three tiers each, on the full checklist
date: 2026-11-26
status: planned        # draft | planned | running | done | abandoned
kind: experiment
extends: exp-07
tags: [experiment, models, providers, openai, anthropic, full-checklist]
---

# exp-12 — two providers, three tiers each, on the full checklist

*exp-07's comparison, widened from one provider to two. The rule is exp-07's:
for each pair and each primary endpoint, the run says better, equivalent or
undecided, and undecided pairs decide whether the run is extended. The note is
committed before the run, so that the arms, the pins, the margin and the
extension rule are fixed before any number exists.*

## Question

On exp-07's configuration — all eleven checks, check-major `A|B ← C_i ← D`,
one session per figure, scored against `gold-v6` — how do OpenAI's **GPT-6.1
Sol, GPT-6.1 Terra and GPT-6 Luna** compare with Anthropic's **Claude Opus
5.5, Sonnet 5.5 and Haiku 5.5**, tier for tier and per check and layer, and at
what cost and time?

## Why

exp-07 settled the model within one provider and moved the baseline to Sonnet
5.5. The harness now routes `openai` through the same `session_client` as
`claude-sdk`, with the output schema enforced and `reasoning_effort` exposed
(`0d0eaa09e`, `8ad709f50`; [`openai-agentic-structured-output.md`](../openai-agentic-structured-output.md)
§ Resolution). Production runs on whichever provider it is configured for, so
whether the skills carry over from Claude to OpenAI models — written on one,
run on another — is now the open lever, and the cheapest one to answer with
the series' machinery.

## Design

| | |
|---|---|
| Checklist | **`fig-checklist-exp07`**, unchanged — exp-07's skills, contract and wording, including the `Skill`-tool naming |
| Arrangement | **`A\|B ← C_i ← D`** only, as exp-07 |
| Entry skill | `do-fig-checklist-cm` v2, the eleven checks in exp-06's order |
| Contract | exp-07's (`experiments/exp-07-models/build_contract.py`), not rebuilt |
| Gold | **`gold-v6`** — exp-07's, not `gold-v7`, so that the Anthropic arms are scored as exp-07 scored them |
| Figures | exp-07's 37 |
| Harness | `mmqc_harness.session_client`, both providers, from branch `agentic-openai` at one commit (≥ `8ad709f50`; see below); `claude-sdk` arms on exp-07's `claude-agent-sdk` 0.2.165, CLI 2.1.294, or the version the run records |
| Models, OpenAI | **`gpt-6.1-sol`, `gpt-6.1-terra`, `gpt-6-luna`**, provider `openai` |
| Models, Anthropic | **`claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`**, provider `claude-sdk` |
| Tier pairing | Sol ↔ Opus, Terra ↔ Sonnet, Luna ↔ Haiku |
| Reasoning | each model's default: OpenAI `reasoning_effort` unset; Claude adaptive thinking, not displayed, as exp-07 |
| Assembly | closure |
| Replicates | **3**, extended to **5** for all six models by the rule below |
| Concurrency | 50; the models run one after another, not side by side |
| Sessions | 6 models × 37 figures × 3 replicates = **666**; **1,110** if extended |
| Turn limit | none, as exp-07 |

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
- **Provider is always explicit.** The harness default is now `openai`, and
  the runner's is `claude-sdk`; `run.py` passes `provider` for every model
  and never relies on either default. Each session's audit records provider,
  requested model and answering model.
- **One commit.** The run is made from a clean tree; `run.py` records
  `git rev-parse HEAD` in the run manifest and refuses a dirty tree. Both
  providers' sessions share that commit.
- **Claude parity (P0).** Because the Claude arms now run on a branch whose
  harness changed, exp-07's three smoke figures are run on `claude-sonnet-5-5`
  from `agentic` and from `agentic-openai`, one replicate each, before the
  run: same dispatch, a valid answer each, and turns and cost in the same
  range. A difference stops the run and the author decides. The
  comparison with exp-07's numbers (below) is the full-scale version of this
  check.
- **After the run**, `agentic` is fast-forwarded to `agentic-openai` (it has
  nothing of its own), so that one branch carries both providers from then on.
  That is the author's call, not part of the experiment.

### Proposed: a branch of its own (2026-11-26, not done)

Discussed with the author: exp-12 may get its own branch instead of running
from `agentic-openai`. Nothing has been branched; this records the proposal.

- **Name**: `exp-12-providers`.
- **Cut from** `agentic-openai` at `ae1f0a117`, the commit that preregistered
  this note. The hypothesis then precedes every runs commit in the branch's
  history.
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
  This would replace the fast-forward of `agentic` proposed above.

### Pins

Every model is named exactly; no alias. The OpenAI line-up is the one
OpenAI's GPT-6 guide recommends per tier (developers.openai.com, "Using
GPT-6", read 2026-11-26): 6.1 Sol for complex work, 6.1 Terra for visual
reasoning and writing, 6 Luna for focused, high-volume tasks. The tiers are
therefore not one generation: Luna is 6, not 6.1, because no `gpt-6.1-luna`
exists. As in exp-07, each session records the model that answered; a session
whose answering model differs from its pin is reported per arm, not dropped.

### Anthropic arms: rerun, not reused

exp-07's Anthropic sessions are not reused. Six weeks and harness changes
(the runner now goes through `mmqc_harness.session_client`) separate them from
this run, and the comparison across providers has to share a harness and a
date. exp-07's numbers are a check on the rerun, not an arm: a Claude model
whose E1 or E2 moves by more than 0.02 from exp-07 is reported as such.

### What has to hold for OpenAI

- **The `Skill` tool.** The skills say "invoke … with the `Skill` tool". The
  `openai` session exposes skills as tools of its own; its tool name and
  invocation are what the run measures as dispatch. If the smoke test shows
  that OpenAI models do not dispatch under exp-07's wording, the run stops
  and the author decides; the wording is not changed for one provider.
- **Images.** Figures are sent as `FigureExample` sends them since gate 4B
  (300 dpi, 2,048 px, JPEG 80), to both providers. Each provider resizes on
  its side; that is part of the provider, and not equalized.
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

### Primary endpoints

Exp-07's, per figure, replicates averaged:

| | endpoint | how many |
|---|---|---|
| E1 | layer S, `correct / (correct + missing + spurious)`, pooled over the eleven checks | 1 |
| E2 | layer 1, correct applicability calls / all, pooled over the eleven checks | 1 |
| E3 | each check's decision, `mean_score` on applicable instances | 11 |

### Pairs

Primary — **across providers, tier for tier**: Sol − Opus, Terra − Sonnet,
Luna − Haiku; and **the two baselines**, Sol − Sonnet and Terra − Sonnet
(Sonnet 5.5 being production's model).

Secondary — **within OpenAI**: Sol − Terra, Terra − Luna, Sol − Luna. Within
Anthropic is exp-07's question; it is reported, not classified again.

For each pair, the paired difference over figures with a 95% percentile
bootstrap interval:

- **better**: the interval excludes 0;
- **equivalent**: the interval lies within **±0.02** (exp-07's margin);
- **undecided**: neither.

### Extension to five replicates

After three replicates, the run is extended to five — for all six models —
if, for any **primary** pair:

- E1 or E2 is undecided; or
- more than three of the eleven E3 decisions are undecided.

As in exp-07, the rule says whether to extend and **the author decides**; it
is decided once, there is no third round, and if extended every number uses
all five replicates.

## Threats to validity

- **The skills were written with Claude.** Every skill was drafted and tuned
  on Sonnet models, and the wording names Claude Code's `Skill` tool. Any
  OpenAI deficit may be the skills' and not the model's; dispatch is read
  first to separate the two.
- **Tiers are labels, not equivalences.** Sol, Terra and Luna are not built to
  match Opus, Sonnet and Haiku; the pairing is by position in each line-up,
  and Luna is a generation older than Sol and Terra.
- **Two runtimes.** Claude runs in the Claude Agent SDK's CLI, OpenAI in the
  harness's own loop. Tool presentation, context handling and image resizing
  differ; the comparison is of each provider as the harness runs it.
- **Default reasoning.** Neither provider's reasoning is tuned. A different
  `reasoning_effort` may change the OpenAI result; that is a follow-up, not
  this run.
- **Cost from two sources.** CLI estimates and API usage at list price are not
  the same measurement.
- **Many intervals.** 13 endpoints × 8 pairs = 104 classifications at 95%;
  about five would exclude 0 by chance. They are read together.
- **Conditional extension, 37 figures, fixed order** — as exp-07.
- **`gold-v6`, not `gold-v7`.** Chosen for comparability with exp-07; the one
  panel `gold-v7` corrects is scored as `gold-v6` has it, equally for all arms.

## Preparation

| # | step | done |
|---|---|---|
| P0 | Claude parity: `claude-sonnet-5-5` on the three smoke figures from `agentic` and from `agentic-openai`; one venv with `mmqc-harness[claude]` and both API keys | |
| P1 | `experiments/exp-12-providers/run.py`, from exp-07's: six models in turn, provider per model, replicates 3, `--extend` to 5, concurrency 50, `GOLD_TAG = "gold-v6"`; stops on connection errors; explicit `provider` per model; records the commit and refuses a dirty tree | |
| P2 | Each `openai` session records the model that answered, usage including reasoning tokens, and the skills it invoked, in `tool_audit.json`, as `claude-sdk` does | |
| P3 | Price table for the three OpenAI models, with the date read | |
| P4 | Smoke test: each of the six models on exp-07's three smoke figures, one replicate; dispatch read before the run | |
| P5 | Notebook `notebooks/experiments/exp-12-providers.ipynb`, from exp-07's: readings per model, pairwise classification for primary and secondary pairs, the extension rule, and the check against exp-07's Anthropic numbers | |

## Runs

| date | arm | command | cost | output |
|------|-----|---------|------|--------|

## Findings

*Pending.*

## Gold this is scored against

**`gold-v6`**.

## Status and next

Planned, 2026-11-26. Next: P1–P4, then the run.
