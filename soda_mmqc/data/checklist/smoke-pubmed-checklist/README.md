<!-- This file is generated. Never hand-edit it: run `python -m soda_mmqc.cli graph smoke-pubmed-checklist --write` instead. `graph smoke-pubmed-checklist` fails when it and the skills disagree. -->

# `smoke-pubmed-checklist`

1 check(s) and 0 shared skill(s), pinned by [`version-manifest.yaml`](version-manifest.yaml).

- **SkillSet digest:** `383d6fc4f0c3beabd0aac5f838de2db79512b5bd1f13a7d3dcf648bc1d9b8d56`

A check is a skill that owns the evaluation contracts (schema.json, benchmark.json). Nothing else distinguishes a check from a shared skill: the hierarchy below is carried entirely by what each skill's own prose asks for, never by where its directory sits.

## Skills

| skill | version | kind | description |
| --- | --- | --- | --- |
| `do-pubmed-legend-search` | v1 | check | Search PubMed with keywords from a figure's legend and report what the search returned. |

## Call graph

- `do-pubmed-legend-search`
