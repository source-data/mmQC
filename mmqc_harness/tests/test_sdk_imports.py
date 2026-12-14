"""Sessions on several threads import the SDKs safely (dagskill's note).

The harness imports each SDK lazily, when a session starts, and runs start
sessions on several threads at once. The MCP SDK's modules import one another
in a cycle, so threads importing them together deadlock or see a partly
initialised module. :func:`mmqc_harness.hosts.import_sdk` imports under one
lock.
"""

from __future__ import annotations

import ast
import importlib
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from mmqc_harness.hosts import import_sdk

HOST_MODULES = (
    "mmqc_harness.hosts.claude_sdk",
    "mmqc_harness.hosts.openai_sdk",
    "mmqc_harness.hosts.google_sdk",
)

# Each thread runs one of these, as a session's first await would: the host's
# SDK import, or the import a session makes to start its own PubMed server.
# The threads start while the test holds the import lock, so none may import
# anything until it lets go; then they import all at once. Unguarded, the race
# shows only now and then (dagskill: MCP's import cycle); the wait catches a
# path that skips the lock every time.
RACE = textwrap.dedent(
    """
    import sys, threading, time
    from mmqc_harness import hosts
    from mmqc_harness.hosts import claude_sdk, google_sdk, openai_sdk
    from mmqc_harness.session import _pubmed_server_class

    steps = [claude_sdk.load_sdk, openai_sdk.load_sdk, google_sdk.load_sdk,
             _pubmed_server_class] * 2
    start, errors = threading.Barrier(len(steps) + 1), []

    def go(step):
        start.wait()
        try:
            step()
        except BaseException as exc:
            errors.append(f"{step.__module__}.{step.__name__}: {exc!r}")

    threads = [threading.Thread(target=go, args=(s,), daemon=True) for s in steps]
    for t in threads:
        t.start()
    with hosts._IMPORTING:
        before = set(sys.modules)
        start.wait()
        time.sleep(1)
        early = sorted(set(sys.modules) - before)
    if early:
        errors.append("imported without the lock: " + ", ".join(early[:5]))
    for t in threads:
        t.join(timeout=120)
    if any(t.is_alive() for t in threads):
        errors.append("a thread is still importing after 120 s")
    print("\\n".join(errors) or "ok")
    sys.exit(1 if errors else 0)
    """
)


def test_sessions_starting_together_import_every_sdk():
    for package in ("claude_agent_sdk", "agents", "google.adk", "mcp"):
        pytest.importorskip(package)
    # A fresh interpreter: this one has imported the SDKs already.
    done = subprocess.run(
        [sys.executable, "-c", RACE], capture_output=True, text=True, timeout=300
    )
    assert done.returncode == 0, done.stdout + done.stderr


def _module(tmp_path, monkeypatch, name: str, body: str) -> None:
    (tmp_path / f"{name}.py").write_text(body)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, name, raising=False)


def test_a_missing_extra_gets_the_install_hint():
    with pytest.raises(ImportError, match=r"pip install x") as raised:
        import_sdk(
            ("mmqc_absent_sdk.sub",), provides=("mmqc_absent_sdk",), hint="pip install x"
        )
    assert isinstance(raised.value.__cause__, ModuleNotFoundError)


def test_a_missing_dependency_is_not_reported_as_a_missing_extra(tmp_path, monkeypatch):
    _module(tmp_path, monkeypatch, "mmqc_fake_sdk", "import mmqc_absent_dependency\n")
    with pytest.raises(ModuleNotFoundError) as raised:
        import_sdk(("mmqc_fake_sdk",), provides=("mmqc_fake_sdk",), hint="pip install x")
    assert raised.value.name == "mmqc_absent_dependency"


def test_an_error_while_importing_keeps_its_cause(tmp_path, monkeypatch):
    # What dagskill saw: a partly initialised module, reported as a missing SDK.
    _module(
        tmp_path,
        monkeypatch,
        "mmqc_fake_sdk",
        "raise ImportError(\"cannot import name 'Server' from partially initialized module\")\n",
    )
    with pytest.raises(ImportError, match="partially initialized"):
        import_sdk(("mmqc_fake_sdk",), provides=("mmqc_fake_sdk",), hint="pip install x")


def _sdk_imports(source: str) -> set:
    """The third-party modules imported inside the module's functions."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.ImportFrom) and inner.module and inner.level == 0:
                names = [inner.module]
            elif isinstance(inner, ast.Import):
                names = [alias.name for alias in inner.names]
            else:
                continue
            for name in names:
                root = name.split(".")[0]
                if root != "mmqc_harness" and root not in sys.stdlib_module_names:
                    found.add(name)
    return found


@pytest.mark.parametrize("name", HOST_MODULES)
def test_sdk_imports_are_listed(name):
    """A host imports, inside its functions, only what it imports under the lock."""
    module = importlib.import_module(name)
    source = Path(module.__file__).read_text()
    assert _sdk_imports(source) == set(module.SDK_MODULES)
