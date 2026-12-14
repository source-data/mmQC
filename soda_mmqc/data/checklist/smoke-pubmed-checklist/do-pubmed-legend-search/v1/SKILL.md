---
name: do-pubmed-legend-search
description: Search PubMed with keywords from a figure's legend and report what the search returned.
requires: []
produces:
  - do-pubmed-legend-search
needs: [pubmed]
---

# PubMed search from the figure legend

## Summary
Choose a few keywords from the figure legend, search PubMed with them, and
report the query and the articles it returned.

## Steps

1. Read the figure legend. Choose two to four keywords that say what the
   figure is about: the main genes or proteins, the organism, the process or
   condition studied. Take each keyword from the legend as it is written;
   add nothing that is not in the legend.
2. Search PubMed with these keywords, in relevance order (PubMed's Best
   Match), following the `builtin-pubmed-search` skill for how to write the
   query.
3. If the search finds no record, leave out the least specific keyword and
   search once more. Do not search a third time.
4. Report the keywords, the query of your last search exactly as you sent
   it, the number of records PubMed reports for it, and up to five of the
   articles it returned, most relevant first, as PubMed returned them: each
   article's PMID, title and publication date as PubMed records them.
5. If the last search also found no record, report a count of 0 and no
   articles.
