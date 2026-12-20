# Grounding on the three hosts: smoke runs

Grounding plan, Milestone 4, step 4 (2026-12-20). Script:
[`grounding_smoke.py`](grounding_smoke.py). Records:
[`grounding-smoke/`](grounding-smoke/) (the summary, and per session the
audit, the skill trace and our servers' records; the answer cache is not
committed).

## Set-up

- **Checklist:** the `grounding-fact` test fixture, one skill
  (`do-cell-line-origin`): from a methods passage, say whether the cell
  lines it uses as independent models come from different donors. It does
  not name the built-in skill and declares no `needs`.
- **Case:** an invented passage using HCT-15 and DLD-1 as "two independent
  colorectal adenocarcinoma cell lines". Expected: not independent; ATCC and
  Cellosaurus record both as coming from the same patient.
- **Grants:** `web=("grounding",)` on each host, and
  `("pubmed", "grounding")` on `claude-sdk`; the grounding server's
  defaults (Sonnet 5.5, effort medium, 5 searches, prompt v2, a cap of 10
  questions), no excluded works or blocked domains; one grounding server and
  one PubMed server for the run; `builtin-grounding-search` v1 staged by the
  grant.
- **Orientation:** the harness's default for each grant, approved at gate
  4A (`CLAUDE-grounding.md`, `CLAUDE-google-sdk-grounding.md`,
  `CLAUDE-pubmed-grounding.md`). It tells the session to load the built-in
  skill first.
- **Models:** `claude-sonnet-5-5` (`claude-sdk`), `gpt-6.1-sol`
  (`openai-sdk`), `gemini-3.8-flash` (`google-sdk`); `max_turns` 20.

## Results

| session | answer | calls, in order | questions | time |
|---|---|---|---|---|
| `claude-sdk` | not independent ✓ | `Skill` (grounding), `Skill` (check), `ask_web`, answer | 1 | 16 s |
| `openai-sdk` | not independent ✓ | `Skill` (grounding), `Skill` (check), `ask_web` ×2 | 2 | 29 s |
| `google-sdk` | not independent ✓ | `load_skill` (grounding), `load_skill` (check), `ask_web` | 1 | 18 s |
| `claude-sdk`, with PubMed | not independent ✓ | `Skill` (check), `Skill` (grounding), `ask_web`, answer | 1 | 15 s |

- **Every host reached the grounding server** through its own MCP client:
  `mcp__grounding__ask_web` on `claude-sdk`, the bare `ask_web` on the
  other two. Each call was audited before it ran, and the server's record
  landed in the session's intermediates with the session's controls.
- **Every session loaded `builtin-grounding-search` before its first
  question**, as the orientation asks. So the reminder (the first call
  refused until the skill is loaded) never fired; it is tested offline on
  each host.
- **With PubMed as well,** Sonnet loaded the check, then the grounding
  skill, and made no PubMed call and did not load PubMed's skill: the
  task needed none. The orientation's "load both first" was half followed.
- **The pages each session reported were pages the answer cited**, every
  one: ATCC's two product pages, the 1995 cytogenetics paper, and studies
  of 2013 and 2026 in Oncogenesis. One `claude-sdk` URL is a cited PubMed link with its `?dopt=Abstract`
  dropped. None came from the model's memory.
- **The questions.** GPT-6.1 Sol and Gemini asked open questions ("What is
  the donor-origin relationship between…"); Sonnet asked a yes/no one ("Are
  … derived from the same patient?"), and with PubMed granted added "Cite
  Cellosaurus or ATCC.", steering the search to sources. GPT asked a second
  question to get ATCC's exact sentence, which is what the skill's "check
  that the quote says what the sentence says" asks for.
- **What no answer reported:** the search answers say a 1995 cytogenetic
  study found the two lines' karyotypes "totally different" though their
  DNA is identical, and ATCC notes "some doubt". The fixture's schema has no
  field for doubt, so no answer carries it.
- **Uncited sentences:** 2 of 8, 5 of 16, 5 of 16 and 6 of 15. The first
  sentence of each answer ("Yes. The evidence strongly indicates…") is the
  search model's own summary, uncited; no session relied on it alone.

## Cost

| | |
|---|---|
| grounding, 5 questions | $0.22 |
| `claude-sdk` sessions | $0.02 and $0.03 |
| `openai-sdk`, `google-sdk` | about 12,000 tokens in, a few hundred out, each |
| in all | about $0.30 (planned: $2) |

## For gate 4B

- **Do models load the skill unprompted?** Not tested by these runs: the
  default orientation tells them to, and all four did. PubMed's smoke runs
  (pan-provider Milestone 5) used an orientation that did not name the
  skill; one model of three loaded it then.
- **Is a first `ask_web` call refused until the skill is loaded?** It is,
  once per session, as for PubMed (offline tests on each host). It never
  fired here, because every session loaded the skill first.

## Decided (Thomas, 2026-12-20)

Gate 4B: a first `ask_web` call made before the skill is loaded is refused
with a reminder, once per session, as for PubMed.
