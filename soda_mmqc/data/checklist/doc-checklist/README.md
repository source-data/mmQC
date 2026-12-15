<!-- This file is generated. Never hand-edit it: run `python -m soda_mmqc.cli graph doc-checklist --write` instead. `graph doc-checklist` fails when it and the skills disagree. -->

# `doc-checklist`

1 check(s) and 1 shared skill(s), pinned by [`version-manifest.yaml`](version-manifest.yaml).

- **SkillSet digest:** `020dc0f7fceaae6e8f0dfed7d06d2b6dd06df9c4c2f59996beacf991d3b29059`

A check is a skill that owns the evaluation contracts (schema.json, benchmark.json). Nothing else distinguishes a check from a shared skill: the hierarchy below is carried entirely by what each skill's own prose asks for, never by where its directory sits.

## Skills

| skill | version | kind | description |
| --- | --- | --- | --- |
| `do-ref-checklist` | v1 | check | Run the reference checklist on a manuscript. |
| `list-reference-entries` | v1 | shared | List the entries of the manuscript's reference list, each copied as printed, in printed order. Use when a check works on the references. |

## Call graph

Each entry is one check and the skills its prose asks for, transitively.

- `do-ref-checklist`
  - `list-reference-entries`
