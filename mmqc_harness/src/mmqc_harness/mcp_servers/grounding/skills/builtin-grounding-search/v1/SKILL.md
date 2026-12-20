---
name: builtin-grounding-search
description: Use whenever you check a fact with `ask_web`, for when to ask, how to phrase the question, how to read the answer and how to report it.
requires: []
---

# Checking a fact on the web

`ask_web` puts one question to a search model. It searches the web and answers from the pages it finds. You do not see the pages: you see its answer, sentence by sentence, each with the page text it rests on.

## When to ask

Ask when the check needs a fact that the example does not give and that you are not sure of: where a cell line comes from, what a reagent or a kit contains, what a method or a statistical test assumes, a threshold or a convention in a field, whether a database or an identifier exists.

Do not ask:

- for what the example says: read it;
- for published papers: use PubMed's tools, if you have them;
- for a verdict on the manuscript: `ask_web` checks facts; the judgement is yours.

Each question counts against the session's limit, and `calls_left` says how many remain. Ask what the check needs.

## Phrase the question

- **One fact per question.** Two facts, two questions.
- **Self-contained.** The search model knows nothing of the manuscript or of your earlier questions. Name the thing in full: the cell line with its catalogue name, the organism, the reagent with its supplier when the example gives one.
- **Ask, do not confirm.** "What tissue does the HEK293 cell line come from?", not "Is HEK293 a kidney cell line?": a leading question invites agreement.
- **Only what identifies the fact.** Do not paste the manuscript's text or describe its findings.

## Read the answer

The result holds:

- `segments`: the answer, one sentence each. A segment marked `cited: true` has `citations`, each with the page's `url`, its `title` and the `quote` the sentence rests on.
- `sources`: every page the answer was written from.
- `queries`: the searches that were run.

Read it this way:

- **A segment marked `cited: false` has no source behind it.** It is the search model's own summary or remark, or a claim it did not cite. Do not rely on it.
- **A quote shows where a sentence comes from, not that it is right.** Check that the quote says what the sentence says, and see what kind of page it is: a supplier, a cell bank, a database, a journal, a forum.
- **Sources that disagree:** report the disagreement; do not choose one.
- **An answer that does not address the question** means the fact was not found. Ask once more if your question was unclear; otherwise report it as not found. Not found is not false.
- **`withheld`:** the answer rested on a page this session must not use, a work it excludes or a domain it blocks. Do not ask the same thing in other words to get round it. Report the fact as not checked.
- **`excluded_works_found`:** the answer drew on a work this session excludes. Do not rely on the sentences that cite it, and say in your report that it was found.
- **An error** (the session's limit reached, the run's budget spent, no recorded answer): go on without another question, and report what you could not check.

## Report

- **Give each question** as you asked it.
- **For each fact you rely on,** give the sentence, the page's URL and the quote, so the fact can be checked.
- **Say that it comes from a web search** ("According to <site>", with the link).
- **List what you could not check,** and why: not found, withheld, or the limit reached.
