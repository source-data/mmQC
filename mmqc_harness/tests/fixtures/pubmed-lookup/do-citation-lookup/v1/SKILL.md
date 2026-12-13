---
name: do-citation-lookup
description: Find one cited article in PubMed and report its PMID and publication year. Use when the content is a single bibliographic citation.
requires: []
---

# Citation lookup

The content you were sent is one bibliographic citation.

1. Search PubMed for the article it cites, with the PubMed tools you were
   given.
2. Report the article's PMID and its year of publication as PubMed records
   them.
3. If no PubMed record matches the citation (authors, title and journal),
   set `found` to `false` and both other fields to `null`. Do not report a
   record that only resembles the citation.
