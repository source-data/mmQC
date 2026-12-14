# PubMed on the three hosts: smoke runs

Pan-provider plan, Milestone 5, step 5 (2026-12-14). Script:
[`pubmed_smoke.py`](pubmed_smoke.py). Records: [`pubmed-smoke/`](pubmed-smoke/)
(the summary, and per host the audit, the skill trace and our server's record).

## Set-up

- **Checklist:** the `pubmed-lookup` test fixture, one skill
  (`do-citation-lookup`): find a cited article in PubMed and report its PMID
  and year. It does not name the built-in skill and declares no `needs`.
- **Case:** the AlphaFold 2021 citation (expected: found, PMID 34265844,
  2021).
- **Grant:** `web=("pubmed",)`, `date_limit="2026/12/13"`; one
  `pubmed_server()` for the three sessions; `builtin-pubmed-search` v1
  staged by the grant.
- **Orientation:** says the session has its skill tools and PubMed's tools;
  it does not name the built-in skill, so the trace shows whether each model
  loads it unprompted.
- **Models:** `claude-sonnet-5-5` (`claude-sdk`), `gpt-6.1-sol`
  (`openai-sdk`), `gemini-3.8-flash` (`google-sdk`); `max_turns` 20.

## Results

| host | answer | skills loaded | PubMed calls | turns | tokens in / out |
|---|---|---|---|---|---|
| `claude-sdk` | found, 34265844, 2021 ✓ | `do-citation-lookup` | `lookup_article_by_citation` | 5 | cached mostly / 260 ($0.02) |
| `openai-sdk` | found, 34265844, 2021 ✓ | `do-citation-lookup`, **`builtin-pubmed-search`** | `lookup_article_by_citation` | 4 | 10,250 / 114 |
| `google-sdk` | found, 34265844, 2021 ✓ | `do-citation-lookup` | `lookup_article_by_citation` | 3 | 28,802 / 552 |

- **Every host reached our server** through its own MCP client. Each call
  was audited before it ran and recorded by the server with the session's
  date limit, and the record landed in the session's intermediates.
- **Tool names:** `mcp__pubmed__lookup_article_by_citation` on
  `claude-sdk`; the bare `lookup_article_by_citation` on the other two.
- **One copy of each result.** The Claude CLI's transcript shows the model
  given the result's text, the server's compact JSON, once. `openai-sdk`
  passes the text by construction. On `google-sdk` the host's callback
  keeps only the text.
- **The built-in skill unprompted:** loaded by GPT-6.1 Sol, not by Sonnet
  5.5 or Gemini 3.8 Flash. Both went straight to the tool that fit the
  task. One session each, on an easy case, where the skill had little to
  add: a citation lookup needs no query syntax.

## Decided (Thomas, 2026-12-14)

The switch is on, once per session: the first PubMed call before the skill
is loaded is refused with a reminder, and later calls run. "If an agent
wants to ignore it, maybe not worth making fail every time."

## Rerun with the switch on

`claude-sdk` and `google-sdk` again, same case and set-up, the switch on.
Records: [`pubmed-smoke-gate/`](pubmed-smoke-gate/).

| host | answer | calls, in order | turns | tokens in / out |
|---|---|---|---|---|
| `claude-sdk` | found, 34265844, 2021 ✓ | `Skill` (check), PubMed **refused**, `Skill` (`builtin-pubmed-search`), PubMed, answer | 8 (was 5) | cached mostly / 425 ($0.03, was $0.02) |
| `google-sdk` | found, 34265844, 2021 ✓ | `load_skill` (check), PubMed **refused**, `load_skill` (`builtin-pubmed-search`), PubMed | 5 (was 3) | 51,904 / 631 (was 28,802 / 552) |

Both models did what the reminder asked: they loaded the skill, then made
the same call again, which ran. The reminder costs a round trip and the
skill's text: two to three turns, and on Gemini about 23,000 more input
tokens. It came once per session, as decided.

## What was put to the decision

**The enforcement switch** (Milestone 5 decisions, "Use by default"): should
the approver refuse PubMed calls until `builtin-pubmed-search` has been
loaded? Two of three models did not load it on their own. On this case that
cost nothing, but on a search it would skip the query rules, the sort and
the reporting rules (attribution, DOI links).

The other way to get the skill used is the second default level:
- calling skills name the built-in skill at their search step;
- the checklist declares `needs: [pubmed]`.

That keeps the choice with the checklist. The switch makes it for every
session.
