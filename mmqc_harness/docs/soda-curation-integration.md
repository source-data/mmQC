# Integrating mmqc-harness into soda-curation

*For soda-curation's developers. State of soda-curation as of tag `3.8.2`, whose line numbers are used here, and of mmqc-harness 0.3.0 (December 2026), with its three providers.*

## What changes, in one paragraph

Today soda-curation runs figure QC as eleven independent model calls per figure, one per check. Each call uses a prompt and schema fetched from Langfuse (`checklists/fig-checklist/<check>`, label `production`), and the calls run one after another. With the harness, each figure gets **one agent session** that runs the whole checklist. The checklist, eleven checks plus a shared panel-classification skill, comes from Langfuse under a new namespace (`skills/fig-checklist/…`), and is the exact version mmQC benchmarked. The session returns one validated answer with a row per panel, which maps directly onto your `figures.<fig>.panels[].qc_checks[]`. Document-level QC stays on the current runner for now.

| | today (3.8.2) | with the harness |
|---|---|---|
| model calls per figure | 11, sequential | 1 session (about 25 turns) |
| instructions | 11 prompts, `checklists/fig-checklist/*` | 13 skills, `skills/fig-checklist/*`, one release |
| figure sent | JPEG encoded twice (bug, below) | JPEG encoded once, as benchmarked |
| answer | 11 lists of panels | one list of panels, each check's fields under its name |
| what was benchmarked | not this path | this path, byte for byte |

## 1. Install

```bash
pip install "mmqc-harness[langfuse,openai-sdk]"   # mmqc-utils, the OpenAI Agents SDK
```

