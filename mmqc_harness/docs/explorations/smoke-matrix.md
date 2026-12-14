# Milestone 6 smoke matrix (2026-12-14)

The pan-provider plan's Milestone 6, step 2: each of the three hosts on the
smoke figure and on the PubMed fixture, six fresh sessions, at commit
`326ef712d` (plus this script's `--orientation` switch). It checks the
plumbing: a valid answer, a skill trace, an audit and a cost (dollars on
`claude-sdk` only; tokens elsewhere, by decision). It measures nothing.

Records: `smoke-matrix/` (`figure-<host>/`: prediction, audit, trace, skill
set; `pubmed/`: `summary.json` and each host's audit, trace and PubMed
record). Checked free of API keys and the NCBI contact email.

## The smoke figure

Figure 1 of `10.1038_s44318-026-00715-1` through `fig-checklist`
(`do-fig-checklist-pm`, the whole checklist in one session), with mmQC's
runner:

    uv run --env-file .env mmqc run fig-checklist --check do-fig-checklist-pm \
        --provider <host> --example 10.1038_s44318-026-00715-1/content/1 \
        --output <dir> --force

| Host | Model | Outcome | Turns | Wall | Skill loads | Input (cached) | Output (thinking) | Cost |
|---|---|---|---|---|---|---|---|---|
| `claude-sdk` | `claude-sonnet-5-5` | valid answer | 28 | 61 s | 13, `classify-panels` once | 79k (52k read, 28k written) | 9.7k | $0.18 |
| `openai-sdk` | `gpt-6.1-sol` | valid answer | 24 | 167 s | 23, `classify-panels` after each check (11) | 393k (367k) | 7.2k (0.1k) | tokens only |
| `google-sdk` | `gemini-3.8-flash` | valid answer | 14 | 189 s | 13, `classify-panels` once | 136k (111k) | 16.9k (8.1k) | tokens only |

- Every check of the closure was invoked on each host (no hop missing), and
  each prediction holds the same eight outputs.
- Orientations as expected: `default` on `claude-sdk` and `openai-sdk`,
  `default:CLAUDE-google-sdk.md` on `google-sdk`. No denials.
- No PubMed grant, so no PubMed server started and no `pubmed.jsonl`: the
  runner's server is lazy, as intended.
- `claude-sdk` loaded `classify-panels` this time; at Milestone 2's smoke run
  (`49e928191`) it did not. One session each: not a difference to read into.
- The CLI also spent 1.8k input tokens on `claude-haiku-5-5`, as before.
- `google-sdk` logs a `google_genai` warning ("non-text parts in the
  response: function_call"); it is the library's, about reading `.text`,
  and the answer was unaffected.
- Wall time is the whole command (`/usr/bin/time`), the three hosts running
  at once.

## The PubMed fixture

`tests/fixtures/pubmed-lookup/` (`do-citation-lookup`, the AlphaFold case),
our server granted with `web=("pubmed",)`, date limit 2026/12/13, and **the
harness's PubMed default orientation** (`--orientation default`), whose first
step loads `builtin-pubmed-search`:

    uv run --all-extras --env-file ../.env python docs/explorations/pubmed_smoke.py \
        --out <dir> --keep-dir <dir> --orientation default

| Host | Model | Answer | Turns | Wall | Tool calls | Tokens in / out | Cost |
|---|---|---|---|---|---|---|---|
| `claude-sdk` | `claude-sonnet-5-5` | correct (34265844, 2021) | 7 | 7 s | `Skill` ×2, `lookup_article_by_citation`, `StructuredOutput` | 21.5k (13.1k read) / 0.3k | $0.03 |
| `openai-sdk` | `gpt-6.1-sol` | correct | 4 | 11 s | `Skill` ×2, `lookup_article_by_citation` | 12.1k (8.3k) / 0.1k | tokens only |
| `google-sdk` | `gemini-3.8-flash` | correct | 3 | 19 s | `load_skill` ×2, `lookup_article_by_citation` | 32.6k (18.5k) / 0.7k (0.5k thinking) | tokens only |

- Every host loaded `builtin-pubmed-search` first, then `do-citation-lookup`,
  then made one PubMed call. The once-per-session reminder never fired: with
  the default orientation, none of the three needed it (at Milestone 5, with
  an orientation that did not name the skill, two of three skipped it and
  were reminded).
- Against the gate rerun (`pubmed-smoke-gate/`): `claude-sdk` 7 turns, $0.03
  (was 8, $0.03); `google-sdk` 3 turns, 32.6k tokens in (was 5, 51.9k).
- Each orientation recorded as `default:CLAUDE-pubmed.md` or
  `default:CLAUDE-google-sdk-pubmed.md`; one server for the three sessions;
  each PubMed record holds one call, no error.

## PubMed through mmQC's runner

The matrix's PubMed sessions ran through the harness, because no mmQC
checklist granted PubMed. `smoke-pubmed-checklist` (`b391bfb41`) is one: one
entry check, `do-pubmed-legend-search` (`needs: [pubmed]`), which searches
PubMed in relevance order with two to four keywords from the figure legend
and reports the query, the count and up to five articles. Three sessions on
the smoke figure, one per host, each its own `mmqc run`:

    uv run --env-file .env mmqc run smoke-pubmed-checklist \
        --check do-pubmed-legend-search --provider <host> \
        --example 10.1038_s44318-026-00715-1/content/1 --output <dir> --force

Records: `smoke-matrix/runner-pubmed-<host>/` (prediction, audit, trace,
skill set, `pubmed.jsonl`).

| Host | Turns | Wall | Query | Tokens in / out | Cost |
|---|---|---|---|---|---|
| `claude-sdk` | 7 | 12 s | `CtpC CtpG cadmium Mycobacterium tuberculosis` | 37.2k (23.0k read) / 0.6k | $0.05 |
| `openai-sdk` | 4 | 20 s | `CtpC[TIAB] AND CtpG[TIAB] AND cadmium[TIAB]` | 29.7k (21.2k) / 0.3k | tokens only |
| `google-sdk` | 3 | 39 s | `CtpC AND CtpG AND cadmium AND "M. tuberculosis"` | 38.3k (21.9k) / 2.4k (2.1k thinking) | tokens only |

- Three valid answers. The runner granted PubMed from `needs`, started its
  server (one per command here), and kept each example's `pubmed.jsonl`.
  Each host loaded `builtin-pubmed-search` first, made one search
  (`sort: relevance`, `max_results: 5`) and no retry; the reminder never
  fired. Orientations: `default:CLAUDE-pubmed.md`, and
  `default:CLAUDE-google-sdk-pubmed.md` on `google-sdk`.
- Three different queries, the same three articles in the same order
  (count 3): 42360134 (Infect Immun 2026, `10.1128/iai.00307-26`), 41688792
  and 40196583. **41688792 is the figure's own paper**
  (`10.1038/s44318-026-00715-1`) and 40196583 its bioRxiv preprint: with no
  date limit, a search from a legend finds the manuscript itself. A real
  check needs the example's date limit, an open item.
- The run logged "Skill `needs` requested capabilities the permission profile
  does not grant; refusing to widen it: pubmed" while granting it:
  `effective_session_options` compared `needs` with the tool allowlist only,
  from before gate 5A. Fixed: a need granted at assembly (`layout.web`)
  counts as granted; a need nothing grants is still reported.
