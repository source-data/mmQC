# exp-12 — six models, two providers — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prepare and run exp-12: six models (GPT-6.1 Sol, GPT-6.1 Terra, GPT-6 Luna on `openai`; Claude Opus/Sonnet/Haiku 5.5 on `claude-sdk`) on the production `fig-checklist` (panel-major, `gold-v7`). The analysis classifies all fifteen pairs and applies the preregistered best-model rule.

**Architecture:** The harness changes go on `agentic-openai`, because they serve production as well as exp-12: there is no provider default anywhere (P0b), and the audit records provider, requested model and wall time (P2). The `exp-12-providers` branch is then cut from that tip. It holds everything specific to exp-12:
- a pure, unit-tested decision-rule module (`analysis.py`);
- a usage/cost normaliser with a dated price table (`usage.py`, `prices.json`);
- the run script (`run.py`), which guards the branch, the commit and the tree;
- the notebook;
- the runs.

Operational tasks (parity, smoke, run) are gated on the author.

**Tech Stack:** Python 3 via `uv run`, pytest, pandas/numpy, `mmqc_harness` (OpenAI Responses API + Claude Agent SDK 0.2.165), `soda_mmqc` agentic runner and reporting, Jupyter.

**Spec:** [`thinking/experiments/exp-12-providers.md`](../experiments/exp-12-providers.md). Read it before starting. It is preregistered, and every number below (models, gold tag, margin, replicates, concurrency, turn limit) is copied from it.

## Global Constraints

- Shell is `zsh`; run Python only through `uv run` (e.g. `uv run pytest …`, `uv run python …`).
- Set `export MAGICK_HOME=/opt/homebrew/opt/imagemagick` in every shell that runs tests or the experiment. Without it, three harness tests and every image conversion fail with "MagickWand shared library not found".
- Checklist `fig-checklist`, entry `do-fig-checklist-pm`, eleven checks in production's order, assembly `closure`. Never `fig-checklist-exp07`.
- Gold: `GOLD_TAG = "gold-v7"`.
- Models are named exactly, with no aliases. The provider is set per model:
  - `gpt-6.1-sol`, `gpt-6.1-terra` and `gpt-6-luna` → `openai`;
  - `claude-opus-5-5`, `claude-sonnet-5-5` and `claude-haiku-5-5` → `claude-sdk`.
- **Reasoning (revised 2026-12-08, Task 10b): every model at `low`, `medium` and `high`, each requested explicitly — 18 arms `<model>@<effort>`.** The preregistered rule reads the six `@medium` arms. *Superseded:* reasoning stays at each model's default: OpenAI `reasoning_effort` is unset; Claude uses adaptive thinking, not displayed, with no `effort`. The level is recorded per session (harness `e37939279`, cherry-picked `1c4a41025`; P6 in the note) and reported per run and model. `CLAUDE_CODE_EFFORT_LEVEL` must be unset: `run.py` refuses otherwise.
- Replicates: **3**, extended to **5** for the six `@medium` arms (`--extend --effort medium`) or all 18 (`--extend`), and only on the author's go-ahead. Five is the ceiling.
- Concurrency **50**. Models run one after another, never side by side.
- Turn limit comes from `fig-checklist/model-defaults.yaml` (`max_turns: 40`). Its `models:` entries are not used, because `run.py` names every model.
- Margin of equivalence **±0.02**. Intervals are 95% percentile bootstrap over the 37 figures, with replicates averaged per figure first.
- There is **no provider default** anywhere: a missing provider is a `TypeError` or an argparse error, and an unknown one is a `ValueError`, both before any request.
- All six arms run from one checkout of branch `exp-12-providers`. `run.py` refuses another branch, uncommitted changes to tracked files, and harness or checklist code that changed since the first recorded run.
- Commits made by an agent end with `Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>`.
- Spend gates: the parity run (Task 8), the smoke run (Task 9), the main run (Task 11) and `--extend` each cost money. Each one **stops for the author** before it starts and after it ends.

## Review Focus

1. **A tie at the top that the rule does not name.** Two cases are not covered by the spec's three outcomes:
   - **A single-model top set whose model is not "best".** The model is beaten by nobody, but it is undecided against a model that is itself beaten by a third. The spec's extension rule stops the run here ("the top set is a single model").
   - **An empty top set.** Every model is beaten on E1 or E2 by some other model, e.g. A > B > C > A.

   Default taken in this plan: a single-model top set is reported as `top set, equivalent` (vacuously) with a printed note; an empty top set is reported as `top set, undecided` with no extension under the literal rule, and is printed as a warning. **The author confirms both before Task 11 reads results.** Tests pin both cases (Task 5).
   *Revised 2026-12-08 (author asked for a recommendation, before any main-run data):* both are `top set, undecided` with the extension proposed; a lone top model equivalent to every rival it does not beat stays `top set, equivalent`. Recorded as a deviation in the note's § The best model.
2. **Input tokens are counted differently per provider.** Claude's `input_tokens` excludes cache reads and writes. OpenAI's `input_tokens` already includes `cached_tokens`. Summing the three fields for OpenAI would double-count cached input in both the token table and the cost. Pinned in Task 6.
3. **Snapshot names from OpenAI.** The answering model comes back as e.g. `gpt-6.1-sol-2026-11-20`, not the pin. A pin-equality check would flag every OpenAI session as a fallback, and an exact-key price lookup would fail. Matching is "equal to the pin, or the pin followed by `-`". It must never be a bare prefix, which would let `gpt-6` match `gpt-6.1-sol`. Pinned in Task 6.
4. **A missing arm or figure must fail loudly, never drop silently.** If a model has not run, or every replicate of a figure failed for one model, the pairwise interval must not quietly use fewer models or figures. `best_model` raises on a missing interval (Task 5), and the notebook asserts 37 paired figures per E1/E2 interval and stops for the author otherwise (Task 10).
5. **Resuming a run must not be blocked by its own output, but code changes must be.** New prediction files are untracked, and the note and notebook get committed between the run and `--extend`, so a "HEAD must equal the first HEAD" or "no untracked files" guard would block legitimate resumes. A change to harness, runner or checklist code between invocations must be refused. Pinned in Task 7.

---

## File Structure

| File | Branch | Responsibility |
|---|---|---|
| `mmqc_harness/src/mmqc_harness/session.py` (modify) | `agentic-openai` | `check_provider`; `provider` required on `session_client` and `run_session`; audit `request` block |
| `mmqc_harness/src/mmqc_harness/__init__.py` (modify) | `agentic-openai` | drop `DEFAULT_PROVIDER`, export `check_provider` |
| `mmqc_harness/src/mmqc_harness/openai_session.py` (modify) | `agentic-openai` | `duration_ms` in the final usage message |
| `mmqc_harness/examples/run_figure_checklist.py` (modify) | `agentic-openai` | `--provider` required |
| `mmqc_harness/tests/test_harness.py` (modify) | `agentic-openai` | new tests; existing calls name their provider |
| `mmqc_harness/README.md`, `mmqc_harness/CHANGELOG.md` (modify) | `agentic-openai` | docs for "no default provider" and the audit's `request` |
| `soda_mmqc/agentic/runner.py` (modify) | `agentic-openai` | `run_check_live(provider=…)` required and validated first |
| `soda_mmqc/core/gold_drafts.py` (modify) | `agentic-openai` | `init_expected_outputs(provider=…)` required |
| `soda_mmqc/cli.py` (modify) | `agentic-openai` | `--provider` `required=True` on `run` and `init` |
| `tests/test_run_aborted.py`, `tests/test_agentic_cli.py`, `tests/test_gold_drafts.py` (modify) | `agentic-openai` | new tests; existing calls name their provider |
| `README.md`, `.env.example` (modify) | `agentic-openai` | remove "the default" wording |
| `experiments/exp-12-providers/analysis.py` (create) | `exp-12-providers` | pure decision rule: classify, intervals, best model, top set, outcome, extension |
| `experiments/exp-12-providers/usage.py` (create) | `exp-12-providers` | one session's usage normalised across providers; OpenAI cost from the price table; foreign-model check |
| `experiments/exp-12-providers/prices.json` (create) | `exp-12-providers` | OpenAI list prices, with the date read |
| `experiments/exp-12-providers/run.py` (create) | `exp-12-providers` | the runner: guards, manifest, preflight, smoke, parity, run, extend |
| `tests/test_exp12_analysis.py`, `tests/test_exp12_usage.py`, `tests/test_exp12_run.py` (create) | `exp-12-providers` | unit tests for the three modules |
| `notebooks/experiments/exp-12-providers.ipynb` (create) | `exp-12-providers` | readings, image and provider checks, pairs, rule, extension, exp-11 check |
| `notebooks/experiments/README.md` (modify) | `exp-12-providers` | list the notebook |
| `thinking/experiments/exp-12-providers.md` (modify) | `exp-12-providers` | Preparation "done" column, Runs table, branch section |

---

### Task 1: The harness has no default provider, and the audit records what was requested

**Branch:** `agentic-openai` (current HEAD `c840b4350`).

**Files:**
- Modify: `mmqc_harness/src/mmqc_harness/session.py:232-256` (provider constants, `session_client`), `:464-524` (`run_session`), `:592-705` (`ToolAuditLog`)
- Modify: `mmqc_harness/src/mmqc_harness/__init__.py:43-55`
- Modify: `mmqc_harness/examples/run_figure_checklist.py:56-58, 87-88`
- Modify: `mmqc_harness/README.md:17-21`, `mmqc_harness/CHANGELOG.md` (`[Unreleased]`)
- Test: `mmqc_harness/tests/test_harness.py`

**Interfaces:**
- Produces:
  - `mmqc_harness.session.check_provider(provider: str) -> str`: returns `provider`, or raises `ValueError("provider must be one of ('openai', 'claude-sdk'), got 'zeta'")`.
  - `session_client(provider: str)`: no default.
  - `run_session(layout, *, provider: str, client=None, …)`: `provider` is required, keyword-only, and validated before anything is sent.
  - `tool_audit.json` gains a top-level `"request": {"provider": str, "model": str | None}`.
  - `mmqc_harness.DEFAULT_PROVIDER` no longer exists, and `mmqc_harness.check_provider` is exported.

- [x] **Step 1: Write the failing tests.** Append the tests below to `mmqc_harness/tests/test_harness.py`, and add `session_client` to the `from mmqc_harness import (...)` block at the top.

```python
def test_there_is_no_default_provider():
    import mmqc_harness

    assert not hasattr(mmqc_harness, "DEFAULT_PROVIDER")
    with pytest.raises(TypeError):
        session_client()


def test_a_session_without_a_provider_does_not_start(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    sent = []

    async def client(parts, options):
        sent.append(parts)
        yield {"result": json.dumps({"verdict": "pass"})}

    with pytest.raises(TypeError, match="provider"):
        asyncio.run(run_session(layout, client=client))
    assert sent == []


def test_an_unknown_provider_is_refused_before_any_request(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    sent = []

    async def client(parts, options):
        sent.append(parts)
        yield {"result": json.dumps({"verdict": "pass"})}

    with pytest.raises(ValueError, match="provider must be one of"):
        asyncio.run(run_session(layout, client=client, provider="zeta"))
    assert sent == []


def test_the_audit_records_the_provider_and_the_model_requested(
    checklist, content, tmp_path, scripted_openai
):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    scripted_openai(_turn(1, content=json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gpt-test"}
    _, _, audit = asyncio.run(run_session(layout, options=options, provider="openai"))

    on_disk = json.loads(audit.path.read_text(encoding="utf-8"))
    assert on_disk["request"] == {"provider": "openai", "model": "gpt-test"}
    assert list(on_disk["usage"]["model_usage"]) == ["gpt-test-2026"], \
        "the requested model and the answering model are both on record"
```

- [x] **Step 2: Run the tests and check that they fail.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run pytest mmqc_harness/tests/test_harness.py -k "default_provider or without_a_provider or unknown_provider or provider_and_the_model" -q`

Expected: 4 FAIL:
- `DEFAULT_PROVIDER` still exists;
- no `TypeError`, because the default applies;
- no `ValueError` before the client runs;
- no `request` key.

- [x] **Step 3: Implement the provider changes in `session.py`.** Replace the block from `#: The OpenAI API` through the end of `session_client` with:

```python
#: The OpenAI API (:mod:`mmqc_harness.openai_session`). Needs
#: ``OPENAI_API_KEY``.
PROVIDER_OPENAI = "openai"
#: The Claude Agent SDK. Needs ``ANTHROPIC_API_KEY`` and the optional
#: ``claude`` extra (``pip install "mmqc-harness[claude]"``).
PROVIDER_CLAUDE_SDK = "claude-sdk"
#: There is deliberately no default: the default once changed silently
#: (Claude, then OpenAI), and a caller that named none ran on the other
#: runtime with a schema-valid answer and nothing to show for it.
PROVIDERS = (PROVIDER_OPENAI, PROVIDER_CLAUDE_SDK)


def check_provider(provider: str) -> str:
    """``provider`` if it is one of :data:`PROVIDERS`.

    Raises:
        ValueError: Otherwise -- before anything is sent.
    """
    if provider not in PROVIDERS:
        raise ValueError(f"provider must be one of {PROVIDERS}, got {provider!r}")
    return provider


def session_client(provider: str):
    """The ``client`` that runs a session on ``provider``.

    Raises:
        ValueError: If the provider is not one of :data:`PROVIDERS`.
    """
    check_provider(provider)
    if provider == PROVIDER_OPENAI:
        from mmqc_harness.openai_session import openai_client

        return openai_client
    return _claude_sdk_client
```

Remove `"DEFAULT_PROVIDER",` from `__all__` (line ~70) and add `"check_provider",`.

In `run_session`, change the signature to:

```python
async def run_session(
    layout: RuntimeLayout,
    *,
    provider: str,
    client=None,
    trace_path: Optional[Path] = None,
    versions: Optional[Mapping[str, str]] = None,
    audit_log: Optional[ToolAuditLog] = None,
    approver: Optional[Any] = None,
    options: Optional[Mapping[str, Any]] = None,
) -> Tuple[Dict[str, Any], SkillTraceRecorder, ToolAuditLog]:
```

In the docstring, replace "``provider`` picks the runtime (:data:`PROVIDERS`; OpenAI by default) and" with "``provider`` picks the runtime (:data:`PROVIDERS`; there is no default) and", then add: "It is recorded in the audit's ``request`` with the requested model, even when ``client`` overrides the runtime."

