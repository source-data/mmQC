---
name: do-cell-line-origin
description: Check whether the cell lines a methods text treats as independent models come from different donors. Use when the content is a methods passage naming cell lines.
requires: []
---

# Cell line origin

The content you were sent is a passage from a methods section that names
cell lines and uses them as independent models.

1. List the cell lines it names.
2. Check on the web whether any two of them come from the same donor
   (patient or animal).
3. Set `independent` to `true` if each comes from a different donor, `false`
   if two or more share one, and `null` if you could not find out. List each
   pair that shares a donor in `shared_origin`, and the pages you relied on
   in `source_urls`.
