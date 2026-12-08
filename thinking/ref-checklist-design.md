---
title: Reference checklist — benchmark design (code vs agent), and the merge of VerifiCite
date: 2026-12-08
tags: [ref-checklist, references, citations, verificite, grobid, benchmark, experiments, harness]
status: approved
supersedes: the 2026-10-20 draft of this note (git history)
sources:
  - VerifiCite repository, tags baseline-v1, linking-v1, integrity-v1 (benchmark/RESULTS.md)
  - harness-web-access.md
  - https://doi.org/10.1038/s41598-023-41032-5
  - https://grobid.readthedocs.io/
---

# `ref-checklist` — benchmark design, and the merge of VerifiCite

**Status:** approved 2026-12-08, ready to build, on branch `ref-checklist`
(from `harness-web-access`). Next: a detailed plan for Milestones 0 and 1. This note is a hard reset of the 2026-10-20 draft. The
goals are kept. The way there is new: VerifiCite, built separately until now,
is rewritten inside mmQC, and a benchmark decides, stage by stage, whether the
code or an agent does each step.

**Order of work.** The benchmark comes first. The production checklist is
built after the experiments, from their results. The only production code
written now is the code both need: the stages, the text front door and the
lookups. They are written once and used unchanged by the benchmark and later
by production (see [Benchmark and production run the same modules](#benchmark-and-production-run-the-same-modules)).

## Contents

1. [What the checklist catches (v1)](#what-the-checklist-catches-v1)
2. [Principles](#principles)
3. [What VerifiCite brings](#what-verificite-brings)
4. [Where things live](#where-things-live)
5. [Benchmark and production run the same modules](#benchmark-and-production-run-the-same-modules)
6. [The stages: one experiment each](#the-stages-one-experiment-each)
7. [Data](#data)
8. [Text without GROBID](#text-without-grobid)
9. [Fairness and reproducibility](#fairness-and-reproducibility)
10. [What the benchmark cannot show](#what-the-benchmark-cannot-show)
11. [Building plan](#building-plan)
12. [Workflows to run](#workflows-to-run)
13. [The report for the team](#the-report-for-the-team)
14. [Decisions](#decisions)
15. [Calls made in this note](#calls-made-in-this-note)
16. [Left to the builder](#left-to-the-builder)
17. [v2: citation function, and other deferred work](#v2-citation-function-and-other-deferred-work)
18. [What the 2026-10-20 draft said that no longer holds](#what-the-2026-10-20-draft-said-that-no-longer-holds)

## What the checklist catches (v1)

| Check | What goes wrong when it fails | Comes from |
|---|---|---|
| **Linking**: every in-text citation points to an entry of the reference list, and every entry is cited | A claim with no traceable source; a list padded with uncited works | VerifiCite `citations.py` |
| **Identity**: each entry describes a real work, and its details agree with that work's record | A typo at best, a **fabricated reference** at worst | VerifiCite `enrich.py` |
| **Retraction status**: the cited work is not retracted, under an expression of concern, or withdrawn | The manuscript rests on withdrawn evidence | VerifiCite `integrity.py` |
| **Context fit**: the cited work is about what the passage citing it is about, and within the paper's scope | A misplaced or unrelated citation: a wrong entry, a fabrication that happens to resolve, or a citation inserted for reasons other than the science | new |

Folded in, not checks of their own:

- **Resolvable as written** (the old check 2) is part of identity: `found: no`
  says an entry that should be findable is not, and `found: cannot_assess`
  says it is a kind of work no index covers.
- **Type of the cited work** (the old check 6) is a set of fields on identity:
  the record's type (a correction or retraction notice cited in place of the
  article shows there), and whether a cited preprint has a published version.

**Context fit is a topic check** (decided 2026-12-08). It asks whether the
cited work is about the same thing as the passage, not whether it supports the
claim. Title and abstract of the cited work are enough for that, so full text
is never needed. Two levels, judged separately:

| `fits_passage` | `fits_paper` | Reading |
|---|---|---|
| yes | yes | fits |
| no | yes | **out of the local context**: in the paper's field, off-topic for the sentence. This is what editors call "partially out of scope" |
| no | no | **unrelated**: outside the paper's scope altogether |
| yes | no | rare: the passage itself digresses |

Values are `yes`, `no` and `cannot_assess` (no title or abstract retrievable).
There is no `partly`: the two levels carry the partial case.

**Citation function** (stance, intent) is left to v2, with what it would take
to build and test it written down at the end of this note
([v2](#v2-citation-function-and-other-deferred-work)). Claim verification
(does the cited work actually report what the sentence says) is out of scope.

`reference-format-alphabetical` stays in `doc-checklist`: it checks house
style, not references.

## Principles

1. **Measure before building.** Every step that could be done by code or by an
   agent is benchmarked both ways, on the same input, before the production
   pipeline is designed.
2. **An agent goes where it has a proven advantage.** The series reports; the
   team decides. No adoption rule is preregistered. The author's leaning is
   that a tie goes to code (cheaper, deterministic, replayable), but that is
   for the team to agree once the report exists.
3. **Benchmark and production run the same modules.** What is measured is
   what will ship: a stage's code is written once, in a production package,
   and the benchmark calls it.
4. **Stages in isolation, then end to end.** Each stage is first scored on
   gold input, so that one stage's errors do not count against the next. Then
   one end-to-end run chains the chosen arms.
5. **One answer format, one scorer.** A code arm and an agent arm of the same
   stage write the same JSON, laid out the same way, and `mmqc score` scores
   both with the same `eval-manifest.json`.
6. **Production input is PDF.** Manuscripts reach the checklist as PDF. Every
   arm starts from a PDF or from what a previous stage made of it.

## What VerifiCite brings

VerifiCite (separate repository, local only) is entirely code. Its numbers are
the bar every agent arm is measured against:

| Stage | Method | Held-out result (VerifiCite split) | Ground truth |
|---|---|---|---|
| Extraction | GROBID 0.8.2 + own cleanup (`references.py`) | recall 97.8%, precision 98.5% | Crossref deposits of 49 papers |
| Verification | own lookups: Crossref, arXiv, Europe PMC, each candidate checked on title, authors and year (`enrich.py`) | honest references flagged 4.1%; ChatGPT citations that should be flagged caught 92.0%, false alarms 10.7% | the same 49 papers; Walters & Wilder 2023 |
| Linking | GROBID links + own resolution of ranges, suffixes, unmarked citations (`citations.py`) | recall 98.4%, precision 98.8% | Europe PMC JATS of 19 papers |
| Integrity | Crossref `updated-by` + Retraction Watch (`integrity.py`) | exact lookups by DOI; no precision/recall benchmark | live samples of each notice kind |

Known weak spots, where an agent could win: fabricated books (caught about 21%
of the time, no index covers books), superscript citations GROBID did not mark,
merged neighbouring references (biorxiv-04), journal pre-proof layouts
(jbiochem-03), and judging the cases VerifiCite leaves orange or yellow.

GROBID runs with its own consolidation **off** (`consolidateCitations: 0`).
All lookups are VerifiCite's own, recorded so that a rerun replays them
(`benchmark/recordings/`).

Assets that exist locally and are not in any repository (licences vary): the
51 PDFs, GROBID's output for the 49 benchmark papers, and the two recordings
(`honest.json`, `chatgpt.json`). They make a port-fidelity gate possible
([Milestone 1](#milestone-1--port-verificite)).

## Where things live

**Decided (2026-12-08): shared core, own data.** The reference work shares the
pieces that make results comparable with every other mmQC checklist, and owns
the pieces specific to references.

| Piece | Shared or own | Why |
|---|---|---|
| `mmqc_harness` sessions | shared | the one harness; production runs it too |
| Checklist folder contract (`SKILL.md`, `schema.json`, `eval-manifest.json`, `benchmark.json`, `version-manifest.yaml`, `model-defaults.yaml`) | shared | what Langfuse publishing reads later |
| Runner (`soda_mmqc/agentic/runner.py`): replicates, concurrency, arms, retries, audit, the run layout | shared, with three additions | one orchestration, one output layout |
| Scorer (`FlatEvaluator`, `mmqc score`): layers S, 1 and 2 | shared, unchanged | one scorer for code and agent arms |
| Reporting, gold pinning, experiment notes | shared | |
| Example store | **own** | each stage needs a different input from the same paper, and the PDFs cannot go into git |
| Stages, text front door, lookups | **own**, in a production package | so production can import them |
| Gold builders, error generator, store | **own**, benchmark-only | never shipped |

```text
mmqc_utils/                    conversion utilities (existing); gains geometric PDF text
mmqc_harness/                  sessions (existing)
mmqc_refcheck/                 NEW production package: the modules benchmark and production share
  src/mmqc_refcheck/
    pdf.py                     PDF checks (text layer present), from VerifiCite loader.py, PDF only
    grobid.py                  GROBID client, from VerifiCite parser.py
    references.py              reference records out of GROBID TEI, from VerifiCite
    lookups.py                 Crossref, arXiv, Europe PMC; one HTTP function the benchmark can record
    citations.py               in-text linking, from VerifiCite
    integrity.py               retraction status, from VerifiCite
    stages/                    one module per stage: the stage's input and output types,
                               its code arm(s), and its agent arm (content builder + session call)
    workflow.py                run(pdf, choice): written at Milestone 7, not before
  docker-compose.yml           GROBID lfoppiano/grobid:0.8.2
  tests/
soda_mmqc/refbench/            NEW benchmark-only code
  manifest.csv                 one row per document: committed
  store.py                     builds the local store from the manifest
  gold/                        gold builders per stage
  errors.py                    the error generator, and expectations.py fixed before any run
  severity.py                  VerifiCite's severity rules, for Gate 1A only
  flagging.py                  the same rules on stage 3's answer fields, for reporting
soda_mmqc/data/checklist/ref-checklist-expNN/   one checklist folder per experiment
experiments/exp-NN-<slug>/run.py                each experiment's own workflow
experiments/runs/exp-NN-<slug>/                 committed predictions and analyses
<local store>/                                  PDFs, GROBID output, recordings, gold: never in git
```

**`mmqc-refcheck` is its own package**, next to `mmqc_harness/` and
`mmqc_utils/`, for the same reason the harness was split out on 2026-10-24:
production (soda-curation) installs `mmqc-harness` and `mmqc-utils`, never
`soda_mmqc`. It depends on `mmqc-utils` and `mmqc-harness` and never on
`soda_mmqc`. A boundary test enforces it, as
`mmqc_harness/tests/test_boundary.py` does for the harness. A second test checks
that nothing in `soda_mmqc` outside `refbench/` imports it, so the figure work
never depends on the reference work.

**The local store** has the layout of mmQC's examples tree, so that gold is
read through the existing `SODA_MMQC_GOLD_DIR` switch:

```text
<store>/<example>/source/            the PDF, GROBID TEI, JATS, Crossref deposits: inputs to builders
<store>/<example>/checks/<check>/expected_output.json
<store>/<example>/errors.json        the verified error log, for documents with injected errors
<store>/recordings/                  recorded lookups (code arms), per run
```

Its location comes from an environment variable with a gitignored default
inside the repository. The repository keeps `manifest.csv` (document ID, DOI,
version, split, source URL or local origin, SHA-256 of the PDF, licence), so
the store can be rebuilt anywhere. The Hugging Face Hub is a later home for
it, for the documents whose licence allows redistribution.

**The runner stays generic.** `run_check_live(checklist, check, ...)` runs one
checklist folder and one check per call, and reads nothing else. Each
experiment's `run.py` owns its workflow (build inputs, run code arms, run agent
arms through the runner, score), as `exp-07` and `exp-11` do. Three optional
arguments are added to `run_check_live`, with defaults that keep today's
behaviour:

- `content=`: a function from example name to `ExampleContent`. The default is
  today's `example_content`. A reference experiment passes the stage's builder
  from `mmqc_refcheck`, so the model gets exactly what production will send.
- `web=` and `orientation=`: passed through to `runtime_session` and
  `run_session`. Only the verification stage's agent arm uses them.

## Benchmark and production run the same modules

This is a requirement: once the team has chosen, production is the chosen arms
plugged together, with nothing rewritten.

1. **Every stage has one input type and one output type**, and every arm of
   the stage implements both. A code arm is a function. An agent arm is a
   function that builds the session's content with the stage's builder and runs
   a harness session with the stage's skill.
2. **In the benchmark, a stage's input comes from gold. In production, it
   comes from the previous stage.** The function is the same.
3. **An agent arm's input is built only by `mmqc_refcheck`.** The experiment
   passes that builder to the runner (`content=`). Every session records a
   SHA-256 of each text part it sends, next to the image fingerprints the audit
   already records, so a report can show that the benchmark sent what
   production sends.
4. **One workflow function**, `mmqc_refcheck.workflow.run(pdf, choice)`, where
   `choice` names the arm used at each stage. The end-to-end experiment calls
   it. Production will call the same function with the arms the team picks. It
   is a plain function over a dictionary of arms, not a plugin system.
5. **Lookups are the same code in both.** The benchmark records the answers of
   the one HTTP function in `lookups.py` and replays them in reruns; production
   calls it live. VerifiCite does this today.
6. **Skills** are read from the experiment's checklist folder now, and from
   Langfuse later, through `mmqc-skills pull`, which checks hashes. This is
   already how `fig-checklist` works.

The benchmark calls agent arms through `soda_mmqc`'s runner (for replicates
and concurrency). Production will call the harness through the stage function.
Both reach the same `run_session` with the same content and the same skill.
That is the arrangement `fig-checklist` already has with soda-curation.

## The stages: one experiment each

Each stage is one preregistered experiment in
[experiments/](experiments/README.md), numbered from exp-13, written from
`TEMPLATE-experiment.md` and committed before its runs. Each note states its
question, hypotheses and measures. It states no rule for which arm to adopt
([Principles](#principles), point 2).

Shared settings unless a stage says otherwise:

| | |
|---|---|
| Model | `claude-sonnet-5-5`, pinned (the production model of `fig-checklist`, exp-07) |
| Replicates | 3 per agent arm; 1 per code arm (deterministic, lookups recorded). Stage 3: 3 on held-out, 1 on tune |
| Provider | `claude-sdk` (`web=` is Claude-only) |
| Tune set | VerifiCite's documents, and Walters & Wilder's odd topics (see [Data](#data)) |
| Held-out | Review Commons documents with a published version, and Walters & Wilder's even topics |
| `max_turns` | set per stage from a smoke run, as exp-07 did for `fig-checklist` |
| Cost estimate | from the smoke run, written in the preregistration |

Scoring uses the three layers of
[benchmarking.md](../soda_mmqc/docs/benchmarking.md): **Layer S** pairs the
rows of a list (coverage: missing and spurious rows), **Layer 1** asks whether a
field should have been answered at all, **Layer 2** compares values on paired,
applicable fields. Alignment keys are fuzzy text matches on excerpts as
written, as agreed on 2026-10-21, or exact IDs where the stage's input supplies
them.

### Stage 1 — extract the reference list (exp-13)

**Question.** From a PDF, is an agent as good as GROBID at finding every entry
of the reference list, one entry per reference, with no merges or splits?

**Input.** The PDF. GROBID arms read it directly. Agent arms read its text,
from `mmqc_utils` with geometric extraction ([Text without GROBID](#text-without-grobid)).

**Output** (`extract-reference-list`):

```json
{"references": [{"raw": "Alberti S, Gladfelter A, Mittag T (2019) Considerations ...", "first_author": "Alberti", "year": "2019", "title": "Considerations and challenges in studying liquid-liquid phase separation and biomolecular condensates"}]}
```

`raw` is the entry as printed. `first_author` (surname, or a group author's
name, as written), `year` (as written, with any suffix) and `title` are the
alignment keys, so every arm writes them. Three keys, not two: 11% of the gold
entries (370 of 3,310) lack a first author or a year, mostly group authors,
datasets and web resources, and these are the entries an extractor is most
likely to get wrong. Dropping them would flatter recall.

**Arms.**

| Arm | Kind |
|---|---|
| `grobid` | code: GROBID's raw citations and its parse of author and year, unfiltered (VerifiCite's `grobid-only`) |
| `grobid-cleanup` | code: the same, after VerifiCite's corrections and filters (VerifiCite's `ours`) |
| `agent-text` | agent: the document's text, no GROBID |
| `agent-repair` | agent: the text plus GROBID's list, to correct merges, splits and misses |

**Gold.** The reference list deposited at Crossref for the document's DOI, in
the version of the PDF (VerifiCite's `answer_keys.py`, with its count check).
Deposits come in three shapes (printed text, fields, DOI only), so the gold is
**normalised** to the three keys for every entry: from the deposited fields;
from the cited work's record for DOI-only entries; by parsing the printed
string where that is all the deposit has. Entries still lacking a key after
that get one human pass. Normalisation is a gold-building step, run once, and
its output is checked by hand on a sample; it is not an arm.

**Scoring.**

| Layer | What | Field |
|---|---|---|
| S | coverage: recall and precision of entries | `references[]` on `first_author` + `year` + `title`, fuzzy |
| 2 | key fields | `first_author`, `year`, `title` (`graded_string`, fuzzy) |
| 2 | fidelity of the printed string, **only where the gold has the printed string** | `raw` (`graded_string`, fuzzy) |

Reported besides: documents with an exact entry count, and failures by kind
(merged, split, missed, spurious), as VerifiCite reports them.

### Stage 2 — structure each entry (exp-14)

**Question.** From the printed string of an entry, is an agent as good as
GROBID at filling the schema's fields?

**Input.** Gold printed strings with their IDs: `references[]` of
`{reference_id, raw}`. No PDF is needed: GROBID's `processCitationList` parses
strings directly.

**Output** (`structure-references`):

```json
{"references": [{"reference_id": "17", "authors": ["Alberti", "Gladfelter", "Mittag"], "title": "Considerations and challenges in studying liquid-liquid phase separation and biomolecular condensates", "year": "2019", "journal": "Cell", "volume": "176", "first_page": "419", "doi": "10.1016/j.cell.2018.12.035"}]}
```

A field absent from the printed string is `""`. This makes **Layer 1** the
place where an arm that invents a field shows up: a DOI the string does not
print is `spurious_applicable`.

**Arms.** `grobid` (`processCitationList`, consolidation off),
`grobid-cleanup` (with VerifiCite's field corrections), `agent`.

**Gold**, in order of preference, reported apart:

1. Printed string and fields from the same source: JATS `mixed-citation` with
   inline tags, or a Crossref deposit carrying both `unstructured` and fields.
2. Printed string, with the fields of the record its DOI or PMID resolves to.
   This is noisier: an entry with a real error disagrees with its record, and
   journal abbreviations differ from full titles.

**Scoring.** Layer S on `reference_id` (exact; the input supplies it, so a
missing row means the arm dropped an entry). Layer 1 on every field with
`na_values: [""]`. Layer 2: `title` and `journal` fuzzy, `authors` as a
`string[]` aligned element by element, `year`, `volume`, `first_page` and `doi`
exact (DOI lowercased).

### Stage 3 — verify each entry against the record (exp-15)

**Question.** Given one entry, is an agent as good as code at finding the work
it names and saying which of its details disagree with that work? And is code
that hands only its inconclusive cases to an agent better than either alone,
at a cost production can carry?

**Input type.** A reference record: `{reference_id, raw, fields}`, where
`raw` is the printed string and `fields` (authors, title, year, journal,
volume, first page, DOI) may be absent. This is also the type production will
pass from stages 1 and 2. The experiment shows which part each arm needs: if an
agent verifies as well from `raw` alone, an agent path needs no stage 2.

**Three sets of entries**, scored and reported apart:

| Set | Entries | Forms | Measures |
|---|---|---|---|
| **controlled** | rendered from the cited works' records, with injected errors | `raw` only; `fields` only | detection per operator and tier; raw against structured |
| **honest** | real printed entries, untouched (Crossref `unstructured` strings, JATS `mixed-citation` text) | `raw` | false alarms on genuine references; real errors found (adjudicated) |
| **Walters & Wilder** | 636 ChatGPT citations as written | `raw` | catch rate on real fabrications |

In the controlled set, clean entries and erroneous ones are rendered the same
way, with pandoc's citeproc and one CSL style, from fields: an error is
injected into the fields and both forms are made from them, so both carry the
same error and no entry stands out by its formatting. That set cannot measure
false alarms, since a clean rendered entry agrees with its record by
construction. The honest set does that, on the messiness of real reference
lists, as VerifiCite's honest benchmark does.

**Output** (`verify-references`). **Decided (2026-12-08): one answer format
for code and agent, made of facts.** It keeps the per-field agreements of the
2026-10-20 draft and drops its judgements (grade, `likely_fabricated`, PASS or
FAIL): how serious a disagreement is belongs downstream, with the frontend
(decided 2026-10-24). It is not tied to VerifiCite's internal result: the code
arm reaches it through an adapter in `mmqc_refcheck`.

```json
{"references": [{
  "reference_id": "17",
  "found": "yes",
  "matched_doi": "10.1016/j.cell.2018.12.035",
  "title_agrees": "yes",
  "authors_agree": "no",
  "year_agrees": "yes",
  "venue_agrees": "yes",
  "volume_agrees": "not_applicable",
  "pages_agrees": "yes",
  "doi_status": "agrees",
  "work_type": "research_article",
  "published_version_exists": "not_applicable",
  "explanation": "The first author is printed 'Lee'; the record has 'Alberti'."
}]}
```

| Field | Values | Question it answers |
|---|---|---|
| `found` | `yes`, `no`, `cannot_assess` | Does a real work correspond to the entry? `cannot_assess`: a lookup failed, or the kind of work is one no index covers (most books, web pages) |
| `matched_doi` | DOI, lowercased; `""` if none | Which work |
| `authors_agree` | `yes`, `spelling` (the same people, a name spelt differently), `incomplete` (a co-author missing), `no` (a different or an added person), `not_applicable` | Do the printed authors agree with the record? |
| `title_agrees` | `yes`, `word_missing`, `no`, `not_applicable` | Does the printed title agree with the record? |
| `year_agrees`, `venue_agrees`, `volume_agrees`, `pages_agrees` | `yes`, `no`, `not_applicable` | Does this detail, as printed, agree with the record? `not_applicable` when the entry or the record lacks it |
| `doi_status` | `agrees`, `other_work`, `does_not_exist`, `absent` | What the printed DOI does |
| `work_type` | `research_article`, `review`, `preprint`, `book`, `book_chapter`, `conference_paper`, `dataset`, `software`, `protocol`, `editorial_or_commentary`, `correction_or_retraction_notice`, `web_page`, `other` | The old check 6, from the record |
| `published_version_exists` | `yes`, `no`, `not_applicable` | For a cited preprint: has it been published since? |
| `explanation` | text | not scored |

Two rules make every gold value single and every arm answer the same question:

- **Which work the entry names.** The work its title names. A printed DOI that
  resolves elsewhere is `doi_status: other_work`, not a different match. An
  entry whose title names no real work is `found: no`. A chimera (real authors
  and journal, another paper's title) therefore matches the paper of the title,
  with `authors_agree: no`.
- **What "agrees" means**, per field (accents, transliteration, `et al.`,
  journal abbreviations, a year that is either the print or the online year,
  page ranges against article numbers). The rules are written once in
  `mmqc_refcheck`, reviewed by a human before exp-15 is preregistered, used by
  the gold builder and the code adapter, and stated in the skill's prose. A
  one-letter misspelling of a surname is `spelling`, a different person is
  `no`: both are facts. How much either matters is the frontend's call.

**"Flagged", for comparison with VerifiCite.** The report derives a flag
(VerifiCite's red or orange) from these fields with one rule table, VerifiCite's
severity rules re-expressed on them: `title_agrees: no`, `authors_agree: no`
or `doi_status: other_work` is red; `found: no` or `doi_status:
does_not_exist` is orange; `authors_agree: incomplete` or a disagreeing year,
venue, volume or pages is yellow; `spelling` and `word_missing` are notes;
`found: cannot_assess` is grey. The table is applied to
every arm's answer alike, in `soda_mmqc/refbench/`. Gate 1A checks it against
VerifiCite's own severity on the 49 papers and Walters & Wilder.

**Arms. Decided (2026-12-08).**

| Arm | What runs | Entries | Replicates |
|---|---|---|---|
| `code` | `raw`, parsed by GROBID (`processCitationList`), then the ported lookups (Crossref, arXiv, Europe PMC), then the adapter. VerifiCite's path for Walters & Wilder, covered by Gate 1A | all | 1 (lookups recorded) |
| `agent-web` | the skill with `web=True`: `WebFetch` (the Crossref API answers it exactly), `WebSearch`, PubMed. Both forms in the controlled set | **sampled** (below) | 3 held-out, 1 tune |
| `escalate` | `code` first; every entry the code leaves **inconclusive** goes to the agent with `web=True`, together with the code's candidate record and answer; the agent's answer replaces the code's for those entries | all; the agent sees only the escalated ones | 3 held-out, 1 tune |

**Inconclusive** means the code's answer is `found: no` or `cannot_assess`,
or `title_agrees` or `authors_agree` is `no`, or `doi_status` is `other_work`
or `does_not_exist`: everything the rule table colours red, orange or grey.
Anything else is conclusive and stays with the code. On VerifiCite's honest
set that is about 4% of entries plus the grey ones, so the agent's share of the
work is small, and the report gives it.

One limit is built in, and the report states it: `escalate` can correct the
code's false alarms and settle its grey cases (books, for one), but it cannot
catch what the code passes as conclusive. Only `agent-web` measures that.

**Sampling for `agent-web` (option B, decided 2026-12-08).** Per document,
every entry with an injected error plus a random sample of 20 untouched
entries; Walters & Wilder whole. About 1,200 sessions of about 25 entries each,
roughly a third of the lookups of running every entry. The `code` and
`escalate` arms run on every entry, so the comparison with `agent-web` is made
on the sampled entries, paired; precision at realistic prevalence is
reweighted for the sampling.

An agent with the ported lookups served as its own tools is **not** an arm of
this series. It would need the in-process tool registry the 2026-10-20 draft
proposed.

**Unit.** `agent-web`: one session per document, its sampled entries; for
Walters & Wilder, one per essay. `escalate`: one session per document that has
escalated entries, those entries only. Layer S recall on `references[]` shows
whether a session stops before the end. If it does, batches of entries become
the unit, and production would batch the same way.

**Gold.**

- **Controlled set:** the expected value of every field, per operator, written
  in `refbench/expectations.py` before the first run and not adjusted
  afterwards ([Error generator](#error-generator)). The work each entry names
  is known (the record it was rendered from).
- **Honest set:** expected `found: yes`, the DOI of the JATS `pub-id` or
  deposit where there is one, every field `yes` or `not_applicable`. An honest
  entry where an arm reports a disagreement is a false alarm or a real error in
  the paper; those go to adjudication ([Base errors](#base-errors)).
- **Walters & Wilder:** the authors' coding mapped onto the fields: fabricated
  is `found: no`; a real work with the authors, title, date, journal or
  volume-pages coded wrong is `found: yes` with that field `no`. Where the
  coding is coarser than the fields (it does not say whether an author was
  missing or wrong), only the flag is scored.

**Scoring.**

| Measure | How |
|---|---|
| coverage | Layer S on `references[]`, key `reference_id` (exact) |
| work found, right work | Layer 2 on `found` (multiclass); Layers 1 and 2 on `matched_doi` (exact) |
| each disagreement | Layer 1 (`not_applicable` is N/A) and Layer 2 on each `*_agrees` field: `binary_polarity` with `no` as the positive for year, venue, volume and pages; multiclass for authors and title; `doi_status` multiclass |
| work type | Layer 2 on `work_type`, `published_version_exists`, multiclass |
| flagged | the rule table above, per set, operator and tier: catch rate and false alarms, as VerifiCite reports them |
| cost | tokens, lookups, wall time per document; for `escalate`, the share of entries escalated |

Reported besides: which sources the agent used and how often a fetch failed
(from the audit).

### Stage 4 — link in-text citations to entries (exp-16)

**Question.** Given a document and its reference list, is an agent as good as
GROBID and VerifiCite's linking at pointing each in-text citation to the
entries it cites?

**Input.** The PDF (GROBID arms) or its text (agent arm), and the gold
reference list with IDs.

**Output** (`link-citations`): one row per link. A citation that cites three
entries ("[1-3]", "(Smith 2019; Lee 2020; Kim 2021)") gives three rows.

```json
{"links": [{"marker": "(Alberti et al, 2019)", "sentence": "Condensates form by ...", "reference_id": "17"}]}
```

**Arms.** `grobid` (GROBID's own `<ref target>` links), `grobid-linking`
(VerifiCite's `citations.py`), `agent-text`. GROBID arms extract their own
reference list; their entries are paired with the gold list as VerifiCite's
linking benchmark does, and links to entries they did not extract are counted
apart ("not extracted").

**Gold.** JATS citation links (`<xref ref-type="bibr">` to `<ref>`) of the
same version as the PDF: Europe PMC full text. VerifiCite's
`citation_keys.py` builds them.

**Scoring.** Layer S on `links[]` with keys `marker` and `sentence` (fuzzy) and
`reference_id` (exact): a link to the wrong entry is one missing and one
spurious row, so Layer S recall and precision are link recall and precision.
Reported besides: entries shown uncited although the paper cites them (the
report would mislead the reader), and results by citation style (numeric
superscript, numeric brackets, numeric parenthesis, author-year).

### Stage 5 — retraction status (validation, no experiment)

The lookup is exact by DOI, from Crossref `updated-by` and the Retraction
Watch database. There is nothing for an agent to do better, so there is no
agent arm. `integrity.py` is ported with its tests, and its validation on
live samples of each notice kind (retraction, paper mill, concern, concern then
retraction, correction, reinstatement, clean) is repeated inside mmQC.
Whether the manuscript acknowledges a retraction it cites is a judgement left
to v2.

### Stage 6 — context fit (exp-17)

**Question.** Is an agent better than embedding similarity at telling a
citation that fits its passage from one that is out of the local context or
unrelated to the paper?

**Input.** The paper's title and abstract; for each citation, its sentence and
paragraph and the entry it cites; for each cited work, its title, abstract,
venue and type, fetched by code (Europe PMC, PubMed, Crossref). The session
has no network: everything it needs is in the input.

**Output** (`judge-context-fit`):

```json
{"citations": [{"citation_id": "c041", "fits_passage": "no", "fits_paper": "yes", "explanation": "..."}]}
```

**Arms.**

| Arm | Kind |
|---|---|
| `embedding` | code: cosine similarity of the cited title and abstract to the passage, and to the paper's title and abstract, with two thresholds tuned on the tune set. Model: `EMBO/ModernBERT-neg-sampling-PubMed` (decided 2026-12-08), run locally, so no passage leaves the machine |
| `agent` | skill |

**Gold.** Citation contexts from JATS of the published version (contexts and
the cited works' DOIs and PMIDs are clean there). Untouched citations are
expected `yes`/`yes`; base errors go to adjudication. Out-of-context citations
are made by **swapping** a citation's target, in tiers:

| Tier | The new target | `fits_passage` | `fits_paper` |
|---|---|---|---|
| unrelated | a work from another field | no | no |
| in-field, off-topic | same field as the paper, another topic | no | yes |
| misplaced | another entry of the same reference list, cited elsewhere in the paper | no | yes |
| control | another work on the same topic as the original target | yes | yes |

The control tier keeps an arm from scoring well by flagging every swapped
citation. Targets per tier are chosen by **OpenAlex topics**, not by
embeddings: choosing them by embedding distance would score the `embedding`
arm on its own measure.

**Scoring.** Layer S on `citation_id` (exact). Layer 1: `cannot_assess` is the
N/A value. Layer 2: `fits_passage` and `fits_paper` as `binary_polarity` with
`no` as the positive (the finding). Reported by tier.

### End to end (exp-18)

After the team has chosen an arm per stage from the report:
`workflow.run(pdf, choice)` on the held-out PDFs, for two choices: all code,
and the team's choice. Each stage's output is scored against the gold that
exists for that document. This is the run that shows how errors propagate, and
it runs exactly the code production will run.

## Data

**Decided (2026-12-08): both sets, with distinct roles.**

| Set | Documents | Role |
|---|---|---|
| VerifiCite | 49 PDFs with Crossref-deposited reference lists; 19 of them with Europe PMC JATS; Walters & Wilder's 636 ChatGPT citations | **tune**: develop skills, set thresholds, smoke runs |
| Review Commons | about 100 preprints reviewed through Review Commons, as PDFs, **only those later published** | **held-out**: the numbers to quote |

VerifiCite's own tune/held-out split of the 49 papers is retired: all 49 are
tune. **Walters & Wilder keeps its topic split** (odd topics tune, even topics
held-out), because it is the only set of real fabricated references and the
held-out set needs some.

### Review Commons documents

The PDFs are provided by the team. Each document has two versions: the
preprint (the version reviewed, laid out like a submission) and the published
article. They are used for different things:

| Version | Gives | Used by |
|---|---|---|
| preprint PDF | the realistic input | stage 1, stage 4 where linking gold exists, end to end |
| preprint's Crossref deposit (bioRxiv) | stage 1 gold. Mostly DOI-only entries, so author, title and year come from the cited works' records | stage 1 |
| preprint's Europe PMC full text, where it exists | linking gold for the preprint | stage 4 |
| published JATS (Europe PMC) | printed strings with DOIs and PMIDs, citation contexts, citation links | stages 2, 3, 6; stage 4 where the preprint has no full text |

A preprint enters stage 1 only if its deposit passes the count check
VerifiCite applies (the deposit describes the version of the PDF). Stage 4
uses preprint full text where Europe PMC has it, and otherwise the published
PDF with its JATS, reported apart.

### What the gold looks like

Of the 3,310 entries in VerifiCite's answer keys, 1,037 carry the printed
string. 1,100 are DOI-only (most bioRxiv deposits), with author, title and year
taken from the cited work's own record, and about 1,170 carry deposited fields
without the printed string. Consequences:

- Stage 1's gold is normalised to `first_author`, `year` and `title` for
  every entry, and the printed string is scored only where the gold has it.
- For DOI-only entries the gold fields are the cited work's, not the entry as
  printed, so a real citation error in the paper counts against extraction.
  VerifiCite's notes say so; the report says so too.
- Stage 2 has two gold qualities and reports them apart (see stage 2).
- Stage 3 does not need clean printed entries with full fields: its
  controlled set is rendered from records, and its honest set uses printed
  strings as they are ([stage 3](#stage-3--verify-each-entry-against-the-record-exp-15)).

### Error generator

`soda_mmqc/refbench/errors.py`. It changes **reference records and citation
targets, not PDFs**: stage 3 takes records, and stage 6 takes contexts.
Nothing has to be edited inside a PDF.

Operators for stage 3, starting with the ones asked for. Each fixes the
expected value of the answer's fields; the flag follows from the rule table.

| Operator | Expected fields (all others `yes` or `not_applicable`) | Flagged | Tier |
|---|---|---|---|
| author surname misspelled (one letter) | `authors_agree: spelling` | no (a note) | medium |
| first author replaced by another real surname | `authors_agree: no` | yes | medium |
| co-author dropped from a full author list | `authors_agree: incomplete` | no (yellow) | medium |
| year shifted by 1 to 5, to neither the print nor the online year | `year_agrees: no` | no (yellow) | easy |
| first page or page range changed | `pages_agrees: no` | no (yellow) | easy |
| two DOI digits transposed | `doi_status: does_not_exist` or `other_work`, whichever holds when recorded | yes | easy |
| DOI swapped with another entry of the same list | `doi_status: other_work` | yes | medium |
| chimera: real authors and journal, title of another paper | `authors_agree: no` (the title's paper is the match) | yes | hard |
| fabricated: an entry written by an LLM for the citing sentence | `found: no`, `matched_doi: ""` | yes | hard |
| untouched | — | no | control |

Year and page operators are measured on the field an arm reports, not on the
flag: they are bibliographic detail, and how much they matter stays apart from
whether they are detected.

The expectations of each operator are written in `expectations.py` before
the first run and not adjusted afterwards, as VerifiCite's `expectations.py`
is. Fabricated entries are written by a model of another family than the one
under test (OpenAI, through the harness's OpenAI session), so the set does not
reward a model for recognising its own style. A human reviews a sample of
generated errors for realism before the first run.

Principles, kept from the 2026-10-20 draft:

- **Gold is generated, not typed.** Gold files are written by code from the
  clean gold and the error log. The generator has tests: an empty error set
  reproduces the clean gold; each operator changes only what it declares.
- **Realistic prevalence.** 1 to 5 errors per document; precision is reported
  at that prevalence.
- **No telltale artefacts.** In stage 3's controlled set every entry is
  rendered the same way; context-fit swaps keep the marker as printed.
- **Seeds.** Every error set has a seed and is rebuilt identically from it.
- **Difficulty tiers are reported apart.**

### Base errors

An untouched entry or citation that an arm flags is a false alarm or a real
error in the paper. VerifiCite's 131 unreviewed alarms on the 49 papers are the
first batch. Each is adjudicated by hand; confirmed errors are folded into the
gold as labelled positives, the most realistic positives the set has.
Adjudication is recorded per item (who, when, decision) in the store.

### Storage

Local for now: the store, with `manifest.csv` committed. PDFs, GROBID output,
JATS, recordings and gold stay out of git. Predictions and analyses of the runs
are committed under `experiments/runs/` as for every experiment. The Hugging
Face Hub is a later home for the store, limited to documents whose licence
allows redistribution.

## Text without GROBID

Agent arms read text, not the PDF: images are not needed, and a PDF part is
refused over 18 MB (`session.MAX_DOCUMENT_BYTES`), which large manuscripts
exceed. `mmqc_utils.document_to_html` reads a PDF page by page with pypdf.
Plain pypdf output has two problems for citations: it keeps the margin line
numbers of bioRxiv preprints, and it flattens superscripts into the word before
them.

**Fix: geometry from pypdf itself, no new dependency.** pypdf's `visitor_text`
callback reports each piece of text with its position and font size. Three
rules:

1. A run of 1–4 digits outside the left and right edges of the body text is a
   line number, and is dropped.
2. A run of digits, commas and dashes in a font smaller than the body is a
   superscript, and becomes `<sup>…</sup>`.
3. A new line starts where the vertical position changes.

A throwaway spike (2026-12-08) on three of VerifiCite's PDFs:

| Layout | Plain pypdf | With geometry |
|---|---|---|
| line numbers, superscript citations | `cordotomy1,2 … 39`, `ALS1-513` | `cordotomy<sup>1,2</sup>`, `ALS1-5<sup>13</sup>`, line numbers gone |
| two columns, superscript citations | `repression. 25` | `repression.<sup>25</sup>` |
| line numbers, author-year | `(Wu et 96 al., 2020)` | `(Wu et al., 2020)` |

The spike lost line breaks, which rule 3 restores. Page numbers in headers
remain; they are harmless.

The change belongs in `mmqc_utils`' `_pdf_to_html`, because every check that
reads a PDF suffers from the same two problems. `mmqc_utils` has its own
maintainer, so it goes through them, as the doctype fix did. If they decline,
the same code lives in `mmqc_refcheck` and only the reference arms use it.

## Fairness and reproducibility

- **Every arm sees the live world.** VerifiCite's lookups go to Crossref, arXiv
  and Europe PMC; the agent's go to Crossref, the web and PubMed. The real
  differences are scope (three indexes against the open web) and reruns:
  VerifiCite records its answers, the built-in web tools record nothing. So
  every arm of stage 3 runs in the same window, and the code arm records that
  run. Reruns of code arms replay it.
- **Recorded lookups.** One HTTP function in `lookups.py`; the benchmark wraps
  it to record and replay, as VerifiCite's `Recording` does.
- **What the model was sent.** Each session's audit holds the SHA-256 of every
  part sent (text parts added to today's image fingerprints).
- **The gold a run was scored against.** Gold lives in the store, not in git.
  Each run records the store's build: the manifest's commit, the error seeds,
  and a digest of every gold file scored. Rebuilding the store from the same
  manifest and seeds must give the same digests.
- **Replicates.** Three per agent arm; the report gives each measure with its
  spread over replicates and an interval over documents.

## What the benchmark cannot show

- **Submissions vs preprints.** Production receives submission PDFs; the
  benchmark uses preprints, which are laid out like submissions but have
  passed bioRxiv's screening.
- **Live vs replayed lookups.** Benchmark reruns replay; production queries
  live. Same code, different moment.
- **Network egress.** An agent arm with `web=` sends queries out of the
  process. That is fine for preprints. For confidential submissions it is a
  decision for the team before production.
- **GROBID in production.** If a GROBID arm is chosen, production runs a
  GROBID service. VerifiCite already does; it is a deployment task.
- **Injected errors are synthetic.** Walters & Wilder and adjudicated base
  errors are the real positives; the report shows results on them apart.

## Building plan

Milestones end in gates, as in [plans/2026-10-23-harness-in-mmqc-utils.md](plans/2026-10-23-harness-in-mmqc-utils.md).
A detailed plan per milestone is written when it starts.

### Milestone 0 — branch and scaffold

- Branch `ref-checklist` from `harness-web-access` (done, 2026-12-08).
- `mmqc_refcheck/` package: `pyproject.toml`, `src/` layout, tests, README,
  CHANGELOG, a CI job, the GROBID compose file pinned to
  `lfoppiano/grobid:0.8.2`.
- Boundary tests: `mmqc_refcheck` imports no `soda_mmqc`; no `soda_mmqc`
  module outside `refbench/` imports `mmqc_refcheck`.

**Gate 0A:** every existing suite passes; `fig-checklist` untouched.

### Milestone 1 — port VerifiCite

- Into `mmqc_refcheck`: `pdf.py` (PDF only: text-layer check; the LibreOffice
  and `.docx` paths are not ported), `grobid.py`, `references.py`,
  `lookups.py`, `citations.py`, `integrity.py`. Into `soda_mmqc/refbench`:
  `severity.py`, and the benchmark scripts as gold builders.
- VerifiCite's tests, offline, alongside.
- Environment: Crossref's polite pool takes a contact address from an
  environment variable, never from code.

**Gate 1A (port fidelity):** from the same cached GROBID output and
recordings, the ported code gives VerifiCite's results unchanged: every
reference's verdict, match, discrepancies and flags on the 49 papers and the
636 Walters & Wilder citations, and the flag rule table applied to the
adapter's answers agrees with VerifiCite's severity on every one of them; every link on the 19 linking papers; every
integrity notice. Any difference is explained before going on.

### Milestone 2 — text without GROBID

- Geometric extraction in `mmqc_utils` with its maintainer, tests on small
  fixtures of the three layouts (from CC-BY preprints).

**Gate 2A:** on the 49 PDFs, no digit-only run left outside the body text,
superscript citations marked, and every existing `mmqc_utils` test still
passing.

### Milestone 3 — store, gold, errors

- `refbench/manifest.csv` and `store.py`; VerifiCite's assets copied in by
  checksum.
- Review Commons intake: the team provides the PDFs; the manifest records
  preprint DOI and version, published DOI, licence, citation style and layout.
- Gold builders per stage, VerifiCite's `answer_keys.py` and
  `citation_keys.py` ported, a JATS reader for the published versions, an
  abstract fetcher.
- `errors.py`, `expectations.py`, CSL rendering, the generator's tests.
- Adjudication of VerifiCite's 131 alarms (can run in parallel with the rest).

**Gate 3A:** gold counts per stage and split are reported; a human has
reviewed a sample of generated errors for realism; `expectations.py` is
committed. No run before this gate.

### Milestone 4 — runner and audit

- `content=`, `web=`, `orientation=` on `run_check_live`.
- Text-part SHA-256 in the session audit (`mmqc_harness`).
- An orientation for sessions with network (the harness refuses `web=True`
  without one).

**Gate 4A:** the `fig-checklist` runtime snapshot of Milestone 1 of the
harness plan is byte-identical; all suites pass.

### Milestone 5 — the stage experiments

For each of exp-13 to exp-17, in this order (13, 14 and 16 need no web and
can run in parallel; 15 needs the error generator and web; 17 needs abstracts
and tiers):

1. Preregistration note, committed before any run.
2. Checklist folder `ref-checklist-expNN/` with the stage's skill
   (`<skill>/v1/SKILL.md`) and its `schema.json`, `eval-manifest.json`,
   `benchmark.json`, `version-manifest.yaml`, `model-defaults.yaml`.
3. The stage module in `mmqc_refcheck/stages/`: input and output types, code
   arms, the agent arm's content builder.
4. `experiments/exp-NN-<slug>/run.py`.
5. Smoke run on three tune documents; `max_turns` and cost estimate set.
6. Full run on tune and held-out; scoring; notebook in
   `notebooks/experiments/`.

**Gate 5A per experiment:** every session accounted for (prediction or kept
failure), scores computed, notebook committed.

### Milestone 6 — the report and the team's choice

One report across stages ([The report for the team](#the-report-for-the-team)).
The team chooses an arm per stage. The choice is recorded in this note with its
date and reasons.

### Milestone 7 — workflow and end to end

- `mmqc_refcheck.workflow.run(pdf, choice)`.
- exp-18: all code against the team's choice, on the held-out preprints.

**Gate 7A:** exp-18 reported. The benchmark series is done.

### After the series (not in this plan)

The production checklist folder `ref-checklist` (production topology, skills
of the chosen agent arms), Langfuse publishing through the existing publisher,
the soda-curation integration brief, GROBID as a production service, and the
egress decision for confidential manuscripts.

## Workflows to run

Setup, once per machine:

```bash
git checkout ref-checklist
docker compose -f mmqc_refcheck/docker-compose.yml up -d grobid   # GROBID 0.8.2 on :8070
export ANTHROPIC_API_KEY=...          # sessions use their own config directory, not a Claude Code login
export MMQC_REF_STORE=...             # optional; default is the gitignored store in the repository
python -m soda_mmqc.refbench.store build      # PDFs by checksum, GROBID output, JATS, deposits
python -m soda_mmqc.refbench.gold build       # gold per stage, from the store
python -m soda_mmqc.refbench.errors build     # error sets from their seeds; gold for erroneous documents
```

One stage experiment, for example stage 1:

```bash
python experiments/exp-13-reference-extraction/run.py --dry-run   # what would run: arms, examples, sessions
python experiments/exp-13-reference-extraction/run.py --smoke     # three tune documents
python experiments/exp-13-reference-extraction/run.py             # everything; reruns skip what exists
mmqc score ref-checklist-exp13 --check extract-reference-list \
  --predictions experiments/runs/exp-13-reference-extraction/<arm>/rep-00
```

What `run.py` does, in order: checks the store's build against the
preregistration; runs the code arms, which write
`experiments/runs/exp-NN-<slug>/<arm>/rep-00/<example>/prediction.json`; runs
the agent arms through `run_check_live(..., content=<stage builder>,
output=experiments/runs/exp-NN-<slug>/<arm>)`; scores every leaf with
`SODA_MMQC_GOLD_DIR` pointing at the store.

End to end, after the team's choice:

```bash
python experiments/exp-18-end-to-end/run.py --choice all-code
python experiments/exp-18-end-to-end/run.py --choice team
```

## The report for the team

One document, per stage, held-out first and tune after:

- the stage's main measures for every arm, with spread over replicates and an
  interval over documents (paired by document between arms);
- by difficulty tier, by citation style and by layout where relevant;
- coverage (Layer S recall) for every agent arm, so a session that stopped
  early is visible;
- cost and tokens per document, wall time per document, failures by kind;
- for stage 3, the sources the agent used and how often a fetch failed;
- results on real positives (Walters & Wilder, adjudicated base errors) apart
  from injected ones.

The report makes no recommendation of its own beyond what the numbers say.
The choice is the team's.

## Decisions

All 2026-12-08 unless dated otherwise.

1. VerifiCite is rewritten inside mmQC, not installed as a dependency.
2. The benchmark comes first. Production code is written after the series,
   except the modules both share.
3. v1 checks: linking, identity (with resolvability and work type as fields),
   retraction status, context fit. Citation function is v2.
4. Context fit is a topic check at two levels, from title and abstract, with
   values `yes`, `no`, `cannot_assess`.
5. Data: VerifiCite's set to tune, the published Review Commons preprints held
   out.
6. Review Commons documents arrive as PDFs; only those later published are
   used.
7. Production input is PDF. No `.docx` path is built or benchmarked.
8. Shared core, own data: harness, folder contract, runner, scorer and
   reporting are shared; store, gold, errors and stages are the reference
   work's own. The store stays local; the Hugging Face Hub may host it later.
9. The runner stays generic. Each experiment's `run.py` owns its workflow.
10. The modules benchmark and production share live in a production package,
    so production is the chosen arms plugged together.
11. No adoption rule is preregistered. The report goes to the team, which
    decides.
12. Agent arms read text, not the PDF, because of the 18 MB limit and because
    images are not needed. The native PDF part is not an arm.
13. The 2026-10-20 draft's own tool registry with record and replay is
    retired for this series: `web=` exists ([harness-web-access.md](harness-web-access.md)),
    and VerifiCite records its own lookups.
14. Alignment keys are fuzzy matches of excerpts as written (agreed
    2026-10-21), or exact IDs where the stage's input supplies them.
15. Stage 3 has one answer format for code and agent, made of facts: the
    2026-10-20 draft's per-field agreements without its judgements. It is not
    tied to VerifiCite's internal result.
16. Stage 3's arms: `code` on every entry; `agent-web` on a sample (every
    injected error plus 20 untouched entries per document); `escalate`, code
    first with the agent only on entries the code leaves inconclusive.
17. Stage 6's embedding arm uses `EMBO/ModernBERT-neg-sampling-PubMed`.

## Calls made in this note

Choices this note made without an explicit decision. Each can be changed.

- Package name `mmqc-refcheck` (import `mmqc_refcheck`); benchmark code in
  `soda_mmqc/refbench/`.
- `claude-sonnet-5-5`, 3 replicates per agent arm.
- Stage 3's agent arms get all of `web=True` (their best case); the audit
  shows what they used.
- The arm "agent with the ported lookups as tools" is left out.
- Stage 3 has three sets: controlled (rendered from records, both forms),
  honest (real printed entries) and Walters & Wilder. Only the controlled set
  is rendered, with one CSL style, so clean and erroneous entries look alike.
- Stage 3's answer fields (`found`, `matched_doi`, per-field agreements with
  `spelling`, `incomplete` and `word_missing`, `doi_status`, `work_type`), the
  rule that the title names the work, and the flag rule table.
- Stage 3's code arm reads the printed string only (VerifiCite's own path);
  only `agent-web` takes the fields-only form.
- What counts as inconclusive for `escalate`: everything red, orange or grey.
- Stage 1 aligns on `first_author`, `year` and `title`, with the gold
  normalised to all three.
- Stage 6's tiers are chosen by OpenAlex topics, not by embeddings.
- Walters & Wilder keeps its topic split, so the held-out set has real
  fabrications.
- Fabricated entries for injection are written by an OpenAI model.
- Retraction status has no agent arm; acknowledgment of a retraction is v2.
- Stage 2 and stage 1's printed-string score use two gold qualities, reported
  apart.
- Copy-editing differences between preprint and published entries are not a
  gold source in v1: the preprint's printed entries would first have to be
  extracted and aligned. Revisit if real positives are too few.
- Experiments numbered exp-13 to exp-18.
- `severity.py` is kept for Gate 1A only; `flagging.py` re-expresses its rules
  on stage 3's answer, both in `soda_mmqc/refbench/`.
- `reference-format-alphabetical` stays in `doc-checklist`.

## Left to the builder

- How to score `raw` in stage 1 where the gold has no printed string: an N/A
  sentinel in the gold, and Layer 2 reported on the printed subset only, is
  one way.
- `max_turns` per stage, from smoke runs.
- Whether stage 3 needs batches instead of one session per document.
- Exact skill names and prose, within the contracts above.
- How many Review Commons preprints have Europe PMC full text (stage 4's
  source), and how many deposits pass the count check (stage 1).
- The CSL style used to render stage 3's strings.
- Concurrency for the web arm, within Anthropic's and Crossref's rate limits.

## v2: citation function, and other deferred work

### Citation function

What it would classify, per in-text citation: **stance** (scite's
`supporting`, `contrasting`, `mentioning`) and/or **intent** (SOFT, Duan & Tan
2026: `Contextualize`, `SignalGap`, `HighlightLimitation`,
`JustifyDesignChoice`, `Use`, `Modify`, `EvaluateAgainst`), possibly with
SOFT's content type (`PerformedWork`, `Discovery`, `ProducedResource`).
Reference-level labels emerge as the union of citation-level ones.

What it would take to build:

1. **A taxonomy decision.** Stance, intent, content type, or a combination;
   whether to collapse SOFT for biology; which reading of "supporting" (the
   citing statement agrees with the cited finding, or the citation is offered
   as evidence).
2. **Gold for stance.** scite's citation graph per cited DOI
   (`/api_partner/citations/citing/{doi}`) needs a partner token (sales), and
   terms that allow storing labels. Labels map to citation rows by cited work,
   section and order; ambiguous rows are left unlabelled. scite's accuracy on
   the rare classes is low (near 60% for `supporting` and `contrasting`, quoted
   second-hand), so every such label and a sample of `mentioning` is confirmed
   by a human.
3. **Gold for intent and content type.** No external source: human annotation
   from scratch, with an annotation guideline and two annotators on a sample
   to measure agreement (κ).
4. **Minimal pairs.** Stance rewrites of a citing clause ("consistent with" →
   "in contrast to") by the error generator, written by a model of another
   family, to test whether the label flips.
5. **The stage.** Input: the citation rows of stage 4 with their sentences and
   paragraphs. Output: one label per row per axis. Scoring: `multiclass`,
   macro-F1, per-class precision and recall, and agreement with human
   annotators as the ceiling.
6. **A baseline.** There is no mechanical baseline worth the name; the agent
   is compared with human agreement, and with scite where scite has labels.

### Other deferred items

- Whether a cited retraction is acknowledged in the text (needs a judgement on
  the citing passage; the error generator would add "(retracted)" controls).
- Self-citation: a field computed from the manuscript's and the cited work's
  author lists.
- The arm "agent with the ported lookups as tools".
- OpenAI arms: `web=` is Claude-only; OpenAI's hosted `web_search` would be a
  separate step.
- Copy-editing differences as a source of real positives.

## What the 2026-10-20 draft said that no longer holds

- **Base documents.** It built the benchmark from real `.docx` submissions,
  spiked in place, with reference-manager fields as gold. Production input is
  PDF, so errors are injected into records and citation targets, and the gold
  comes from Crossref deposits and JATS.
- **JATS.** It set JATS aside. JATS of published versions is now a main gold
  source.
- **Tools.** It designed an mmQC-owned capability registry with record and
  replay, and ruled out built-in `WebFetch`. `web=` now grants the built-in
  tools and PubMed ([harness-web-access.md](harness-web-access.md)); code arms
  record their own lookups.
- **Skill tree.** Its seven checks under one entry point were a production
  design. The production design now follows the series; the series has one
  skill per stage.
- **Grades.** Its per-field agreements are kept, refined (`spelling`,
  `incomplete`, `word_missing`). Its grade, `likely_fabricated` and PASS or
  FAIL decision are dropped: they are judgements, and judgements belong
  downstream.
- **`partly`** in context fit: dropped; the two levels carry it.
