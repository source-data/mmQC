---
title: ref-checklist M5b — gold for the other 41 VerifiCite papers
date: 2026-12-16
status: in progress (25 of 39 papers have gold; 50 rows to review)
---

# ref-checklist M5b — gold for the other 41 VerifiCite papers

**Goal:** `do-ref-checklist` gold for VerifiCite's other 41 papers (PLOS 9, J Biol Chem 10,
bioRxiv 20, LSA 2; 2,547 entries counted by hand; biorxiv-11 and -12 deposit nothing, so 39 papers and 2,410 entries are built from the deposit), so extraction is measured on varied styles:
numbered references, single columns with line numbers, preprints.

**The problem:** their Crossref deposits carry fields, not the printed string. PLOS and J Biol Chem
deposit fields; bioRxiv and LSA deposit a DOI pointing to the cited record, with that record's
fields. `build_ref_gold.py` rightly refuses them. biorxiv-11 and -12 have nothing deposited.

## Route (decided 2026-12-16)

1. **Inputs.** Copy the PDFs from VerifiCite into `content/`. Add the examples to
   `benchmark.json`.
2. **Candidates.** Run GROBID (raw) and the agent (one Claude pass, `list-reference-entries` v2)
   on the 39 papers.
3. **Match by fields.** For each deposited record, find an extracted entry that contains its first
   author, year and title (fuzzy; threshold set from the data). A match makes that entry's printed
   text the gold string. If both arms match, prefer the agent's string, because it keeps
   line-break hyphens and spaces right (M5). The GROBID string is a fallback.
4. **Hand review.** Records with no match go to `review.csv` beside the gold: key, fields, the
   page to look at, and a column for the printed entry. A rerun of the builder merges the answers.
5. **Checks.** Each paper's gold count equals `manual_count`. Each entry records its provenance:
   `fields-validated` with its arm, or `hand`.
6. **What gets reported.** Layer S (found, missing, spurious) on all 49 papers. Exact text on the
   first 10 only: on the 39 the strings come from an arm, which would flatter it.

## Licences and storage

- 33 PDFs can be redistributed. 6 cannot: biorxiv-01, 04, 07 and 11 are bioRxiv no-reuse, and
  biorxiv-16 and 17 have no licence deposited. Those 6 stay local and gitignored; their gold is
  committed.
- About 250 MB of new PDFs. Git LFS or plain git is decided before any of them is committed. Until
  then nothing under `content/` of the 39 is committed.

## Done when

The 39 papers have gold that validates against the schema and matches each hand count. Every hand
row is reviewed. Both arms are scored at layer S on all 49 papers.