- **Dependency versions.** `mmqc-harness` needs `mmqc-utils>=0.3.5`; soda-curation locks 0.3.3, so update the lock. Pin `mmqc-harness` itself to a release (0.3.0, tag `mmqc-harness-v0.3.0`, at the time of writing), and move to a new one when mmQC says it is benchmarked: each release pins its agent SDKs exactly, and a new SDK can change answers. 0.3.0 adds a grounding web search and keeps 0.2.1's SDK pins; a `fig-checklist` session sends what it sent under 0.2.1, so 0.2.1's benchmark stands for it.
- **The provider.** This brief uses `openai-sdk` (the OpenAI Agents SDK). The same checklist runs on `google-sdk` (Gemini through Google's ADK: the `google-sdk` extra, `GEMINI_API_KEY`) or `claude-sdk` (the `claude` extra, `ANTHROPIC_API_KEY`) by changing `provider=` in the two calls of section 4; the checklist's `model-defaults.yaml` names a model for each. Every call names its provider: there is no default.
- **Docker** (`Dockerfile.cpu`, `python:3.12-slim-bookworm`):
  - **No bundled CLI.** The `openai-sdk` provider calls the API directly; run the example in section 4 with a real key. Only `provider="claude-sdk"` (the `claude` extra) needs the Claude Code CLI the Agent SDK bundles.
  - **ImageMagick** is already installed, with the EPS/PDF policy relaxed. On Debian, Wand finds it without `MAGICK_HOME`.
  - **A writable runtime directory, off any bind mount:** the system temp directory is fine. Each session creates and deletes one there.
- **Environment:**
  - `OPENAI_API_KEY` for the sessions;
  - the existing `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL` (or `LANGFUSE_HOST`), for pulling skills from the mmQC project.
- **No network beyond the model's API.** `fig-checklist` sessions reach nothing else. The harness can also give a session PubMed or a grounding web search, each through an MCP server of its own, granted by name (`web=("pubmed",)`, `web=("grounding",)`); no published checklist uses either. If one does:
  - PubMed needs the `pubmed-server` extra, `NCBI_API_KEY` and `NCBI_EMAIL`, and one server per batch (`mmqc_harness.mcp_servers.pubmed.pubmed_server`), shared by its sessions;
  - grounding needs the `grounding-server` extra and `ANTHROPIC_API_KEY` (its searches run on Anthropic's API, outside the EU), one server per batch (`mmqc_harness.mcp_servers.grounding.grounding_server`), and the manuscript's own title and DOI as excluded works, so a search does not hand the session the paper under review.

## 2. Get the checklist, and keep it current

```bash
mmqc-skills pull   fig-checklist --entry do-fig-checklist-pm --dest /app/data/skills
mmqc-skills verify /app/data/skills/fig-checklist
mmqc-skills status /app/data/skills/fig-checklist
```

- **`pull`** is atomic. It verifies before swapping a new release in, leaves the previous copy if anything fails, and does nothing when the copy is already current. It records the release in `release.json`.
- **`verify`** works offline: content hashes, and the checklist's structural rules.
- **`status`** exits 1 when mmQC has published a newer release.

How automatic to make it is your choice. Two reasonable set-ups:

- **Pinned per deploy:** `pull` in the image build or deploy step, `verify` at start-up, and refuse to start QC on failure. A new release reaches production with the next deploy.
- **Followed:** `status` in a scheduled job, `pull` when it exits 1. Releases reach production without a deploy, and still only after they verify.

The old prompts under `checklists/…` are untouched; the harness never reads them.

## 3. Build the input

Use the **source figure file**, the one from the manuscript package, not the base64 JPEG in `figure_data.json`:

```python
from mmqc_harness import ExampleContent, figure_parts

content = ExampleContent(
    source_root=empty_dir,                            # nothing needs staging
    parts=figure_parts(figure_path, figure.figure_caption),
    files={},
    label=f"{manuscript_id}/{figure.figure_label}",
)
```

`figure_parts` converts the figure exactly as mmQC's benchmark does: `mmqc_utils.convert_to_bounded_jpeg` at 300 dpi, longest side 2,048 px, JPEG quality 80, **encoded once**.

The current path encodes twice:
1. `convert_to_pil_image` (`object_detection.py:63`) decodes the bounded JPEG into PIL;
2. `get_figure_images_and_captions` (`match_caption_panel_base.py:225`) saves it again at quality 80.

The same happens to panel crops (around line 341). There is an issue drafted for this, worth fixing on the current path too.

**Expected panel labels.** The current QC prepends a "CRITICAL PANEL LABEL CONSTRAINT" with the labels from `zip_structure`, and drops any panel outside them. Do **not** add that to the harness's input. The checklist finds and classifies the panels itself (`classify-panels`), and every benchmark result was measured without the list. Adding it would run an input mmQC has not measured. If you want the constraint, ask mmQC to benchmark it first. Comparing the answer's labels with `zip_structure` afterwards, as a report, is fine.

## 4. Run it

The runnable example, `examples/run_figure_checklist.py`, is the whole path. In short:

```python
import asyncio
from mmqc_harness import effective_session_options, load_model_defaults, run_session, runtime_session, validate_skills

checklist = Path("/app/data/skills/fig-checklist")
skills, defaults = validate_skills(checklist), load_model_defaults(checklist)

with runtime_session(checklist, "do-fig-checklist-pm", content, parent=runtime_dir,
                     provider="openai-sdk") as layout:
    options = effective_session_options(layout, skills, defaults=defaults.session)
    options["model"] = defaults.model_for("openai-sdk")            # gpt-6.1-sol
    answer, trace, audit = asyncio.run(run_session(layout, options=options, provider="openai-sdk"))
```

- **Concurrency.** Run figures concurrently, since a session takes about three minutes on `openai-sdk` (24 turns on one figure, December 2026; about a minute on `claude-sdk`). A thread pool where each thread calls `asyncio.run(...)` is what mmQC uses. The QC pipeline is sequential today (`qc_pipeline.py:178-183`), so this is new.
- **Failures:**
  - `run_session` raises `AnswerFailure`, a `ValueError`, when a session ends without a valid answer; its `outcome` says which (`no_answer`, `invalid_answer`), and the audit records it. Record that figure's QC as failed; do not invent rows.
  - API errors (key, quota, network) propagate. Stop the batch on an authentication or credit error, since every other figure would fail the same way.
- **Partial dispatch.** In a few percent of sessions the agent answers some checks without invoking them. `trace.invoked` lists the checks actually run. Decide whether to retry such a figure once, or record which checks ran.
- **Cost:** OpenAI does not report cost, and the harness keeps no price table; `audit.usage["usage"]` and `["model_usage"]` carry the token counts to price (one `fig-checklist` figure on `openai-sdk`: about 393k input tokens, 367k of them cached, and 7k output). Only `claude-sdk` reports dollars (`audit.usage["total_cost_usd"]`, about $0.18 per figure with Sonnet 5.5).

## 5. Map the answer to `qc_results`

The answer, valid against the entry point's schema:

```json
{"outputs": [
  {"panel_label": "A",
   "panel_classes": ["micrograph"],
   "micrograph-scale-bar": {"micrograph": "yes", "scale_bar_on_image": "yes", "…": "…"},
   "error-bars-defined":   {"is_a_plot": "no", "decision": "not_applicable", "…": "…"},
   "…": "nine more checks"}
]}
```

Into the current structure (`qc_pipeline.py:246-337`):

```text
figures.<figure>.panels[i] = {
  "panel_label": row["panel_label"],
  "qc_checks": [ {"check_name": <check, as below>, "model_output": row[<check>]}
                 for each of the eleven checks ]
}
```

- **`check_name`:** soda-curation's names are the checks' names with hyphens turned to underscores (`error-bars-defined` → `error_bars_defined`). The eleven are identical.
- **`model_output`:** the check's object for that panel, with the same fields as each check's own schema, minus `panel_label`.
- **`panel_classes`:** the panel's content types (micrograph, plot, blot, …). It isn't a check; keep it on the panel if it is useful.
- **`qc_check_metadata`:** replace each prompt's permalink and version with the release:
  - `release.json`'s `release` and the skill versions and content hashes;
  - the image fingerprint from `audit.inputs` (SHA-256, dimensions);
  - `trace.invoked`;
  - `audit.usage`, which feeds your `cost` block.

## 6. Pass or fail is not soda-curation's call

Our understanding is that **deciding whether a check passes or fails is not
soda-curation's responsibility**, and should not be. It belongs to the
"handlers" of the frontend application, Data4Rev, which interpret each
check's answer for editors and authors. soda-curation's job is to run the
checks and hand over their answers unchanged: each check's object for each
panel, under `model_output`.

The current output has a `passed` field per check. At 3.8.2 it is set from
"the model returned a non-empty answer" (`base_analyzers.py:298-301`), not
from any verdict. If Data4Rev reads it as pass or fail, that is a mistake or
a miscommunication to clear up with the Data4Rev team, not something to fix
by computing a verdict in soda-curation. Until that is settled, keep
`passed` as it is today, or drop it if no consumer needs it.

What a handler needs to interpret an answer is published with each check
(section 2):

- the check's schema, which states every field and its values;
- its `eval-manifest`, which declares which values mean "does not apply"
  (`na_values`).

## 7. Roll-out

1. **Install, pull, verify.** Run the example on a few figures from real packages, as your container user. This is also the first check that sessions reach the OpenAI API from your image: mmQC has run the harness on macOS, not in your container.
2. **Side by side.** Add the harness behind a config flag and run both paths on the same manuscripts. Compare per check and per panel; the panel-major answer makes the comparison mechanical.
3. **Switch** panel QC to the harness. Keep document-level QC on the current runner until mmQC publishes a `doc-checklist` of skills, then switch it the same way.

Guideline reviews, such as the acceptance-guidelines step with its prose report, are a different kind of check and are not part of this.

## Appendix: found while reading soda-curation 3.8.2

Not caused by the harness. Noted here because they touch the same code:

- **`passed` is not a verdict.** Panel checks set it from "non-empty dict" (`base_analyzers.py:298-301`), figure and manuscript checks from `bool(result)` (`:419-422`, `:612-615`). If anything downstream reads it as pass or fail, see section 6.
- **A latent `TypeError`.** `FigureQCAnalyzer.analyze_figure` takes 3 arguments, but `qc_pipeline.py:195-197` passes 4. It is caught as status `error`, and is latent only because no figure-level test is configured.
- **Document tests can be skipped.** They run inside the figure loop, on the first figure (`qc_pipeline.py:217`), so a manuscript with no figures runs none.
- **The analyzer factory never finds a module.** `AnalyzerFactory` imports `soda_curation.qc_tests.<name>`, which does not exist, so every test falls back to the generic analyzer (`analyzer_factory.py:27-43`).
- **Images are encoded twice** (section 3).
