# The PubMed MCP server

PubMed for agent sessions, on NCBI's E-utilities: search, article records,
related articles, citations, ID conversion, open-access full text and MeSH.
It is an MCP server of our own, built to replace Anthropic's in mmQC's
sessions (pan-provider plan, Milestone 4). What it adds:

- **a date limit per session**, held by the server in every tool, so a
  session reviewing a 2019 preprint sees only what PubMed held in 2019;
- **a record of every call**, per session, with each request sent to NCBI;
- **a cache** of NCBI's answers, so a run can be replayed offline;
- **one rate limit for a whole run**, however many sessions share it;
- **a skill**, `builtin-pubmed-search`, that comes with it.

Install it with `pip install "mmqc-harness[pubmed-server]"`. The harness's
[guide](../../../../docs/guide.md#module-mmqc_harnessmcp_serverspubmed) is
the reference; this file is the map.

## The tools

Seven, with Anthropic's names where the function is the same:

| tool | what it does |
|---|---|
| `search_articles` | a PubMed query; a page of short records, the count and PubMed's translation of the query; most recent first by default |
| `get_article_metadata` | full records: abstract, authors with affiliations, MeSH terms, publication types |
| `find_related_articles` | PubMed's similar articles, scored; or the PMC, gene, protein or nucleotide links |
| `convert_article_ids` | PMIDs, PMC IDs and DOIs, from one to the others |
| `lookup_article_by_citation` | the PMID of a citation as written in a reference list |
| `get_full_text_article` | the full text of an open-access article in PubMed Central |
| `lookup_mesh` | MeSH headings for a term (ours: Anthropic's server has none) |

Every result is checked against its schema (`models.py`) and sent as one
compact JSON, the same in the result's text and its structured content.

## The date limit

The limit is on the date a record **entered PubMed** (EDAT), not its
publication date: an article published in 2018 but indexed in 2020 was not
visible in 2019. Each tool holds it in its own way (the guide's table): a
search simply does not match later records, and an item asked for by name
(a PMID, a citation, a PMC ID) that entered later comes back as withheld.
Every result says which limit applied. A session's limit can only be earlier than
the server's own `--date-limit`.

## Running it

**In a run of the harness** (the usual way). Grant it to a session with
`web=("pubmed",)` or a skill's `needs: [pubmed]`, and open one server for
the run:

```python
from mmqc_harness import assemble_runtime, run_session
from mmqc_harness.mcp_servers.pubmed import pubmed_server

with pubmed_server(cache_dir=Path("cache/pubmed")) as pubmed:
    layout = assemble_runtime(checklist, entry, content, orientation=orientation,
                              web=("pubmed",), date_limit="2019/08/22", provider="openai-sdk")
    answer, trace, audit = asyncio.run(run_session(layout, provider="openai-sdk", pubmed=pubmed))
```

`pubmed_server` (`manager.py`) starts the server on a free loopback port,
waits until it answers and stops it at the end. Each session's host sends
two headers, `Mmqc-Session` (where its record goes) and `Mmqc-Date-Limit`;
the model never sees them. A session given no server starts one of its own.
The server's record of the session ends up in its
`artifacts/intermediates/pubmed.jsonl`.

**On its own**, for any MCP client:

```
mmqc-pubmed-server                                    # stdio, one session
mmqc-pubmed-server --transport streamable-http --port 8791 \
    --cache-dir cache/pubmed --record-dir runs/x --date-limit 2019/08/22
```

`--offline` serves only from the cache. The key and the contact email come
from the environment: `NCBI_API_KEY` (10 requests a second instead of 3)
and `NCBI_EMAIL`, which NCBI asks callers to send. Neither is ever put on a
command line, recorded or cached. NCBI's answers can echo them (the PMC ID
Converter does), so they are scrubbed from every answer as it arrives.

## The skill

`skills/builtin-pubmed-search/v<n>/SKILL.md` covers:
- choosing the tool;
- writing queries (field tags, author names, truncation, MeSH, dates as
  parameters);
- reading the results;
- reporting them, with attribution to PubMed and a DOI link for each
  article.

A `pubmed` grant stages it beside the checklist's skills. The audit records
its version and hash, and it is part of the cache key. The server also
offers it as an MCP prompt, for clients that do not stage it.

**Loaded first, once.** A session whose first PubMed call comes before the
skill is loaded gets that call refused, with a reminder naming the skill.
Later calls run whether or not it was loaded. `builtin_skill_first=False`
turns this off; `server_skills=False` leaves the skill out altogether.

Checklists name it but cannot shadow it:
- the `builtin-` prefix is reserved;
- a skill whose text names `builtin-pubmed-search` must declare
  `needs: [pubmed]`.

## The files

| file | holds |
|---|---|
| `server.py` | the MCP server: the seven tools, sessions from headers, records, the CLI (`main`) |
| `tools.py` | what each tool does, and how it holds the date limit |
| `eutils.py` | the NCBI client: rate limit, retries, cache, scrubbing |
| `parse.py` | PubMed XML, ESummary JSON and PMC's JATS, read into records |
| `models.py` | each tool's output schema (`SCHEMA_VERSION`) |
| `dates.py` | dates and the `DateLimit` |
| `manager.py` | `pubmed_server` / `PubMedServer`: one server for a run |
| `skills/` | the built-in skill, by version |

## Changing it

- **A result's shape:** edit `models.py` and bump `SCHEMA_VERSION`, which
  is in the cache key. The tests check every recorded call against the
  models.
- **The skill:** a new version is a new `v<n>/` directory, never an edit of
  one already used in a run. Its text encodes judgement about searching
  PubMed, so it is reviewed by a person before it ships.
- **Tests,** from `mmqc_harness/`:

  ```
  uv run --group test --all-extras pytest -q tests/test_pubmed_server.py tests/test_pubmed_manager.py tests/test_pubmed_hosts.py
  MMQC_PUBMED_LIVE=1 uv run --group test --all-extras --env-file ../.env pytest -q tests/test_pubmed_live.py
  ```

  The offline tests replay NCBI answers recorded under
  `tests/fixtures/pubmed/responses/`. After changing what the tools request,
  record them again:

  ```
  uv run --all-extras --env-file ../.env python tests/fixtures/pubmed/record_fixtures.py
  ```

  Then check that no recorded answer holds the key or the email.
- **Background:** the explorations behind its design are in `docs/explorations/`:
  - `pubmed-side-by-side.md`: ours next to Anthropic's on dagskill's calls;
  - `pubmed-smoke.md`: the three hosts.

  The plan's Milestones 4 and 5 hold the decisions.
