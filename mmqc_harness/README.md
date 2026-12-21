# mmqc-harness

Run a structured quality-control checklist on one example — a figure and its caption, a manuscript — in a sealed agent session on Claude, OpenAI or Gemini, exactly as [mmQC](https://github.com/source-data/mmQC) benchmarks it.

![mmQC publishes a production checklist to Langfuse; an application pulls a verified local copy with mmqc-skills; per figure, the figure is converted once, a throwaway runtime holds the closure of skills and a sealed agent session on claude-sdk, openai-sdk or google-sdk with only its skill tool, and run_session returns the validated answer, the skill trace and an audit with tokens, cost and image fingerprints; the runtime is then deleted](docs/harness-overview.svg)

**Documentation:** this README is the quick start. The [guide](docs/guide.md) explains concepts, the life of a session, containment, results, publishing, and the API. [Integrating into soda-curation](docs/soda-curation-integration.md) is the brief for the production application. [Moving dagskill](docs/dagskill-upgrade.md) lists what changed for a caller of 0.1.0, and of 0.2 (section 0, for 0.3.0). [`examples/run_figure_checklist.py`](examples/run_figure_checklist.py) runs the whole path on one figure, with `--mock` for a run without a model.

A checklist is a set of **skills**: Markdown instructions that call each other by name. One of them, the **entry point**, owns a JSON schema, and the session's answer is constrained to it. mmQC writes the skills, benchmarks them against curated gold, and publishes the production version to Langfuse. An application installs this package, pulls the published checklist, and runs it on its own examples. Because both sides use the same harness, the same figure conversion and the same skill files, a benchmark score describes what production does.

## Installation

```bash
pip install mmqc-harness
```

This brings [`mmqc-utils`](../mmqc_utils) (the figure and document conversions). Every session names its provider; there is no default. Each provider is a host with its own extra, its SDK pinned exactly, because a silently updated agent runtime would make results incomparable:

| `provider=` | runs the session on | install | key |
|---|---|---|---|
| `"claude-sdk"` | the Claude Agent SDK (Claude Code), which ran mmQC's recorded experiments | `mmqc-harness[claude]` | `ANTHROPIC_API_KEY` |
| `"openai-sdk"` | the OpenAI Agents SDK, with our `Skill` tool | `mmqc-harness[openai-sdk]` | `OPENAI_API_KEY` |
| `"google-sdk"` | Google's ADK, with skills through ADK's own `SkillToolset` | `mmqc-harness[google-sdk]` | `GEMINI_API_KEY` |

`openai-sdk` replaced our own loop on the OpenAI Responses API, `provider="openai"`, which tag `mmqc-harness-v0.1.0` keeps. Our PubMed server is the `pubmed-server` extra, our grounding search the `grounding-server` extra (it needs `ANTHROPIC_API_KEY` whatever the session's provider).

You also need:

- **the provider's key** in the environment (table above);
- **ImageMagick**, for converting figures. On macOS with Homebrew set `MAGICK_HOME=/opt/homebrew/opt/imagemagick`; on Debian or Ubuntu install `libmagickwand-dev`;
- **the `langfuse` package and credentials,** to pull checklists from Langfuse: `pip install "mmqc-harness[langfuse]"`, plus `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL`.

## Getting a checklist: `mmqc-skills`

mmQC publishes each production checklist to Langfuse, one prompt per skill (`skills/<checklist>/<skill>`, label `production`). Keep a local copy and run from it:

```bash
mmqc-skills pull   fig-checklist --entry do-fig-checklist-pm --dest skills/
mmqc-skills verify skills/fig-checklist
mmqc-skills status skills/fig-checklist
```

- **`pull`** brings `skills/fig-checklist` to the published release, or does nothing if it is already there. It fetches into a temporary directory and checks it first:
  - each `SKILL.md` against its content hash;
  - a single release;
  - the production rules: one entry point, every skill reached, one call graph.

  Only then does it swap the copy into place, so a refused update leaves the previous copy untouched. It writes `release.json` beside the skills, recording the release, the label, when it was fetched, and each skill's version and hash.
- **`verify`** checks a local copy offline against `release.json`. Use it at start-up or in a health check.
- **`status`** compares the local release with the published one.

| exit code | meaning |
|---|---|
| `0` | fine (for `status`: up to date) |
| `1` | a check failed (for `status`: an update is available) |
| `2` | a usage or configuration error |

`SKILL.md` files are written back byte-identical. The contract files (`schema.json`, `eval-manifest.json`, `model-defaults.yaml`) are equal in content, rewritten from the prompt's config. The same operations are available in Python: `mmqc_harness.publication.pull_checklist`, `verify_local_checklist` and `published_release`.

## Running a checklist on a figure

```python
import asyncio
from pathlib import Path

from mmqc_harness import (
    ExampleContent,
    effective_session_options,
    figure_parts,
    load_model_defaults,
    run_session,
    runtime_session,
    validate_skills,
)

checklist = Path("skills/fig-checklist")
skills = validate_skills(checklist)
defaults = load_model_defaults(checklist)

content = ExampleContent(
    source_root=Path("figure-3"),      # a directory, staged into the runtime; may be empty
    parts=figure_parts("figure-3/figure.tif", caption),
    files={},                          # supporting files by role, under source_root (none needed)
    label="figure-3",
)

with runtime_session(checklist, "do-fig-checklist-pm", content, parent=Path("/var/tmp/mmqc"),
                     provider="openai-sdk") as layout:
    options = effective_session_options(layout, skills, defaults=defaults.session)
    options["model"] = defaults.model_for("openai-sdk")
    answer, trace, audit = asyncio.run(run_session(layout, options=options, provider="openai-sdk"))
```

**The content.**
- `figure_parts(source, caption)` gives the caption, then the figure as the model receives it. The figure is converted **once** with `mmqc_utils.convert_to_bounded_jpeg`: rasterized at 300 dpi, longest side 2,048 px, JPEG quality 80. Those bytes are sent unchanged.
- Build figures with it, so the model sees what mmQC benchmarked. Do not decode and re-encode its output: every lossy pass adds artefacts, and fine text such as axis labels, scale bars and panel letters goes first.
- An image part either names a file under `source_root`, `{"kind": "image", "path": ...}`, or carries its bytes, `{"kind": "image", "media_type": ..., "data": ...}`.

**The runtime.**
- `runtime_session` assembles a sealed runtime, yields it, and removes it afterwards, even on failure. The runtime holds the entry point, every skill its pinned prose reaches (one version each), and the example's content.
- It is created under `parent`, the system temp directory by default. Keep that off synced folders, and outside any repository that holds skills: the Claude Agent SDK discovers skills from parent directories.

**The answer.** `run_session` returns:
- `answer`, already validated against the entry point's schema;
- `trace.invoked`, the skills the session called, in order;
- `audit`, which records the session's tool calls, its token usage and, on `claude-sdk`, its cost (`audit.usage`), and a **fingerprint of every image and document sent** (`audit.inputs`: kind, media type, size, SHA-256, and dimensions for an image).

`run_session` raises `ValueError` when the session ends without an answer, or with one that is not JSON or does not satisfy the schema. The audit is also written to `tool_audit.json` in the runtime; copy it out before the runtime is removed if you keep it.

**One session per figure.** On `fig-checklist` a session takes about a minute on `claude-sdk` with Sonnet 5.5, and about three on `openai-sdk` with GPT-6.1 Sol or `google-sdk` with Gemini 3.8 Flash (one figure each, December 2026). Run figures concurrently: sessions share nothing.

## What a session can do

One thing: load a skill. It has the provider's skill tool and nothing else: `Skill` on `claude-sdk` and `openai-sdk`, ADK's `load_skill` and `load_skill_resource` on `google-sdk`. No shell, file, network or subagent tools; every tool call is audited and can be refused before it runs. On `claude-sdk` the profile also sets `permission_mode` `dontAsk`, reads only the project's settings, and keeps the CLI's transcript inside the runtime; the other two hosts run in your process and keep no transcript.

The content arrives in the request, and the answer is the structured output. `session_options(layout)` returns the exact profile, and the permission profile is not configurable. The [guide](docs/guide.md#4-containment-what-a-session-can-do) lists each host's tools and how it refuses a call.

**Its standing instructions** are the runtime's `CLAUDE.md`. By default it is the harness's template, written for mmQC's checks; pass `provider=` to `runtime_session` so it names that provider's skill tools (`Skill`, or `load_skill` and `load_skill_resource` on `google-sdk`). A session whose only network grants are our servers gets the template's variant for them (`pubmed`, `grounding`, or both), which names their tools and loads their built-in skills first. An application whose sessions do something else passes its own file: `runtime_session(..., orientation=Path("review.md"))`, or the same argument to `assemble_runtime`.
- The file is copied verbatim. A missing file, a directory or a symbolic link is refused.
- Its source (a path, `"default"`, or `"default:<file>"` for another template) and SHA-256 are on the layout (`layout.orientation_source`, `layout.orientation_sha256`), in `tool_audit.json` under `orientation`, and in `session_cache_key`.
- It changes what the session is told, not what it may do: the permission profile is the same.

**Its opening instruction** comes before the content in the request. By default it is mmQC's: "Apply the `<entry>` check to the example below, and answer with the structured output you were given a schema for." Pass `instruction="..."` to `runtime_session` or `assemble_runtime` to word the task your own way. It is sent verbatim, and an empty one is refused. Name the entry point in it if the session should start there, because nothing else in the request does. Its source (`"default"` or `"caller"`) and SHA-256 are recorded like the orientation's: on the layout, under `instruction` in `tool_audit.json`, and in the cache key.

**Network access** is off unless the caller grants it, by name, with one switch: `web=("pubmed",)` grants our own PubMed server and `web=("grounding",)` our grounding search, `ask_web`, each on every provider; `web=("WebSearch", "WebFetch", "pubmed-anthropic")` gives a `claude-sdk` session Claude Code's web tools and Anthropic's PubMed MCP server (what `web=True` gave until 0.3.0, which removed it); no names (the default) means no network at all. `grounding=GroundingSettings(...)` sets what the grounding search excludes, blocks and counts. Nothing else in the profile changes. The grant needs your own orientation, since the default one says the skill tool is the only tool, except our servers, which have defaults of their own (`pubmed`, `grounding`, or both); it is refused on a provider that cannot carry it; the granted names are recorded under `web` in `tool_audit.json` and in the cache key. See the [guide](docs/guide.md#4-containment-what-a-session-can-do) for what `WebFetch` returns and what leaves the process.

Checklist defaults (`model-defaults.yaml`) may set the model and session knobs such as `max_turns`, nothing else.

## PubMed as an MCP server

`mmqc-pubmed-server` (`pip install "mmqc-harness[pubmed-server]"`) serves PubMed from NCBI's E-utilities. It has seven tools, named as on Anthropic's PubMed server where the function is the same; `lookup_mesh` is ours. It differs from Anthropic's server in four ways:
- **Date limit per session.** The server enforces it on the date records entered PubMed, in every tool.
- **Records.** Every call is recorded for its session.
- **Cache.** NCBI's responses can be cached.
- **One server per run.** It serves every session of a run within NCBI's rate limit.

A session gets it with `web=("pubmed",)` or a skill's `needs: [pubmed]`, on `claude-sdk`, `openai-sdk` and `google-sdk`, with its date limit (`assemble_runtime(..., date_limit="2019/08/22")`) and its built-in skill, `builtin-pubmed-search`. A run opens one server for all its sessions:

```python
from mmqc_harness.mcp_servers.pubmed import pubmed_server

with pubmed_server(cache_dir=Path("cache/pubmed")) as pubmed:
    prediction, trace, audit = asyncio.run(run_session(layout, provider="openai-sdk", pubmed=pubmed))
```

See the [guide](docs/guide.md#4-containment-what-a-session-can-do) and its [module reference](docs/guide.md#module-mmqc_harnessmcp_serverspubmed).

## Grounding search as an MCP server

`mmqc-grounding-server` (`pip install "mmqc-harness[grounding-server]"`) checks facts on the web. It has one tool, `ask_web(question)`: a search model (Sonnet 5.5 at effort medium by default) searches with Anthropic's web search and answers sentence by sentence, each sentence with the pages and quoted text it rests on, or marked `cited: false`. Like our PubMed server it records every call for its session, caches answers and serves every session of a run; in addition:
- **Excluded works.** The caller names the works a session must not read (title and DOI); an answer resting on one is withheld or flagged.
- **Controls.** Blocked domains and a cap on questions per session (10 by default); a budget per run.
- **No date limit.** No web search holds one.
- **Egress.** Questions go to Anthropic's API and its web search, which may run outside the EU.

A session gets it with `web=("grounding",)`, on `claude-sdk`, `openai-sdk` and `google-sdk`, with its settings (`assemble_runtime(..., grounding=GroundingSettings(...))`) and its built-in skill, `builtin-grounding-search`; a skill's `needs: [grounding]` does not grant it. A run opens one server for all its sessions:

```python
from mmqc_harness import GroundingSettings
from mmqc_harness.mcp_servers.grounding import grounding_server

settings = GroundingSettings(excluded_works=[{"title": "...", "doi": "10.1101/..."}], on_excluded="withhold")
with grounding_server(cache_dir=Path("cache/grounding"), run_budget_usd=5.0) as grounding:
    prediction, trace, audit = asyncio.run(run_session(layout, provider="openai-sdk", servers={"grounding": grounding}))
```

with `layout` assembled with `web=("grounding",)` and `grounding=settings`. See the [guide](docs/guide.md#4-containment-what-a-session-can-do) and the [server's README](src/mmqc_harness/mcp_servers/grounding/README.md).

## The production rules

A checklist published to production obeys three rules, which `mmqc_harness.publication.production_entry_point` checks:
- **one entry point**, a skill no other calls, owning `schema.json`;
- **every pinned skill reached** from it;
- **one topology:** versions of a skill may differ in prose, never in which skills they call.

`mmqc-skills pull` refuses a checklist that breaks them.

## Publishing (mmQC's side)

`mmqc_harness.publication.skill_payloads(checklist_dir)` builds one Langfuse prompt per pinned skill. The text is the whole `SKILL.md`. The config holds:
- the contracts;
- the model defaults, on the entry point;
- `skill`: checklist, name, version, role, content hash, and `release`, the digest of the whole set.

mmQC's publisher (`.github/scripts/publish_langfuse_skills.py`) skips a release Langfuse already carries, and verifies each publish by loading it back.

## Logging

The harness logs under `mmqc_harness` and configures no handlers; attach your own.

## Development

```bash
cd mmqc_harness
MAGICK_HOME=/opt/homebrew/opt/imagemagick uv run --group test pytest
```

The tests build their own small checklist and never call a model: sessions run against a client that replays messages. `tests/test_boundary.py` holds the package to two rules:
- it imports nothing from mmQC;
- importing it writes no file, reads no `.env`, and loads neither mmQC nor the SDK.
