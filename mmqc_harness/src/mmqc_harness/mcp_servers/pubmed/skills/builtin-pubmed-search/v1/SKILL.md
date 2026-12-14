---
name: builtin-pubmed-search
description: Use whenever you look something up with the PubMed tools (search, article records, related articles, a citation or an ID to resolve, a full text, a MeSH heading), for which tool to use, how to write the query and how to read what comes back.
requires: []
---

# Searching PubMed

## Choose the tool

| You have | You want | Tool |
|---|---|---|
| a question, a topic, an author, a journal | articles | `search_articles` |
| a reference as written in a reference list | its PMID | `lookup_article_by_citation` (do not search for it) |
| a DOI or a PMC ID | its PMID, or the other way round | `convert_article_ids` |
| PMIDs | abstract, authors, MeSH terms, publication types | `get_article_metadata` |
| one article that is on target | articles like it | `find_related_articles` (`pubmed_pubmed`) |
| an article's PMC ID | its methods or results text | `get_full_text_article` |
| a word you are unsure PubMed indexes | the MeSH heading for it | `lookup_mesh` |

## Write the query

1. **Start short.** One entity, or one entity and one concept. Never a pasted title or a string of concepts.
2. **Use indexed names**: official gene and protein symbols, MeSH headings. Not lab nicknames.
3. **Tag the fields that matter.** Tags are not case-sensitive.

   | Tag | Field | Example |
   |---|---|---|
   | `[TIAB]` | title or abstract | `prion[TIAB]` |
   | `[MH]` | MeSH heading, with its narrower headings | `"tau proteins"[MH]` |
   | `[MAJR]` | MeSH heading as a main topic | `"prion diseases"[MAJR]` |
   | `[AU]` | any author | `Aguzzi A[AU]` |
   | `[1AU]` or `[FirstAuthor]` | first author | `Aguzzi A[1AU]` |
   | `[LASTAU]` or `[LastAuthor]` | last author | `Aguzzi A[LASTAU]` |
   | `[AD]` | an author's affiliation | `Zurich[AD]` |
   | `[TA]` | journal title, abbreviated as in PubMed | `"EMBO J"[TA] OR Nature*[TA]` |
   | `[PT]` | publication type | `review[PT]` |

   **Author names:** last name first, no comma.
   - **Best:** the full first name, `Smith Jim[LASTAU]`.
   - **For someone with a middle initial:** two initials, `Smith JC[LASTAU]`, are as good or better. They also find papers from before 2002, which PubMed records with initials only.
   - **A single initial** (`Smith J`) brings in every namesake: 10,259 last-author records for Smith J, against 41 for Smith Jim.
   - **Never the first name first.** `Jim Smith[LASTAU]` tags only `Smith` and searches `Jim` in every field.
4. **Combine** with `AND`, `OR` and `NOT` in capitals, and use parentheses. A phrase in quotes is searched exactly as written.
5. **Truncate with `*`** to find every ending of a word: `neurodegenerat*[TIAB]`, `"tau protein*"[TIAB]`, `Nature*[TA]` (every journal whose title starts with "Nature"). The stem needs at least four letters. PubMed silently ignores a shorter one: `tau*` is searched as `tau`.
6. **Find the MeSH heading with `lookup_mesh`** before searching with `[MH]`. Search with the heading itself (`"Tauopathies"[MH]`), not the word you started from.
7. **Choose the order.** Results come most recent first (`sort="pub_date"`, the default). Ask for `sort="relevance"` for PubMed's Best Match, when the most pertinent articles matter more than the newest, for example on a broad topic. Best Match can order the same query differently from one call to the next; the date order does not change.
8. **Limit by date with the parameters of `search_articles`**, not in the query: `date_from` and `date_to` (YYYY, YYYY/MM or YYYY/MM/DD; one end is enough), and `datetype`, which is `pdat` (publication date, the default) or `edat` (the date the record entered PubMed). For example, `search_articles(query="prion[TIAB]", date_from="2019", date_to="2021")`. PubMed adds them to the query, so `query_translation` shows them as `[Date - Publication]`. A date tag in the query (`2019:2021[DP]`) is the same filter. Use one or the other: given both, both apply.

## Read what comes back

- **Read `query_translation` first.** It shows how PubMed understood the query. An untagged word can map to something you did not mean: a bare `tau` also matches the journal *Transl Androl Urol*. Fix it with a tag (`tau[TIAB]`, `"tau proteins"[MH]`).
- **Check `count` against what you expected:**
  - `0`: drop the most specific term, or replace `[MH]` with `[TIAB]`. An empty first search does not mean the literature is silent.
  - Thousands: add a concept, use `[MAJR]`, or ask for `sort="relevance"` to see the most pertinent first.
- **A list without your entity in its titles means the query failed.** Rewrite the query; do not read the list.
- **Read the abstract** (`get_article_metadata`) before relying on an article. A title is not a finding.
- **Check `publication_types`**: a review, a preprint (`is_preprint`), a retraction notice.
- **Full text** comes only from PubMed Central's open-access articles. `available: false` means use the abstract.
- **More results:** call again with `retstart` (pages of up to 100).

## Date limit

A result carrying `date_limit` comes from a session limited to work that entered PubMed on or before that date. The tools apply the limit themselves: you do not need to set dates for it, and nothing gets round it. Something `withheld` came out after the limit. Do not use it, report it, or reason from it. Report only what the limit leaves.

## Report

- **Give each query** as you sent it, its `count`, and the PMIDs you relied on, so the search can be checked and rerun.
- **Say that the information comes from PubMed** ("According to PubMed", "Retrieved from PubMed").
- **Cite every article you use with its DOI as a link**, `[DOI](https://doi.org/<doi>)`. If it has no DOI, link its PubMed page, `https://pubmed.ncbi.nlm.nih.gov/<pmid>/`.
