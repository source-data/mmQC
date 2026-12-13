# Harness: send PDFs by `file_id`, not inline

**Status: proposed (Thomas, 2026-12-02), plan written, not started.** For the `claude-sdk` provider, a `document`
part should be uploaded with the Files API and sent as `{"type": "file", "file_id": …}` instead of inline base64.
Replaces the 18 MB ceiling (`session.MAX_DOCUMENT_BYTES`) for documents and, if it works, the need to shrink PDFs
ahead of time (dagskill's `shrink.py`, slated to move to `mmqc_utils`). Phase 0 below (a probe) decides whether
any of it is built.

## Why: the CLI silently strips large inline documents

Measured 2026-12-02 (probe: [`mmqc_harness/docs/probe_pdf_drop.py`](../mmqc_harness/docs/probe_pdf_drop.py)).
One-page synthetic PDFs (a code word on the page, padded with an embedded file of random bytes), each arm asked
for the code word; Haiku 5.5. The CLI arms went through a local logging proxy (`ANTHROPIC_BASE_URL`) that
recorded each `/v1/messages` body.

| PDF | Messages API direct | bundled CLI 2.1.294, stdin by hand | `claude_agent_sdk.query()` 0.2.165 | CLI 2.1.309, stdin by hand |
|---|---|---|---|---|
| 1 MB | seen | seen | seen | seen |
| 18.5 MB | seen | seen | seen | seen |
| 19.5 MB | **seen** | not seen ("NONE") | not seen | not seen |

- **Not the API**: it took the 19.5 MB PDF (its request limit is 128 MB on the first-party API).
- **Not the Python wrapper**: the CLI fed by hand, no SDK, fails the same way.
- **The CLI accepts the document and keeps it**: its session transcript (`~/.claude/projects/…/*.jsonl`) holds the
  `document` block (26.0 MB serialized).
- **The CLI leaves it out of the request**: proxy record at 18.5 MB, a 24.7 MB request with the document; at 19.5 MB,
  a 12 KB request with no document block, the question text only.
- **Silent**: exit code 0, `is_error: false`, nothing in `--debug-file`. Still so in CLI 2.1.309.
- Threshold between 24.7 and 26.0 MB of base64 request, i.e. 18.5–19.5 MB of PDF; per message, not per document
  (2026-11-26: two 15 MB PDFs in one message were both dropped).

No public issue describes this (search of anthropics/claude-code and the Agent SDK repos, 2026-12-02). Related, all
about the CLI's own client-side 20 MB request limit, which *errors* instead:
[#26018](https://github.com/anthropics/claude-code/issues/26018),
[#44950](https://github.com/anthropics/claude-code/issues/44950),
[#22956](https://github.com/anthropics/claude-code/issues/22956). Not yet reported.

## A second reason: every turn re-sends the document

The CLI sends the whole history on every turn. A session that hops through `Skill` calls sends the inline PDF once
per turn: a 15 MB PDF over six turns is ~120 MB of base64 uploaded for one check. With a `file_id` each turn sends
a few bytes for the document. The session transcript under `agent_home` shrinks the same way (26 MB at 19.5 MB of
PDF). Not yet measured on a real session; the live check in phase 8 records request sizes per turn.

## Facts the design rests on

Files API (docs and `claude-api` skill, 2026-12-02):

- GA: `client.files.upload / delete / list`, no beta header. Content block:
  `{"type": "document", "source": {"type": "file", "file_id": …}}`.
- 500 MB a file, 1 TB per organization; ~500 file requests a minute. Upload, list and delete are free; the
  document is billed as input tokens, as inline.
- Files are scoped to the **workspace**: any key in it can read them, and only a key in it can.
- Not ZDR-eligible: a file stays stored until deleted (or until `expires_in_seconds`, 3,600 minimum).
- Page limit still applies: 600 pages a request on 1M-context models, 100 otherwise.

In this repository (checked 2026-12-02):

- **The installed `anthropic` has no `client.files`.** It is 0.79.0, which has only `client.beta.files` (the beta
  header era). Current releases are 2.x (2.16.0). `mmqc-harness` does not declare `anthropic` at all; the root
  project declares `anthropic>=0.5.0`, used by `soda_mmqc/lib/api.py`. Uploading needs a 2.x pin, and that bump
  also moves `lib/api.py` onto 2.x. Do not build on `client.beta.files`: its shape changed in 2.x to match the GA
  namespace.
- **The session's credential is `ANTHROPIC_API_KEY`.** `session_options` points `CLAUDE_CONFIG_DIR` at an isolated
  `agent_home`, so a Claude Code login is invisible to the CLI (log 2026-11-30). An uploader reading the same
  variable uploads into the workspace the session reads from. A CLI routed elsewhere (`CLAUDE_CODE_USE_BEDROCK`,
  `CLAUDE_CODE_USE_VERTEX`, an OAuth token) would not find the file; the harness must refuse that case before
  uploading, not run without the document.
- **One PDF is sent by many sessions.** `soda_mmqc.agentic.runner.run_check_live` runs one session per
  (SkillSet × replicate × example), at concurrency 38, each worker thread with its own `asyncio.run(run_session(…))`.
  Uploading per session would upload the same PDF once per arm and replicate, 38 at a time. The upload belongs to
  the run: a map from the PDF's sha256 to its `file_id`, filled once, shared by the workers, deleted at the end.
- `render.image_fingerprints` already records each document's sha256 in the audit (`audit.inputs`); nothing in the
  harness keys on what was sent, so a `file_id` can be added to the record without changing any cache or skip rule.

## Design

1. **A document store, owned by whoever owns the run.** New `mmqc_harness.files.DocumentStore`: `file_id_for(data,
   name) -> str` uploads on first sight of a sha256 and returns the cached `file_id` after; thread-safe, with a lock
   per hash so two workers that meet the same PDF at once upload it once. A context manager: on exit it deletes
   every file it uploaded (in a `finally`), logging and continuing past a delete that fails. Uploads carry
   `expires_in_seconds` (default a few hours, enough for the longest run; settable) as the backstop for a crashed
   run. It takes its upload/delete client as an argument, so tests pass a fake and no test touches the network.
2. **`run_session(…, documents=store)`.** When given, a `claude-sdk` session's document parts are sent through the
   store. When not given, `run_session` opens a store for the one session and closes it after, so a caller that
   runs one session (dagskill) needs no change. The runner passes one store for the whole run.
3. **Parts carry the `file_id`; rendering stays offline.** `run_session` rewrites each document part to
   `{"kind": "document", "file_id": …, "media_type": PDF}` before handing the parts to the client;
   `render_anthropic` renders a part with a `file_id` as a `file` source and every other part as now.
   `render_openai` refuses a `file_id` part. No network call inside rendering.
4. **One switch, `pdf_transport`.** `"file"` (default for `claude-sdk` once phase 0 passes) or `"inline"`, which keeps
   today's behaviour, ceiling included, for reproducing earlier runs and for the tests that exercise inline. An
   OpenAI session is unaffected and always inline.
5. **The ceiling counts only what is inline.** With `file` transport, documents leave the byte total;
   images (still inline, unmeasured) stay in it under `MAX_DOCUMENT_BYTES`. With `inline`, the check is today's.
6. **Credential guard.** Before the first upload: refuse if `ANTHROPIC_API_KEY` is unset, or if the session's
   environment selects Bedrock or Vertex, with a message naming `pdf_transport="inline"` as the way out.
7. **Audit.** Each document's entry in `audit.inputs` gains `transport` (`file` or `inline`) and, for `file`, the
   `file_id`. Its sha256 and bytes stay as they are. The `file_id` is a record of what was sent, never a key.

## Implementation plan

**Phase 0 — check it works (the gate; nothing else starts until it passes).** Add a `file` arm to
`probe_pdf_drop.py`: upload the padded PDF with a 2.x `anthropic` in a scratch environment, send the `file_id`
block through `query()` and through the CLI fed by hand, delete in a `finally`. Sizes 1, 19.5 and 40 MB, Haiku 5.5,
same proxy. Pass means, at every size:

- the code word is read;
- the proxy shows a `document` block with `source_type: "file"` and a small request (KB, not MB);
- at 1 MB, `input_tokens` equals the inline arm's: the model is shown the same thing either way.

Also record: whether the CLI rejects or rewrites the block (unknown source type, its own 20 MB check applied to
something else); what happens when the `file_id` was deleted before the call, or the page limit is exceeded —
it must be an error, not another silent drop. Cost: cents. If the CLI strips or rejects `file` sources, stop here,
record it, keep the 18 MB ceiling and the shrinking route, and file the CLI issue with both findings.

**Phase 1 — dependency.** Pin `anthropic` 2.x (the release checked in phase 0) in `mmqc-harness`'s `claude` extra
and raise the root project's floor to match. Run the root test suite, `lib/api.py`'s tests in particular, before
going on; fix what 2.x breaks there in its own commit.

**Phase 2 — `mmqc_harness/files.py`.** `DocumentStore` as in Design 1. Unit tests with a fake client: one upload
per hash across threads, cached `file_id` returned, every upload deleted on exit (also when the body raises), a
failed delete logged and the rest still deleted, `expires_in_seconds` passed through.

**Phase 3 — parts and rendering (`render.py`).** `file_id` document parts; `render_anthropic` emits the `file`
source; `render_openai` raises on one; `image_fingerprints` unchanged (it reads the original parts, before the
rewrite). Tests on the rendered shape.

**Phase 4 — `session.py`.** `run_session(documents=None, pdf_transport=…)`; the per-session store when none is
given; the rewrite of document parts; the credential guard; the ceiling on inline bytes only; `transport` and
`file_id` in the audit. Update the four `MAX_DOCUMENT_BYTES` tests in `tests/test_harness.py` (they become the
`inline` transport's tests) and add: a large document under `file` transport is not refused; the fake client
receives `file` sources; the store is closed after a session that raises; the guard refuses Bedrock/Vertex and a
missing key.

**Phase 5 — runner (`soda_mmqc/agentic/runner.py`).** In `run_check_live`, for `claude-sdk`, open one
`DocumentStore` around the unit loop (sequential and pool paths alike) and pass it to every `run_session`; it
closes when the run ends, including after `RunAborted`. A test that a run of several units on one PDF uploads it
once and deletes it once.

**Phase 6 — docs.** `docs/guide.md` § Documents and the list of refusals (the ceiling now applies to inline
content; `pdf_transport`; workspace and data notes); `CHANGELOG.md`; the harness README if it mentions the
ceiling; this note's status; `thinking/log.md`.

**Phase 7 — the CLI issue.** File against anthropics/claude-code with the table above, the proxy records and the
CLI versions. Independent of the rest; can go any time after phase 0.

**Phase 8 — live check.** One `run_check_live` on a real PDF over 19 MB, Haiku 5.5, two replicates at concurrency 2:
the PDF uploaded once, both sessions read it (an answer that cites its content), request size per turn from the
audit's turn usage or a proxy, and `client.files.list()` empty afterwards. Record cost and findings here and in the
log.

## Open

- **Data policy.** Files API storage is not ZDR-eligible: unpublished manuscripts would sit in the workspace until
  deleted or expired. Inline requests may be covered by ZDR if EMBO has it. Needs a decision before phase 4 makes
  `file` the default; until then `inline` could stay the default and `file` be opt-in.
- **Default transport.** `file` for `claude-sdk` after phase 0 (proposed), or opt-in. Depends on the data policy.
- **Keep the inline path at all?** Proposed: yes, for reproducing earlier runs and as the way out of the guard.
- **Page limit.** Check it in the harness (needs a PDF library the harness does not depend on yet) or leave it to
  the API's error. Phase 0 says whether that error is loud.
- **OpenAI.** OpenAI has its own file upload; out of scope.
- **dagskill.** Once this lands, does it still need `shrink.py` for size, or only for page count and cost?
