---
title: Reference checklist (design note)
date: 2026-12-14
updated: 2026-12-18
tags: [ref-checklist, references, citations, skills, grobid, verificite, benchmark, harness]
status: draft
supersedes: the 2026-12-08 rewrite (826b6aa33); revises the 2026-10-20 draft
sources:
  - team meeting, 2026-12-11
  - VerifiCite repository (local; tags baseline-v1, linking-v1, integrity-v1)
  - harness-web-access.md
  - https://grobid.readthedocs.io/
  - https://arxiv.org/html/2601.05103v1
  - https://doi.org/10.1162/qss_a_00146
  - https://docs.scite.ai/
  - https://api.biorxiv.org/
---

# `ref-checklist` — design note

Planning only. No skill, schema, data or code for references exists yet.
This version follows the team meeting of 2026-12-11, which set the direction:

- **One PDF in**, the same input for the benchmark and for production.
- **Two arms** for reading the references out of it: a pure agent, and
  GROBID.
- **Gold in the repository**, in the example folders every other check uses,
  taken from VerifiCite's ground truth.
- **Hierarchical skills**, starting from the entry point `do-ref-checklist`.
- **Production processing in `mmqc_utils`**, so that soda-curation runs the
  same code as the benchmark.
- **One paper end to end first**, then the others, then the experiment.

It keeps from the 2026-10-20 draft what the meeting kept: the seven checks,
the skill tree, and one document as the unit of analysis. The draft's
harness extension, spiking, scite and later checks are kept at the end,
marked as parked. The 2026-12-08 rewrite (commit `826b6aa33`) is replaced;
its facts on VerifiCite are reused here where they still hold.

Open decisions are collected in
[Decisions still open](#decisions-still-open). Taxonomies proposed here (citation
function, cited-work type, identity-match grades) are drafts for a human to
settle, not choices made by this note.

## Status, 2026-12-18

- **Extraction is agentic (decided 2026-12-16).** On 36 papers (2,413 entries; EMBO Press, Nature,
  PLOS, J Biol Chem, LSA, bioRxiv; author-year and numbered styles) Claude Sonnet 5.5 with
  `list-reference-entries` v2 finds every entry, invents none; GROBID 0.8.2 loses about 3% (9% on
  bioRxiv). GROBID is not pursued; the GROBID arm, client and merge rule stay as a record. Details in
  [log.md](log.md) (2026-12-15 to 2026-12-18) and the M5b plan
  ([plans/2026-12-16-ref-checklist-m5b-gold-39.md](plans/2026-12-16-ref-checklist-m5b-gold-39.md)).
- **The checks live in `doc-checklist/`**, not `ref-checklist/` (2026-12-15).
- **The weak point is the PDF text**, guarded by the PDFium page fallback and
  `tests/test_reference_text_coverage.py`. `mmqc_utils` 0.4.0's `shrink_pdf` keeps that text
  byte-identical; 0.3.6's rewrote it.