Make the body's first lines check the provider and resolve `options` before anything is recorded. Replace everything from `intermediates = …` through `run = client or session_client(provider)` / `options = dict(...)` with:

```python
    check_provider(provider)
    intermediates = layout.artifacts_root / INTERMEDIATES_DIRNAME
    recorder = SkillTraceRecorder(
        trace_path or intermediates / SKILL_TRACE_FILENAME, versions or {}
    )
    audit = audit_log or ToolAuditLog(intermediates / TOOL_AUDIT_FILENAME)
    options = dict(options if options is not None else session_options(layout))
    audit.note_request({"provider": provider, "model": options.get("model")})
    # Before anything is sent, so a session that fails still records what
    # the model was shown.
    audit.note_inputs(image_fingerprints(layout.input_parts, layout.root))
    audit.note_orientation(
        {"source": layout.orientation_source,
         "sha256": layout.orientation_sha256}
    )
    audit.note_instruction(
        {"source": layout.instruction_source,
         "sha256": layout.instruction_sha256}
    )
    run = client or session_client(provider)
```

Keep the `options["hooks"] = …` assignment that follows unchanged.

- [x] **Step 4: Implement the `request` block in `ToolAuditLog`.** In `ToolAuditLog.__init__`, add the following before `self.path.parent.mkdir(...)`:

```python
        #: What the caller asked for: the provider and the model. The model
        #: that answered is in ``usage["model_usage"]``; the two can differ.
        self.request: Dict[str, Any] = {}
```

In `_flush`, add `"request": self.request,` as the first key of the dict. Then add this method next to `note_instruction`:

```python
    def note_request(self, info: Mapping[str, Any]) -> None:
        self.request = dict(info)
        self._flush()
```

- [x] **Step 5: Update the package exports.** In `mmqc_harness/src/mmqc_harness/__init__.py`, remove `DEFAULT_PROVIDER` from the `from mmqc_harness.session import (...)` block and from `__all__`. Add `check_provider` to both, keeping `__all__` sorted as it is today.

- [x] **Step 6: Update the example script.** In `mmqc_harness/examples/run_figure_checklist.py`, remove `DEFAULT_PROVIDER,` from the import and replace the `--provider` argument with:

```python
    parser.add_argument("--provider", choices=PROVIDERS, required=True,
                        help="the agent runtime; there is no default")
```

- [x] **Step 7: Name the provider in the existing harness tests.**
  - In `mmqc_harness/tests/test_harness.py`, every `run_session(layout, client=client)` call (lines ~218, 275, 365, 375, 382, 606) becomes `run_session(layout, client=client, provider="claude-sdk")`. These fake clients speak the SDK's message shape.
  - Every `run_session(...)` in the OpenAI tests that has no `provider` (lines ~494, 507, 516, 517, 528) gains `provider="openai"`.
  - The mock-mode example test (line ~815) adds `"--provider", "openai",` to the argv list.

- [x] **Step 8: Run the whole harness suite.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run pytest mmqc_harness/tests -q -p no:cacheprovider`

Expected: all pass (66 existing + 4 new = 70).

- [x] **Step 9: Update the harness docs.**
  - `mmqc_harness/README.md` line 17: replace "sessions run on OpenAI's API by default" with "every session names its provider (`run_session(..., provider="openai")` or `provider="claude-sdk"`); there is no default". Line 21: replace "for the sessions (`ANTHROPIC_API_KEY` instead with `provider="claude-sdk"`)" with "for `provider="openai"` (`ANTHROPIC_API_KEY` for `provider="claude-sdk"`)".
  - `mmqc_harness/CHANGELOG.md` `[Unreleased]`: under `### Added`, change the bullet "`session_client(provider)`, `PROVIDERS`, `DEFAULT_PROVIDER`, and `provider=` on `run_session`." to "`session_client(provider)`, `PROVIDERS`, `check_provider`, and `provider=` on `run_session`.", and add "The audit (`tool_audit.json`) records `request`: the provider and the model asked for.". Under `### Changed`, replace the bullet that begins "**The default provider is `openai`.**" with "**There is no default provider.** `provider` is required on `session_client` and `run_session`; an unknown one is a `ValueError` before anything is sent. The Claude Agent SDK is the optional extra `claude` (`pip install "mmqc-harness[claude]"`), still pinned exactly; `openai>=1.68.0` is a dependency. The SDK client is `session._claude_sdk_client` (was `_default_client`)."

- [x] **Step 10: Commit.**

