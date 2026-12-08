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


def test_a_claude_effort_set_in_the_environment_is_refused(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "high")
    monkeypatch.setattr(run, "expected_image_sha256", lambda example: "")
    monkeypatch.setattr(run, "benchmark_examples", lambda: ["x"])
    problems = run.preflight(["claude-haiku-5-5"])
    assert any("CLAUDE_CODE_EFFORT_LEVEL" in p for p in problems)

    monkeypatch.delenv("CLAUDE_CODE_EFFORT_LEVEL")
    assert not any("CLAUDE_CODE_EFFORT_LEVEL" in p for p in run.preflight(["claude-haiku-5-5"]))