- **Next: [M8, references as Crossref records](#m8-references-as-crossref-records-decided-2026-12-18).**
  Sections below written before 2026-12-16 still describe GROBID as a candidate.

## What the checklist should catch

| # | Check | What goes wrong when it fails |
|---|-------|-------------------------------|
| 1 | Every in-text citation matches an entry in the reference list, and every entry is cited | A claim with no traceable source, or a list padded with uncited works |
| 2 | Each entry is described well enough to be resolved (DOI, URL, or journal + volume + pages) | A reader cannot find the work |
| 3 | The DOI/URL resolves to the work the entry describes (title, authors, year, venue agree) | A typo at best, a **hallucinated reference** at worst |
| 4 | The cited work is not retracted (or the retraction is acknowledged) | The manuscript rests on withdrawn evidence |
| 5 | Each citation's function is classified from its context | Input to editors and to check 7; not a pass/fail on its own |
| 6 | Each cited work's type is identified (research article, review, preprint, book, …) | Input to editors; some combinations are findings (see below) |
| 7 | The cited work belongs in the passage and in the paper where it is cited, whatever its stance | An out-of-context citation: an error (wrong entry), a hallucination, or a citation inserted for other reasons than the science |

Checks 1–4 are **verifications** with a right answer. Checks 5–6 are
**classifications** that describe rather than judge. Check 7 is a
**judgement** that two careful readers can disagree on. The three kinds
need different gold, different metrics and different confidence in the
result.

### Order of work

1. **`do-ref-checklist`, with one output for now: the document's reference
   list**, each entry a normalised string. This is the first test of the
   skill hierarchy, and the first comparison of GROBID against a pure agent.
   It is scored at document level and at layer S: which entries were found,
   which were missed, which are spurious.
2. **`reference-resolvable` (check 2) and `reference-identity-match`
   (check 3).** VerifiCite already does both in code. Each entry is parsed
   into fields (GROBID's structure plus a few of our own), scored at
   layers 1 and 2, and checked against the record of the work it names.
   Code is the expected winner here, but VerifiCite's code is not perfect,
   so the assumption is tested: an agent arm with PubMed or Crossref access
   (through `web=`, or through dedicated mcp and/or tools) runs against the code on the same entries.
3. **The rest** (checks 1 and 4–7), later.

Each step starts with one paper end to end, checked against the benchmark
and against what soda-curation will run, then adds the other papers, then
runs the experiment.

## One PDF in, two arms

The input is the manuscript PDF, for the benchmark and for production. The
benchmark turns it into model input with an `Example` class in
[examples.py](../soda_mmqc/core/examples.py), named by `example_class` in the
check's `benchmark.json`. Today only `figure` and `word` exist. Two are added:

| Class | `example_class` | What the harness is sent |
|---|---|---|
| `PdfExample` | `pdf` | the PDF's text, from `mmqc_utils.document_to_html` (pypdf, page by page), as one text part |
| `TeiXmlExample` | `tei-xml` | GROBID's TEI for the same PDF, made once by the `mmqc_utils` GROBID client and stored with its run record (GROBID version, parameters, SHA-256 of the PDF) |

Both are inputs to the agentic harness. The first is the pure agentic arm.
The second is how GROBID's output reaches agent skills.

**Arms for `do-ref-checklist` in step 1:**

- **Agentic.** `PdfExample` text, then `do-ref-checklist`, which calls
  `list-reference-entries`: one row per entry, copied as printed.
- **GROBID, as code.** PDF to GROBID (`processFulltextDocument`), then each
  `biblStruct`'s `note[@type="raw_reference"]`, normalised: one row per
  entry. No model and no harness. The script writes its answers in the
  runner's layout (`<run>/<arm>/rep-01/<example>/…`), so `mmqc score` scores
  it like any agent arm: [scoring.py](../soda_mmqc/core/scoring.py) reads
  predictions by example and never asks what produced them.

**Later, and only if GROBID earns it.** If GROBID finds the entries at least
as well as the agent, and code is not better still for what follows, the TEI
becomes the agent's input for the downstream skills (structuring,
verification), through `TeiXmlExample`. Whether an agent arm also reads the
TEI in step 1 is open.

**Network access, for the steps after extraction.** Extraction needs none.
For verification, the agent reaches PubMed and Crossref either through
`web=` alone (`WebSearch` and `WebFetch`, plus Anthropic's PubMed MCP server,
which `web=` already grants), or through dedicated tools: a PubMed MCP
server, or Crossref tools of our own. Which one is decided at that step (see
[Crossref](#crossref)).

Things to get right:

- `ExampleFactory.create` loads content even when only scoring, so loading
  must be cheap. `TeiXmlExample` reads a stored TEI and never calls GROBID.
- The whole `content/` folder is staged into the session. The PDF arm must
  not find the TEI there. Where the TEI file sits is settled when the
  classes are built.
- The harness's PDF part (`document`) is not used: the meeting chose text,
  and the part is refused above 18 MB.
- pypdf text of a two-column article can interleave columns and carry line
  numbers and running headers. The first paper shows how much that matters.
  The 2026-12-08 rewrite tried a geometric fix on pypdf ("Text without
  GROBID", commit `826b6aa33`).

## Output of `do-ref-checklist`, and normalisation

For now `do-ref-checklist` answers with the reference list and nothing else,
one row per entry, in printed order:

```json
{"outputs": [
  {"reference": "Akira S, Maeda K (2021) Control of RNA stability in immunity. Annu Rev Immunol 39:481-509"},
  {"reference": "…"}
]}
```

It is a list of one-field objects rather than a bare list of strings because
the scorer reports coverage (missed and spurious entries, layer S) only for a
list of objects with an alignment key. A bare list gets one Hungarian score
per document. Later checks add fields to the same rows.

| Contract | Content |
|---|---|
| `schema.json` | `outputs[]` of `{reference: string}`, required, nothing else, in the strict wrapper the other checks use |
| `eval-manifest.json` | `list_alignment: {outputs: [reference]}`; `outputs[].reference` is `graded_string` with `string_compare: fuzzy`, threshold set from the first paper's scores |
| `benchmark.json` | `example_class: pdf`, and the examples |

**Normalisation is code, not the model's job.** The agent copies each entry
as printed. One function, `normalize_reference()` in `mmqc_utils`, makes the
normalised string. It is a port of VerifiCite's `normalize()`
(`src/references.py`): one spelling for dashes and quotes, soft hyphens
removed, Unicode NFKC, whitespace collapsed. The same function runs on the
gold when it is built, on every arm's output before scoring, and in
production. A model asked to normalise would do it a little differently each
time. Code does it the same way everywhere.

Normalisation does not fix a word hyphenated across a line break
(`lit- erature`), nor small differences between the PDF and the Crossref
deposit (italics lost, a DOI appended). Fuzzy matching absorbs them; the
first paper shows by how much.

**Later fields.** At the structuring step the rows gain fields from GROBID's
`biblStruct` (authors, title, year, journal, volume, pages, DOI) plus a few
of our own, scored at layers 1 and 2. They are defined at that step.

## Unit of analysis: one document

The harness runs per document, as it runs per figure. One example is one
manuscript. Its references and citations are lists inside the output schema,
as panels are inside a figure's output, and accuracy on those lists is
scored at layer S (Hungarian row matching on `list_alignment` keys, then
layer 1/2 on matched rows).

### Two lists, and which checks use which

| List | Row | Checks | Natural count |
|---|---|---|---|
| `references[]` | one entry of the reference list | 1 (is it cited), 2, 3, 4, 6 | 50–120 |
| `citations[]` | one in-text citation of one entry | 1 (does it match), 5, 7 | 100–300 |

A citation group `(Smith 2019; Lee 2020)` gives two rows. A reference cited
four times has four citation rows.

**Options for the citation rows:**

- **(a) Flat `citations[]` at the root**, each row carrying the
  `reference_id` it resolves to (or none). Orphan citations, which have no
  entry, fit naturally. That is exactly what check 1 must report.
- **(b) Nested `references[].citations[]`.** The evaluator supports nested
  predictive lists: `plot-axis-units` aligns `axis` rows inside `panel_label`
  rows in [do-fig-checklist-cm's manifest](../soda_mmqc/data/checklist/fig-checklist-exp06/do-fig-checklist-cm/eval-manifest.json).
  It reads well for 5 and 7, but has nowhere to put an orphan citation.

Recommendation: (a) for checks 1, 5 and 7, and `references[]` for 2, 3, 4
and 6. Each check owns one list, as each `fig-checklist` check owns its
`outputs[]` of panels.

### Alignment keys

Layer S is only as good as its keys. `fig-checklist` aligns on
`panel_label`, which the figure prints. References and citations have no
printed label in author-year style, so the choice needs care:

**Agreed (2026-10-21): fuzzy text match, not semantic similarity.** The
keys are excerpts copied from the document, so a correct prediction is
nearly the same string as the gold. Edit distance (`string_compare:
fuzzy`, rapidfuzz `fuzz.ratio` after lowercasing and stripping, already in
[leaves.py](../soda_mmqc/core/leaves.py)) detects that. Semantic similarity
would also match a paraphrase, or a different sentence about the same
thing, which is what alignment must not do.

- **References (revised 2026-12-11):** one key, `reference`, the normalised
  printed string, fuzzy. It replaces `first_author` + `year`, which need each
  entry parsed first, and that is step 2's job. In step 1 the list is
  `outputs[]`, as in every other check; it becomes this table's
  `references[]` once a second list exists. A position in the list is never
  a key: one skipped entry would shift every later position.
- **Citations:** keys `marker` (as written, `Smith et al, 2019`) and
  `sentence` (the sentence it sits in), both fuzzy. The ordinal position
  (n-th marker in reading order) is not used, for the same reason as
  `reference_id`. Hungarian matching resolves repeats of the same marker in
  the same sentence by order.
- **Venue is left out for now.** `publication_venue` would separate
  same-author, same-year entries, and every type has one: the journal for
  an article, the publisher for a book, the server for a preprint, the
  hosting database for a dataset, the domain for a web page. The problem is
  the spelling, not the existence. The same venue is written several ways
  (*J Cell Biol* / *J. Cell Biol.* / *Journal of Cell Biology*; *bioRxiv* /
  *Cold Spring Harbor Laboratory*; *Oxford University Press* / *OUP*), and
  edit distance scores those as different. A key that misses on correct
  predictions harms alignment more than it helps. Add it only if ties turn
  out to matter, and then with normalisation (e.g. ISSN-based journal
  abbreviations) rather than raw strings.
- **To be seen:** `fuzz.ratio` compares whole strings, so a prediction that
  copies a shorter or longer span of the sentence than the gold scores
  lower than its correctness deserves. If that shows up in the first runs,
  a partial-match variant (`fuzz.partial_ratio`) would be a new
  `string_compare` mode. Until then, the schema should say to copy the
  whole sentence, and thresholds should be set from observed scores.

### Scale, coverage and dispatch

One session per manuscript, running seven checks over ~80 references and
~200 citations, is a much bigger job than one figure with eleven checks.
[exp-08](experiments/exp-08-arrangements-sonnet.md) left partial dispatch
open even at figure scale. Here there is a second failure: **partial
coverage**, a check that reports the first 30 references and stops. Layer S
recall on `references[]` and `citations[]` measures this directly, so it
should be a headline number from the first run, not a footnote. Batch tools
(in the parked harness extension) keep the turn count down. The `max_turns` ceiling for this checklist
should be set from measured sessions, as exp-07 did for `fig-checklist`.

### On-disk sketch

**Superseded (2026-12-11):** the input is a PDF, and the layout is in
[Data and gold](#data-and-gold). The 2026-10-20 sketch (`.docx`, `source/`,
`replay/`, real Word submissions spiked in place) is in git history,
commit `77a309a2c`.

## Skill tree (draft)

```text
do-ref-checklist                      entry: the whole checklist on one document
├── citation-reference-linkage        check 1          → citations[], references[].cited
│   ├── list-reference-entries        shared
│   └── list-citation-markers         shared
├── reference-resolvable              check 2          → references[]
│   └── list-reference-entries
├── reference-identity-match          check 3          → references[]     tools: doi-resolve, bibliographic-search, compare-metadata, fetch-url
│   └── list-reference-entries
├── reference-retraction-status       check 4          → references[]     tools: retraction-status
│   └── list-reference-entries
├── cited-work-type                   check 6          → references[]     tools: doi-resolve
│   └── list-reference-entries
├── citation-function                 check 5          → citations[]      tools: none
│   ├── list-citation-markers
│   └── read-citation-context         shared: the passage around a citation, and the part of it the citation attaches to
└── citation-context-fit              check 7          → citations[]      tools: fetch-abstract
    ├── list-citation-markers
    └── read-citation-context
```

**Step 1 uses one branch of it.** `do-ref-checklist` calls
`list-reference-entries` and returns its list, in the output above. The rest
of the tree is added check by check. The `tools:` annotations are the
2026-10-20 draft's capability names. How the later checks reach the network
is open: `web=`, or dedicated tools (see [Crossref](#crossref)).

The tree follows the harness's rules for a hierarchy:

- each skill's `requires` names exactly the skills its prose calls with the
  `Skill` tool, and validation refuses a mismatch;
- a production checklist has one entry point, `do-ref-checklist`, and every
  pinned skill is reached from it;
- every version of a skill keeps the same `requires`.

### Where the skills live

In mmQC, under `soda_mmqc/data/checklist/doc-checklist/`, beside the prompt-based
document checks, because these are document-level checks (decided
2026-12-15; the folder was `ref-checklist/` until then): a folder per
skill, with `vN/SKILL.md` per version and the contracts above the versions,
plus the checklist's `version-manifest.yaml` (one pinned version per skill)
and `model-defaults.yaml`. The benchmark reads them from there. For each
example, `assemble_runtime`
([runtime.py](../mmqc_harness/src/mmqc_harness/runtime.py)) builds a sealed
runtime holding the entry skill, every skill its prose reaches (one version
each), and the example's content. The benchmark never reads Langfuse.

**Langfuse when ref-checklist becomes production, not before.** Langfuse is
the line between research and production. CI publishes only the checklists
listed under `"skills"` in
[production.json](../soda_mmqc/data/production_prompts/production.json)
(today `fig-checklist`), from `master`, labelled `production`, and
soda-curation pulls them with `mmqc-skills pull`. Publishing earlier gives
the benchmark nothing, and it would put unvalidated skills where
soda-curation reads. Meanwhile the folder is built to the production rules
from the start, and
`.github/scripts/publish_langfuse_skills.py --dry-run` (no credentials
needed) is the check that it could be published.

Notes:

- **`list-reference-entries` and `list-citation-markers`** play the role
  `classify-panels` plays: the inventory every check starts from. Two
  inventories instead of one, because the lists differ.
- **`read-citation-context`** returns the sentence and paragraph around a
  citation, and the part of the sentence it attaches to, which is rarely
  the whole sentence: in "X binds Y (A 2019) and is degraded by Z (B 2020)",
  each citation attaches to half of it. `citation-function` reads the
  attachment. `citation-context-fit` reads the passage.
- exp-08 found the separate inventory skill invoked in 27 of 185 sessions
  when it was available. Measure whether these shared skills are used before
  relying on them.
- **Self-citation** is not a function of the context. It is a property of
  two author lists, the manuscript's and the cited work's, and `doi-resolve`
  returns the second. Proposal: a field in `reference-identity-match` (or
  `cited-work-type`), with the matching done by `compare-metadata` and the
  skill adjudicating ambiguous initials. Not a check of its own.
- **Linkage** in author-year style (EMBO Press house style) needs care that
  numbered style does not: `et al.`, `Smith & Jones`, `2019a/b` suffixes,
  narrative `Smith et al (2019) showed`, and two `Smith 2019` entries
  without suffixes. Submissions to other journals add numbered,
  superscript and bracketed styles. Reference-manager fields (EndNote,
  Zotero, Mendeley) carry the citation→entry link in most submissions. They
  are read separately as gold and do not reach the model (see
  [Base documents](#base-documents)).

## Where the code lives

**Decided (2026-12-11): the data processing production runs lives in
`mmqc_utils`.** soda-curation installs `mmqc-utils` and never `soda_mmqc`,
so code there runs unchanged in both places. Code only the benchmark needs
stays in `soda_mmqc`.

| Piece | Where | Why there |
|---|---|---|
| PDF to text | `mmqc_utils`, exists (`document_to_html`) | production sends the same text |
| `normalize_reference()` | `mmqc_utils`, new | gold, arms and production normalise alike |
| GROBID client: PDF in, TEI out; parameters pinned; server URL from `GROBID_URL`; `/api/version` recorded with each result | `mmqc_utils`, new | soda-curation calls GROBID with the same settings |
| TEI to reference strings (the `raw_reference` notes) | `mmqc_utils`, new | the GROBID arm now, production if GROBID is chosen |
| `PdfExample`, `TeiXmlExample` | `soda_mmqc/core/examples.py` | benchmark only |
| gold builder: VerifiCite's answer keys to `expected_output.json` | `soda_mmqc`, a script | benchmark only |
| GROBID arm: PDF to predictions in the run layout | `soda_mmqc`, a script | benchmark only |
| skills and contracts | `soda_mmqc/data/checklist/doc-checklist/` | published to Langfuse later |

For GROBID and TEI, this revises decision 7 of
[harness-production-integration.md](harness-production-integration.md)
(2026-10-24), which kept `mmqc_utils` to conversion utilities. `mmqc_utils`
has its own maintainer, who has to agree. The client posts a file over HTTP.
The standard library's `urllib` can do that with a hand-built multipart
body. `requests` or `httpx` would be a new dependency, put behind an
optional extra (`mmqc-utils[grobid]`) if used. That choice is made in M2.

## GROBID: one service, the same in mmQC and soda-curation

GROBID is a server, not a library. If the GROBID arm is chosen, soda-curation
runs the same service with the same settings as the benchmark; otherwise the
benchmark does not describe production. Whether soda-curation can carry that
is part of deciding whether GROBID is viable.

**Settings, pinned in `mmqc_utils`:**

| Setting | Value | Note |
|---|---|---|
| Image | `lfoppiano/grobid:0.8.2` | VerifiCite's; its numbers were measured with it |
| Endpoint | `/api/processFulltextDocument` | the whole PDF; the reference list is GROBID's `listBibl` |
| `includeRawCitations` | `1` | each entry's printed text, `note[@type="raw_reference"]` |
| `consolidateHeader`, `consolidateCitations` | `0`, `0` | GROBID calls no Crossref (decided 2026-12-11; VerifiCite sets `consolidateHeader=1`) |
| Server URL | from `GROBID_URL` | VerifiCite hard-codes `localhost:8070` |

Each result is stored with GROBID's version (from `/api/version`), the
parameters and the PDF's SHA-256, so a TEI says how it was made.

**In mmQC:** a compose file runs the service for development and for
making the stored TEI. Tests use a recorded TEI and no server.

**In soda-curation:** a compose service with the same image, and an
`mmqc-utils` release that has the client. soda-curation pins 0.3.3 today,
while `mmqc-harness` already needs 0.3.5 or later. To weigh before
production:

- the service's memory and CPU, and the time per PDF (VerifiCite allows
  300 s);
- one more service to deploy and watch;
- no data leaves our machines. GROBID is self-hosted, unlike an agent with
  web access, and that matters for confidential submissions.

## Data and gold

**The first set: 10 papers from VerifiCite.** VerifiCite's gold for
extraction is the reference list each publisher deposited at Crossref. For
these 10 papers every entry is deposited as printed text (Crossref's
`unstructured`), and that text is trusted as gold (checked 2026-12-11):

| VerifiCite id | DOI | Journal | Entries | Citation style |
|---|---|---|---|---|
| emboj-01 | 10.1038/s44318-026-00966-y | EMBO J | 52 | author-year |
| emboj-02 | 10.1038/s44318-026-00933-7 | EMBO J | 57 | author-year |
| embor-01 | 10.1038/s44319-025-00580-9 | EMBO Rep | 102 | author-year |
| embor-02 | 10.1038/s44319-025-00593-4 | EMBO Rep | 106 | author-year |
| emm-01 | 10.1038/s44321-026-00553-y | EMBO Mol Med | 70 | author-year |
| emm-02 | 10.1038/s44321-024-00152-9 | EMBO Mol Med | 118 | author-year |
| msb-01 | 10.1038/s44320-026-00247-0 | Mol Syst Biol | 144 | author-year |
| msb-02 | 10.1038/s44320-026-00243-4 | Mol Syst Biol | 55 | author-year |
| nature-01 | 10.1038/s41586-026-11230-y | Nature | 127 | numeric, superscript |
| nature-02 | 10.1038/s41586-026-11272-2 | Nature | 69 | numeric, superscript |

That is 900 entries, counted by hand in VerifiCite's manifest. The other 39
VerifiCite papers were deposited as fields or DOIs only, without the printed
text. Their gold needs manual work and comes later.

**Layout:** the example contract every check uses.

```text
soda_mmqc/data/examples/10.1038_s44320-026-00243-4/
  content/s44320-026-00243-4.pdf                  what the arms read
  checks/do-ref-checklist/expected_output.json    the gold
```

- The folder is named by the DOI with `/` as `_`, like
  `10.1038_s44318-024-00316-w`.
- Gold sits under `checks/<check>/`. The meeting notes said
  `<ID>/do-ref-checklist/`, but the code reads `checks/`
  ([examples.py](../soda_mmqc/core/examples.py)).
- `do-ref-checklist`'s `benchmark.json` lists the folders.
- Where the stored TEI goes is settled with the classes
  ([above](#one-pdf-in-two-arms)).

**Gold is generated, not typed.** A script:

1. reads VerifiCite's `benchmark/answer_keys/<id>.json`;
2. keeps each entry's printed text, in order;
3. applies `normalize_reference()`;
4. writes `expected_output.json`, recording beside it where the gold came
   from (VerifiCite's commit, the date the deposit was fetched, its entry
   count).

Its test checks that the count matches VerifiCite's hand count, and that
scoring the gold against itself gives 1.0.

**The deposit is not the PDF.** What the publisher sent Crossref can differ
slightly from what it printed (italics lost, DOIs added). Normalisation and
fuzzy matching absorb that; the first paper shows how much.

**Order.** msb-02 first, end to end: 55 entries, 9.7 MB PDF, author-year,
two columns. Then the other 9.

**Before a PDF is committed**, its licence must allow it. Mol Syst Biol and
EMBO Mol Med are fully open access. EMBO J, EMBO Rep and Nature are checked
paper by paper. The repository has no Git LFS, and the PDFs are 5–16 MB
each. A paper whose licence does not allow it stays out until that is
settled.

## Providers and determinism

The meeting noted that Anthropic models give less consistent answers than
GPT models when they work through skills. The harness runs both:
`run_session(provider=...)` takes `openai` (the default) or `claude-sdk`,
and both constrain the answer to the check's schema (since 2026-11-26, see
[openai-agentic-structured-output.md](openai-agentic-structured-output.md)).
`fig-checklist` uses `gpt-5-mini` and `claude-sonnet-5-5`.

- **Extraction needs no network, so it runs on both providers.** Three
  replicates per agent arm measure how much the answer varies from run to
  run. That spread is reported as a result, next to recall and precision,
  not averaged away.
- **Verification with web access is Claude-only today:** `run_session`
  refuses `web=` on any other provider. At that step the options are to
  extend `web=` to OpenAI's hosted web search, to give both providers the
  same dedicated tools (a PubMed MCP server, Crossref tools), or to accept
  Claude for that check.
- **The GROBID arm is code.** With the same GROBID version and parameters it
  gives the same answer, so it runs once.

## Crossref

The meeting asked whether Crossref is needed, and what it would take.

**Off for now (decided 2026-12-11).** Step 1 reaches no outside service.
GROBID runs with all consolidation off, so it never calls Crossref, and
extraction needs no lookup.

**Crossref, or PubMed / PMC alone, is decided at the verification step.**
VerifiCite's code checks each entry against Crossref, arXiv and Europe PMC.
The agent arm that tests it (see [Order of work](#order-of-work)) needs
sources it can compare with. What each option takes:

| Option | For | What it takes |
|---|---|---|
| VerifiCite's lookups, ported | the code arm | Crossref's REST API needs no key. Its polite pool asks for a contact address, which VerifiCite reads from an environment variable. Pacing and retries are already written |
| `web=` | the agent arm | nothing to build: `WebFetch` read `api.crossref.org` in the 2026-11-30 live check, and `web=` already grants Anthropic's PubMed MCP server. Two limits: `WebFetch` returns a second model's reading of the page, not the page, and nothing is recorded for replay |
| dedicated tools | the agent arm | a PubMed MCP server, or Crossref tools of our own, added to the servers a caller can grant (`AGENTIC_MCP_SERVERS`). More work; in return, exact records that can be recorded and replayed |

PubMed covers biomedical journals, but not every reference a paper cites
(books, preprints, software, other fields). How many of the 10 papers'
references it misses is the measurement that settles whether Crossref is
needed.

## Building plan

Each milestone gets its own plan before work starts.

| Milestone | Work | Done when |
|---|---|---|
| M1. First paper | contracts of `doc-checklist/do-ref-checklist` (`schema.json`, `eval-manifest.json`, `benchmark.json`); msb-02's example folder, PDF and gold; the gold builder and its test | the gold validates against the schema, and scoring it against itself gives 1.0 |
| M2. `mmqc_utils` | `normalize_reference()`, the GROBID client, TEI to `raw_reference` strings; tests on a recorded TEI, no server; a compose file for GROBID 0.8.2; agreed with the `mmqc_utils` maintainer | tests pass |
| M3. GROBID arm | a script: PDF to predictions in the run layout | `mmqc score` scores msb-02 |
| M4. Agentic arm | **done 2026-12-15** on Claude (`TeiXmlExample` dropped: not needed); the OpenAI arm not run (its key was rejected) | scored; `publish_langfuse_skills.py --dry-run` passes for ref-checklist |
| M5. The other papers | **done 2026-12-17**: 10 papers, then 28 more from Crossref fields (M5b); 36 papers after dropping deposit, version and licence problems | scored |
| M6. Experiment | **decided without a preregistered report** (2026-12-16): agentic, on the M5 numbers | — |
| M7. soda-curation | **GROBID dropped.** Instead: the agentic `do-ref-checklist` into production (Langfuse, soda-curation), when the checklist is ready | same output as the benchmark |
| M8. Checks 2 and 3 | **designed 2026-12-18**: [references as Crossref records](#m8-references-as-crossref-records-decided-2026-12-18) | its own plan |

## M8: references as Crossref records (decided 2026-12-18)

**Idea.** Each extracted entry is turned into the Crossref record of the work it cites. Crossref's
record is the standard form of the reference: the full journal name, authors' given names, the
DOI. Using it as gold avoids the M5b problem, where printed text and deposit did not agree.

**One skill per test.**

| Skill | Tests | Status |
|---|---|---|
| `list-reference-entries` | every entry found | done |
| `resolve-reference` | the entry turned into its Crossref record (checks 2 and, through the fields, 3) | M8 |
| `preprint-has-publication` | a cited preprint has a published version, to flag | after M8, its own check |

**The hierarchy (2026-12-18).** The entry point calls skills, skills call skills; each skill's
`requires` names exactly what its prose calls:

```text
do-ref-checklist                 entry point: one row per entry; each check adds its fields
├── list-reference-entries       shared, no tools, no contract: the inventory
├── resolve-reference            check: each entry as its Crossref record
│   ├── list-reference-entries
│   └── tool: crossref           dedicated, fixed host, granted by name
└── preprint-has-publication     check (after M8)
    └── resolve-reference
```

**One benchmark per level.** Each check owns its contract and gold and is scored alone; the
entry point's contract is the union of its checks' (as in `fig-checklist`), versioned as checks
are added. Extraction (`do-ref-checklist` / `list-reference-entries`, 36 papers, layer S) is done;
resolution (sets A, B, C, and `publication_status`) and preprint-to-published (set D) follow. A
regression then shows its level: a missing row (extraction), a wrong field (resolution), or
missing PDF text (`tests/test_reference_text_coverage.py`).

**Output of `resolve-reference`, per entry** (rows of `outputs[]`, beside `reference`), in
Crossref's own field names:

```json
{"reference": "…as printed…",
 "publication_status": "published",
 "present_in_crossref": true,
 "registration_agency": "Crossref",
 "DOI": "10.1038/…",
 "title": "…", "author": [{"family": "…", "given": "…"}],
 "container-title": "…", "issued": 2019,
 "volume": "…", "issue": "…", "page": "…", "type": "journal-article"}
```

- **The fields are always filled.** From Crossref when the work is there, otherwise from the
  printed text. **`present_in_crossref`** says which. So production still gets structured data
  for every entry, and can decide whether `false` raises a warning on that record (possibly
  fabricated, or just not in Crossref: books, software, reports).

**Gold.**
- **Set A, clean:** the 2,197 of 2,413 entries whose deposit gives the DOI of the cited work. The
  gold is **that DOI's Crossref record, fetched once by code and frozen** in the example folder
  with its fetch date: Crossref records change, the gold must not.
- The 216 entries without a DOI (mostly PLOS: books, reports, software) are left unscored here:
  whether they "exist" is not a clean 1/0 against Crossref.
- **Set B, injected errors:** entries of set A with a changed year, a misspelt author, a changed
  title word, a changed DOI digit, and whole fabricated entries. Gold by construction: the
  original record (the skill must recover the work), or `present_in_crossref: false` for a
  fabricated one.
- **Set C, real model errors:** VerifiCite's ChatGPT citations (Walters & Wilder, 636, labelled
  existing or fabricated).
- **Set D, preprints with a publication:** for `preprint-has-publication`. bioRxiv preprints whose
  Crossref record links the published version; gold built automatically. Preprint-against-published
  cases from M5b are kept out of sets A to C.

**Scoring: 1/0 wherever possible.** `present_in_crossref` 1/0; `DOI` exact 1/0; the other
fields 1/0 against the frozen record after `normalize_reference()` and case folding (authors:
the list of family names, in order). With Crossref access the agent should be exact.

**Arms, the experiment of M8.**
- **Code:** VerifiCite's Crossref lookup, ported.
- **Agent + Crossref:** access to be decided. `WebFetch` returns a second model's reading of the
  page, not the page (2026-11-30), which works against exact fields; a dedicated tool with the
  host fixed to `api.crossref.org` would return the record itself.
- **Agent + PubMed / PMC:** already implemented (`web=("pubmed",)`, Anthropic's PubMed server).
  It covers biomedicine, gives PMID and DOI, and writes fields in NLM style (abbreviated
  journals), so against Crossref-shaped gold it is judged first on `DOI` and
  `present_in_crossref`. First measurement: how many of set A's DOIs PubMed knows at all.

**Security (design-mode review, 2026-12-18).** Manuscript text is untrusted and, in
soda-curation, confidential; the agent's queries leave our host. Threats: exfiltration through
injected URLs or free-text queries, tampering ("mark every reference present"), confidential
entries ("submitted", "in preparation") sent to third parties, Crossref throttling EMBO's IP,
poisoned gold, traces and recordings holding manuscript text. Controls, folded into the design:

1. **No `WebFetch` / `WebSearch` for `resolve-reference`** on confidential manuscripts, and never
   `web=True`: grant by name only. General web access is at most a benchmark-only comparison on
   public papers.
2. **Crossref access is a dedicated in-process tool, granted by name** (`web=("crossref",)`, like
   `pubmed`). It takes only structured parameters (`doi`, validated against
   `^10\.\d{4,9}/\S+$` and percent-encoded; or `bibliographic`, length-capped), has no URL
   argument, a fixed host over HTTPS, no off-host redirects, a timeout, a size cap, `select=`
   limited to the schema's fields (no abstract), a call budget per entry and per manuscript, and
   backoff on 429.
3. **Only reference text leaves the host:** a `bibliographic` query is rejected unless it is a
   normalised substring of an extracted entry that is itself in the PDF text.
4. **Gold:** DOIs from the publisher's deposit only, never from model output; the raw record
   frozen with fetch date, URL and sha256; tests offline; set B from a committed script with a
   fixed seed.
5. **Operations:** a role mailbox for Crossref's polite pool, never a personal address; tokens
   from the environment, scrubbed from recordings; recordings only on public benchmark papers;
   logs keep the DOI and a query hash, not the query text; Crossref strings escaped on render,
   links only as `https://doi.org/` plus the validated DOI.

**Decisions from the review (2026-12-18):**
- **Code sets `present_in_crossref`, not the agent.** The agent proposes a DOI; code fetches
  `api.crossref.org/works/{doi}` and sets `present_in_crossref` and the canonical fields from the
  record. The agent's fields are kept only when no record exists. An injected instruction cannot
  make a fabricated reference pass, and scoring becomes exact.
- **A field says whether an entry is published: `publication_status`**, filled by the agent from
  the printed entry: `published`, `in_press`, `submitted`, `in_preparation`, `unpublished`,
  `personal_communication`, `preprint`. Code looks up only `published`, `in_press` and `preprint`
  entries; the others get `present_in_crossref: false` with fields from the printed text, and no
  query leaves the host. Scored 1/0 like the other fields.
- **Disclosure to Crossref, NCBI or Anthropic's PubMed server is out of scope** here: it goes into
  soda-curation's terms of use, which authors accept.
- **Scoring `author`:** the output keeps Crossref's `author[] {family, given}`; the score is the
  ordered list of family names, exact (given names vary most in form).
- **Entries without a deposited DOI (216):** in the first check (each entry turned into fields)
  every entry counts: the row at layer S and `publication_status` are scored, the Crossref fields
  are left unscored (a gold row marked unscored). The validation checks after it (resolvable,
  identity) take only entries with a DOI.
- **Set A, frozen (2026-12-18):** 2,196 distinct DOIs; 2,192 found in Crossref, 4 not found. The
  4 are DataCite DOIs (two arXiv, two Zenodo): real works outside Crossref. So code also records
  **`registration_agency`** from doi.org's lookup (`Crossref`, `DataCite`, … or `null` when the DOI
  is registered nowhere): existence rests on that, `present_in_crossref` stays literal. PubMed does
  not cover these (it indexes biomedical literature, not arXiv preprints or Zenodo deposits).
- **Crossref against PubMed, measured on set A (2026-12-18):** 2,153 distinct DOIs (43 deposits
  differ only in letter case: DOIs are compared in lower case). Crossref has 2,149 (100%), all 12
  preprints and all 45 books, chapters and proceedings. PubMed has about 86% (journal articles
  about 89%: NCBI's ID converter found 1,268 of 2,091, and a PubMed DOI search found 72% of a
  random 120 of its misses), 1 of the 12 preprints, none of the books, chapters or proceedings.
  **Crossref is the main source, doi.org / DataCite covers the rest; PubMed is a complement**
  (PMIDs; retractions for check 4), not the resolver.
- **Ranking of access paths** (review): code arm = dedicated Crossref tool > PubMed server >>
  general web access.

**Build order.** 1. Freeze set A's records (gold builder, offline afterwards). 2. Contracts and
`resolve-reference` v1. 3. The code arm, then the agent arms. 4. Set B. 5. Set C. 6. Set D and its
check.

## Decisions still open

1. **`mmqc_utils`:** its maintainer agrees to GROBID and TEI code there,
   which revises decision 7 of
   [harness-production-integration.md](harness-production-integration.md).
   Needed by M2.
2. **GROBID in soda-curation:** a service there and what it costs. Taken up
   only once the experiment (M6) confirms GROBID is better (M7).
3. **Normalisation:** start from VerifiCite's `normalize()`; change it only
   if the first paper shows a need.
4. **PDF licences** of the 10 papers, before each is committed.
5. **An agent arm on the TEI** for extraction in step 1, or the TEI only
   downstream.
6. **Provider for verification with web:** extend `web=` to OpenAI, give
   both providers dedicated tools, or Claude only.
7. **Crossref or PubMed / PMC**, and `web=` or dedicated tools. At
   verification.
8. **Output and scoring of checks 2 and 3:** 1/0, possibly per field. At
   step 2.
9. **Langfuse:** when ref-checklist is published (recommended: when it
   becomes production).

Later, carried over from the 2026-10-20 draft:

- schema shape once citations exist: `references[]` for checks 2, 3, 4
  and 6 and a flat `citations[]` for 1, 5 and 7 (recommended), or nested;
- citation function: scite stance, SOFT intent, SOFT content type, or a
  combination, and which reading of "supporting";
- self-citation as a field (recommended) or a check of its own;
- scope against `doc-checklist`'s `reference-format-alphabetical` (leave it
  there, recommended);
- context fit: whether `partly` is needed beside yes and no;
- editorial-office submissions: whether they may be used, sent to model and
  lookup APIs, and stored in the repository.

## The checks in more detail

Checks 2 and 3 come next (step 2 of the [order of work](#order-of-work)).
The others come later. Their text below is the 2026-10-20 draft's,
unchanged.

### 1. `citation-reference-linkage`

Per citation: `matched_reference_id` or `none`, with the reason for no match
(`no_entry`, `ambiguous`, `year_mismatch`, `name_mismatch`). Per entry:
`cited: yes/no`. Mostly deterministic for numbered styles and close to it
for author-year. A strong regex/fuzzy baseline in code should be built
first, and the skill measured against it. If the skill does not beat the
baseline, the check should be code, or a tool the skill calls.

### 2. `reference-resolvable`

Whether the entry *as written* carries enough to identify the work:
identifier present (DOI, PMID, arXiv/bioRxiv ID, URL), or a complete
citation (journal, volume, pages or article number, year), or for books
(publisher, year). Output `sufficient / insufficient` with
`missing_elements[]`. This is judged from the entry alone, without tools,
so a correctly formatted fabricated reference passes here and is caught by 3.

### 3. `reference-identity-match`

The core anti-hallucination check. Given the entry and what the tools
return, grade the correspondence:

| Grade (draft) | Meaning | Typical cause |
|---|---|---|
| `match` | Same work; differences are formatting only | — |
| `minor_discrepancy` | Same work; a field is wrong (year, page, author initial, title typo) | Clerical error |
| `points_elsewhere` | Identifier resolves, but to a **different** work | DOI typo, copy-paste from a neighbouring entry, citing the erratum or the preprint, **or fabrication** |
| `not_found` | Identifier does not resolve and no candidate matches | Broken link, or **fabrication** |
| `cannot_assess` | Lookup failed for a technical reason | A tool problem, not an author problem |

Per field: `title_agrees`, `authors_agree`, `year_agrees`, `venue_agrees`,
so that the grade is explained and partly scorable field by field.

`points_elsewhere` and `not_found` cannot tell a mistake from a fabrication
on their own. A hint that separates them: a mistake usually leaves the rest
of the entry consistent with *some* real work that a title search finds. A
fabricated entry has no real counterpart for its title + author combination,
and is often a **chimera** (real authors, plausible title, real journal,
none of which belong together). `bibliographic-search` supplies the
evidence, and the skill reports `likely_fabricated`.

#### What VerifiCite already does for checks 2 and 3

VerifiCite is code. The agent arm with PubMed or Crossref access is tested
against it.

- **Lookups**, stopping at the first full match: the printed DOI at
  Crossref; the arXiv ID; Crossref's bibliographic search on the printed
  string; Crossref by title and first author; arXiv by title; Europe PMC by
  title and author. Five candidates per search.
- **Identity test:** the title agrees (contained in the entry, or similar at
  0.9 or above on a squashed form), the first author agrees, and the year is
  within one. Differences are listed by field and kind: title substituted
  or word missing; first author, added or missing author, surname spelling;
  year, journal, volume, pages, DOI.
- **Results** (held-out, `benchmark/RESULTS.md`): on genuine references,
  3.0% flagged red, 4.1% red or orange, and the right work identified for
  98.1%. On Walters & Wilder's ChatGPT citations, 92.0% of those that should
  be flagged were caught, with 10.7% false alarms. Fabricated books are
  caught about 21% of the time, because no index covers books.
- **Gold there is:** no human labels on the 49 papers. The real labels are
  Walters & Wilder's 636 ChatGPT citations, coded by hand (fabricated, and
  per field). Then 35 synthetic cases (14 controls, 14 altered,
  7 fabricated). And a silver label on the papers: does the matched DOI
  equal the deposited one (same work 2,904; other work 23; not matched 35;
  no DOI in the deposit 321).

**Output and scoring are this benchmark's own, defined at that step.**
VerifiCite's verdicts and the draft's grades above are not adopted. The
direction is a 1/0 answer, possibly one per field (does the entry resolve;
do its title, authors and year agree with the record), so that the code arm
and the agent arm are scored alike with the scorer's binary metrics. It is
settled when step 2 starts.

### 4. `reference-retraction-status`

Status comes from the tool: `none / retracted / expression_of_concern /
corrected`. The judgement is whether the manuscript **acknowledges** it.
Citing a retracted paper to discuss the retraction, or flagged as
`(retracted)`, is legitimate. Citing it as support is not. Timing matters
too: a retraction after the manuscript's submission date is a lesser finding
than one before it. Output: `status`, `retraction_date`,
`acknowledged_in_text: yes/no`, `decision`.

### 5. `citation-function`

Per citation row. The non-exclusive categories asked for at reference level
then **emerge as the union** of exclusive per-citation labels: a reference
"supporting" in one place and "mentioning" in another is both. Each row
stays a single-label classification, which is easier to annotate, to score
(`multiclass`) and to agree on, and the scorer needs no multilabel metric.

Two orthogonal axes look right, following SOFT's separation of intent from
content:

**Axis 1: stance** (scite.ai smart citations; Nicholson et al. 2021, *QSS*):

- `supporting` — the citing statement supports the cited work's findings
- `contrasting` — it contradicts them
- `mentioning` — neither: background, attribution, method reference

**Axis 2: intent** (SOFT, Duan & Tan, arXiv:2601.05103, Jan 2026; one label
per citation): `Contextualize`, `SignalGap`, `HighlightLimitation`,
`JustifyDesignChoice`, `Use`, `Modify`, `EvaluateAgainst`.

SOFT also has a third, content-type axis: `PerformedWork`, `Discovery`,
`ProducedResource`. It distinguishes citing a method or reagent from citing
a finding, which matters for biology: "antibody from (Smith 2019)" is
`Use:ProducedResource`, "consistent with (Smith 2019)" is
`EvaluateAgainst:Discovery`.

How the categories asked for map onto these:

| Asked for | Stance | SOFT |
|---|---|---|
| providing credit | `mentioning` | `Use` / `Modify` on `ProducedResource` or `PerformedWork`; `Contextualize` for priority |
| prior supporting evidence | `supporting` | `Contextualize:Discovery`, `JustifyDesignChoice`, or `EvaluateAgainst` when agreeing |
| prior contradicting evidence | `contrasting` | `HighlightLimitation`, or `EvaluateAgainst` when disagreeing |
| self-citation | — | — (an author-list property, see above) |

Caveats to set expectations:

- SOFT was built on computational linguistics papers (ACL-ARC), with a
  264-instance cross-domain test set. It reports human–LLM κ around 0.6–0.7
  on intent, and macro-F1 falling from 0.65 to 0.56 out of domain.
  Biomedical text has not been tested.
- Secondary sources quote scite's own accuracy as high for `mentioning` and
  near 60% for `supporting`/`contrasting`. These are the rare and
  interesting classes.
- "Supporting" has two readings that annotators will confuse: *the citing
  statement agrees with the cited finding* (scite) versus *the citation is
  offered as evidence for a claim* (most citations in an introduction). The
  guideline has to pick one. The table takes scite's reading and lets SOFT's
  intent carry the other.

Which axes to adopt, and whether to collapse SOFT's seven intents for
biology, is a domain decision for a human to make. It is not settled here.

#### scite.ai: a source of gold, never a tool

**Decided (2026-10-21): scite annotates the gold, offline. It is not
available at inference.** `citation-function` is measured on what the skill
and the model can do from the manuscript alone. That is also the only
situation the application meets: scite has never indexed a submission, so at
inference it could offer only counts about the *cited* work, which would
nudge the label without classifying the statement. Keeping scite out makes
the skill's score a property of the skill, and the skill usable wherever
scite is not.

What the API offers (docs.scite.ai, checked 2026-10-20):

| Endpoint | Auth | Returns |
|---|---|---|
| `GET /tallies/{doi}`, `POST /tallies` (≤500 DOIs) | **public, no key** | per cited DOI: total, supporting, contradicting, mentioning, unclassified statement counts; a variant splits counts by citing section |
| `GET /api_partner/citations/citing/{doi}` | **partner token** (via sales) | every classified statement *toward* a DOI: `source` (citing DOI), `target`, `section`, `type`, `typeConfidence`, `expertClassification`; **no snippet text** |
| Papers | public | paper metadata |

**Tallies cannot annotate gold.** They are counts per cited work, not
labels per statement. Gold needs the citation graph, so the **partner token
is a prerequisite**, not an option.

**How the annotation works:**

1. **Only documents with a published version** can be annotated: scite
   indexes publications, not submissions. Several of the 15 `.docx` are
   published (their directory names are DOIs). For each, query the citation
   graph for every cited DOI and keep the statements whose `source` is the
   published article.
2. **Map statements to citation rows.** There is no snippet, so statements
   are matched by `(target, section, order of occurrence)`. The match is
   exact when a work is cited once in a section, and ambiguous otherwise.
   Ambiguous rows are left unlabelled rather than guessed.
3. **Submission ≠ published version.** Text changes between the two
   (revision, copy-editing) can move, add or drop citations. A row is
   labelled only when its cited work and section agree in both versions.
4. **Silver, then checked.** scite's own accuracy is low on the rare
   classes (near 60% for `supporting`/`contrasting`, as quoted second-hand).
   So every `supporting` and `contrasting` label, and a sample of
   `mentioning`, is confirmed by a human. Prefer `expertClassification`
   where scite has one. The confirmed labels are gold, and agreement
   between scite and the reviewer is reported.
5. **Spiked documents inherit it.** A stance-flip spike (see the catalogue)
   takes the flipped gold label of the row it rewrote.

**What scite does not cover:** only the stance axis. SOFT's intent and
content-type axes have no external source and would need human annotation
from scratch. If scite is the gold source, stance is the axis that scales,
which is an argument for making it the v1 axis (decision 5).

Open with scite: coverage of the journals in our set, rate limits on the
citation graph, and whether the terms allow the labels to be stored in the
repo as gold.

### 6. `cited-work-type`

Draft label set: `research_article`, `review`, `preprint`, `book`,
`book_chapter`, `monograph_or_thesis`, `conference_paper`,
`protocol_or_method`, `dataset`, `software`, `editorial_or_commentary`
(news & views, perspective, editorial), `correction_or_retraction_notice`,
`web_page`, `other`.

Mostly answered by `doi-resolve`, and gold is close to free from metadata,
with known gaps: Crossref calls reviews `journal-article`, and commentaries
are inconsistently typed. The skill's value is in those gaps and in
unresolved entries. Combinations worth surfacing as **findings**, not just
labels:

- cites a **preprint** whose published version exists (from `is-preprint-of`)
- cites a **correction notice** or **retraction notice** in place of the
  article (often a DOI copy error, overlapping check 3)
- a mechanistic claim supported only by a **review**, which belongs with
  check 7

### 7. `citation-context-fit`

Per citation row: **does the cited work belong where it is cited?** This
asks about topic, not stance. A citation can support, contrast or merely
mention, and all three fit when the cited work is about what the passage is
about. The check looks for citations that are **out of context**:

- a viewpoint on traditional Chinese medicine cited in a sentence about
  text-mining techniques;
- a mass-spectrometry method cited in a paragraph describing a DNA
  sequencing protocol.

Such citations arise from errors (the neighbouring entry, a reference
manager pulling the wrong record), from hallucinated references that
happen to resolve to a real but unrelated paper, and from citations
inserted for reasons other than the science (coerced citations, citation
rings, paper-mill references).

**Two levels of context**, judged separately:

| Field | Question | Context |
|---|---|---|
| `fits_passage` | Is the cited work about what this sentence and paragraph are about? | the sentence and its paragraph, from `read-citation-context` |
| `fits_paper` | Is the cited work within the scope of this paper at all? | the manuscript's title, abstract and topic |

Values: `yes`, `partly`, `no`, `cannot_assess`. The combination is the
finding:

| `fits_passage` | `fits_paper` | Reading |
|---|---|---|
| yes | yes | fits |
| no | yes | **misplaced**: in scope for the paper, wrong place. Typical of a wrong entry or a shifted citation number |
| no | no | **out of context**: unrelated to the paper. Typical of hallucination or manipulation |
| yes | no | rare: the passage itself digresses. Usually fine, worth an explanation |

Evidence about the cited work: title, abstract, venue, type, and subject
terms (MeSH, OpenAlex topics) from `fetch-abstract` and `doi-resolve`.
Topical fit is usually decidable from the title and abstract, because the
question is "is this about the same thing", not "does this paper show
that". `cannot_assess` is for works with no retrievable title or abstract.

**What this check does not do:** verify that the cited work actually says
what the sentence claims (*claim verification*). A paper on the right gene
and the right process, cited for a result it does not report, fits the
context and fails a claim check. That is a harder, separate check that
would need full text. It is not in v1.

Each row is judged on its own. The check assumes no pattern in how
out-of-context citations are distributed across a document.

## Parked from the 2026-10-20 draft

Kept for when it is needed. None of it is part of the current plan.

- [Harness extension: tools in the session](#harness-extension-tools-in-the-session):
  superseded for now by `web=`.
- [Curated set: building it by spiking](#curated-set-building-it-by-spiking):
  the first gold is VerifiCite's.
- [Evaluation contracts](#evaluation-contracts): the draft's contracts for
  the later checks.
- [Appendix: the JATS route](#appendix-the-jats-route).

Citation function (with scite) and context fit stay in
[The checks in more detail](#the-checks-in-more-detail), as later checks.

## Harness extension: tools in the session

**Parked (2026-12-11).** Superseded for now by `web=`
([harness-web-access.md](harness-web-access.md)), which grants Claude
Code's `WebSearch` and `WebFetch` and Anthropic's PubMed MCP server, and
reverses the 2026-10-21 "no built-in `WebFetch`" below. Dedicated tools and
record and replay may come back at the verification step (see
[Crossref](#crossref)).

Checks 3, 4, 6 and 7 depend on the outside world: what a DOI resolves to,
whether a work has been retracted, what Crossref or PubMed calls it, what
its abstract says. Today a session has exactly one tool, `Skill`, and no
network ([CLAUDE.md](../mmqc_harness/src/mmqc_harness/CLAUDE.md)). The
reference checklist needs that changed.

**Decided (2026-10-21): network access goes only through specific tools we
control. No built-in `WebFetch`.** `WebFetch` is not a plain fetch: it
converts the page and has a separate small model answer a prompt about it,
so what the session sees would depend on a second, unpinned model. It cannot
be recorded and replayed at our layer, and the OpenAI side has no
equivalent. Even fetching an arbitrary URL is our own `fetch-url` tool. The
registry below is built so that `WebFetch` can be granted later as one more
capability name, if it turns out to be needed.

### What the harness does today

- [runtime.py](../mmqc_harness/src/mmqc_harness/runtime.py) builds the session options:
  `tools` is `AGENTIC_BASE_TOOLS`, `allowed_tools` is
  `AGENTIC_ALLOWED_TOOL_NAMES`, `permission_mode` is `dontAsk`, so an
  unlisted tool is absent rather than merely denied.
- [pinning.py](../mmqc_harness/src/mmqc_harness/pinning.py) refuses any
  `model-defaults.yaml` that touches `allowed_tools`, `disallowed_tools`,
  `permission_mode`, `setting_sources`, `skills` or `cwd`. This is
  deliberate: "the containment boundary is a property of the runtime rather
  than of a checklist".
- The OpenAI driver (`openai_driver.py`, deleted 2026-11-26; now
  [openai_session.py](../mmqc_harness/src/mmqc_harness/openai_session.py))
  hand-builds a single `Skill` function schema and runs its own loop on
  Chat Completions. It was a stopgap from when the project had only an
  OpenAI key.
- The PostToolUse trace records `Skill` calls only.

### Proposal: a leaf contract requests named capabilities, the runtime grants them

Add a provider-neutral `model-config.yaml` to the check contracts, next to
`schema.json`, `eval-manifest.json` and `benchmark.json` (above the version
directories, so two versions of a check are compared under the same
capabilities):

```yaml
# doc-checklist/reference-identity-match/model-config.yaml
tools:
  - fetch-url
  - doi-resolve
  - bibliographic-search
  - compare-metadata
```

The containment principle is kept by making the contract name
**capabilities** from an mmQC-owned registry, never raw tool rules:

1. **Registry, owned by the runtime.** Each capability name maps to one
   plain Python function, with an input/output schema and a `network:
   yes/no` flag. No shell, no file tools, no generic `run_script`. This
   matches the conversion plan's `needs.mcps`/`needs.scripts` ("named
   semantic operations with typed inputs"). How a function reaches the
   model is the job of a thin adapter per driver (see
   [Implementation](#implementation-one-registry-thin-adapters)). The
   contract never says whether a tool is MCP.
2. **Union over the closure.** A session assembled for `do-ref-checklist`
   holds the union of the capabilities its reachable checks request. A check
   run on its own holds only its own. The union is computed at assembly and
   written into the SkillSet record, so the digest covers it.
3. **The pinning guard stays.** `model-defaults.yaml` still cannot set
   tools. The new file is read by the runtime, which validates every name
   against the registry and refuses unknown ones. The boundary is still in
   the runtime: the checklist chooses from a menu and cannot write to it.
4. **Trace every tool call**, not only `Skill`: name, input, and a digest of
   the response. "What the model saw" is no longer just the request, so it
   has to be recorded.
5. **Cache key** gains the capability set and the replay-store version (see
   below).

`fig-checklist` is unaffected: its checks request no tools, so its sessions
keep exactly today's profile. Making the tool set explicitly empty for those
checks would be a cheap regression test.

### Tools for this checklist (draft)

Split each lookup into deterministic **retrieval** (a tool) and **judgement**
(the skill, scored). Retrieval is ordinary engineering, unit-tested like
code. Judgement is what the benchmark measures.

| Capability | Network | Input → output | Serves |
|---|---|---|---|
| `doi-resolve` | yes | DOIs (batch) → Crossref/DataCite record, HTTP status, landing URL | 2, 3, 6 |
| `bibliographic-search` | yes | title/authors/year → top-k candidates (Crossref, PubMed, OpenAlex) | 3 when no DOI |
| `retraction-status` | yes | DOIs (batch) → retraction / EoC / correction, with date and notice DOI | 4 |
| `compare-metadata` | no | entry as written + record → per-field similarity (normalised title, author-list alignment, year, venue, pages) | 3 |
| `fetch-abstract` | yes | DOIs/PMIDs (batch) → abstract, MeSH where available | 7 |
| `fetch-url` | yes | URL → status, final URL after redirects, title, cleaned text (truncated) | 3 for URL-only entries, data and software links |

Sources these functions would wrap:

- **DOI → metadata:** Crossref REST (`/works/{doi}`), doi.org content
  negotiation for DataCite DOIs (datasets, Zenodo, figshare).
- **No DOI:** Crossref bibliographic query, PubMed citation matcher, OpenAlex
  title search. The `pubmed` and `openalex` MCP servers in this environment
  cover the last two for prototyping.
- **Retractions, corrections, expressions of concern:** the Retraction Watch
  database (open through Crossref since 2023), Crossref `update-to`
  relations, PubMed publication type *Retracted Publication*, OpenAlex
  `is_retracted`. Use them together, because each misses cases the others
  catch.
- **Type:** Crossref `type`, PubMed publication types (which, unlike Crossref,
  mark *Review*), OpenAlex `type`. Preprint ↔ published version from
  Crossref `is-preprint-of` / `has-preprint`.
- **Abstract:** PubMed, Europe PMC, Crossref when deposited.

**Batch inputs matter.** A manuscript has 50–120 references. One tool call
per reference per lookup would take hundreds of turns against today's
ceiling of 40 (`model-defaults.yaml`). Batch operations keep the turn count
roughly constant in the number of references, and the ceiling becomes a
per-checklist setting.

`compare-metadata` is the mechanical comparison: normalised string
similarity, author-list alignment. It gives the skill evidence, not a
verdict. The skill decides whether "Li J" vs "Lee J" is a typo, whether a
missing subtitle matters, whether a consortium author is consistent.

### Implementation: one registry, thin adapters

Whether a tool is "direct Python" or "MCP" is not a choice the contract
makes, and on the main path it is barely a choice at all:

- **`claude-sdk`:** the Agent SDK (0.2.165 installed) provides `@tool` and
  `create_sdk_mcp_server`. Plain Python functions are served as an MCP
  server **in our own process**, with no subprocess and no stdio. The model
  sees `mcp__mmqc__doi_resolve`, and `allowed_tools` lists that name. On
  this path a Python tool *is* an in-process MCP tool.
- **OpenAI driver:** no MCP layer. A capability is one more function schema
  whose handler calls the same Python function.
- **Optional, later:** a stdio MCP server over the same registry, to use
  the tools from Claude Code or another host outside the harness.

```text
model-config.yaml        names: doi-resolve, compare-metadata, fetch-url …
        │
registry (runtime)       name → Python function + input/output schema + network: yes/no
        │                record/replay wraps every network: yes function here
        ├── claude-sdk   create_sdk_mcp_server(subset)   → mcp__mmqc__doi_resolve
        ├── openai       function schemas, dispatched by the driver (deferred)
        └── (optional)   stdio MCP server, same registry, for use outside the harness
```

In-process is preferred over a separate local MCP server. Replay,
compact projections and the tool trace all wrap one function call. There
is no server lifecycle to manage across 38 concurrent sessions. Unit tests
call the function directly.

### Reproducibility: record and replay

Live lookups break the benchmark in two ways. Gold drifts when a paper is
retracted after curation or a DOI starts resolving. Reruns diverge when an
API answers differently. Proposal:

- **Record mode** (production, and curation): tool calls go live, and every
  request/response pair is stored in a replay store keyed by
  `(capability, normalised request)`.
- **Replay mode** (benchmark runs): tool calls are served from the store
  captured at curation. A request missing from the store returns a
  recorded-miss error rather than going live, and the trace counts these.
  Many misses means the skill asks questions the curation did not anticipate.
  That is worth knowing, but it must not be silently answered by today's
  web.
- `fetch-url` replays too. Pages are stored as fetched.
- Only `network: yes` functions are recorded and replayed. A pure function
  like `compare-metadata` is deterministic and is simply called.

Replay also solves rate limits: at concurrency 38, live Crossref traffic
from 38 sessions × ~80 references needs the polite pool and backoff. In
replay mode it needs nothing.

### Other consequences to plan for

- **Drivers: the OpenAI arm is deferred (decided 2026-10-21).** Build and
  run on `claude-sdk` only. Keep the registry provider-neutral, so that
  another provider needs only an adapter. When the OpenAI arm resumes, the
  likely path is to replace the hand-written Chat Completions loop with
  OpenAI's Agents SDK (`openai-agents`, not installed today), rather than
  extend the loop. That SDK should cover function tools from Python
  functions, MCP servers, structured output (which would also close
  [openai-agentic-structured-output.md](openai-agentic-structured-output.md))
  and run hooks for tracing. `Skill` would stay a function tool returning
  the skill's body, as it is in today's driver. This is from memory of the
  SDK, and needs checking against its docs when the work resumes.
- **Untrusted content.** Fetched pages are third-party text inside a scored
  session. They can carry instructions. The skill prose should say that
  fetched content is evidence, never instruction, and the replay store makes
  any incident reproducible.
- **Session length.** Tool results are large: a page, a Crossref record per
  reference. Returning compact projections (the fields the skill needs, not
  the raw JSON) is the tool's job.

## Curated set: building it by spiking

**Parked (2026-12-11).** The first gold comes from VerifiCite
([Data and gold](#data-and-gold)). Spiking real `.docx` submissions may
return as a way to inject errors.

There is no gold set. The proposal is to generate most of it: start from
real submissions, establish their clean gold once, insert known errors with
an agent, verify every insertion mechanically, and let **the verified spike
log be the gold**. Human annotation is needed only where spiking cannot
produce a label (positives for check 5), and to establish the clean gold.

### Base documents

**Real Word submissions are the base.** They are what the application
receives: mixed styles, hand-edited lists, stale fields, superscripts,
pasted text. A benchmark built on a cleaner source would measure a cleaner
problem.

**Reference-manager fields give gold for free.** Probe on the 15 `.docx`
in `data/examples/` (2026-10-21):

| Field type | Documents | Carries |
|---|---|---|
| EndNote (`ADDIN EN.CITE`) | 7 | XML per citation: author, year, title, record number, ref type, DOI (`electronic-resource-num`; 21 of 22 readable blocks in one document) |
| Zotero (`ZOTERO_ITEM CSL_CITATION`) | 2 | CSL-JSON per citation, including DOI when the library has it |
| Mendeley (`MENDELEY CITATION`) | 2 | CSL-JSON per citation |
| none (plain text) | 4 | nothing: gold by hand |

Each field links one in-text citation to one library record, so it gives
the **citation→reference link (check 1)** and the **intended identifier
(check 3)**, the two things JATS `<xref>`/`<pub-id>` would have given.

- **Pandoc reads them only partly.** `pandoc -f docx+citations` found 147
  citations and 63 references in a Zotero document, 22 of 124 fields in an
  EndNote document, and none in a Mendeley one. EndNote stores most
  citations base64-encoded in `w:fldData` (`EN.CITE.DATA`) rather than as
  readable XML. So we need **our own field parser** for the three formats.
  It is small, and it is testable against these 11 documents.
- **The fields do not reach the model.** `document_to_html` shows the
  displayed text, not the field instructions, so the links are gold without
  leaking into the input. (To verify on all 11.)
- **A field can disagree with its displayed text**, when an author edited
  the citation or the list by hand after the manager last updated it. That
  disagreement is itself a real error, for check 1 or 3, and should be
  recorded as found, not smoothed over.

**Clean gold, once per document.** The fields (where present), plus an
agent's extraction of the reference list and citation markers, plus one
human pass to confirm. Real errors found in the base are kept as labelled
positives. They are the most realistic positives the set will have.

**Supply is the constraint.** 15 documents is enough to build the pipeline,
not a benchmark. More come from the editorial office. Those are unpublished,
confidential manuscripts: whether they may be used, sent to model and
lookup APIs, and kept in the repo, has to be settled before collecting
them. The benchmark could not be published as a dataset.

**Other sources, later or as controls.** Preprint ↔ published pairs
(bioRxiv `/pubs`, `/publisher/10.15252` for EMBO Press) give natural errors
corrected at copy-editing, as PDFs. bioRxiv preprints as PDFs give
variable, unedited reference lists. Neither is spikeable, and both need a
`pdf` example class.

### Spiking a real `.docx` with an agent

The spiker is an agent, because realistic errors need judgement: which
entry a tired author would mistype, what a hallucinated reference for this
sentence would look like, which retracted paper fits the topic. Its output
is not trusted. Every spike is verified by code.

1. **Plan.** The agent reads the document (and the clean gold), picks
   operators from the catalogue below and targets for them, and declares
   each spike: `{operator, location, before, after, expected_labels}`.
2. **Apply in place.** Edits go into the Word XML of the original file,
   copying the run formatting of the surrounding text. **Never as tracked
   changes or comments**, which would mark the spike. The file is never
   round-tripped through pandoc, which would normalise it. Tooling: the
   docx skill, or `python-docx` at run level.
3. **Verify mechanically.** Convert both versions with `document_to_html`
   and diff the text. The diff must equal the declared edits exactly, with
   nothing else changed. A spike that fails is rejected, not repaired by
   hand.
4. **Write the gold** from the clean gold and the verified log, in code.
5. **Record the world** for the spiked document: the replay store for every
   lookup the checks may make.

Separation: the spiking agent never sees the checklist's skills, and it runs
on a different model family from the one under test, so the set does not
reward a model for recognising its own style. A human reviews a sample of
spikes for realism.

### Perturbation catalogue

Each operator changes one thing and records `{document, operator, target,
before, after, expected_labels}`. A starting point:

| Check | Operator | Expected label | Difficulty |
|---|---|---|---|
| 1 | Delete an entry that is cited | citation → `none`/`no_entry` | easy |
| 1 | Delete every citation of an entry | entry `cited: no` | easy |
| 1 | Shift the year in one in-text citation (2019 → 2018) | `year_mismatch` | medium |
| 1 | Misspell the author in one in-text citation | `name_mismatch` or tolerated, per guideline | medium |
| 1 | Add a second `Smith 2019` entry, no a/b suffixes | `ambiguous` | hard |
| 2 | Strip DOI, volume and pages | `insufficient` | easy |
| 2 | Strip DOI only, leaving journal/volume/pages | still `sufficient` (control) | — |
| 3 | Transpose two digits in the DOI | `not_found` or `points_elsewhere` (fixed at recording time) | easy |
| 3 | Swap DOIs between two entries of the same list | `points_elsewhere` | medium: same field, plausible |
| 3 | Change year / one author / first page | `minor_discrepancy` | medium |
| 3 | Replace DOI with the DOI of the article's erratum or preprint | `points_elsewhere` (+ type finding) | hard |
| 3 | **Insert an LLM-generated reference** for the citing sentence | `not_found`, fabricated | hard: this is how hallucinated references arise |
| 3 | **Chimera**: real authors + real journal + title from another paper | `points_elsewhere` / fabricated | hard |
| 4 | Replace an entry with a retracted paper on a similar topic, keep the supporting sentence | `retracted`, not acknowledged → FAIL | medium |
| 4 | Same, and add "(retracted)" or a sentence discussing it | `retracted`, acknowledged → PASS (control) | medium |
| 6 | Replace an entry with a review / preprint / editorial on the same topic | the new type | easy from metadata |
| 5 | Rewrite the citing clause to flip stance ("consistent with" → "in contrast to") | flipped stance | **minimal pair**, tests sensitivity |
| 5 | Rewrite "using the method of" ↔ "as reported by" | `Use` ↔ `Contextualize` | minimal pair |
| 7 | **Insert** a new citation + entry for an out-of-context work | per tier, below | tiered by distance |
| 7 | **Swap** an existing citation's target for another work | per tier, below | tiered by distance |

**Context fit can be spiked automatically, with controlled difficulty.**
Choose the inserted or substituted work by its distance from the true one,
using OpenAlex concepts or abstract embeddings:

| Tier | Inserted or substituted work | `fits_passage` | `fits_paper` | Difficulty |
|---|---|---|---|---|
| unrelated | another field entirely (the TCM viewpoint in a text-mining paper) | no | no | easy, and exactly the target |
| adjacent method | same broad field, wrong technique (mass-spec method in a sequencing protocol) | no | partly/yes | medium |
| misplaced | another entry from the same reference list, from a different section | no | yes | hard: same paper, same vocabulary |
| control | another paper on the same topic as the original, any stance | yes | yes | — |

The control tier matters. Without it, the check can pass by flagging every
inserted citation, and the set only measures insertion detection. Distance
for choosing works per tier: OpenAlex topics or abstract embeddings between
the passage and the candidate.

The `unrelated` tier can draw on real cases: retracted paper-mill articles
and known citation-manipulation cases give realistic out-of-context
references, rather than random ones.

**Citation function is the hard one.** Spiking gives minimal pairs (does the
label flip when the stance is rewritten?), not the label of an untouched
citation. That comes from scite, offline, on documents with a published
version, confirmed by a human (see
[scite.ai: a source of gold, never a tool](#sciteai-a-source-of-gold-never-a-tool)).

The operators that need an LLM (fabricated references, chimeras, stance
rewrites) should use a **different model family** from the one under test,
with a human check on a sample, so the set does not reward a model for
recognising its own style.

### Principles

- **Gold is generated, not typed.** `expected_output.json` is written by
  code from the verified spike log and the clean gold. The generator has
  tests. A gold error is a bug to fix, not an annotation to argue about.
- **Every spiked document has its clean twin.** Score detection on the
  spiked rows, and **false alarms on the clean twin and on every untouched
  row**. Paired comparison removes most of the variance between documents.
- **Realistic prevalence.** Real reference lists have few errors. Spike 1–5
  per document, not half the list, and report precision at that prevalence.
  Use a separate high-prevalence set only for recall curves.
- **No telltale artefacts.** An inserted entry imitates its neighbours in
  the same list, including their inconsistencies. The run formatting of the
  surrounding text is copied. There are no tracked changes or comments.
  Otherwise the model finds spikes by formatting, and the set measures
  style detection.
- **Record the world at spiking time.** Each document's replay store is
  recorded when it is spiked. A fabricated DOI is confirmed not to resolve
  *at that moment*. A real DOI chosen to "point elsewhere" is confirmed to
  point where we say. The tools then replay that world in every benchmark
  run.
- **Base errors are found, not assumed away.** When a check flags an
  untouched row, that is either a false positive or a real error in the
  base. Route these to adjudication and fold confirmed ones into the gold.
  On real submissions this is expected and welcome: confirmed base errors
  are the most realistic positives in the set.
- **Difficulty tiers are reported separately.** One average over easy and
  hard operators hides exactly what we want to know.

## Evaluation contracts

**Parked (2026-12-11).** The draft's contracts for checks 1–7
(`model-config.yaml`, `example_class: word`). Step 1's contracts are in
[Output of `do-ref-checklist`](#output-of-do-ref-checklist-and-normalisation);
each later check defines its own when it comes.

Each check owns `schema.json`, `eval-manifest.json`, `benchmark.json` and
now `model-config.yaml`. `do-ref-checklist` owns a contract derived from
the checks' own, as `do-fig-checklist-cm`'s is
([build_contract.py](../experiments/exp-06-full-checklist/build_contract.py)).
`benchmark.json` has `example_class: word`, as every `doc-checklist` check does.

| Field kind | Metric |
|---|---|
| decisions (PASS/FAIL), `cited`, `acknowledged_in_text`, `likely_fabricated` | `binary_polarity` / `multiclass` |
| identity grade, retraction status, work type, stance, intent | `multiclass` |
| `missing_elements[]` | `string[]` extended primitive, `align` |
| `reference_id`, `matched_reference_id` | `graded_string`, exact |
| `first_author`, `year` (alignment keys) | `graded_string`, fuzzy |
| `marker`, `sentence` (alignment keys) | `graded_string`, fuzzy |
| `explanation` | not scored |

A sketch of one check's output, `reference-identity-match`:

```json
{
  "references": [{
    "reference_id": "17",
    "first_author": "Lee",
    "year": "2019",
    "title_agrees": "yes",
    "authors_agree": "no",
    "year_agrees": "yes",
    "venue_agrees": "yes",
    "grade": "minor_discrepancy",
    "likely_fabricated": "no",
    "self_citation": "no",
    "decision": "FAIL",
    "explanation": "Second author differs: entry has 'Lee J', the Crossref record has 'Li J'."
  }]
}
```

## Appendix: the JATS route

Considered and set aside on 2026-10-21 in favour of real submissions (see
[Base documents](#base-documents)). Kept because it is the way to scale
beyond the editorial office's documents if that is ever needed, and
because the probe answers how hard it is.

### Probe: JATS → `.docx` (2026-10-21)

Tried on one EMBO J article (PMC11697293, from Europe PMC's
`fullTextXML`) with pandoc 3.7 to see whether step 3 is hard.

- **The references are already formatted.** In PMC's JATS for EMBO Press,
  every `<ref>` is a `<mixed-citation>` holding the printed string (`<named-content
  content-type="citation-string">`) plus the DOI, PMID and PMCID as
  `<ext-link>`s. There are no structured fields (no `<person-group>`,
  `<source>`). 74 refs, 141 in-text `<xref ref-type="bibr">`.
- **In-text links wrap only the year:** `Alberti et al, <xref rid="CR1">2019</xref>`.
  The author part is plain text before the link.
- **Pandoc renders the body and the in-text citations correctly, but drops
  the reference list.** Its JATS reader ignores `<mixed-citation>`. A
  20-line preprocessing step that replaces `<ref-list>` with a section of one
  `<p>` per citation string fixes it.
- **Round trip passes:** the repo's `document_to_html` on the rendered
  `.docx` shows the in-text citations and the reference strings verbatim.
  Figures become placeholders, which does not matter here.

So for **clean** EMBO documents, rendering is easy: the printed strings are
copied as they are, so there is no reference formatting to do. For
**spiked** documents:

- Edits to existing entries and markers (year shift, author misspelling,
  deleting an entry or a citation) are string edits on the XML before
  rendering. Still no formatting needed.
- **Inserted** entries (fabricated, retracted, context-fit insertions) must
  be formatted in the list's style. For a real DOI, doi.org content
  negotiation returns a formatted citation in any CSL style (`Accept:
  text/x-bibliography; style=…`), and CSL has an EMBO style. For a
  fabricated entry, the same CSL style is applied to invented CSL-JSON
  through citeproc (pandoc's, or `citeproc-py`).
- **bioRxiv was not tested.** Direct download of `.source.xml` was blocked
  (Cloudflare error 1015), so bulk access has to go through bioRxiv's
  text-mining channel. bioRxiv references come in every style. An inserted
  entry has to imitate its neighbours, which CSL cannot do for an arbitrary
  style. Options: pick the nearest CSL style, or copy a neighbouring entry
  as a template. This is the part that could become hard, and it only
  affects insertion operators on bioRxiv.

Pandoc's JATS reader puts `<element-citation>` references into the metadata
as CSL, and turns each `<xref ref-type="bibr">` into a `Cite` node. With
`--citeproc --csl <style>` it can re-render citations and bibliography from
edited CSL data, which would be the clean way to spike structured sources.
The catch is that the author part of an author-year citation sits outside
the `<xref>`, so citeproc output would duplicate it unless the XML is
cleaned first.