```bash
git add mmqc_harness/src/mmqc_harness/session.py mmqc_harness/src/mmqc_harness/__init__.py \
  mmqc_harness/examples/run_figure_checklist.py mmqc_harness/tests/test_harness.py \
  mmqc_harness/README.md mmqc_harness/CHANGELOG.md
git commit -m "mmqc-harness: no default provider; the audit records provider and requested model"
```
**Done 2026-12-04, `e433be4`.** Harness suite 70/70. Deviations:
- `mmqc_harness/docs/guide.md` and `docs/soda-curation-integration.md` also said "the default `openai`", and the README and integration code samples called `run_session` without a provider. Updated them as well.
- `git add` of files under `mmqc_harness/src/` needs `-f` (`.gitignore`'s `src/` rule), even for tracked files.
- `soda_mmqc`'s runner calls `run_session` without `provider=`, so the main suite fails until Task 2.

---

### Task 2: `soda_mmqc` has no default provider

**Branch:** `agentic-openai`.

**Files:**
- Modify: `soda_mmqc/agentic/runner.py:347-434` (`run_check_live`), `:496-507` (the `run_session` call)
- Modify: `soda_mmqc/core/gold_drafts.py:100-128`
- Modify: `soda_mmqc/cli.py:135-144, 258-263`
- Modify: `README.md:200-201`, `.env.example:7-8`
- Test: `tests/test_run_aborted.py`, `tests/test_agentic_cli.py`, `tests/test_gold_drafts.py`

**Interfaces:**
- Consumes: `mmqc_harness.check_provider(provider) -> str` and `run_session(..., provider=…)` from Task 1.
- Produces:
  - `run_check_live(checklist, check, *, provider: str, …)`: required, and validated before any runtime is assembled.
  - `init_expected_outputs(checklist, checks=None, *, provider: str, …)`: required.
  - `mmqc run` and `mmqc init` exit 2 without `--provider`.

- [x] **Step 1: Write the failing tests.** Append the following to `tests/test_run_aborted.py`. It reuses that file's `_failing_with`, `_two_examples`, `CHECKLIST` and `CHECK`.

```python
def test_a_run_without_a_provider_does_not_start(tmp_path: Path, monkeypatch):
    calls = _failing_with(monkeypatch, "never reached")
    with pytest.raises(TypeError, match="provider"):
        run_check_live(CHECKLIST, CHECK, output=tmp_path, examples=_two_examples())
    assert calls == []


def test_an_unknown_provider_is_refused_before_any_runtime(tmp_path: Path, monkeypatch):
    calls = _failing_with(monkeypatch, "never reached")
    with pytest.raises(ValueError, match="provider must be one of"):
        run_check_live(CHECKLIST, CHECK, output=tmp_path, examples=_two_examples(),
                       provider="zeta")
    assert calls == []
    assert not any(tmp_path.iterdir()), "nothing is written for a run that cannot start"
```

Append the following to `tests/test_agentic_cli.py` at module level:

```python
@pytest.mark.parametrize("argv", [
    ["run", "fig-checklist", "--check", "do-fig-checklist-pm", "--mock"],
    ["init", "fig-checklist", "--from-run", "somewhere"],
])
def test_the_agentic_commands_require_a_provider(argv, capsys):
    from soda_mmqc import cli

    with pytest.raises(SystemExit) as exit_:
        cli.main(argv)
    assert exit_.value.code == 2
    assert "--provider" in capsys.readouterr().err
```

Append the following to `tests/test_gold_drafts.py`, inside the class or module that holds the other `init_expected_outputs` tests, and reuse its `CHECKLIST`/`CHECK`:

```python
def test_drafting_requires_a_provider(tmp_path):
    with pytest.raises(TypeError, match="provider"):
        init_expected_outputs(CHECKLIST, [CHECK], from_run=tmp_path)
```

- [x] **Step 2: Run the tests and check that they fail.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run pytest tests/test_run_aborted.py tests/test_agentic_cli.py tests/test_gold_drafts.py -k "provider" -q`

Expected: the new tests FAIL, because the defaults (`"claude-sdk"`) still apply.

- [x] **Step 3: Implement the change in `runner.py`.** In `run_check_live`'s signature, replace `provider: str = "claude-sdk",` with `provider: str,`, which stays keyword-only after `*`. Make the first statement of the body, before the `replicates` check:

```python
    check_provider(provider)
```

Add `check_provider` to the existing `mmqc_harness` import in `runner.py`; if the runner imports `session_client` from `mmqc_harness.session`, import it from there. Then pass the provider to the session:

```python
                    prediction, recorder, audit = asyncio.run(
                        run_session(
                            layout,
                            provider=provider,
                            versions=versions,
                            approver=approver,
                            options=options,
                            client=client,
                        )
                    )
```

- [x] **Step 4: Implement the change in `gold_drafts.py`.** In `init_expected_outputs`, replace `provider: str = "claude-sdk",` with `provider: str,`. Update the docstring line to "provider: Agent runtime. Required, with no default; used only for a live run." Then add `check_provider(provider)` as the first statement, with `from mmqc_harness import check_provider` at the top.

- [x] **Step 5: Implement the change in `cli.py`.** Replace both `--provider` arguments with:

```python
    run.add_argument(
        "--provider",
        choices=PROVIDERS,
        required=True,
        help=(
            "Which agent runtime to drive; there is no default. "
            "claude-sdk needs ANTHROPIC_API_KEY, openai needs "
            "OPENAI_API_KEY. API_PROVIDER in .env does not affect this"
        ),
    )
```

and, for `init`:

```python
    init.add_argument(
        "--provider",
        choices=PROVIDERS,
        required=True,
        help="Agent runtime for a live run; there is no default",
    )
```

with `from mmqc_harness import PROVIDERS` at the top of `cli.py`.

- [x] **Step 6: Name the provider in the existing tests.**
  - Every `async def fake_session(layout, *, versions, approver, options, client):` becomes `async def fake_session(layout, *, provider, versions, approver, options, client):`. There are three in `tests/test_run_aborted.py` (lines ~38, 102, 160) and three in `tests/test_agentic_cli.py` (lines ~4022, 4395, 4575). Where a fake forwards to the real `run_session` (`tests/test_agentic_cli.py:4026`), forward `provider=provider` too.
  - Every `run_check_live(...)` call in those two files without a `provider=` gains `provider="claude-sdk"`. The exception is the two new "without a provider" tests.
  - Every `init_expected_outputs(...)` in `tests/test_gold_drafts.py` gains `provider="claude-sdk"`, except the new test.
  - Every `cli.main([... "run" ...])` / `cli.main([... "init" ...])` argv in `tests/test_agentic_cli.py` (lines ~4200, 4496, 4504, 4516, 4526, and any others the suite reports) gains `"--provider", "claude-sdk"`, except the new parametrized test.

To find the stragglers, run: `uv run pytest tests -q -x 2>&1 | grep -E "TypeError|required: --provider" | head`.

- [x] **Step 7: Run the full suite.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run pytest tests mmqc_harness/tests -q -p no:cacheprovider`

Expected: all pass. Integration tests stay deselected by `addopts`.

- [x] **Step 8: Check that nothing still relies on a default.**

Run: `grep -rn --include=*.py -E "DEFAULT_PROVIDER|provider: str = |default=\"claude-sdk\"|default=\"openai\"" soda_mmqc mmqc_harness experiments --exclude-dir=runs`

Expected: no output. `soda_mmqc/lib/api.py`'s `provider: str = None` / `""` belong to the single-prompt layer, which is not an agent runtime, and are left as they are. If this grep shows them, that is expected. Every `experiments/exp-*/run.py` already passes `provider=PROVIDER`, so none needs changing.

- [x] **Step 9: Update the docs.**
  - `README.md:200`: change `# for --provider claude-sdk, the default` to `# for --provider claude-sdk`, and add after line 201: "`mmqc run` and `mmqc init` require `--provider`; there is no default."
  - `.env.example:7-8`: change to `# Agent runtime keys: ANTHROPIC_API_KEY for --provider claude-sdk,` / `# OPENAI_API_KEY for --provider openai. --provider is required; there is no default.`
  - The untracked `notebooks/openai-pipeline-*.ipynb` belong to the author. Do not edit or commit them. Mention in the task report that any `run_session` call in them now needs `provider=`.

- [x] **Step 10: Commit.**

```bash
git add soda_mmqc/agentic/runner.py soda_mmqc/core/gold_drafts.py soda_mmqc/cli.py \
  tests/test_run_aborted.py tests/test_agentic_cli.py tests/test_gold_drafts.py README.md .env.example
git commit -m "soda_mmqc: provider required on run_check_live, init_expected_outputs and the CLI"
```

**Done 2026-12-04, `7518c28`.** Full suite: 1048 passed, 4 skipped. One test is deselected, see below. Deviations:
- `tests/test_agentic_cli.py` needed more than the six `fake_session`s: the `_run` helper (now defaults `provider="claude-sdk"`), a fourth fake (`fake_run_agent_session`), and the "audit starts as an empty file" expectation, which gains `"request": {}` from Task 1.
- README: the `mmqc run`/`mmqc init` usage examples gained `--provider claude-sdk`. The "require `--provider`" sentence went after the `.env` code block, not inside it.
- `tests/test_no_cross_property_aggregate.py::test_the_notebooks_do_not_reimplement_the_walker` fails only because of the author's untracked `notebooks/openai-pipeline-smoke-test.ipynb`. That notebook was left untouched. Any `run_session` call in the untracked `notebooks/openai-pipeline-*.ipynb` now needs `provider=`.

---

### Task 3: The OpenAI session records its wall time (P2)

**Branch:** `agentic-openai`.

`claude-sdk` reports `duration_ms`. The OpenAI loop does not, so "time per figure" would be missing for three arms. Reasoning tokens are already summed (`_Usage.add`) but are not tested; this task pins that as well. The answering model (`model_usage` keys, per-turn `model`) and the invoked skills (`skill_trace.json` via `SkillTraceRecorder`) are already recorded, as the existing test `test_an_openai_session_discovers_skills_and_answers_in_the_schema` shows.

**Files:**
- Modify: `mmqc_harness/src/mmqc_harness/openai_session.py:37-45` (imports), `:275-440` (`openai_client`)
- Modify: `mmqc_harness/CHANGELOG.md`
- Test: `mmqc_harness/tests/test_harness.py`

**Interfaces:**
- Produces: the OpenAI session's final usage message carries `duration_ms: int` (wall time of the loop, in ms), as `claude-sdk`'s does. `audit.usage["usage"]["reasoning_tokens"]` and `audit.usage["model_usage"][<answering model>]["reasoning_tokens"]` are populated from `output_tokens_details.reasoning_tokens`.

- [x] **Step 1: Write the failing test.** Append to `mmqc_harness/tests/test_harness.py`:

```python
def test_an_openai_session_records_reasoning_tokens_and_wall_time(
    checklist, content, tmp_path, scripted_openai
):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    turn = _turn(1, content=json.dumps({"verdict": "pass"}))
    turn["usage"]["output_tokens_details"] = {"reasoning_tokens": 7}
    scripted_openai(turn)
    options = {**session_options(layout), "model": "gpt-test"}
    _, _, audit = asyncio.run(run_session(layout, options=options, provider="openai"))

    assert audit.usage["usage"]["reasoning_tokens"] == 7
    assert audit.usage["model_usage"]["gpt-test-2026"]["reasoning_tokens"] == 7
    assert isinstance(audit.usage["duration_ms"], int) and audit.usage["duration_ms"] >= 0
```

- [x] **Step 2: Run the test and check that it fails.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run pytest mmqc_harness/tests/test_harness.py -k reasoning_tokens_and_wall_time -q`

Expected: FAIL with `KeyError: 'duration_ms'`.

- [x] **Step 3: Implement.** In `openai_session.py`, add `import time` to the imports. Immediately before `api = _make_api()`, add:

```python
    started = time.monotonic()
```

In the `final` dict, add after `"num_turns": turns,`:

```python
        "duration_ms": int((time.monotonic() - started) * 1000),
```

In `openai_client`'s docstring, add: "The final message reports ``duration_ms``, the loop's wall time, as the Agent SDK does."

- [x] **Step 4: Run the harness suite.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run pytest mmqc_harness/tests -q -p no:cacheprovider`

Expected: all pass.

- [x] **Step 5: Update the CHANGELOG and commit.** In `mmqc_harness/CHANGELOG.md` `[Unreleased]` `### Added`, add: "The OpenAI session reports `duration_ms` (the loop's wall time) in its usage, as the Agent SDK does."

```bash
git add mmqc_harness/src/mmqc_harness/openai_session.py mmqc_harness/tests/test_harness.py mmqc_harness/CHANGELOG.md
git commit -m "mmqc-harness: the OpenAI session records its wall time"
```

**Done 2026-12-04, `1d23c37`.** Harness suite: 71 passed. No deviations.

---

### Task 4: Cut the `exp-12-providers` branch and set up one environment for both providers

This is the proposal in the spec's "Proposed: a branch of its own". The spec names `ae1f0a117` as the cut point. This plan cuts from the tip of `agentic-openai` after Tasks 1–3 instead, so the branch carries:
- the revised preregistration `c840b4350`;
- P0b (Tasks 1–2);
- P2 (Task 3).

The preregistration still precedes every runs commit. Record this deviation in the note.

**Files:**
- Modify: `thinking/experiments/exp-12-providers.md` (§ "Proposed: a branch of its own", § Preparation)

- [x] **Step 1: Check that the tree is clean and the suite passes on `agentic-openai`.**

Run: `git status --short --untracked-files=no && export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run pytest tests mmqc_harness/tests -q -p no:cacheprovider 2>&1 | tail -1`

Expected: no modified tracked files; the final line reports only passes.

- [x] **Step 2: Cut the branch.**

```bash
git switch -c exp-12-providers
```

- [x] **Step 3: Check that one environment can run both providers.**

Run: `uv run python -c "import claude_agent_sdk, openai; from importlib.metadata import version as v; print(v('claude-agent-sdk'), v('openai'))"`

Expected: `0.2.165 <openai version>`. The root `pyproject.toml` already depends on `mmqc-harness[claude]`. If the import fails, run `uv sync` and retry.

Then run: `[ -n "$OPENAI_API_KEY" ] && [ -n "$ANTHROPIC_API_KEY" ] && echo both-keys || echo MISSING`

Expected: `both-keys`. If a key is set only in `.env`, export it in the shell; `run.py` reads the environment.

- [x] **Step 4: Update the note.** In `thinking/experiments/exp-12-providers.md`, retitle § "Proposed: a branch of its own (2026-11-26, not done)" to "A branch of its own (done 2026-12-04)". Replace its first paragraph with: "exp-12 runs from branch `exp-12-providers`, cut from `agentic-openai` at `<sha of Task 3's commit>` rather than `ae1f0a117`, so that it carries the revised preregistration (`c840b4350`), P0b and P2; the preregistration precedes every runs commit." In § Preparation, put `2026-12-04, <Task 1 sha>, <Task 2 sha>` in P0b's "done" cell and `2026-12-04, <Task 1 sha> (request), <Task 3 sha> (duration)` in P2's.

- [ ] **Step 5: Commit and push.**

```bash
git add thinking/experiments/exp-12-providers.md
git commit -m "exp-12: branch cut; P0b and P2 done"
git push -u origin exp-12-providers
git push origin agentic-openai
```

**Done 2026-12-04, `eee7347` (push pending).** Branch `exp-12-providers` cut at `e054dbe1b`: Task 3's `1d23c37` plus the plan's progress commit. Suite: 1049 passed, with the notebook test deselected as in Task 2. `claude-agent-sdk` 0.2.165, `openai` 3.11.0. Deviations and open items:
- The note's stale "Cut from `ae1f0a117`" bullet was updated as well.
- `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` are not set in the agent's shell (`MISSING`), and `.env` is content-excluded for the agent. The author exports both before Task 8.
- Step 5's push waits for the author's confirmation.

---

### Task 5: The decision rule as a tested module

**Branch:** `exp-12-providers`.

**Files:**
- Create: `experiments/exp-12-providers/analysis.py`
- Test: `tests/test_exp12_analysis.py`

**Interfaces:**
- Produces, in `analysis.py`:
  - `MARGIN = 0.02`
  - `DECIDING = ("E1 layer S", "E2 layer 1")` (the endpoint labels exp-11's notebook writes)
  - `SEED = 20261204`, `RESAMPLES = 10_000`
  - `OUTCOME_BEST`, `OUTCOME_EQUIVALENT`, `OUTCOME_UNDECIDED` (the spec's three outcome names)
  - `Interval = Tuple[float, float]`; `Intervals = Mapping[Tuple[str, str, str], Interval]` (keyed `(a, b, endpoint)`; holds the interval of `a − b`)
  - `bootstrap_interval(diff, rng, resamples=RESAMPLES) -> Interval`
  - `classify(low, high, margin=MARGIN) -> str` (`"better" | "equivalent" | "undecided" | "both"`)
  - `interval(intervals, m, n, endpoint) -> Interval` (flips a stored `n − m`; `KeyError` if absent)
  - `is_better(intervals, m, n, endpoint) -> bool`; `is_equivalent(intervals, m, n, endpoint, margin=MARGIN) -> bool`
  - `pairwise_intervals(per_figure: pd.DataFrame, models: Sequence[str], endpoints: Sequence[str], rng) -> Tuple[Dict, pd.DataFrame]` (`per_figure` columns: `condition, endpoint, example, rate`)
  - `best_model(models, intervals, deciding=DECIDING) -> Optional[str]`
  - `top_set(models, intervals, deciding=DECIDING) -> List[str]`
  - `outcome(models, intervals, deciding=DECIDING, margin=MARGIN) -> Dict[str, Any]` (keys: `outcome`, `hypothesis`, `best`, `top_set`, `undecided_pairs`, `note`)
  - `should_extend(models, intervals, deciding=DECIDING, margin=MARGIN) -> bool`

- [x] **Step 1: Write the failing tests.** Create `tests/test_exp12_analysis.py`:

```python
"""exp-12's decision rule, as preregistered (thinking/experiments/exp-12-providers.md § The comparison)."""

from __future__ import annotations

import importlib.util
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_PATH = Path(__file__).resolve().parents[1] / "experiments" / "exp-12-providers" / "analysis.py"
_spec = importlib.util.spec_from_file_location("exp12_analysis", _PATH)
analysis = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(analysis)

E1, E2 = analysis.DECIDING
UNDECIDED = (-0.05, 0.05)
EQUIVALENT = (-0.01, 0.01)
A_BETTER = (0.03, 0.08)          # a - b excludes 0, in a's favour


def intervals(models, default=UNDECIDED, **_):
    """Every pair undecided on both endpoints unless overridden."""
    return {(a, b, e): default for a, b in combinations(models, 2) for e in (E1, E2)}


@pytest.mark.parametrize("low, high, verdict", [
    (0.03, 0.08, "better"), (-0.08, -0.03, "better"),
    (-0.01, 0.015, "equivalent"), (0.005, 0.015, "both"),
    (-0.05, 0.05, "undecided"), (-0.01, 0.03, "undecided"),
])
def test_classify(low, high, verdict):
    assert analysis.classify(low, high) == verdict


def test_an_interval_stored_one_way_is_read_the_other():
    iv = {("a", "b", E1): (0.01, 0.04)}
    assert analysis.interval(iv, "b", "a", E1) == (-0.04, -0.01)
    assert analysis.is_better(iv, "a", "b", E1) and not analysis.is_better(iv, "b", "a", E1)


def test_a_model_better_than_each_other_on_one_endpoint_is_best():
    models = ["a", "b", "c"]
    iv = intervals(models, default=EQUIVALENT)
    iv[("a", "b", E1)] = A_BETTER
    iv[("a", "c", E2)] = A_BETTER
    result = analysis.outcome(models, iv)
    assert result["best"] == "a" and result["outcome"] == analysis.OUTCOME_BEST
    assert result["top_set"] == ["a"] and result["hypothesis"] == "supported"
    assert not analysis.should_extend(models, iv)


def test_better_on_one_endpoint_and_worse_on_the_other_is_not_best():
    models = ["a", "b"]
    iv = intervals(models)
    iv[("a", "b", E1)] = A_BETTER
    iv[("a", "b", E2)] = (-0.08, -0.03)
    assert analysis.best_model(models, iv) is None
    assert analysis.top_set(models, iv) == [], "each is beaten by the other on one endpoint"


def test_undecided_against_one_rival_is_not_best_and_extends():
    models = ["a", "b", "c"]
    iv = intervals(models)
    iv[("a", "c", E1)] = A_BETTER
    iv[("b", "c", E1)] = A_BETTER          # a, b undecided; both beat c
    result = analysis.outcome(models, iv)
    assert result["best"] is None and result["top_set"] == ["a", "b"]
    assert result["outcome"] == analysis.OUTCOME_UNDECIDED
    assert result["hypothesis"] == "inconclusive"
    assert analysis.should_extend(models, iv)


def test_a_top_set_equivalent_on_both_endpoints_stops_at_three():
    models = ["a", "b", "c"]
    iv = intervals(models)
    iv[("a", "b", E1)] = iv[("a", "b", E2)] = EQUIVALENT
    iv[("a", "c", E1)] = iv[("b", "c", E2)] = A_BETTER
    result = analysis.outcome(models, iv)
    assert result["top_set"] == ["a", "b"] and result["outcome"] == analysis.OUTCOME_EQUIVALENT
    assert result["hypothesis"] == "not supported"
    assert not analysis.should_extend(models, iv)


def test_a_single_model_top_set_that_is_not_best_stops_and_says_so():
    # a is undecided against b; b is beaten by c; c is beaten by a.
    models = ["a", "b", "c"]
    iv = intervals(models)
    iv[("c", "b", E1)] = A_BETTER
    iv[("a", "c", E1)] = A_BETTER
    result = analysis.outcome(models, iv)
    assert result["best"] is None and result["top_set"] == ["a"]
    assert result["outcome"] == analysis.OUTCOME_EQUIVALENT and result["note"]
    assert not analysis.should_extend(models, iv)


def test_a_cycle_leaves_no_top_set_and_is_undecided_without_extending():
    models = ["a", "b", "c"]
    iv = intervals(models)
    iv[("a", "b", E1)] = A_BETTER
    iv[("b", "c", E1)] = A_BETTER
    iv[("c", "a", E1)] = A_BETTER
    result = analysis.outcome(models, iv)
    assert result["top_set"] == [] and result["outcome"] == analysis.OUTCOME_UNDECIDED
    assert result["note"]
    assert not analysis.should_extend(models, iv)


def test_a_missing_arm_is_an_error_not_a_smaller_comparison():
    models = ["a", "b", "c"]
    iv = intervals(["a", "b"])
    with pytest.raises(KeyError, match="c"):
        analysis.outcome(models, iv)


def test_pairwise_intervals_pair_figures_and_name_the_better_model():
    rows = []
    for example in ("f1", "f2", "f3"):
        rows += [{"condition": "a", "endpoint": E1, "example": example, "rate": 0.9},
                 {"condition": "b", "endpoint": E1, "example": example, "rate": 0.8}]
    iv, table = analysis.pairwise_intervals(pd.DataFrame(rows), ["a", "b"], [E1],
                                            np.random.default_rng(0))
    low, high = iv[("a", "b", E1)]
    assert low == pytest.approx(0.1) and high == pytest.approx(0.1)
    assert table.loc[0, "verdict"] == "better: a" and table.loc[0, "n_figures"] == 3
```

- [x] **Step 2: Run the tests and check that they fail.**

Run: `uv run pytest tests/test_exp12_analysis.py -q`

Expected: collection error, because `analysis.py` does not exist.

- [x] **Step 3: Implement.** Create `experiments/exp-12-providers/analysis.py`:

```python
"""exp-12's decision rule: pairs classified, the best model, the top set.

Pure functions over bootstrap intervals, so that the rule preregistered in
thinking/experiments/exp-12-providers.md § The comparison is tested before
any number exists. The notebook computes per-figure endpoints; this module
pairs them, bootstraps them and reads the rule.

An interval is that of ``a - b`` over figures (replicates averaged first),
keyed ``(a, b, endpoint)``; either order may be stored.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

MARGIN = 0.02
#: E1 and E2 decide; E3 is reported. The labels exp-11's notebook writes.
DECIDING = ("E1 layer S", "E2 layer 1")
SEED = 20261204
RESAMPLES = 10_000

OUTCOME_BEST = "one best model"
OUTCOME_EQUIVALENT = "top set, equivalent"
OUTCOME_UNDECIDED = "top set, undecided"
_HYPOTHESIS = {OUTCOME_BEST: "supported", OUTCOME_EQUIVALENT: "not supported",
               OUTCOME_UNDECIDED: "inconclusive"}

Interval = Tuple[float, float]
Intervals = Mapping[Tuple[str, str, str], Interval]


def bootstrap_interval(diff: Sequence[float], rng: np.random.Generator,
                       resamples: int = RESAMPLES) -> Interval:
    values = np.asarray(diff, dtype=float)
    values = values[~np.isnan(values)]
    if values.size == 0:
        raise ValueError("no paired figures to bootstrap")
    means = rng.choice(values, size=(resamples, values.size), replace=True).mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return float(low), float(high)


def classify(low: float, high: float, margin: float = MARGIN) -> str:
    """exp-07's classes; "both" excludes 0 *and* lies within the margin."""
    differs = low > 0 or high < 0
    within = low >= -margin and high <= margin
    return {(True, True): "both", (True, False): "better",
            (False, True): "equivalent", (False, False): "undecided"}[(differs, within)]


def interval(intervals: Intervals, m: str, n: str, endpoint: str) -> Interval:
    if (m, n, endpoint) in intervals:
        return intervals[(m, n, endpoint)]
    if (n, m, endpoint) in intervals:
        low, high = intervals[(n, m, endpoint)]
        return -high, -low
    raise KeyError(f"no interval for {m} - {n} on {endpoint}")


def is_better(intervals: Intervals, m: str, n: str, endpoint: str) -> bool:
    return interval(intervals, m, n, endpoint)[0] > 0


def is_equivalent(intervals: Intervals, m: str, n: str, endpoint: str,
                  margin: float = MARGIN) -> bool:
    low, high = interval(intervals, m, n, endpoint)
    return low >= -margin and high <= margin


def pairwise_intervals(per_figure: pd.DataFrame, models: Sequence[str],
                       endpoints: Sequence[str], rng: np.random.Generator,
                       resamples: int = RESAMPLES) -> Tuple[Dict, pd.DataFrame]:
    """Every pair's paired difference per endpoint, its interval and class."""
    found: Dict[Tuple[str, str, str], Interval] = {}
    rows: List[Dict[str, Any]] = []
    for endpoint in endpoints:
        sub = per_figure[per_figure["endpoint"] == endpoint].pivot_table(
            index="example", columns="condition", values="rate")
        for a, b in combinations(models, 2):
            if a not in sub or b not in sub:
                continue
            diff = (sub[a] - sub[b]).dropna().to_numpy()
            if not len(diff):
                continue
            low, high = bootstrap_interval(diff, rng, resamples)
            found[(a, b, endpoint)] = (low, high)
            verdict = classify(low, high)
            if verdict in ("better", "both"):
                verdict += f": {a if low > 0 else b}"
            rows.append({"a": a, "b": b, "pair": f"{a} - {b}", "endpoint": endpoint,
                         "difference": float(diff.mean()), "ci_low": low, "ci_high": high,
                         "n_figures": int(len(diff)), "verdict": verdict})
    return found, pd.DataFrame(rows)


def _beaten(models, intervals, m, deciding) -> bool:
    return any(is_better(intervals, n, m, e) for n in models if n != m for e in deciding)


def best_model(models: Sequence[str], intervals: Intervals,
               deciding: Sequence[str] = DECIDING) -> Optional[str]:
    """M is best if, against each other N, M - N is better on at least one
    deciding endpoint and N - M is better on none."""
    winners = [
        m for m in models
        if all(any(is_better(intervals, m, n, e) for e in deciding)
               and not any(is_better(intervals, n, m, e) for e in deciding)
               for n in models if n != m)
    ]
    assert len(winners) <= 1, f"the rule admits at most one best model, got {winners}"
    return winners[0] if winners else None


def top_set(models: Sequence[str], intervals: Intervals,
            deciding: Sequence[str] = DECIDING) -> List[str]:
    """The models no other model is better than on any deciding endpoint."""
    return [m for m in models if not _beaten(models, intervals, m, deciding)]


def outcome(models: Sequence[str], intervals: Intervals,
            deciding: Sequence[str] = DECIDING, margin: float = MARGIN) -> Dict[str, Any]:
    best = best_model(models, intervals, deciding)
    top = top_set(models, intervals, deciding)
    undecided = [(a, b, e) for a, b in combinations(top, 2) for e in deciding
                 if not is_equivalent(intervals, a, b, e, margin)]
    note = ""
    if best is not None:
        name = OUTCOME_BEST
    elif not top:
        name = OUTCOME_UNDECIDED
        note = ("empty top set: every model is beaten by another on E1 or E2 "
                "(a cycle); the spec does not name this case -- the author decides")
    elif not undecided:
        name = OUTCOME_EQUIVALENT
        if len(top) == 1:
            note = (f"single-model top set ({top[0]}) that is not best: equivalent "
                    "vacuously; the spec does not name this case -- the author decides")
    else:
        name = OUTCOME_UNDECIDED
    return {"outcome": name, "hypothesis": _HYPOTHESIS[name], "best": best,
            "top_set": top, "undecided_pairs": undecided, "note": note}


def should_extend(models: Sequence[str], intervals: Intervals,
                  deciding: Sequence[str] = DECIDING, margin: float = MARGIN) -> bool:
    """The spec's rule: no best model, and a top set of more than one model
    with at least one pair undecided on E1 or E2. The author decides."""
    result = outcome(models, intervals, deciding, margin)
    return result["best"] is None and len(result["top_set"]) > 1 and bool(result["undecided_pairs"])
```

- [x] **Step 4: Run the tests and check that they pass.**

Run: `uv run pytest tests/test_exp12_analysis.py -q`

Expected: all pass.

- [x] **Step 5: Commit.**

```bash
git add experiments/exp-12-providers/analysis.py tests/test_exp12_analysis.py
git commit -m "exp-12: the decision rule as a tested module"
```

**Done 2026-12-07, `687da0b57`.** As planned, no deviations: 15/15 tests (the brief's code verbatim); RED was the expected collection error. Rule checked against the spec's § The best model and § Extension.

---

### Task 6: Usage across providers, and OpenAI cost from a dated price table (P3, part 1)

**Branch:** `exp-12-providers`.

**Files:**
- Create: `experiments/exp-12-providers/usage.py`
- Create: `experiments/exp-12-providers/prices.json`
- Test: `tests/test_exp12_usage.py`

**Interfaces:**
- Consumes: `tool_audit.json` as written after Tasks 1–3 (`request`, `usage.usage`, `usage.model_usage`, `usage.total_cost_usd` for Claude, `usage.duration_ms`).
- Produces, in `usage.py`:
  - `PRICES = Path(__file__).with_name("prices.json")`
  - `CLAUDE_BACKGROUND = "claude-haiku-5-5"` (the Claude CLI's own background model)
  - `load_prices(path: Path = PRICES) -> Dict` (raises `ValueError` naming every null field, or a missing `read_on`)
  - `matches_pin(model: str, pin: str) -> bool` (equal to the pin, or `pin + "-" + snapshot`)
  - `price_key(model: str, prices: Mapping) -> Optional[str]`
  - `openai_cost_usd(model_usage: Mapping[str, Mapping[str, int]], prices: Mapping) -> float`
  - `foreign_models(pin: str, provider: str, answering: Sequence[str]) -> List[str]`
  - `session_usage(audit: Mapping, prices: Optional[Mapping] = None) -> Dict[str, Any]` (keys: `provider, requested_model, answering_models, cost, cost_source, input_tokens, cached_input_tokens, output_tokens, reasoning_tokens, turns, seconds`)

- [x] **Step 1: Write the failing tests.** Create `tests/test_exp12_usage.py`:

```python
"""exp-12: one session's usage, read the same way for both providers."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "experiments" / "exp-12-providers" / "usage.py"
_spec = importlib.util.spec_from_file_location("exp12_usage", _PATH)
usage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(usage)

PRICES = {"read_on": "2026-12-04", "unit": "USD per 1M tokens", "models": {
    "gpt-6.1-sol": {"input": 10.0, "cached_input": 1.0, "output": 40.0},
    "gpt-6-luna": {"input": 1.0, "cached_input": 0.1, "output": 4.0},
}}


def test_a_snapshot_matches_its_pin_and_a_sibling_does_not():
    assert usage.matches_pin("gpt-6.1-sol-2026-11-20", "gpt-6.1-sol")
    assert usage.matches_pin("gpt-6.1-sol", "gpt-6.1-sol")
    assert not usage.matches_pin("gpt-6.1-sol", "gpt-6")
    assert not usage.matches_pin("gpt-6.1-solar", "gpt-6.1-sol")


def test_openai_cost_counts_cached_input_once_and_reasoning_inside_output():
    model_usage = {"gpt-6.1-sol-2026-11-20": {
        "input_tokens": 1_000_000, "cache_read_input_tokens": 400_000,
        "output_tokens": 100_000, "reasoning_tokens": 60_000}}
    # 600k fresh x $10 + 400k cached x $1 + 100k output x $40
    assert usage.openai_cost_usd(model_usage, PRICES) == pytest.approx(6.0 + 0.4 + 4.0)


def test_a_model_with_no_price_is_an_error():
    with pytest.raises(ValueError, match="gpt-6.1-terra"):
        usage.openai_cost_usd({"gpt-6.1-terra-2026": {"input_tokens": 1}}, PRICES)


def test_an_unfilled_price_table_is_refused(tmp_path):
    path = tmp_path / "prices.json"
    path.write_text(json.dumps({"read_on": None, "models": {
        "gpt-6.1-sol": {"input": None, "cached_input": 1.0, "output": 40.0}}}))
    with pytest.raises(ValueError, match=r"read_on.*gpt-6.1-sol\.input"):
        usage.load_prices(path)


def test_input_tokens_are_totalled_by_each_provider_s_own_convention():
    claude = {"request": {"provider": "claude-sdk", "model": "claude-sonnet-5-5"},
              "usage": {"total_cost_usd": 0.5, "num_turns": 20, "duration_ms": 90_000,
                        "usage": {"input_tokens": 10, "cache_creation_input_tokens": 200,
                                  "cache_read_input_tokens": 3000, "output_tokens": 50},
                        "model_usage": {"claude-sonnet-5-5": {}, "claude-haiku-5-5": {}}}}
    openai = {"request": {"provider": "openai", "model": "gpt-6-luna"},
              "usage": {"num_turns": 18, "duration_ms": 60_000,
                        "usage": {"input_tokens": 3000, "cache_read_input_tokens": 2000,
                                  "cache_creation_input_tokens": 0, "output_tokens": 500,
                                  "reasoning_tokens": 300},
                        "model_usage": {"gpt-6-luna-2026": {"input_tokens": 3000,
                                        "cache_read_input_tokens": 2000, "output_tokens": 500}}}}
    c = usage.session_usage(claude)
    o = usage.session_usage(openai, PRICES)
    assert c["input_tokens"] == 3210 and c["cost"] == 0.5 and c["cost_source"] == "CLI estimate"
    assert c["reasoning_tokens"] is None, "Claude does not report thinking tokens apart"
    assert o["input_tokens"] == 3000, "OpenAI's input_tokens already include cached ones"
    assert o["cached_input_tokens"] == 2000 and o["reasoning_tokens"] == 300
    assert o["cost"] == pytest.approx((1000 * 1.0 + 2000 * 0.1 + 500 * 4.0) / 1e6)
    assert o["cost_source"] == "API usage x list price (2026-12-04)"
    assert (o["turns"], o["seconds"]) == (18, 60.0)


def test_foreign_models_ignore_snapshots_and_the_claude_background_model():
    assert usage.foreign_models("gpt-6-luna", "openai", ["gpt-6-luna-2026"]) == []
    assert usage.foreign_models("claude-opus-5-5", "claude-sdk",
                                ["claude-opus-5-5", "claude-haiku-5-5"]) == []
    assert usage.foreign_models("claude-opus-5-5", "claude-sdk",
                                ["claude-opus-5-5", "claude-sonnet-5-5"]) == ["claude-sonnet-5-5"]
    assert usage.foreign_models("gpt-6.1-sol", "openai", ["gpt-6.1-terra-2026"]) == ["gpt-6.1-terra-2026"]
```

- [x] **Step 2: Run the tests and check that they fail.**

Run: `uv run pytest tests/test_exp12_usage.py -q`

Expected: collection error, because `usage.py` does not exist.

- [x] **Step 3: Implement.** Create `experiments/exp-12-providers/usage.py`:

```python
"""exp-12: one session's usage, read the same way for both providers.

The two runtimes report differently:
- Claude's ``input_tokens`` exclude cache reads and writes, and its cost is
  the CLI's estimate (``total_cost_usd``).
- OpenAI's ``input_tokens`` include the cached ones, ``output_tokens``
  include the reasoning tokens, and no cost is reported. Cost is computed
  here from the usage at the list prices in ``prices.json``, read on the
  day of the run.

The two costs are different measurements and carry their source.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

PRICES = Path(__file__).with_name("prices.json")
#: The Claude CLI's own background model: in every Claude session's usage.
CLAUDE_BACKGROUND = "claude-haiku-5-5"
_FIELDS = ("input", "cached_input", "output")


def load_prices(path: Path = PRICES) -> Dict[str, Any]:
    prices = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = [] if prices.get("read_on") else ["read_on"]
    for model, entry in sorted((prices.get("models") or {}).items()):
        missing += [f"{model}.{f}" for f in _FIELDS if entry.get(f) is None]
    if missing:
        raise ValueError(f"{path}: fill these from the provider's price page first: "
                         + ", ".join(missing))
    return prices


def matches_pin(model: str, pin: str) -> bool:
    return model == pin or model.startswith(pin + "-")


def price_key(model: str, prices: Mapping[str, Any]) -> Optional[str]:
    keys = [k for k in prices["models"] if matches_pin(model, k)]
    return max(keys, key=len) if keys else None


def openai_cost_usd(model_usage: Mapping[str, Mapping[str, int]],
                    prices: Mapping[str, Any]) -> float:
    total = 0.0
    for model, counts in model_usage.items():
        key = price_key(model, prices)
        if key is None:
            raise ValueError(f"no price for {model!r} in the price table")
        price = prices["models"][key]
        cached = counts.get("cache_read_input_tokens", 0) or 0
        fresh = (counts.get("input_tokens", 0) or 0) - cached
        output = counts.get("output_tokens", 0) or 0
        total += (fresh * price["input"] + cached * price["cached_input"]
                  + output * price["output"]) / 1_000_000
    return total


def foreign_models(pin: str, provider: str, answering: Sequence[str]) -> List[str]:
    """Answering models other than the pin (a snapshot of the pin counts as
    the pin; the Claude CLI's background model is expected)."""
    expected = {CLAUDE_BACKGROUND} if provider == "claude-sdk" else set()
    return sorted(m for m in answering if not matches_pin(m, pin) and m not in expected)


def session_usage(audit: Mapping[str, Any],
                  prices: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    request = audit.get("request") or {}
    provider = request.get("provider")
    spent = audit.get("usage") or {}
    tokens = spent.get("usage") or {}
    per_model = spent.get("model_usage") or {}
    if provider == "openai":
        input_tokens = tokens.get("input_tokens") or 0
        cost = openai_cost_usd(per_model, prices) if per_model and prices else None
        source = f"API usage x list price ({prices['read_on']})" if prices else "no price table"
        reasoning = tokens.get("reasoning_tokens") or 0
    else:
        input_tokens = sum(tokens.get(k) or 0 for k in
                           ("input_tokens", "cache_creation_input_tokens",
                            "cache_read_input_tokens"))
        cost = spent.get("total_cost_usd")
        source = "CLI estimate"
        reasoning = None
    duration = spent.get("duration_ms")
    return {
        "provider": provider,
        "requested_model": request.get("model"),
        "answering_models": sorted(per_model),
        "cost": cost,
        "cost_source": source,
        "input_tokens": input_tokens,
        "cached_input_tokens": tokens.get("cache_read_input_tokens") or 0,
        "output_tokens": tokens.get("output_tokens") or 0,
        "reasoning_tokens": reasoning,
        "turns": spent.get("num_turns"),
        "seconds": duration / 1000 if duration is not None else None,
    }
```

Create `experiments/exp-12-providers/prices.json`. It is deliberately unfilled; Task 9 fills it on the day of the smoke test, and `load_prices` refuses it until then:

```json
{
  "read_on": null,
  "source": "https://openai.com/api/pricing/",
  "unit": "USD per 1M tokens",
  "note": "Standard tier list prices, read on the day of the run. Reasoning tokens are billed as output and are already inside output_tokens.",
  "models": {
    "gpt-6.1-sol":   {"input": null, "cached_input": null, "output": null},
    "gpt-6.1-terra": {"input": null, "cached_input": null, "output": null},
    "gpt-6-luna":    {"input": null, "cached_input": null, "output": null}
  }
}
```

- [x] **Step 4: Run the tests and check that they pass.**

Run: `uv run pytest tests/test_exp12_usage.py -q`

Expected: all pass.

- [x] **Step 5: Commit.**

```bash
git add experiments/exp-12-providers/usage.py experiments/exp-12-providers/prices.json tests/test_exp12_usage.py
git commit -m "exp-12: usage read the same way for both providers; OpenAI price table (unfilled)"
```

**Done 2026-12-07, `20339f7e2`.** 7/7 tests. One deviation: the CLI does report Claude's thinking tokens (`usage.output_tokens_details.thinking_tokens`, inside `output_tokens`; per model as `thinkingTokens`), so `session_usage` returns them as `reasoning_tokens` instead of `None`, keeping `None` when the field is absent; one test added (`test_claude_thinking_tokens_are_read_when_the_cli_reports_them`, RED→GREEN). Checked on real smoke audits (luna, Opus): fields parse, Opus's background `claude-haiku-5-5` is not flagged as foreign. `prices.json` stays unfilled until Task 9.

---

### Task 7: `run.py`, the runner and its guards (P1)

**Branch:** `exp-12-providers`.

**Files:**
- Create: `experiments/exp-12-providers/run.py`
- Test: `tests/test_exp12_run.py`

**Interfaces:**
- Consumes:
  - `run_check_live(..., provider=…)` (Task 2) and `RunAborted` from `soda_mmqc.agentic.runner`;
  - `usage.session_usage`, `usage.foreign_models`, `usage.load_prices` (Task 6);
  - `mmqc_harness.figure_image_part`;
  - `EXAMPLE_FACTORY.create(example, "figure").image_path` (the stored file).
- Produces, in `run.py`:
  - constants `CHECKLIST`, `ENTRY`, `CHECKS`, `CLASSIFY`, `MODELS: Dict[str, str]` (model → provider, in run order), `GOLD_TAG`, `ARM = "pinned"`, `REPLICATES = 3`, `EXTENDED = 5`, `CONCURRENCY = 50`, `BRANCH = "exp-12-providers"`, `RUNS`, `CODE_PATHS`, `EXP11_SONNET` (exp-11's converted-arm root);
  - `git_state(repo: Path = REPO) -> Dict[str, Any]` (`branch`, `head`, `dirty` — tracked changes only);
  - `tree_problem(state: Mapping, expected_branch: str = BRANCH) -> Optional[str]`;
  - `code_changed_since(first_head: str, repo: Path = REPO) -> List[str]`;
  - `record_invocation(root: Path, entry: Mapping) -> None` and `first_run_head(root: Path) -> Optional[str]`;
  - `expected_image_sha256(example: str) -> str`;
  - `preflight(models: Sequence[str]) -> List[str]` (problems; empty means go);
  - `run(root, *, models, replicates, limit, force, keep_runtime=False) -> List[str]`;
  - `report_smoke(root, models) -> int`; `report_parity(reference_leaf: Path, branch_leaf: Path) -> int`;
  - `main(argv) -> int`. Flags: `--smoke`, `--model`, `--limit`, `--force`, `--dry-run`, `--extend`, `--keep-runtime`, `--parity`, `--parity-report PATH`.

- [x] **Step 1: Write the failing tests.** Create `tests/test_exp12_run.py`:

```python
"""exp-12's run guards: one branch, no uncommitted code, no code change mid-run."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "experiments" / "exp-12-providers" / "run.py"
_spec = importlib.util.spec_from_file_location("exp12_run", _PATH)
run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "exp-12-providers")
    _git(tmp_path, "config", "user.email", "t@example.org")
    _git(tmp_path, "config", "user.name", "t")
    for rel in ("soda_mmqc/agentic/runner.py", "thinking/note.md"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("one\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "start")
    return tmp_path


def test_untracked_output_does_not_dirty_the_tree_but_a_tracked_edit_does(repo: Path):
    (repo / "experiments" / "runs").mkdir(parents=True)
    (repo / "experiments" / "runs" / "prediction.json").write_text("{}")
    state = run.git_state(repo)
    assert state["branch"] == "exp-12-providers" and not state["dirty"]
    assert run.tree_problem(state) is None

    (repo / "thinking" / "note.md").write_text("two\n")
    assert "uncommitted" in run.tree_problem(run.git_state(repo))


def test_another_branch_is_refused(repo: Path):
    _git(repo, "switch", "-q", "-c", "agentic-openai")
    assert "exp-12-providers" in run.tree_problem(run.git_state(repo))


def test_a_code_change_since_the_first_run_is_found_and_a_note_is_not(repo: Path):
    first = run.git_state(repo)["head"]
    (repo / "thinking" / "note.md").write_text("runs table\n")
    _git(repo, "commit", "-qam", "note")
    assert run.code_changed_since(first, repo) == []
    (repo / "soda_mmqc" / "agentic" / "runner.py").write_text("two\n")
    _git(repo, "commit", "-qam", "code")
    assert run.code_changed_since(first, repo) == ["soda_mmqc/agentic/runner.py"]


def test_the_manifest_keeps_every_invocation_and_the_first_run_head(tmp_path: Path):
    run.record_invocation(tmp_path, {"kind": "smoke", "head": "aaa"})
    run.record_invocation(tmp_path, {"kind": "run", "head": "bbb"})
    run.record_invocation(tmp_path, {"kind": "run", "head": "ccc"})
    entries = json.loads((tmp_path / "manifest.json").read_text())
    assert [e["head"] for e in entries] == ["aaa", "bbb", "ccc"]
    assert run.first_run_head(tmp_path) == "bbb"
    assert run.first_run_head(tmp_path / "nowhere") is None
```

- [x] **Step 2: Run the tests and check that they fail.**

Run: `uv run pytest tests/test_exp12_run.py -q`

Expected: collection error, because `run.py` does not exist.

- [x] **Step 3: Implement.** Create `experiments/exp-12-providers/run.py`:

```python
"""Run exp-12: six models, two providers, on the production checklist.

`fig-checklist`, panel-major (`do-fig-checklist-pm`), scored against
`gold-v7`, run by each model in turn with its own provider
(thinking/experiments/exp-12-providers.md):

    openai      gpt-6.1-sol, gpt-6.1-terra, gpt-6-luna
    claude-sdk  claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5

Output:

    experiments/runs/exp-12-providers/<model>/pinned/rep-NN/<example>/
    experiments/runs/exp-12-providers/manifest.json     every invocation

    uv run python experiments/exp-12-providers/run.py --dry-run
    uv run python experiments/exp-12-providers/run.py --parity
    uv run python experiments/exp-12-providers/run.py --parity-report experiments/runs/exp-12-providers/parity/agentic/pinned/rep-00
    uv run python experiments/exp-12-providers/run.py --smoke
    uv run python experiments/exp-12-providers/run.py
    uv run python experiments/exp-12-providers/run.py --extend   # only on the author's go-ahead

666 sessions: 6 models x 37 figures x 3 replicates, at concurrency 50,
one model after another; 1,110 with --extend. Runs only from branch
`exp-12-providers` with no uncommitted change to tracked files, and refuses
to continue a run if the harness, runner or checklist changed since its
first invocation. Re-running skips what has a prediction and keeps a
recorded failure; an account or connection error stops the run.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

REPO = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))

from soda_mmqc import logger                                      # noqa: E402
from soda_mmqc.agentic.runner import RunAborted, run_check_live   # noqa: E402
from soda_mmqc.config import resolve_check_dir                    # noqa: E402
from soda_mmqc.core.examples import EXAMPLE_FACTORY               # noqa: E402
from mmqc_harness import figure_image_part                        # noqa: E402
from mmqc_harness.runtime import ASSEMBLY_CLOSURE                 # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


usage = _load("exp12_usage", HERE / "usage.py")

CHECKLIST = "fig-checklist"
ENTRY = "do-fig-checklist-pm"
#: In D's order.
CHECKS = (
    "micrograph-scale-bar", "image-annotation-defined", "single-channel-for-overlay",
    "individual-data-points", "error-bars-defined", "plot-axis-units", "plot-gap-labeling",
    "stat-significance-level", "stat-test", "replication-reporting",
    "panel-image-matches-caption",
)
CLASSIFY = "classify-panels"
IDENTIFY = "identify-panels"

#: Run in this order, one after another; each names its provider.
MODELS: Dict[str, str] = {
    "gpt-6.1-sol": "openai",
    "gpt-6.1-terra": "openai",
    "gpt-6-luna": "openai",
    "claude-opus-5-5": "claude-sdk",
    "claude-sonnet-5-5": "claude-sdk",
    "claude-haiku-5-5": "claude-sdk",
}
PARITY_MODEL = "claude-sonnet-5-5"
GOLD_TAG = "gold-v7"
ASSEMBLY = ASSEMBLY_CLOSURE
ARM = "pinned"
REPLICATES, EXTENDED = 3, 5
CONCURRENCY = 50
SMOKE_FIGURES = 3

BRANCH = "exp-12-providers"
RUNS = REPO / "experiments" / "runs" / "exp-12-providers"
MANIFEST = "manifest.json"
#: exp-11's converted arm: the only like-for-like reference (Sonnet 5.5).
EXP11_SONNET = REPO / "experiments" / "runs" / "exp-11-input-parity" / "converted"
#: What must not change between the first run invocation and the last.
CODE_PATHS = (
    "mmqc_harness/src", "mmqc_harness/pyproject.toml", "mmqc_utils/src",
    "soda_mmqc/agentic", "soda_mmqc/core", "soda_mmqc/config.py",
    "soda_mmqc/data/checklist/fig-checklist", "pyproject.toml",
    "experiments/exp-12-providers/run.py",
)
KEYS = {"openai": "OPENAI_API_KEY", "claude-sdk": "ANTHROPIC_API_KEY"}


# --------------------------------------------------------------------------
# Guards: one branch, one commit's code.
# --------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def git_state(repo: Path = REPO) -> Dict[str, Any]:
    """Branch, HEAD, and whether a *tracked* file has uncommitted changes.

    Untracked files are ignored: the run's own predictions are untracked
    until committed, and must not stop a resume.
    """
    return {
        "branch": _git(repo, "rev-parse", "--abbrev-ref", "HEAD"),
        "head": _git(repo, "rev-parse", "HEAD"),
        "dirty": bool(_git(repo, "status", "--porcelain", "--untracked-files=no")),
    }


def tree_problem(state: Mapping[str, Any], expected_branch: str = BRANCH) -> Optional[str]:
    if state["branch"] != expected_branch:
        return f"on branch {state['branch']!r}; exp-12 runs only from {expected_branch!r}"
    if state["dirty"]:
        return "tracked files have uncommitted changes; commit or stash them first"
    return None


def code_changed_since(first_head: str, repo: Path = REPO) -> List[str]:
    out = _git(repo, "diff", "--name-only", first_head, "HEAD", "--", *CODE_PATHS)
    return [line for line in out.splitlines() if line]


def record_invocation(root: Path, entry: Mapping[str, Any]) -> None:
    path = Path(root) / MANIFEST
    entries = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    entries.append(dict(entry))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")


def first_run_head(root: Path) -> Optional[str]:
    path = Path(root) / MANIFEST
    if not path.is_file():
        return None
    runs = [e for e in json.loads(path.read_text(encoding="utf-8")) if e.get("kind") == "run"]
    return runs[0]["head"] if runs else None


def _invocation(kind: str, state: Mapping[str, Any], models: Sequence[str],
                replicates: int, argv: Sequence[str]) -> Dict[str, Any]:
    def version(package: str) -> Optional[str]:
        try:
            return metadata.version(package)
        except metadata.PackageNotFoundError:
            return None

    return {
        "kind": kind, "started": datetime.now(timezone.utc).isoformat(),
        "branch": state["branch"], "head": state["head"], "argv": list(argv),
        "replicates": replicates, "concurrency": CONCURRENCY,
        "models": {m: MODELS[m] for m in models}, "gold": GOLD_TAG,
        "packages": {p: version(p) for p in ("mmqc-harness", "claude-agent-sdk", "openai")},
    }


# --------------------------------------------------------------------------
# Preflight: both clients start, both keys are set, the image converts.
# --------------------------------------------------------------------------

def benchmark_examples() -> List[str]:
    return json.loads((resolve_check_dir(CHECKLIST, ENTRY) / "benchmark.json")
                      .read_text(encoding="utf-8"))["examples"]


def expected_image_sha256(example: str) -> str:
    """What every arm must have sent: the stored figure through figure_image_part."""
    stored = EXAMPLE_FACTORY.create(example, "figure").image_path
    return hashlib.sha256(figure_image_part(stored)["data"]).hexdigest()


def preflight(models: Sequence[str]) -> List[str]:
    problems: List[str] = []
    providers = {MODELS[m] for m in models}
    for provider in sorted(providers):
        if not os.environ.get(KEYS[provider]):
            problems.append(f"{KEYS[provider]} is not set ({provider})")
    if "claude-sdk" in providers:
        try:
            import claude_agent_sdk  # noqa: F401
        except ImportError as exc:
            problems.append(f"the claude-sdk client cannot start: {exc}")
    if "openai" in providers:
        try:
            import openai  # noqa: F401
        except ImportError as exc:
            problems.append(f"the openai client cannot start: {exc}")
        try:
            usage.load_prices()
        except ValueError as exc:
            problems.append(str(exc))
    try:
        expected_image_sha256(benchmark_examples()[0])
    except ImportError as exc:
        problems.append(f"the figure cannot be converted: {str(exc).splitlines()[0]} "
                        "(export MAGICK_HOME=/opt/homebrew/opt/imagemagick)")
    return problems


# --------------------------------------------------------------------------
# The run.
# --------------------------------------------------------------------------

def run(root: Path, *, models: Sequence[str], replicates: int, limit: Optional[int],
        force: bool, keep_runtime: bool = False) -> List[str]:
    failures: List[str] = []
    for model in models:
        provider = MODELS[model]
        logger.info("--- %s (%s), %d replicate(s) ---", model, provider, replicates)
        _, report = run_check_live(
            CHECKLIST, ENTRY, output=root / model, model=model, provider=provider,
            limit=limit, replicates=replicates, force=force, assembly=ASSEMBLY,
            concurrency=CONCURRENCY, keep_runtime=keep_runtime,
            # A failure is kept as one (exp-07, decided with the author).
            retry_failed=False,
        )
        failures += [f"{model} rep-{e['replicate']:02d} {e['example']}: {e.get('error', '')}"
                     for e in report if e["status"] == "failed"]
        logger.info("  %-18s %d ran, %d skipped, %d failed", model,
                    sum(e["status"] == "ok" for e in report),
                    sum(e["status"] == "skipped" for e in report),
                    sum(e["status"] == "failed" for e in report))
    return failures


# --------------------------------------------------------------------------
# Reports: read the traces and the audits, nothing else.
# --------------------------------------------------------------------------

def _session(example_dir: Path, prices: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    intermediates = example_dir / "intermediates"
    trace = json.loads((intermediates / "skill_trace.json").read_text(encoding="utf-8"))
    audit = json.loads((intermediates / "tool_audit.json").read_text(encoding="utf-8"))
    skills = [e.get("skill") for e in trace if isinstance(e, dict) and e.get("skill")]
    sent = audit.get("inputs") or []
    return {
        "skills": skills,
        "called": list(dict.fromkeys(s for s in skills if s in CHECKS)),
        "usage": usage.session_usage(audit, prices),
        "image_sha256": sent[0]["sha256"] if len(sent) == 1 else None,
        "answer_ok": (example_dir / "prediction.json").is_file(),
    }


def _prices_or_none() -> Optional[Mapping[str, Any]]:
    try:
        return usage.load_prices()
    except ValueError:
        return None


def report_smoke(root: Path, models: Sequence[str]) -> int:
    worst = 0
    prices = _prices_or_none()
    logger.info("--- smoke: dispatch, provider, answering model, image, cost ---")
    for model in models:
        leaf = root / model / ARM / "rep-00"
        found = sorted(p.parent.parent for p in leaf.glob("**/intermediates/tool_audit.json"))
        if not found:
            logger.error("  %s: no sessions", model)
            worst = 1
            continue
        full = 0
        for example_dir in found:
            example = str(example_dir.relative_to(leaf))
            s = _session(example_dir, prices)
            u = s["usage"]
            missing = [c for c in CHECKS if c not in s["called"]]
            full += not missing and s["answer_ok"]
            image_ok = s["image_sha256"] == expected_image_sha256(example)
            foreign = usage.foreign_models(model, MODELS[model], u["answering_models"])
            logger.info(
                "  %-18s %-38s %2d/11%s  classify x%d  %s  answer %s  image %s  "
                "%s/%s  answered by %s  $%s (%s)  %s turns  %s in  %s out  %s reasoning  %ss",
                model, example, len(s["called"]), f" (missing {missing})" if missing else "",
                s["skills"].count(CLASSIFY),
                "in order" if s["called"] == [c for c in CHECKS if c in s["called"]] else "OUT OF ORDER",
                "ok" if s["answer_ok"] else "NONE", "ok" if image_ok else "WRONG",
                u["provider"], u["requested_model"], u["answering_models"],
                f"{u['cost']:.3f}" if u["cost"] is not None else "?", u["cost_source"],
                u["turns"], u["input_tokens"], u["output_tokens"], u["reasoning_tokens"],
                u["seconds"])
            if (u["provider"], u["requested_model"]) != (MODELS[model], model):
                logger.error("    asked for %s/%s, recorded %s/%s", MODELS[model], model,
                             u["provider"], u["requested_model"])
                worst = 1
            if foreign:
                logger.warning("    answered by another model: %s", foreign)
            unexpected = set(s["skills"]) - {ENTRY, CLASSIFY, IDENTIFY, *CHECKS}
            if unexpected:
                logger.warning("    outside the closure: %s", sorted(unexpected))
            if not image_ok or not s["answer_ok"]:
                worst = 1
        logger.info("  %-18s all eleven checks and an answer in %d/%d", model, full, len(found))
        if full == 0:
            logger.error("  %s: never dispatched all eleven checks with an answer", model)
            worst = 1
    return worst


def report_parity(reference_leaf: Path, branch_leaf: Path) -> int:
    """`agentic` against `exp-12-providers`, Sonnet 5.5, the smoke figures.
    Prints both side by side; fails on a missing answer or a dispatch
    difference. Turns and cost are for the author to read."""
    worst = 0
    examples = sorted({str(p.parent.parent.relative_to(leaf))
                       for leaf in (reference_leaf, branch_leaf)
                       for p in leaf.glob("**/intermediates/tool_audit.json")})
    for example in examples:
        sides = {}
        for name, leaf in (("agentic", reference_leaf), (BRANCH, branch_leaf)):
            d = leaf / example
            sides[name] = _session(d, None) if (d / "intermediates" / "tool_audit.json").is_file() else None
        for name, s in sides.items():
            if s is None:
                logger.error("  %-38s %-18s no session", example, name)
                worst = 1
                continue
            u = s["usage"]
            logger.info("  %-38s %-18s %2d/11  answer %s  %s turns  $%s  %ss", example, name,
                        len(s["called"]), "ok" if s["answer_ok"] else "NONE", u["turns"],
                        f"{u['cost']:.3f}" if u["cost"] is not None else "?", u["seconds"])
            worst |= not s["answer_ok"]
        a, b = sides["agentic"], sides[BRANCH]
        if a and b and a["called"] != b["called"]:
            logger.error("  %s: dispatch differs: %s vs %s", example, a["called"], b["called"])
            worst = 1
    return int(worst)


# --------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--extend", action="store_true",
                        help=f"Take every model to {EXTENDED} replicates (the author's decision)")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--smoke", action="store_true", help="Each model on the three smoke figures, one replicate")
    parser.add_argument("--model", choices=list(MODELS), default=None, help="With --smoke: that model only")
    parser.add_argument("--keep-runtime", action="store_true", help="With --smoke: keep runtimes")
    parser.add_argument("--parity", action="store_true",
                        help=f"P0: {PARITY_MODEL} on the smoke figures from this branch")
    parser.add_argument("--parity-report", type=Path, default=None, metavar="AGENTIC_LEAF",
                        help="P0: compare the agentic run's rep-00 leaf with this branch's")
    args = parser.parse_args(argv)

    if args.parity_report:
        return report_parity(args.parity_report,
                             RUNS / "parity" / BRANCH / PARITY_MODEL / ARM / "rep-00")

    state = git_state()
    problem = tree_problem(state)
    if problem and not args.dry_run:
        logger.error("exp-12 will not run: %s", problem)
        return 2

    if args.smoke or args.parity:
        models = [PARITY_MODEL] if args.parity else ([args.model] if args.model else list(MODELS))
        root = RUNS / "parity" / BRANCH if args.parity else RUNS / "smoke"
        problems = preflight(models)
        for line in problems:
            logger.error("preflight: %s", line)
        if problems:
            return 2
        record_invocation(root, _invocation("parity" if args.parity else "smoke",
                                            state, models, 1, argv))
        try:
            failures = run(root, models=models, replicates=1, limit=args.limit or SMOKE_FIGURES,
                           force=True, keep_runtime=args.keep_runtime)
        except RunAborted as stopped:
            logger.error("stopped on an account or connection error: %s", stopped)
            return 2
        for line in failures:
            logger.error("  %s", line)
        return report_smoke(root, models) or (1 if failures else 0)

    replicates = EXTENDED if args.extend else REPLICATES
    n = len(benchmark_examples())
    n = min(n, args.limit) if args.limit else n
    logger.info("exp-12: up to %d session(s), %d replicates, concurrency %d, at %s",
                len(MODELS) * n * replicates, replicates, CONCURRENCY, state["head"][:9])
    if args.dry_run:
        for model, provider in MODELS.items():
            print(f"  {model:<20} {provider:<11} -> {RUNS / model / ARM}")
        if problem:
            print(f"  (a real run would refuse: {problem})")
        return 0
    first = first_run_head(RUNS)
    if first:
        changed = code_changed_since(first)
        if changed:
            logger.error("code changed since the first run at %s: %s", first[:9], changed)
            return 2
    problems = preflight(list(MODELS))
    for line in problems:
        logger.error("preflight: %s", line)
    if problems:
        return 2
    record_invocation(RUNS, _invocation("run", state, list(MODELS), replicates, argv))
    try:
        failures = run(RUNS, models=list(MODELS), replicates=replicates,
                       limit=args.limit, force=args.force)
    except RunAborted as stopped:
        logger.error("exp-12 stopped on an account or connection error: %s", stopped)
        logger.error("Fix the key, the account or the network, then rerun the same command: "
                     "predictions already written are skipped.")
        return 2
    if failures:
        logger.error("%d session(s) failed:", len(failures))
        for line in failures:
            logger.error("  %s", line)
        return 1
    logger.info("exp-12 complete; runs under %s", RUNS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [x] **Step 4: Run the tests and check that they pass.**

Run: `uv run pytest tests/test_exp12_run.py -q`

Expected: 4 passed.

- [x] **Step 5: Do a dry run without spending.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run python experiments/exp-12-providers/run.py --dry-run`

Expected: `up to 666 session(s), 3 replicates, concurrency 50`, followed by six lines that pair each model with its provider. Then run `uv run python experiments/exp-12-providers/run.py --dry-run --extend`; expected: `up to 1110 session(s)`.

- [x] **Step 6: Check that the smoke figures are exp-07's.**

Run: `uv run python -c "import json; a=json.load(open('soda_mmqc/data/checklist/fig-checklist/do-fig-checklist-pm/benchmark.json'))['examples']; b=json.load(open('soda_mmqc/data/checklist/fig-checklist-exp07/do-fig-checklist-cm/benchmark.json'))['examples']; print(a==b, a[:3])"`

Expected: `True` followed by the three `10.1038_s44318-026-00715-1/content/{1,2,3}` figures. These are the same 37 figures in the same order, so `--limit 3` is exp-07's smoke set.

- [x] **Step 7: Run the whole suite and commit.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run pytest tests mmqc_harness/tests -q -p no:cacheprovider 2>&1 | tail -1`

Expected: only passes.

```bash
git add experiments/exp-12-providers/run.py tests/test_exp12_run.py
git commit -m "exp-12: run.py -- six models, provider per model, branch and code guards (P1)"
```

Mark P1 done in the note's Preparation table in the next commit that touches the note (Task 8).

**Done 2026-12-07, `8c3dc00c7`.** As planned, no deviations (the brief's code verbatim). 4/4 guard tests; dry run 666 / 1110 with `--extend`, six model→provider lines; smoke figures are exp-07's (same 37, same order). Checked without spending: `expected_image_sha256` of figure 1 equals the sha256 an earlier OpenAI session recorded in `inputs`; `preflight` finds both keys and both clients and refuses only on the unfilled `prices.json` (Task 9). Reasoning is left at each model's default, as the spec says. Full suite 1075 passed, 4 skipped.

---

### Task 8: Claude parity, `agentic` against `exp-12-providers` (P0) — **spends money; stop for the author before and after**

**Branch:** `exp-12-providers`, plus a temporary worktree of `agentic`.

**Files:**
- Output: `experiments/runs/exp-12-providers/parity/{agentic,exp-12-providers}/…`
- Modify: `thinking/experiments/exp-12-providers.md` (§ Preparation P0 and P1, § Runs)

- [x] **Step 1: Ask the author to approve the spend.** The cost is 2 × 3 Sonnet 5.5 sessions, roughly 6 × exp-11's per-figure cost. Wait for a yes.

- [x] **Step 2: Run Sonnet 5.5 from `agentic`.**

```bash
git worktree add ../mmQC-agentic agentic
cd ../mmQC-agentic && uv sync
export MAGICK_HOME=/opt/homebrew/opt/imagemagick
uv run mmqc run fig-checklist --check do-fig-checklist-pm --provider claude-sdk \
  --model claude-sonnet-5-5 --limit 3 --concurrency 3 --force \
  --output /Users/cagataygursoy/Repos/mmQC/experiments/runs/exp-12-providers/parity/agentic
cd /Users/cagataygursoy/Repos/mmQC
```

Expected: three `ok` lines. `agentic` predates P0b, so `--provider` is optional there; it is named anyway. The predictions land under `…/parity/agentic/pinned/rep-00/`.

- [x] **Step 3: Run Sonnet 5.5 from this branch.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run python experiments/exp-12-providers/run.py --parity`

Expected: exit 0, and the smoke report lists three sessions with `11/11`, `answer ok`, `image ok` and `claude-sdk/claude-sonnet-5-5`.

- [x] **Step 4: Compare the two runs.**

Run: `uv run python experiments/exp-12-providers/run.py --parity-report experiments/runs/exp-12-providers/parity/agentic/pinned/rep-00`

Expected: exit 0, with each figure shown on both sides with the same dispatch and a valid answer. Read turns and cost side by side. **If dispatch differs, an answer is missing, or turns or cost are visibly out of range, stop: the author decides.** The `agentic` audit has no `request` block, so its provider shows `None`; that is expected.

- [x] **Step 5: Remove the worktree and record the run.**

```bash
git worktree remove ../mmQC-agentic
```

In the note, fill P0's "done" cell with `2026-12-xx, agentic <agentic sha> vs exp-12-providers <HEAD sha>: <dispatch>, <turns range>, <cost range>` and P1's with `<Task 7 sha>`. Add a Runs row: `| 2026-12-xx | parity (Sonnet 5.5, 3 figures, both branches) | run.py --parity; mmqc run … | $x.xx | experiments/runs/exp-12-providers/parity/ |`.

```bash
git add experiments/runs/exp-12-providers/parity thinking/experiments/exp-12-providers.md
git commit -m "exp-12: P0 Claude parity, agentic against exp-12-providers"
```

**Done 2026-12-07, `bc2b5acd3`.** Approved by the author. agentic `05fd9d049` vs exp-12-providers `9d0c80c3c`: 3/3 `ok` on both sides, 11/11 dispatch, answers present, parity report exit 0; turns 26–28, cost $0.15–0.26 per figure, $1.17 total. Orientation, instruction and image sha256 identical across branches. Sonnet skipped `classify-panels` on 2 of the branch's 3 figures (sampling: inputs identical). Deviation: the `agentic` worktree went under the git-ignored `.superpowers/sdd/…/mmQC-agentic`, not `../mmQC-agentic`, so that `load_dotenv()` finds the main repo's `.env`; removed afterwards. P0 and P1 marked done in the note.

---

### Task 9: Price table and smoke test (P3, P4) — **spends money; stop for the author before and after**

**Branch:** `exp-12-providers`.

**Files:**
- Modify: `experiments/exp-12-providers/prices.json`
- Output: `experiments/runs/exp-12-providers/smoke/<model>/pinned/rep-00/…`
- Modify: `thinking/experiments/exp-12-providers.md` (P3, P4, Runs)

- [x] **Step 1: Fill the price table (P3).** Open OpenAI's pricing page. Fill `input`, `cached_input` and `output` for `gpt-6.1-sol`, `gpt-6.1-terra` and `gpt-6-luna` with the Standard-tier prices in USD per 1M tokens, and set `"read_on": "2026-12-xx"`. Stop and tell the author in either of these cases:
  - the page lists a separate price for cache writes, or a long-context tier;
  - it says reasoning tokens are not billed as output.

  In either case, `usage.openai_cost_usd` would need a field it does not have.

Run: `uv run python -c "import importlib.util as u; s=u.spec_from_file_location('m','experiments/exp-12-providers/usage.py'); m=u.module_from_spec(s); s.loader.exec_module(m); print(m.load_prices()['read_on'])"`

Expected: the date, with no `ValueError`.

```bash
git add experiments/exp-12-providers/prices.json
git commit -m "exp-12: OpenAI list prices, read 2026-12-xx (P3)"
```

- [x] **Step 2: Ask the author to approve the spend.** The cost is 6 models × 3 figures × 1 replicate = 18 sessions. Wait for a yes.

- [x] **Step 3: Run the smoke test (P4).**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run python experiments/exp-12-providers/run.py --smoke 2>&1 | tee /tmp/exp12-smoke.log`

Expected:
- the preflight passes;
- 18 sessions run;
- for each model, the report shows dispatch per figure, `provider/model` equal to the arm, `image ok` and a cost with its source.

Exit 0 means every arm dispatched all eleven checks with an answer in at least one figure, and every image and provider is correct.

- [x] **Step 4: Read dispatch before anything else.** This is the spec's "What has to hold for OpenAI".
  - If an OpenAI model dispatches no checks, or calls skills by a name the trace cannot read, the run stops and the author decides. The skills' wording is **not** changed for one provider.
  - Record, per model: checks dispatched (x/11 per figure), `classify-panels` calls, the answering model, turns, cost, reasoning tokens and seconds.

- [x] **Step 5: Record the results and commit.** In the note, fill P3's "done" cell with `2026-12-xx, prices.json`, and P4's with a one-line summary per model. Add a Runs row for the smoke test.

```bash
git add experiments/runs/exp-12-providers/smoke thinking/experiments/exp-12-providers.md
git commit -m "exp-12: smoke test, six models on the three smoke figures (P4)"
```

**Done 2026-12-07, `778ffdce3` (prices), `6854f9a05` (smoke).** Spend approved by the author. Deviation, against Step 1's stop: the price page (developers.openai.com/api/docs/pricing) lists cache-write rates and a long-context tier. OpenAI's caching guide says writes are billed *instead of* input (default 30 min = 1.25x input; the harness sets no ttl), so `prices.json` gained `cache_write` and `openai_cost_usd` bills `cache_creation_input_tokens` at it (test RED→GREEN, 8/8). Long context (>272K input per request) does not arise: requests peak near 30K. Smoke: exit 0, 18/18 sessions 11/11 in order, answer and image ok, answered by the pin; $2.81 ($0.83 OpenAI, $1.98 Claude). OpenAI models dispatch through the `Skill` tool by name; gpt-6.1-sol and -terra call `classify-panels` once per check (x11), the others once; gpt-6-luna finishes in 3–14 turns.

---

### Task 10: The notebook (P5), exercised on the smoke run

**Branch:** `exp-12-providers`.

**Files:**
- Create: `notebooks/experiments/exp-12-providers.ipynb` (from `notebooks/experiments/exp-11-input-parity.ipynb`)
- Modify: `notebooks/experiments/README.md`

**Interfaces:**
- Consumes:
  - `run.py` (Task 7): `CHECKLIST`, `ENTRY`, `CHECKS`, `CLASSIFY`, `MODELS`, `GOLD_TAG`, `ARM`, `EXP11_SONNET`, `expected_image_sha256`;
  - `analysis.py` (Task 5);
  - `usage.py` (Task 6);
  - the exp-11 notebook's helpers, kept verbatim: `per_example_rate`, `rows_s`, `to_per_check`, `split_check`, `is_decision`, `bootstrap_mean`, `per_figure_endpoints`.
- Produces: the readings, the image and provider checks, `comparison` (all fifteen pairs × E1, E2, E3), `result` (the rule's outcome), the extension verdict, and the exp-11 Sonnet check.

The cell numbers below are those of the exp-11 notebook as of `c840b4350`.

- [x] **Step 1: Copy the notebook.**

```bash
cp notebooks/experiments/exp-11-input-parity.ipynb notebooks/experiments/exp-12-providers.ipynb
uv run jupyter nbconvert --clear-output --inplace notebooks/experiments/exp-12-providers.ipynb
```

- [x] **Step 2: Rewrite cell 0 (markdown).** Change the title to "# exp-12 — the best of six models, two providers, on the production checklist". In one paragraph, say:
  - the six models, with their providers;
  - `fig-checklist` panel-major against `gold-v7`;
  - 3 replicates (5 if extended);
  - the cost sources;
  - that `EXP12_ROOT=…/smoke` exercises the notebook on the smoke run;
  - a link to `../../thinking/experiments/exp-12-providers.md`.

- [x] **Step 3: Replace the configuration in cell 3.** Keep the imports, `pd.set_option`, `_load`, `model_leaves`, `owning_check`, `split_check`, `to_per_check`, `is_decision`, `bootstrap_mean` and the final print loop. Replace everything from `exp11 = _load(...)` through `RESAMPLES = 10_000` with:

```python
exp12 = _load("exp12_run", Path("../../experiments/exp-12-providers/run.py"))
analysis = _load("exp12_analysis", Path("../../experiments/exp-12-providers/analysis.py"))
usage_mod = _load("exp12_usage", Path("../../experiments/exp-12-providers/usage.py"))
assert exp12.GOLD_TAG == GOLD_TAG, "the runner and this notebook name different gold"

CHECKS, CLASSIFY = exp12.CHECKS, exp12.CLASSIFY
IDENTIFY = "identify-panels"
#: The six arms, in run order; the rule reads these and nothing else.
MODELS = list(exp12.MODELS)
PROVIDER = dict(exp12.MODELS)
SHORT = {m: m.replace("claude-", "").replace("-5-5", " 5.5") for m in MODELS}
#: exp-11's converted Sonnet arm: a check on the Sonnet rerun, not an arm.
EXP11 = "exp-11 sonnet (converted)"
MARGIN = analysis.MARGIN
PAIRS = list(combinations(MODELS, 2))
assert len(PAIRS) == 15

DECISIONS = {
    "micrograph-scale-bar": "scale_bar_defined_in_caption",
    "image-annotation-defined": "annotation_defined_in_caption",
    "single-channel-for-overlay": "all_channels_shown_separately",
    "individual-data-points": "decision",
    "error-bars-defined": "decision",
    "plot-axis-units": "decision",
    "plot-gap-labeling": "decision",
    "stat-significance-level": "decision",
    "stat-test": "decision",
    "replication-reporting": "decision",
    "panel-image-matches-caption": "image_matches_caption",
}
assert set(DECISIONS) == set(CHECKS)

#: Set EXP12_ROOT to `.../smoke` to exercise the notebook on the smoke test.
ROOT = Path(os.environ.get("EXP12_ROOT", "../../experiments/runs/exp-12-providers"))
SOURCES = {m: (ROOT / m, exp12.ARM, exp12.CHECKLIST, exp12.ENTRY, "pm") for m in MODELS}
SOURCES[EXP11] = (Path("../..") / exp12.EXP11_SONNET.relative_to(exp12.REPO), "pinned",
                  "fig-checklist-exp11", exp12.ENTRY, "pm")
PRICES = usage_mod.load_prices(Path("../../experiments/exp-12-providers/prices.json"))
GOLD = gold_root()
SEED = analysis.SEED
RESAMPLES = analysis.RESAMPLES
```

Add `from itertools import combinations` to the imports at the top of the cell.

- [x] **Step 4: Replace cell 7 (images: identical bytes across all six arms).** Keep `read_json` and the `MAGICK_HOME` guard, and replace the rest with:

```python
expected, rows = {}, []
for model, replicate, leaf in model_leaves():
    if model == EXP11:
        continue
    for audit_path in leaf.rglob("intermediates/tool_audit.json"):
        example = str(audit_path.parent.parent.relative_to(leaf))
        if example not in expected:
            expected[example] = exp12.expected_image_sha256(example)
        sent = (read_json(audit_path) or {}).get("inputs") or []
        rows.append({"condition": model, "replicate": replicate, "example": example,
                     "images": len(sent), "sha256": sent[0]["sha256"] if sent else None,
                     "as_expected": len(sent) == 1 and sent[0]["sha256"] == expected[example]})
sent_images = pd.DataFrame(rows)
wrong = sent_images[~sent_images["as_expected"]]
across = sent_images.groupby("example")["sha256"].nunique()
if len(wrong) or (across > 1).any():
    print(wrong[["condition", "replicate", "example", "images"]])
    raise RuntimeError(f"{len(wrong)} session(s) did not send the converted figure; "
                       f"{int((across > 1).sum())} figure(s) differ across arms")
print(f"{len(sent_images)} sessions: every arm sent identical bytes for each of "
      f"{sent_images['example'].nunique()} figures")
```

- [x] **Step 5: Insert a new code cell after cell 7, checking each arm's provider and requested model.**

```python
rows = []
for model, replicate, leaf in model_leaves():
    if model == EXP11:
        continue
    for audit_path in leaf.rglob("intermediates/tool_audit.json"):
        request = (read_json(audit_path) or {}).get("request") or {}
        rows.append({"condition": model, "provider": request.get("provider"),
                     "requested": request.get("model")})
requests = pd.DataFrame(rows)
bad = requests[(requests["provider"] != requests["condition"].map(PROVIDER))
               | (requests["requested"] != requests["condition"])]
if len(bad):
    print(bad.value_counts())
    raise RuntimeError(f"{len(bad)} session(s) ran on another provider or model than their arm")
print(requests.groupby(["condition", "provider", "requested"]).size())
```

- [x] **Step 6: Replace cell 13 (usage, answering model, fallback).**

```python
rows = []
for model, replicate, leaf in model_leaves():
    for audit_path in leaf.rglob("intermediates/tool_audit.json"):
        audit = read_json(audit_path) or {}
        u = usage_mod.session_usage(audit, PRICES)
        provider = PROVIDER.get(model, "claude-sdk")
        pin = model if model in PROVIDER else "claude-sonnet-5-5"
        foreign = usage_mod.foreign_models(pin, provider, u["answering_models"])
        spent = audit.get("usage") or {}
        rows.append({
            "condition": model, "replicate": replicate,
            "example": str(audit_path.parent.parent.relative_to(leaf)),
            **{k: u[k] for k in ("provider", "cost", "cost_source", "input_tokens",
                                 "cached_input_tokens", "output_tokens", "reasoning_tokens",
                                 "turns", "seconds")},
            "answering_models": tuple(u["answering_models"]),
            "other_models": tuple(foreign),
            "stop_reason": spent.get("stop_reason"),
            "terminal_reason": spent.get("terminal_reason"),
            "concurrency": (audit.get("session") or {}).get("concurrency"),
        })
usage = pd.DataFrame(rows)
usage["fallback"] = usage["other_models"].map(bool)
print("sessions answered by another model than the pin:")
print(usage.groupby("condition")["fallback"].agg(["sum", "count"]).reindex(MODELS))
print("to which:", usage[usage["fallback"]].groupby(["condition", "other_models"]).size().to_dict() or "none")
print("terminal reasons:", usage.groupby(["condition", "terminal_reason"]).size().to_dict())
```

- [x] **Step 7: Keep the per-figure fallback cell (cell 15) verbatim.** Check that it only uses `usage["fallback"]`, `example` and `condition`.

- [x] **Step 8: Update cell 17 for the reference arm.** After `PRESENT = …`, change the two lines to:

```python
PRESENT = [m for m in MODELS if m in set(scores["condition"])]
PLOTTED = PRESENT
```

and add:

```python
missing_arms = [m for m in MODELS if m not in PRESENT]
if missing_arms and not os.environ.get("EXP12_ROOT"):
    raise RuntimeError(f"arms with no scores: {missing_arms}; the rule needs all six")
```

- [x] **Step 9: Replace cells 35–39 (comparison and hypothesis) with three cells.** Keep cell 36's `per_figure_endpoints()` definition verbatim; it writes `"E1 layer S"`, `"E2 layer 1"` and `"E3 <check>"`.

Markdown cell: "## The comparison: all fifteen pairs. Per figure, replicates averaged; a − b; **better** (interval excludes 0), **equivalent** (within ±0.02), **undecided**; E1 and E2 decide, E3 is reported."

Code cell:

```python
endpoints = per_figure_endpoints()
endpoints = endpoints[endpoints["condition"].isin(MODELS)]
ENDPOINTS = list(analysis.DECIDING) + [f"E3 {c}" for c in CHECKS]
intervals, comparison = analysis.pairwise_intervals(
    endpoints, PRESENT, ENDPOINTS, np.random.default_rng(SEED), RESAMPLES)

n_figures = len(exp12.benchmark_examples())
short = comparison[comparison["endpoint"].isin(analysis.DECIDING)
                   & (comparison["n_figures"] != n_figures)]
if len(short) and not os.environ.get("EXP12_ROOT"):
    print(short[["pair", "endpoint", "n_figures"]])
    raise RuntimeError("an E1/E2 interval pairs fewer than all figures: a failed figure was "
                       "dropped instead of counted -- the author decides before reading on")
comparison.pivot_table(index="endpoint", columns="pair", values="verdict",
                       aggfunc="first").reindex(ENDPOINTS)
```

Code cell (the rule, the top set and the extension):

```python
result = analysis.outcome(PRESENT, intervals)
print(f"outcome: {result['outcome']}  (hypothesis {result['hypothesis']})")
print(f"best model: {result['best'] or 'none'}")
print(f"top set: {result['top_set']}")
if result["undecided_pairs"]:
    print("undecided in the top set:", result["undecided_pairs"])
if result["note"]:
    print("NOTE:", result["note"])
replicates_now = scores[scores["condition"].isin(MODELS)].groupby("condition")["replicate"].nunique()
print("replicates per model:", replicates_now.to_dict())
if replicates_now.max() < exp12.EXTENDED:
    extend = analysis.should_extend(PRESENT, intervals)
    print(f"extension rule: {'EXTEND to five' if extend else 'stop at three'} -- the author decides")

# E3 per check: the models no other model is better than on that check.
e3_top = {c: analysis.top_set(PRESENT, intervals, deciding=(f"E3 {c}",)) for c in CHECKS}
pd.Series(e3_top, name="no other model better on E3")
```

- [x] **Step 10: Replace cells 40–43 (exp-11-specific) with the exp-11 Sonnet check.**

Markdown: "## Sonnet 5.5 against exp-11's converted arm. Not an arm: a check on the rerun. Reported if E1 or E2 moves by more than 0.02 (exp-11: E1 1.000, E2 0.986 on complete sessions)."

Code (cell 43's `keep`/`full` pattern, applied to two conditions):

```python
full = set(map(tuple, sessions[sessions["dispatch"] == "all eleven"][
    ["condition", "replicate", "example"]].itertuples(index=False)))
keep = lambda f: f[[k in full for k in zip(f["condition"], f["replicate"], f["example"])]]
pair = ["claude-sonnet-5-5", EXP11]
e1 = lambda f: per_example_rate(f.assign(all="all"), "outcome", ("correct_row",),
                                ("correct_row", "missing_row", "spurious_row"), by=("all",))
e2 = lambda f: per_example_rate(f.assign(all="all"), "layer1", ("correct_applicable", "correct_NA"), by=("all",))
check = pd.DataFrame({
    "E1, all": e1(rows_s).groupby("condition")["rate"].mean(),
    "E2, all": e2(layer_1).groupby("condition")["rate"].mean(),
    "E1, complete": e1(keep(rows_s)).groupby("condition")["rate"].mean(),
    "E2, complete": e2(keep(layer_1)).groupby("condition")["rate"].mean(),
}).reindex(pair)
moved = (check.loc[pair[0]] - check.loc[pair[1]]).abs()
print("moved by more than 0.02:", list(moved[moved > MARGIN].index) or "none")
check.round(4)
```

- [x] **Step 11: Update cells 44–46 (cost and time).** Change cell 44's markdown to: "Cost per figure. Claude: the CLI's estimate, background model included. OpenAI: API usage × list price read on `PRICES['read_on']`. Two different measurements, side by side." In cell 45, replace the quantities tuple with `("cost", "input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens", "turns", "seconds")`, and add before the return expression:

```python
print("cost sources:", usage.groupby("condition")["cost_source"].unique().to_dict())
```

Delete `background_cost` from cell 46 wherever it appears.

- [x] **Step 12: Leave cells 47–52 as they are.** They are sessions not invoking every check, and error analysis. They read `sessions`, `rows_s`, `layer_1`, `scores` and `MODELS`/`PRESENT`. Update the final markdown's link to `thinking/experiments/exp-12-providers.md`.

- [x] **Step 13: Exercise the notebook on the smoke run.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && cd notebooks/experiments && EXP12_ROOT=../../experiments/runs/exp-12-providers/smoke uv run jupyter nbconvert --to notebook --execute --output /tmp/exp12-smoke-check.ipynb exp-12-providers.ipynb`

Expected: it executes to the end. On three figures and one replicate, intervals are wide and mostly `undecided`, and the 37-figure guards are skipped because `EXP12_ROOT` is set. The image check passes, and the provider check shows six `(model, provider, model)` groups with 3 sessions each. Fix any `NameError` left over from a removed exp-11 name: `STORED`, `CONVERTED`, `BACKGROUND`, `MODEL` and `exp11` must not appear anywhere. Check with:

`grep -c -E "STORED|CONVERTED|BACKGROUND|exp11\.|\\bMODEL\\b" notebooks/experiments/exp-12-providers.ipynb`

Expected: `0`.

- [x] **Step 14: Clear the outputs, list the notebook, and commit.**

```bash
uv run jupyter nbconvert --clear-output --inplace notebooks/experiments/exp-12-providers.ipynb
```

Add a row for `exp-12-providers.ipynb` to `notebooks/experiments/README.md`, in the same format as exp-11's. In the note, fill P5's "done" cell.

```bash
git add notebooks/experiments/exp-12-providers.ipynb notebooks/experiments/README.md thinking/experiments/exp-12-providers.md
git commit -m "exp-12: notebook -- fifteen pairs, best-model rule, image and provider checks (P5)"
git push
```

**Done 2026-12-07, `ade1f4be6`.** Runs end to end on the smoke output: image bytes identical across arms, provider and model as pinned 18/18, fifteen pairs, rule and extension verdict; Sonnet vs exp-11 within 0.02. Deviations: cell 15 drops `other_output_tokens` (no such column now); cells 19 and 34 also used exp-11 arm names (benchmark read via `MODELS[0]`, `STYLE` for six models); cost sources printed as strings; README has no per-notebook list, so no row added; `git push` held for the author.

---

### Task 10b: The effort sweep (P7) — revision of 2026-12-08, decided with the author

**Done 2026-12-08** (this task was added after Task 10, before any run):

- `run_check_live(effort=…)` on `agentic-openai` (`0927ec689`), cherry-picked as `386de57bf`. It is sent as `reasoning_effort` (openai) or `effort` (claude-sdk). `None` sends nothing, and an unknown level is refused before any session. Three tests are in `tests/test_run_aborted.py`.
- A probe ($0.14) showed that all six models accept `low` and `high`. The OpenAI API reports back the level it was sent.
- `run.py`:
  - `EFFORTS`, `ARMS` (18, model-major), `arm_name`, `arm_dir` (`<model>/effort-<level>`), `select_arms`;
  - `--model` and `--effort` are repeatable filters, for the smoke run and the main run;
  - the manifest records `arms` with each arm's effort;
  - `effort_problem` fails the smoke report on any session not at its arm's level;
  - P0 parity keeps `effort=None` and its old leaf.
- Notebook:
  - the conditions are `<model>@<effort>`;
  - the effort guard compares each session against its arm;
  - the preregistered rule is run on `PRIMARY` (the six `@medium` arms), with seed `SEED`;
  - the sweep uses all 153 pairs with seed `SEED + 1`, and reports the best configuration and the within-model effort pairs;
  - the exp-11 check is against `claude-sonnet-5-5@medium`.
- Verified:
  - dry run: 18 arms, 1,998 sessions; `--extend --effort medium` gives 1,110;
  - the notebook ran end to end on a scratch copy of the smoke run in all 18 arm directories, with audits patched to each arm's effort.

- [x] **Smoke run of the 18 arms — spends money; stop for the author before and after.** Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run python experiments/exp-12-providers/run.py --smoke 2>&1 | tee /tmp/exp12-smoke-effort.log`. That is 54 sessions, estimated at about $8–12. Expected: exit 0; every session dispatches 11/11 with an answer and the image ok; every session's effort matches its arm (`reported by the API` for OpenAI, `requested` for Claude). Record it as P7's result and add a Runs row. From each arm's per-figure cost, estimate the main run (× 37 × 3), and show that estimate to the author before Task 11.

---

### Task 11: The run, the readings, and the extension decision — **spends money; the author approves each step**

**Branch:** `exp-12-providers`.

- [ ] **Step 1: Ask the author to confirm Review Focus item 1 and approve the run.** Review Focus item 1 is the single-model and empty top-set defaults (revised 2026-12-08, see there). The scope is the author's: the six `@medium` arms (`run.py --effort medium`, 666 sessions, ~$95; read with `notebooks/experiments/exp-12-providers-medium.ipynb`) or all 18 (1,998 sessions, ~$282; read with both notebooks). Wait for a yes.

- [ ] **Step 2: Run three replicates.**

Run: `export MAGICK_HOME=/opt/homebrew/opt/imagemagick && uv run python experiments/exp-12-providers/run.py 2>&1 | tee experiments/runs/exp-12-providers/run-3.log`

Expected: 18 arms in turn, each `111 ran`, exit 0. On exit 2 (account or connection error), fix the cause and rerun the **same** command: done sessions are skipped and kept failures stay failures. On exit 1, the listed failures are kept as failures, which the spec allows; report them.

- [ ] **Step 3: Commit the runs before reading them.**

```bash
git add experiments/runs/exp-12-providers
git commit -m "exp-12: runs, 18 arms (six models x three efforts) x 37 figures x 3 replicates"
```

- [ ] **Step 4: Execute the notebook on the full run.** Start the kernel with `MAGICK_HOME` set, and do not set `EXP12_ROOT`. Run every cell. All guards must pass: scored leaves, identical images, providers, reasoning effort (each session requested and ran at its arm's level), all 18 arms present, 37 paired figures per E1/E2 interval. If one fails, stop and show the author.

- [ ] **Step 5: Report the extension rule to the author.** Show the outcome, the top set, any undecided pairs and the extension verdict. **The author decides.** If the answer is to extend:

Run: `uv run python experiments/exp-12-providers/run.py --extend --effort medium 2>&1 | tee experiments/runs/exp-12-providers/run-5.log` (the six `@medium` arms; drop `--effort medium` to extend all 18, if that is the author's call)

The code guard refuses if harness, runner or checklist code changed since the three-replicate run. Then commit the runs and re-execute the notebook. Every number now uses all five replicates. There is no third round.

- [ ] **Step 6: Record the result in the note.**
  - Fill § Runs: one row per invocation, with the date, command, cost total from the notebook, the reasoning effort per model (from the notebook's effort table) and output path.
  - Under § Findings, state the preregistered outcome (`@medium`) with its intervals, then the added analyses: the best configuration over 18 arms, and each model's effort pairs with cost per arm. Also state the top set, cost/time/dispatch for the top set side by side, the exp-11 Sonnet check, the fallbacks, and whether the extension was taken.
  - Set the front matter to `status: done`.

```bash
git add thinking/experiments/exp-12-providers.md notebooks/experiments/exp-12-providers.ipynb
git commit -m "exp-12: findings"
git push
```

Merging the branch is the author's call; leave it unmerged.

---

## Self-review (done while writing)

- **Spec coverage:**
  - P0b → Tasks 1–2; P2 → Tasks 1 (`request`) and 3 (`duration_ms`); branch proposal → Task 4.
  - P1 → Task 7; P0 → Task 8; P3 → Tasks 6 and 9; P4 → Task 9; P5 → Task 10.
  - Run, extension and findings → Task 11.
  - Image identity across arms → Task 10 Step 4; provider per arm → Task 10 Step 5; answering model and fallback → Tasks 6 and 10.
  - Reasoning tokens → Tasks 3 and 6; cost source side by side → Tasks 6 and 10.
  - The 15 pairs, best-model rule, top set, three outcomes and extension rule → Tasks 5 and 10; E3 top per check → Task 10 Step 9; exp-11 ±0.02 check → Task 10 Step 10.
  - One commit's code and a clean tree → Task 7; the `Skill`-tool dispatch stop → Task 9 Step 4.
- **Deviation recorded:** the spec names `run_example`; the function is `soda_mmqc.agentic.runner.run_check_live`, and that is what Task 2 changes. The branch is cut after P0b and P2 instead of at `ae1f0a117` (Task 4).
- **Type consistency:** the endpoint labels `"E1 layer S"` and `"E2 layer 1"` are the same in `analysis.DECIDING`, the tests and the notebook's `per_figure_endpoints`. `MODELS` is a model → provider dict in `run.py`, and the notebook uses `list(exp12.MODELS)` and `dict(exp12.MODELS)`. The audit's `request` keys `provider` and `model` are the same in Tasks 1, 6, 7 and 10.
