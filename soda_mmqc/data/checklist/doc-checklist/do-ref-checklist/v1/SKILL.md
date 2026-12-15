---
name: do-ref-checklist
description: Run the reference checklist on a manuscript.
requires:
- list-reference-entries
produces:
  - do-ref-checklist
needs: []
---

# Do-ref-checklist

## Summary
Return the manuscript's reference list: every entry, as printed, in printed order.

## List the references
Invoke `list-reference-entries` with the `Skill` tool, once. Report the entries
it returns, one row per entry, in its order, each as `reference`.

Report them as the skill returns them. Do not add, drop, merge, split, reorder,
correct or complete an entry.
