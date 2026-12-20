"""The agentic harness on a checklist built here, with no mmQC in sight.

An application will hand the harness its own checklist directory and its own
content; these tests do the same with a toy checklist:

    do-toy (entry point, owns schema.json)
      └── check-a (v1, v2: same edges, different prose; owns schema.json)
            └── shared (no schema)
    extra (shared, pinned, reached by nothing)

No session reaches the Agent SDK: `run_session` takes a client, and the tests
pass one that replays messages.
"""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import pytest

from mmqc_harness import (
    AnswerFailure,
    ExampleContent,
    assemble_runtime,
    run_session,
    runtime_session,
    session_options,
)
from mmqc_harness.render import render_anthropic
from mmqc_harness.runtime import (
    AGENTIC_CLAUDE_TEMPLATE,
    AGENTIC_FORBIDDEN_TOOLS,
    AGENTIC_INPUT_MANIFEST_FILENAME,
    ASSEMBLY_ALL,
    _leaf_schema,
    session_cache_key,
)

# Smallest valid PNG (1x1, transparent).
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNkYAAAAAYAAj"
    "CB0C8AAAAASUVORK5CYII="
)

SCHEMA = {
    "type": "object",
    "properties": {"verdict": {"type": "string", "enum": ["pass", "fail"]}},
    "required": ["verdict"],
    "additionalProperties": False,
}


def _skill(root: Path, name: str, version: str, *, requires=(), prose=""):
    calls = "".join(f"\nInvoke the `{r}` skill with the `Skill` tool.\n" for r in requires)
    text = (
        "---\n"
        f"name: {name}\n"
        f"description: {name}, described unambiguously.\n"
        f"requires: [{', '.join(repr(r) for r in requires)}]\n"
        "---\n\n"
        f"# {name}\n\n{prose or 'Do the thing.'}\n{calls}"
    )
    path = root / name / version / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _schema(root: Path, name: str):
    envelope = {"format": {"type": "json_schema", "name": name, "schema": SCHEMA}}
    (root / name / "schema.json").write_text(json.dumps(envelope), encoding="utf-8")


@pytest.fixture
def checklist(tmp_path) -> Path:
    root = tmp_path / "toy"
    _skill(root, "do-toy", "v1", requires=("check-a",))
    _schema(root, "do-toy")
    _skill(root, "check-a", "v1", requires=("shared",), prose="Look closely.")
    _skill(root, "check-a", "v2", requires=("shared",), prose="Look very closely.")
    _schema(root, "check-a")
    _skill(root, "shared", "v1")
    _skill(root, "extra", "v1")
    (root / "version-manifest.yaml").write_text(
        "checklist: toy\nskills:\n  do-toy: v1\n  check-a: v2\n  shared: v1\n  extra: v1\n",
        encoding="utf-8",
    )
    return root


@pytest.fixture
def content(tmp_path) -> ExampleContent:
    source = tmp_path / "example"
    (source / "data").mkdir(parents=True)
    (source / "figure.png").write_bytes(PNG)
    (source / "data" / "table.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    return ExampleContent(
        source_root=source,
        parts=(
            {"kind": "text", "text": "Figure caption:\nA cell."},
            {"kind": "image", "path": "figure.png"},
        ),
        files={"source_data": ["data/table.csv"]},
        label="example-1",
    )


def _skills_in(layout) -> set:
    return {p.parent.name for p in layout.skills_root.glob("*/SKILL.md")}


# --- assembly ---------------------------------------------------------------


def test_the_closure_is_assembled_and_nothing_else(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    assert _skills_in(layout) == {"do-toy", "check-a", "shared"}


def test_all_assembles_every_pinned_skill(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", assembly=ASSEMBLY_ALL)
    assert _skills_in(layout) == {"do-toy", "check-a", "shared", "extra"}


def test_the_manifest_picks_the_prose(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    assert "very closely" in (layout.skills_root / "check-a" / "SKILL.md").read_text()


def test_explicit_pins_override_the_manifest(checklist, content, tmp_path):
    pins = {"do-toy": "v1", "check-a": "v1", "shared": "v1", "extra": "v1"}
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", pins=pins)
    assert "very closely" not in (layout.skills_root / "check-a" / "SKILL.md").read_text()


def test_the_content_is_staged_and_named(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    assert (layout.input_root / "figure.png").read_bytes() == PNG
    manifest = json.loads((layout.input_root / AGENTIC_INPUT_MANIFEST_FILENAME).read_text())
    assert manifest == {"source_data": ["input/data/table.csv"]}
    assert layout.input_parts[1] == {"kind": "image", "path": "input/figure.png"}
    assert layout.example == "example-1"


def test_a_fresh_runtime_goes_under_the_parent(checklist, content, tmp_path):
    parent = tmp_path / "runtimes"
    parent.mkdir()
    layout = assemble_runtime(checklist, "do-toy", content, parent=parent)
    assert layout.root.parent == parent


def test_an_entry_point_needs_a_schema(checklist, content, tmp_path):
    with pytest.raises(ValueError, match="schema.json"):
        assemble_runtime(checklist, "shared", content, root=tmp_path / "rt")


def test_an_unknown_entry_point_is_refused(checklist, content, tmp_path):
    with pytest.raises(ValueError, match="no SKILL.md"):
        assemble_runtime(checklist, "nope", content, root=tmp_path / "rt")


def test_a_missing_checklist_is_refused(tmp_path, content):
    with pytest.raises(FileNotFoundError):
        assemble_runtime(tmp_path / "nowhere", "do-toy", content, root=tmp_path / "rt")


def test_gold_in_the_content_is_refused_unless_excluded(checklist, content, tmp_path):
    (content.source_root / "checks").mkdir()
    (content.source_root / "checks" / "expected_output.json").write_text("{}", encoding="utf-8")
    root = tmp_path / "rt"
    with pytest.raises(ValueError, match="checks"):
        assemble_runtime(checklist, "do-toy", content, root=root)
    assert not root.exists(), "a refused assembly leaves nothing behind"

    excluded = ExampleContent(**{**vars(content), "exclude": ("checks",)})
    layout = assemble_runtime(checklist, "do-toy", excluded, root=root)
    assert not (layout.input_root / "checks").exists()


def test_the_runtime_session_removes_the_runtime(checklist, content, tmp_path):
    with runtime_session(checklist, "do-toy", content, root=tmp_path / "rt") as layout:
        assert layout.root.is_dir()
    assert not layout.root.exists()


# --- the orientation (`CLAUDE.md`) -------------------------------------------


def _sha256(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def orientation(tmp_path) -> Path:
    path = tmp_path / "review-orientation.md"
    path.write_bytes(b"# Manuscript review\n\nWrite a peer review.\r\n\xc3\xa9\n")
    return path


def test_the_default_orientation_is_the_template(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    template = AGENTIC_CLAUDE_TEMPLATE.read_bytes()
    assert layout.orientation_path.read_bytes() == template
    assert layout.orientation_source == "default"
    assert layout.orientation_sha256 == _sha256(template)


def test_the_default_orientation_names_each_providers_skill_tools(checklist, content, tmp_path):
    template = AGENTIC_CLAUDE_TEMPLATE.read_bytes()
    for provider in ("claude-sdk", "openai-sdk"):
        layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / provider, provider=provider)
        assert layout.orientation_path.read_bytes() == template, f"{provider}: the benchmarked text, unchanged"
        assert layout.orientation_source == "default"

    google = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "google", provider="google-sdk")
    text = google.orientation_path.read_text(encoding="utf-8")
    assert google.orientation_source == "default:CLAUDE-google-sdk.md"
    assert "`load_skill` and `load_skill_resource`" in text and "`Skill`" not in text
    assert google.orientation_sha256 == _sha256(google.orientation_path.read_bytes())
    # Only the tool names differ from the template.
    expected = template.decode("utf-8").replace(
        "exactly one tool, `Skill`,", "exactly two tools, `load_skill` and `load_skill_resource`,"
    ).replace("with the `Skill` tool", "with the `load_skill` tool")
    assert " ".join(text.split()) == " ".join(expected.split())

    with pytest.raises(ValueError, match="unknown provider"):
        assemble_runtime(checklist, "do-toy", content, root=tmp_path / "x", provider="nope")


def test_a_runtime_with_another_providers_default_orientation_is_refused(checklist, content, tmp_path):
    def never(parts, options):
        raise AssertionError("refused before anything is sent")

    skill_wording = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "a")
    with pytest.raises(ValueError, match="provider='google-sdk'"):
        asyncio.run(run_session(skill_wording, client=never, provider="google-sdk"))
    adk_wording = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "b", provider="google-sdk")
    with pytest.raises(ValueError, match="provider='openai-sdk'"):
        asyncio.run(run_session(adk_wording, client=never, provider="openai-sdk"))


def test_a_custom_orientation_is_copied_verbatim_and_recorded(checklist, content, orientation, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", orientation=orientation)
    assert layout.orientation_path == layout.root / "CLAUDE.md"
    assert layout.orientation_path.read_bytes() == orientation.read_bytes()
    assert layout.orientation_source == str(orientation)
    assert layout.orientation_sha256 == _sha256(orientation.read_bytes())

    client = _client({"result": json.dumps({"verdict": "pass"})})
    _, _, audit = asyncio.run(run_session(layout, client=client, provider="openai-sdk"))
    recorded = json.loads(audit.path.read_text(encoding="utf-8"))
    assert recorded["orientation"] == {
        "source": str(orientation), "sha256": _sha256(orientation.read_bytes()),
    }


def test_the_runtime_session_passes_the_orientation(checklist, content, orientation, tmp_path):
    with runtime_session(checklist, "do-toy", content, root=tmp_path / "rt", orientation=orientation) as layout:
        assert layout.orientation_path.read_bytes() == orientation.read_bytes()


def _symlink(tmp_path, orientation):
    link = tmp_path / "link.md"
    link.symlink_to(orientation)
    return link


@pytest.mark.parametrize("make, reason", [
    (lambda tmp_path, orientation: tmp_path / "absent.md", "does not exist"),
    (lambda tmp_path, orientation: tmp_path, "not a regular file"),
    (_symlink, "symbolic link"),
], ids=["missing", "directory", "symlink"])
def test_an_unusable_orientation_is_refused(checklist, content, orientation, tmp_path, make, reason):
    root = tmp_path / "rt"
    with pytest.raises(ValueError, match=reason):
        assemble_runtime(checklist, "do-toy", content, root=root, orientation=make(tmp_path, orientation))
    assert not root.exists(), "a refused assembly leaves nothing behind"


def test_the_cache_key_follows_the_orientation(checklist, content, orientation, tmp_path):
    def key(name, orientation=None):
        layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / name, orientation=orientation)
        return session_cache_key(layout, model="m", options=session_options(layout))

    assert key("a") == key("b")
    assert key("c", orientation) == key("d", orientation)
    assert key("e", orientation) != key("f")

    changed = tmp_path / "changed.md"
    changed.write_bytes(orientation.read_bytes() + b"One more line.\n")
    assert key("g", changed) != key("h", orientation)


# --- the instruction that opens the request ----------------------------------


REVIEW = "Write a peer review of the manuscript below, starting with `do-toy`."


def _sent(layout):
    sent = []

    async def client(parts, options):
        sent.extend(parts)
        yield {"result": json.dumps({"verdict": "pass"})}

    _, _, audit = asyncio.run(run_session(layout, client=client, provider="openai-sdk"))
    return sent, json.loads(audit.path.read_text(encoding="utf-8"))


def test_the_default_instruction_names_the_entry_point(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    expected = (
        "Apply the `do-toy` check to the example below, and answer with the "
        "structured output you were given a schema for."
    )
    sent, audit = _sent(layout)
    assert sent[0] == {"kind": "text", "text": expected}
    assert sent[1:] == list(layout.input_parts)
    assert audit["instruction"] == {"source": "default", "sha256": _sha256(expected.encode())}


def test_a_custom_instruction_is_sent_verbatim_and_recorded(checklist, content, tmp_path):
    with runtime_session(checklist, "do-toy", content, root=tmp_path / "rt", instruction=REVIEW) as layout:
        assert (layout.instruction, layout.instruction_source) == (REVIEW, "caller")
        assert layout.instruction_sha256 == _sha256(REVIEW.encode())
        sent, audit = _sent(layout)
    assert sent[0] == {"kind": "text", "text": REVIEW}
    assert audit["instruction"] == {"source": "caller", "sha256": _sha256(REVIEW.encode())}


@pytest.mark.parametrize("instruction", ["", "  \n", b"bytes"], ids=["empty", "blank", "bytes"])
def test_an_unusable_instruction_is_refused(checklist, content, tmp_path, instruction):
    root = tmp_path / "rt"
    with pytest.raises(ValueError, match="instruction"):
        assemble_runtime(checklist, "do-toy", content, root=root, instruction=instruction)
    assert not root.exists()


def test_the_cache_key_follows_the_instruction(checklist, content, tmp_path):
    def key(name, instruction=None):
        layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / name, instruction=instruction)
        return session_cache_key(layout, model="m", options=session_options(layout))

    assert key("a", REVIEW) == key("b", REVIEW)
    assert key("c", REVIEW) != key("d")
    assert key("e", REVIEW) != key("f", REVIEW + " Be brief.")


# --- the permission profile -------------------------------------------------


def test_the_session_has_one_tool_and_no_way_out(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    options = session_options(layout)
    assert options["tools"] == ["Skill"]
    assert options["allowed_tools"] == ["Skill"]
    assert options["permission_mode"] == "dontAsk"
    assert options["setting_sources"] == ["project"]
    assert {"Bash", "Agent", "WebFetch"} <= set(options["disallowed_tools"])
    assert set(options["disallowed_tools"]) == set(AGENTIC_FORBIDDEN_TOOLS)
    assert options["skills"] == sorted(_skills_in(layout))
    assert Path(options["env"]["CLAUDE_CONFIG_DIR"]).is_relative_to(layout.root)
    assert options["output_format"] == {"type": "json_schema", "schema": SCHEMA}


# --- the web, when the caller grants it --------------------------------------


class FakePubMedServer:
    """Stands in for a running `PubMedServer`: its URL and headers, and the
    record it would keep."""

    def __init__(self, root, url="http://127.0.0.1:9/mcp"):
        self.url, self.running, self.record_dir = url, True, Path(root) / "pubmed-records"

    def headers(self, session, date_limit=None):
        return {"mmqc-session": session, **({"mmqc-date-limit": date_limit} if date_limit else {})}

    def copy_record(self, session, destination):
        source = self.record_dir / session / "pubmed.jsonl"
        if not source.is_file():
            return False
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
        return True


def _web_layout(checklist, content, orientation, tmp_path, web, name="rt"):
    return assemble_runtime(checklist, "do-toy", content, root=tmp_path / name,
                            orientation=orientation, web=web)


def test_what_web_true_granted_is_granted_by_name_as_before(checklist, content, orientation, tmp_path):
    """G6: `web=True` is gone; its three names grant the set it had, options
    and all, so its cache keys hold (pinned in test_servers); Anthropic's
    server is `pubmed` inside the session."""
    plain = session_options(assemble_runtime(checklist, "do-toy", content, root=tmp_path / "a"))
    layout = _web_layout(checklist, content, orientation, tmp_path, ("WebSearch", "WebFetch", "pubmed-anthropic"), "b")
    assert layout.web == ("WebSearch", "WebFetch", "pubmed-anthropic")
    assert not layout.builtin_skills, "Anthropic's server brings no skill of ours"
    options = session_options(layout)
    assert options["tools"] == ["Skill", "WebSearch", "WebFetch"]
    assert options["allowed_tools"] == ["Skill", "WebSearch", "WebFetch", "mcp__pubmed"]
    assert set(options["disallowed_tools"]) == set(AGENTIC_FORBIDDEN_TOOLS) - {"WebSearch", "WebFetch"}
    assert options["mcp_servers"] == {"pubmed": {"type": "http", "url": "https://pubmed.mcp.claude.com/mcp"}}
    changed = {k for k in options if k not in ("cwd", "skills", "env") and options.get(k) != plain.get(k)}
    assert changed == {"tools", "allowed_tools", "disallowed_tools", "mcp_servers"}


def test_web_true_is_refused_naming_what_it_granted(checklist, content, orientation, tmp_path):
    with pytest.raises(ValueError, match=r"web=True was removed in mmqc-harness 0\.3\.0.*'WebSearch', 'WebFetch', "
                                         r"'pubmed-anthropic'.*'pubmed' and 'grounding'"):
        _web_layout(checklist, content, orientation, tmp_path, True)


def test_web_false_means_no_network_at_all(checklist, content, tmp_path):
    options = session_options(assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", web=False))
    assert options["tools"] == ["Skill"]
    assert options["allowed_tools"] == ["Skill"]
    assert "mcp_servers" not in options


def test_web_can_grant_our_pubmed_alone(checklist, content, orientation, tmp_path):
    from mmqc_harness.runtime import LOCAL_PUBMED_URL

    layout = _web_layout(checklist, content, orientation, tmp_path, ["pubmed"])
    options = session_options(layout)
    assert layout.web == ("pubmed",)
    assert options["tools"] == ["Skill"]
    assert options["allowed_tools"] == ["Skill", "mcp__pubmed"]
    assert set(options["disallowed_tools"]) == set(AGENTIC_FORBIDDEN_TOOLS)
    assert options["mcp_servers"] == {"pubmed": {"type": "http", "url": LOCAL_PUBMED_URL}}


def test_web_can_grant_search_and_fetch_without_pubmed(checklist, content, orientation, tmp_path):
    options = session_options(_web_layout(checklist, content, orientation, tmp_path, ("WebFetch", "WebSearch")))
    assert options["tools"] == ["Skill", "WebSearch", "WebFetch"]
    assert "mcp_servers" not in options


@pytest.mark.parametrize("web", [("nope",), "pubmed"], ids=["unknown", "bare-string"])
def test_an_unknown_network_capability_is_refused(checklist, content, orientation, tmp_path, web):
    with pytest.raises(ValueError, match="web="if isinstance(web, str) else "Unknown network capability"):
        _web_layout(checklist, content, orientation, tmp_path, web)


def test_the_web_needs_an_orientation_of_the_callers(checklist, content, tmp_path):
    root = tmp_path / "rt"
    for web in (("WebSearch", "WebFetch", "pubmed-anthropic"), ("pubmed-anthropic",), ("pubmed", "WebFetch")):
        with pytest.raises(ValueError, match="needs an orientation"):
            assemble_runtime(checklist, "do-toy", content, root=root, web=web)
        assert not root.exists()


def test_the_cache_key_follows_the_web_grant(checklist, content, orientation, tmp_path):
    def key(name, web):
        layout = _web_layout(checklist, content, orientation, tmp_path, web, name)
        return session_cache_key(layout, model="m", options=session_options(layout))

    assert key("a", False) == key("b", False)
    assert key("c", ("WebSearch", "WebFetch", "pubmed-anthropic")) == key("d", ("WebSearch", "WebFetch", "pubmed-anthropic"))
    assert key("e", ("WebSearch", "WebFetch", "pubmed-anthropic")) != key("f", False)
    assert key("g", ("pubmed",)) != key("h", ("WebSearch", "WebFetch", "pubmed-anthropic"))


def test_the_audit_records_the_web_grant(checklist, content, orientation, tmp_path):
    for web, recorded in ((False, []), (("WebSearch", "WebFetch", "pubmed-anthropic"), ["WebSearch", "WebFetch", "pubmed-anthropic"]),
                          (("pubmed",), ["pubmed"])):
        layout = _web_layout(checklist, content, orientation, tmp_path, web, f"rt-{len(recorded)}")
        client = _client({"result": json.dumps({"verdict": "pass"})})
        _, _, audit = asyncio.run(run_session(layout, client=client, provider="claude-sdk",
                                              pubmed=FakePubMedServer(tmp_path)))
        assert json.loads(audit.path.read_text(encoding="utf-8"))["web"] == recorded


def test_a_checklist_cannot_add_tools_or_servers(checklist, content, orientation, tmp_path):
    from mmqc_harness.runtime import effective_session_options

    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    options = effective_session_options(
        layout, {}, defaults={"tools": ["Skill", "WebSearch"], "mcp_servers": {"x": {"type": "http", "url": "u"}}},
    )
    assert options["tools"] == ["Skill"]
    assert "mcp_servers" not in options


@pytest.mark.parametrize("key", ["tools", "mcp_servers"])
def test_model_defaults_cannot_set_tools_or_servers(checklist, key):
    from mmqc_harness import load_model_defaults

    (checklist / "model-defaults.yaml").write_text(f"models: {{}}\nsession:\n  {key}: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match=f"may not set {key}"):
        load_model_defaults(checklist)


def test_the_web_tools_and_anthropic_s_pubmed_are_refused_off_claude_sdk(checklist, content, orientation, tmp_path):
    layout = _web_layout(checklist, content, orientation, tmp_path, ("pubmed-anthropic",))
    sent = []

    async def client(parts, options):
        sent.append(parts)
        yield {"result": json.dumps({"verdict": "pass"})}

    with pytest.raises(ValueError, match="cannot carry pubmed-anthropic|grants pubmed-anthropic"):
        asyncio.run(run_session(layout, client=client, provider="openai-sdk"))
    assert not sent, "refused before anything is sent"


def test_the_runtime_session_passes_the_web_grant(checklist, content, orientation, tmp_path):
    with runtime_session(checklist, "do-toy", content, root=tmp_path / "rt",
                         orientation=orientation, web=("WebSearch", "WebFetch", "pubmed-anthropic")) as layout:
        assert "mcp__pubmed" in session_options(layout)["allowed_tools"]


def test_the_content_renders_for_anthropic(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    blocks = render_anthropic(layout.input_parts, layout.root)
    assert blocks[0] == {"type": "text", "text": "Figure caption:\nA cell."}
    assert blocks[1]["type"] == "image"
    assert base64.b64decode(blocks[1]["source"]["data"]) == PNG


# --- running a session ------------------------------------------------------


def _client(*messages):
    async def client(parts, options):
        for message in messages:
            yield message

    return client


def _skill_call(name, use_id):
    return {"content": [{"name": "Skill", "input": {"skill": name}, "id": use_id}]}


def test_a_session_returns_its_validated_answer_and_its_trace(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    client = _client(
        _skill_call("check-a", "t1"),
        _skill_call("shared", "t2"),
        {"result": json.dumps({"verdict": "pass"})},
    )
    prediction, trace, audit = asyncio.run(run_session(layout, client=client, provider="openai-sdk"))
    assert prediction == {"verdict": "pass"}
    assert trace.invoked == ["check-a", "shared"]
    assert json.loads((layout.artifacts_root / "prediction.json").read_text()) == prediction


def test_an_answer_outside_the_schema_is_refused(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    client = _client({"result": json.dumps({"verdict": "maybe"})})
    with pytest.raises(ValueError):
        asyncio.run(run_session(layout, client=client, provider="openai-sdk"))


def test_a_prose_answer_is_refused(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    client = _client({"result": "I cannot answer within this schema."})
    with pytest.raises(ValueError, match="not JSON"):
        asyncio.run(run_session(layout, client=client, provider="openai-sdk"))


# --- the outcomes every host reports the same way ---------------------------


def _audit_outcome(layout):
    return json.loads((layout.artifacts_root / "intermediates" / "tool_audit.json").read_text())["outcome"]


@pytest.mark.parametrize("messages, outcome, reason", [
    ([{"num_turns": 3, "terminal_reason": "max_turns", "subtype": "error_max_turns"}], "no_answer", "max_turns"),
    ([{"num_turns": 3}], "no_answer", None),
    ([{"result": "```json\n{\"verdict\": \"pass\"}\n```", "num_turns": 1}], "invalid_answer", "not_json"),
    ([{"result": json.dumps({"verdict": "maybe"}), "num_turns": 1}], "invalid_answer", "schema"),
    ([{"num_turns": 4, "subtype": "error_max_structured_output_retries", "terminal_reason": "completed"}],
     "invalid_answer", "constraint"),
])
def test_a_session_without_a_usable_answer_fails_the_same_way_on_every_host(
    checklist, content, tmp_path, messages, outcome, reason
):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    with pytest.raises(AnswerFailure) as caught:
        asyncio.run(run_session(layout, client=_client(*messages), provider="openai-sdk"))
    assert isinstance(caught.value, ValueError), "callers that caught ValueError still do"
    assert (caught.value.outcome, caught.value.reason) == (outcome, reason)
    recorded = _audit_outcome(layout)
    assert (recorded["outcome"], recorded["reason"]) == (outcome, reason)
    assert recorded["detail"] == str(caught.value)[:500]
    if reason == "schema":
        assert (layout.artifacts_root / "prediction.json").is_file(), "kept for inspection"


def test_an_answer_is_recorded_as_the_outcome(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    asyncio.run(run_session(layout, client=_client({"result": json.dumps({"verdict": "pass"})}),
                            provider="openai-sdk"))
    assert _audit_outcome(layout) == {"outcome": "answer", "reason": None, "detail": None}


class _ResultMessage:
    """The Claude Agent SDK's end record, as far as `run_session` reads it."""

    def __init__(self, subtype, terminal_reason, result=None):
        self.subtype, self.terminal_reason, self.result = subtype, terminal_reason, result
        self.num_turns, self.is_error = 5, subtype != "success" or result is None


def _fake_claude_query(monkeypatch, record, error_subtype):
    sdk = pytest.importorskip("claude_agent_sdk")

    async def query(prompt, options):
        yield record
        if error_subtype is not None:
            raise sdk.ResultError("Claude Code returned an error result",
                                  data={"subtype": error_subtype, "is_error": True})

    monkeypatch.setattr(sdk, "query", query)
    return sdk


@pytest.mark.parametrize("subtype, terminal, outcome, reason", [
    ("error_max_structured_output_retries", "completed", "invalid_answer", "constraint"),
    ("error_max_turns", "max_turns", "no_answer", "max_turns"),
])
def test_a_claude_sdk_session_without_an_answer_is_an_outcome_not_a_crash(
    checklist, content, tmp_path, monkeypatch, subtype, terminal, outcome, reason
):
    _fake_claude_query(monkeypatch, _ResultMessage(subtype, terminal), subtype)
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    with pytest.raises(AnswerFailure) as caught:
        asyncio.run(run_session(layout, options=session_options(layout), provider="claude-sdk"))
    assert (caught.value.outcome, caught.value.reason) == (outcome, reason)


def test_a_claude_sdk_session_answers_through_its_end_record(checklist, content, tmp_path, monkeypatch):
    _fake_claude_query(monkeypatch, _ResultMessage("success", "completed", json.dumps({"verdict": "pass"})), None)
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    prediction, _, audit = asyncio.run(run_session(layout, options=session_options(layout), provider="claude-sdk"))
    assert prediction == {"verdict": "pass"}
    assert audit.outcome["outcome"] == "answer"
    assert audit.usage["subtype"] == "success"


def test_a_claude_sdk_api_error_is_still_raised(checklist, content, tmp_path, monkeypatch):
    sdk = _fake_claude_query(monkeypatch, _ResultMessage("success", "api_error", "API Error: 529"), "success")
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    with pytest.raises(sdk.ResultError):
        asyncio.run(run_session(layout, options=session_options(layout), provider="claude-sdk"))


# --- the OpenAI runtime -----------------------------------------------------


class _ScriptedOpenAI:
    """Stands in for `AsyncOpenAI`: replays one response per turn and keeps
    each request, as the API would have received it."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.requests = []
        self.closed = False
        api = self

        class _Responses:
            async def create(self, **request):
                api.requests.append(json.loads(json.dumps(request)))
                return api.turns.pop(0)

        self.responses = _Responses()

    async def close(self):
        self.closed = True


def _turn(index, *, calls=(), content=None):
    output = [{"type": "reasoning", "id": f"rs-{index}", "summary": [], "encrypted_content": "opaque"}]
    output += [
        {"type": "function_call", "id": f"fc-{index}-{n}", "call_id": f"call-{index}-{n}",
         "name": "Skill", "arguments": json.dumps({"name": name})}
        for n, name in enumerate(calls)
    ]
    if content is not None:
        output.append({"type": "message", "role": "assistant",
                       "content": [{"type": "output_text", "text": content}]})
    return {
        "id": f"resp-{index}",
        "model": "gpt-test-2026",
        "status": "completed",
        "usage": {"input_tokens": 100, "output_tokens": 10,
                  "input_tokens_details": {"cached_tokens": 40}},
        "output": output,
    }


# --- the OpenAI Agents SDK host (`openai-sdk`) ------------------------------


def _sdk_json(value):
    """A request as the API would receive it: SDK objects dumped, omitted
    parameters dropped."""
    from openai import Omit, NotGiven

    if isinstance(value, (Omit, NotGiven)):
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(exclude_none=True)
    if isinstance(value, dict):
        return {k: _sdk_json(v) for k, v in value.items()
                if not isinstance(v, (Omit, NotGiven)) and v is not None}
    if isinstance(value, (list, tuple)):
        return [_sdk_json(v) for v in value]
    return value


class _ScriptedSDKOpenAI(_ScriptedOpenAI):
    """`AsyncOpenAI` for the Agents SDK: the same replay, with each turn as
    the `Response` object the SDK reads."""

    def __init__(self, *turns):
        from openai.types.responses import Response

        super().__init__(*(Response.model_validate(_sdk_turn(t)) for t in turns))
        api = self

        class _Responses:
            async def create(self, **request):
                api.requests.append(_sdk_json(request))
                return api.turns.pop(0)

        self.responses = _Responses()


def _sdk_turn(turn):
    """A `_turn` with the fields a `Response` requires."""
    output = []
    for item in turn["output"]:
        item = dict(item)
        if item["type"] in ("function_call", "message"):
            item["status"] = "completed"
        if item["type"] == "message":
            item["id"] = f"msg-{turn['id']}"
            item["content"] = [{**part, "annotations": []} for part in item["content"]]
        output.append(item)
    usage = turn["usage"]
    return {
        **turn,
        "output": output,
        "created_at": 0, "object": "response", "parallel_tool_calls": True,
        "tool_choice": "auto", "tools": [],
        "usage": {**usage, "total_tokens": usage["input_tokens"] + usage["output_tokens"],
                  "input_tokens_details": {"cache_write_tokens": 0, **usage["input_tokens_details"]},
                  "output_tokens_details": {"reasoning_tokens": 0}},
    }


@pytest.fixture
def scripted_sdk(monkeypatch):
    pytest.importorskip("agents")
    import mmqc_harness.hosts.openai_sdk as openai_sdk

    made = []

    def install(*turns):
        api = _ScriptedSDKOpenAI(*turns)

        def make():
            made.append(api)
            return api

        monkeypatch.setattr(openai_sdk, "_make_api", make)
        return api

    install.made = made
    return install


def test_an_openai_sdk_session_discovers_skills_and_answers(checklist, content, tmp_path, scripted_sdk):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    api = scripted_sdk(
        _turn(1, calls=["do-toy"]),
        _turn(2, calls=["check-a", "extra"]),
        _turn(3, content=json.dumps({"verdict": "fail"})),
    )
    options = {**session_options(layout), "model": "gpt-test"}
    prediction, trace, audit = asyncio.run(run_session(layout, options=options, provider="openai-sdk"))

    assert prediction == {"verdict": "fail"}
    assert trace.invoked == ["do-toy", "check-a", "extra"]
    assert api.closed, "one client per session, closed at its end"

    first = api.requests[0]
    assert first["model"] == "gpt-test"
    assert first["store"] is False, "unpublished figures are not stored at OpenAI"
    assert "reasoning.encrypted_content" in first["include"]
    assert [t["name"] for t in first["tools"]] == ["Skill"]
    system, opening = first["instructions"], first["input"][0]["content"]
    assert "check-a, described unambiguously." in system
    assert "Look very closely." not in system, "a skill's body is sent only when it is invoked"
    assert "extra" not in system, "only the assembled closure is offered"
    assert opening[1]["type"] == "input_text" and opening[2]["type"] == "input_image"

    third = api.requests[2]["input"]
    reasoning = [m for m in third if m.get("type") == "reasoning"]
    assert reasoning and reasoning[0]["encrypted_content"] == "opaque", \
        "each turn's reasoning travels back with the conversation"
    answers = {m["call_id"]: m["output"] for m in third if m.get("type") == "function_call_output"}
    assert "Look very closely." in answers["call-2-0"]
    assert answers["call-2-1"].startswith("No skill named 'extra'")

    assert audit.session_info["tools"] == ["Skill"]
    assert audit.session_info["skills"] == ["check-a", "do-toy", "shared"]
    assert audit.session_info["source"] == "configured", "not read back from the SDK, and says so"
    assert audit.usage["num_turns"] == 3
    assert audit.usage["usage"]["input_tokens"] == 300
    assert audit.usage["usage"]["cache_read_input_tokens"] == 120
    assert audit.usage["model_usage"]["gpt-test-2026"]["output_tokens"] == 30
    assert "total_cost_usd" not in audit.usage, "an unreported cost must not look like a free run"
    assert [t["model"] for t in audit.turns] == ["gpt-test-2026"] * 3, \
        "the model that answered, not the one requested"
    assert [t["usage"]["input_tokens"] for t in audit.turns] == [100] * 3


def test_an_openai_sdk_tool_call_denied_by_the_operator_runs_nothing(
    checklist, content, tmp_path, scripted_sdk
):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    api = scripted_sdk(_turn(1, calls=["check-a"]), _turn(2, content=json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gpt-test"}
    _, trace, audit = asyncio.run(run_session(
        layout, options=options, provider="openai-sdk",
        approver=lambda name, tool_input: (False, "not today")))

    answer = [m for m in api.requests[1]["input"] if m.get("type") == "function_call_output"][0]["output"]
    assert answer == "Denied: not today"
    assert [e["decision"] for e in audit.entries] == ["deny"]
    assert [e["tool_use_id"] for e in audit.entries] == ["call-1-0"], "the hook sees the model's call id"


def test_an_openai_sdk_session_that_never_answers_is_refused(checklist, content, tmp_path, scripted_sdk):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    api = scripted_sdk(*(_turn(n, calls=["shared"]) for n in range(3)))
    options = {**session_options(layout), "model": "gpt-test", "max_turns": 2}
    with pytest.raises(ValueError, match="no structured result"):
        asyncio.run(run_session(layout, options=options, provider="openai-sdk"))
    assert len(api.requests) == 2
    assert api.closed
    audit = json.loads((layout.artifacts_root / "intermediates" / "tool_audit.json").read_text())
    assert audit["usage"]["terminal_reason"] == "max_turns"
    assert (audit["outcome"]["outcome"], audit["outcome"]["reason"]) == ("no_answer", "max_turns")
    assert len(audit["turns"]) == 2, "the turns taken are kept"


def test_an_openai_sdk_answer_that_is_not_json_is_an_invalid_answer(checklist, content, tmp_path, scripted_sdk):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    scripted_sdk(_turn(1, content="The panel shows no error bars."))
    options = {**session_options(layout), "model": "gpt-test"}
    with pytest.raises(AnswerFailure) as caught:
        asyncio.run(run_session(layout, options=options, provider="openai-sdk"))
    assert (caught.value.outcome, caught.value.reason) == ("invalid_answer", "not_json")


def test_an_openai_sdk_session_sends_the_reasoning_effort_it_is_given(
    checklist, content, tmp_path, scripted_sdk
):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    answer = json.dumps({"verdict": "pass"})
    options = {**session_options(layout), "model": "gpt-test"}
    plain = scripted_sdk(_turn(1, content=answer))
    asyncio.run(run_session(layout, options=options, provider="openai-sdk"))
    high = scripted_sdk(_turn(2, content=answer))
    _, _, audit = asyncio.run(run_session(
        layout, options={**options, "reasoning_effort": "high"}, provider="openai-sdk"))

    assert "effort" not in (plain.requests[0].get("reasoning") or {}), "no effort given: the model's own default"
    assert high.requests[0]["reasoning"]["effort"] == "high"
    assert audit.session_info["reasoning_effort"] == "high"
    assert len(scripted_sdk.made) == 2, "a client per session, each in its own event loop"


def test_an_openai_sdk_session_is_not_traced(checklist, content, tmp_path, scripted_sdk):
    from agents import add_trace_processor
    from agents.tracing.processor_interface import TracingProcessor

    seen = []

    class _Seen(TracingProcessor):
        def on_trace_start(self, trace): seen.append(trace)
        def on_trace_end(self, trace): pass
        def on_span_start(self, span): seen.append(span)
        def on_span_end(self, span): pass
        def shutdown(self): pass
        def force_flush(self): pass

    add_trace_processor(_Seen())
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    scripted_sdk(_turn(1, calls=["do-toy"]), _turn(2, content=json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gpt-test"}
    asyncio.run(run_session(layout, options=options, provider="openai-sdk"))
    assert seen == [], "a session would otherwise be exported to OpenAI's trace store"


def test_an_openai_sdk_session_constrains_its_answer_to_the_schema(checklist, content, tmp_path, scripted_sdk):
    from mmqc_harness.hosts.openai_sdk import _is_strict_compatible

    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    api = scripted_sdk(_turn(1, calls=["do-toy"]), _turn(2, content=json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gpt-test"}
    prediction, _, audit = asyncio.run(run_session(layout, options=options, provider="openai-sdk"))

    schema = _leaf_schema(layout)
    for request in api.requests:
        assert request["text"]["format"] == {
            "type": "json_schema", "name": "final_output", "schema": schema,  # the SDK's name
            "strict": _is_strict_compatible(schema),
        }, "the schema on every turn, beside the Skill tool"
        assert [tool["name"] for tool in request["tools"]] == ["Skill"]
    assert prediction == {"verdict": "pass"}
    assert audit.outcome["outcome"] == "answer"


def test_an_openai_sdk_refusal_is_no_answer(checklist, content, tmp_path, scripted_sdk):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    refusal = _turn(1)
    refusal["output"].append({"type": "message", "role": "assistant",
                              "content": [{"type": "refusal", "refusal": "I cannot help with that."}]})
    scripted_sdk(refusal)
    options = {**session_options(layout), "model": "gpt-test"}
    with pytest.raises(AnswerFailure) as caught:
        asyncio.run(run_session(layout, options=options, provider="openai-sdk"))
    assert (caught.value.outcome, caught.value.reason) == ("no_answer", "refusal")
    audit = json.loads((layout.artifacts_root / "intermediates" / "tool_audit.json").read_text())
    assert audit["events"] == [{"subtype": "refusal",
                                "data": json.dumps({"refusal": "I cannot help with that."})}]


def test_an_openai_sdk_session_needs_a_model(checklist, content, tmp_path, scripted_sdk):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    scripted_sdk()
    with pytest.raises(ValueError, match="needs `model`"):
        asyncio.run(run_session(layout, provider="openai-sdk"))


# --- Google's ADK host (`google-sdk`) ----------------------------------------


def _gemini_turn(index, *, calls=(), content=None, model="gemini-test-2026"):
    """One model response: `load_skill` calls, or a final text."""
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    parts = [types.Part(function_call=types.FunctionCall(
                id=f"call-{index}-{n}", name="load_skill", args={"skill_name": name}))
             for n, name in enumerate(calls)]
    if content is not None:
        parts.append(types.Part(text=content))
    return LlmResponse(
        content=types.Content(role="model", parts=parts),
        model_version=model,
        finish_reason=types.FinishReason.STOP,
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=100, candidates_token_count=10,
            thoughts_token_count=5, cached_content_token_count=40),
    )


@pytest.fixture
def scripted_gemini(monkeypatch):
    """Stands in for ADK's `Gemini` model: replays one response per call and
    keeps each request, under the real runner and `SkillToolset`."""
    pytest.importorskip("google.adk")
    from google.adk.models.base_llm import BaseLlm

    import mmqc_harness.hosts.google_sdk as google_sdk

    class _Scripted(BaseLlm):
        turns: list = []
        requests: list = []

        async def generate_content_async(self, llm_request, stream=False):
            self.requests.append(llm_request.model_copy(deep=True))
            yield self.turns.pop(0)

    def install(*turns):
        model = _Scripted(model="gemini-test", turns=list(turns), requests=[])
        monkeypatch.setattr(google_sdk, "_make_model", lambda name: model)
        return model

    return install


def _declared(request):
    return sorted(d.name for t in (request.config.tools or []) for d in (t.function_declarations or []))


def _function_responses(request):
    return {p.function_response.id: p.function_response.response
            for c in request.contents for p in (c.parts or []) if p.function_response}


def test_a_google_sdk_session_loads_skills_with_adk_and_answers(checklist, content, tmp_path, scripted_gemini):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", provider="google-sdk")
    model = scripted_gemini(
        _gemini_turn(1, calls=["do-toy"]),
        _gemini_turn(2, calls=["check-a", "extra"]),
        _gemini_turn(3, content=json.dumps({"verdict": "fail"})),
    )
    options = {**session_options(layout), "model": "gemini-test"}
    prediction, trace, audit = asyncio.run(run_session(layout, options=options, provider="google-sdk"))

    assert prediction == {"verdict": "fail"}
    assert trace.invoked == ["do-toy", "check-a", "extra"], "load_skill calls are the trace"

    first = model.requests[0]
    assert _declared(first) == ["load_skill", "load_skill_resource"], "no run_skill_script"
    system = "".join(p.text or "" for p in first.config.system_instruction.parts) \
        if hasattr(first.config.system_instruction, "parts") else str(first.config.system_instruction)
    assert layout.orientation_sha256 and "check-a, described unambiguously." in system, \
        "the catalogue is in the instruction (eager discovery)"
    assert "Look very closely." not in system, "a skill's body is sent only when it is loaded"
    assert "extra" not in system, "only the assembled closure is offered"
    assert "exactly two tools, `load_skill` and `load_skill_resource`" in system, \
        "the google-sdk orientation names ADK's tools"
    assert "`Skill`" not in system, "no tool the session does not have"
    opening = first.contents[0].parts
    assert opening[1].text and opening[2].inline_data.mime_type == "image/png"

    third = _function_responses(model.requests[2])
    assert "Look very closely." in json.dumps(third["call-2-0"])
    assert "extra" in json.dumps(third["call-2-1"]) and "Look" not in json.dumps(third["call-2-1"])

    assert audit.session_info["tools"] == ["load_skill", "load_skill_resource"]
    assert audit.session_info["skills"] == ["check-a", "do-toy", "shared"]
    assert audit.session_info["source"] == "configured"
    assert audit.usage["num_turns"] == 3
    assert audit.usage["usage"]["input_tokens"] == 300
    assert audit.usage["usage"]["output_tokens"] == 45, "answer and thinking tokens"
    assert audit.usage["usage"]["reasoning_tokens"] == 15
    assert audit.usage["usage"]["cache_read_input_tokens"] == 120
    assert "total_cost_usd" not in audit.usage, "an unreported cost must not look like a free run"
    assert [t["model"] for t in audit.turns] == ["gemini-test-2026"] * 3, \
        "the model that answered, not the one requested"
    assert [e["tool_use_id"] for e in audit.entries] == ["call-1-0", "call-2-0", "call-2-1"]


def test_a_google_sdk_tool_call_denied_by_the_operator_runs_nothing(
    checklist, content, tmp_path, scripted_gemini
):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", provider="google-sdk")
    model = scripted_gemini(_gemini_turn(1, calls=["check-a"]),
                            _gemini_turn(2, content=json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gemini-test"}
    _, _, audit = asyncio.run(run_session(
        layout, options=options, provider="google-sdk",
        approver=lambda name, tool_input: (False, "not today")))

    assert _function_responses(model.requests[1])["call-1-0"] == {"error": "Denied: not today"}
    assert [e["decision"] for e in audit.entries] == ["deny"]


def test_a_google_sdk_session_that_never_answers_is_refused(checklist, content, tmp_path, scripted_gemini):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", provider="google-sdk")
    model = scripted_gemini(*(_gemini_turn(n, calls=["shared"]) for n in range(4)))
    options = {**session_options(layout), "model": "gemini-test", "max_turns": 2}
    with pytest.raises(ValueError, match="no structured result"):
        asyncio.run(run_session(layout, options=options, provider="google-sdk"))
    assert len(model.requests) == 2
    audit = json.loads((layout.artifacts_root / "intermediates" / "tool_audit.json").read_text())
    assert audit["usage"]["terminal_reason"] == "max_turns"
    assert (audit["outcome"]["outcome"], audit["outcome"]["reason"]) == ("no_answer", "max_turns")
    assert len(audit["turns"]) == 2, "the turns taken are kept"
    assert audit["events"] and "limit of `2`" in audit["events"][0]["data"], "ADK's report, as an event"


def test_a_google_sdk_answer_that_is_not_json_is_an_invalid_answer(checklist, content, tmp_path, scripted_gemini):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", provider="google-sdk")
    scripted_gemini(_gemini_turn(1, content='```json\n{"verdict": "pass"}\n```'))
    options = {**session_options(layout), "model": "gemini-test"}
    with pytest.raises(AnswerFailure) as caught:
        asyncio.run(run_session(layout, options=options, provider="google-sdk"))
    assert (caught.value.outcome, caught.value.reason) == ("invalid_answer", "not_json")


def test_a_google_sdk_session_sends_the_thinking_level_it_is_given(
    checklist, content, tmp_path, scripted_gemini
):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", provider="google-sdk")
    answer = json.dumps({"verdict": "pass"})
    options = {**session_options(layout), "model": "gemini-test"}
    plain = scripted_gemini(_gemini_turn(1, content=answer))
    asyncio.run(run_session(layout, options=options, provider="google-sdk"))
    low = scripted_gemini(_gemini_turn(2, content=answer))
    _, _, audit = asyncio.run(run_session(
        layout, options={**options, "reasoning_effort": "low"}, provider="google-sdk"))

    assert plain.requests[0].config.thinking_config is None, "no level given: the model's own default"
    assert str(low.requests[0].config.thinking_config.thinking_level).lower().endswith("low")
    assert audit.session_info["reasoning_effort"] == "low"


def test_a_google_sdk_orientation_is_sent_literally(checklist, content, tmp_path, scripted_gemini):
    orientation = tmp_path / "braces.md"
    orientation.write_text("Answer as {verdict: ...}; keep {name} as written.\n", encoding="utf-8")
    model = scripted_gemini(_gemini_turn(1, content=json.dumps({"verdict": "pass"})))
    with runtime_session(checklist, "do-toy", content, root=tmp_path / "rt",
                         orientation=orientation) as layout:
        options = {**session_options(layout), "model": "gemini-test"}
        asyncio.run(run_session(layout, options=options, provider="google-sdk"))
    system = model.requests[0].config.system_instruction
    text = "".join(p.text or "" for p in system.parts) if hasattr(system, "parts") else str(system)
    assert "{verdict: ...}; keep {name} as written." in text, "ADK substitutes braces in `instruction`"


def test_a_google_sdk_session_constrains_its_answer_with_gemini_s_own_schema(
    checklist, content, tmp_path, scripted_gemini
):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", provider="google-sdk")
    model = scripted_gemini(_gemini_turn(1, calls=["do-toy"]),
                            _gemini_turn(2, content=json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gemini-test"}
    prediction, _, audit = asyncio.run(run_session(layout, options=options, provider="google-sdk"))

    for request in model.requests:
        assert request.config.response_json_schema == _leaf_schema(layout)
        assert request.config.response_mime_type == "application/json"
        assert request.config.response_schema is None
        assert _declared(request) == ["load_skill", "load_skill_resource"], \
            "no set_model_response: ADK's own route does not send the schema on AI Studio"
    assert prediction == {"verdict": "pass"}
    assert audit.outcome["outcome"] == "answer"


def test_a_google_sdk_session_needs_a_model(checklist, content, tmp_path, scripted_gemini):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", provider="google-sdk")
    scripted_gemini()
    with pytest.raises(ValueError, match="needs `model`"):
        asyncio.run(run_session(layout, provider="google-sdk"))


# --- a figure as the model receives it --------------------------------------


@pytest.fixture
def large_figure(tmp_path) -> Path:
    """A PNG wider than the figure limit, so the builder has to downscale."""
    from PIL import Image

    path = tmp_path / "large.png"
    Image.new("RGB", (3000, 1200), "white").save(path)
    return path


def test_the_builder_converts_once(large_figure):
    """The bytes sent are `convert_to_bounded_jpeg`'s, not a re-encode of them."""
    from mmqc_utils import convert_to_bounded_jpeg
    from mmqc_harness import figure_image_part
    from mmqc_harness.content import (
        FIGURE_JPEG_QUALITY, FIGURE_MAX_DIMENSION, FIGURE_RASTERIZATION_DPI)

    part = figure_image_part(large_figure)
    once = convert_to_bounded_jpeg(
        large_figure, rasterization_dpi=FIGURE_RASTERIZATION_DPI,
        max_dimension=FIGURE_MAX_DIMENSION, compression_quality=FIGURE_JPEG_QUALITY)
    assert part == {"kind": "image", "media_type": "image/jpeg", "data": once}
    assert figure_image_part(large_figure)["data"] == once, "deterministic"


def test_the_builder_bounds_the_figure(large_figure):
    from PIL import Image
    import io

    from mmqc_harness import figure_parts

    caption, image = figure_parts(large_figure, "A wide figure.")
    assert caption == {"kind": "text", "text": "Figure caption:\nA wide figure."}
    with Image.open(io.BytesIO(image["data"])) as decoded:
        assert decoded.format == "JPEG"
        assert max(decoded.size) == 2048


def _inline(content: ExampleContent) -> ExampleContent:
    parts = (content.parts[0], {"kind": "image", "media_type": "image/png", "data": PNG})
    return ExampleContent(**{**vars(content), "parts": parts})


def test_an_image_carrying_its_bytes_is_sent_not_staged(checklist, content, tmp_path):
    (content.source_root / "figure.png").unlink()
    layout = assemble_runtime(checklist, "do-toy", _inline(content), root=tmp_path / "rt")
    assert layout.input_parts[1]["data"] == PNG
    assert not list(layout.input_root.glob("*.png")), "nothing derived is written in"
    block = render_anthropic(layout.input_parts, layout.root)[1]
    assert block["source"]["media_type"] == "image/png"
    assert base64.b64decode(block["source"]["data"]) == PNG


def test_an_image_part_names_a_file_or_carries_bytes_not_both(tmp_path):
    from mmqc_harness.render import image_bytes

    with pytest.raises(ValueError, match="exactly one"):
        image_bytes({"kind": "image", "path": "a.png", "data": PNG,
                     "media_type": "image/png"}, tmp_path)
    with pytest.raises(ValueError, match="exactly one"):
        image_bytes({"kind": "image"}, tmp_path)
    with pytest.raises(ValueError, match="media_type"):
        image_bytes({"kind": "image", "data": PNG}, tmp_path)


@pytest.mark.parametrize("inline", [False, True], ids=["staged", "inline"])
def test_the_session_records_what_the_model_was_shown(checklist, content, tmp_path, inline):
    import hashlib

    example = _inline(content) if inline else content
    layout = assemble_runtime(checklist, "do-toy", example, root=tmp_path / "rt")
    client = _client({"result": json.dumps({"verdict": "pass"})})
    _, _, audit = asyncio.run(run_session(layout, client=client, provider="openai-sdk"))
    assert audit.inputs == [{
        "kind": "image",
        "part": 1,
        "source": "inline" if inline else "input/figure.png",
        "media_type": "image/png",
        "bytes": len(PNG),
        "sha256": hashlib.sha256(PNG).hexdigest(),
        "dimensions": [1, 1],
    }]
    recorded = json.loads(audit.path.read_text(encoding="utf-8"))
    assert recorded["inputs"] == audit.inputs


# --- a PDF the provider reads itself -----------------------------------------

# A one-page PDF, empty but well formed: enough for every check on this side,
# which never opens the document -- the provider does.
PDF = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF\n"
)


def _with_pdf(content: ExampleContent, *, inline: bool) -> ExampleContent:
    if inline:
        part = {"kind": "document", "media_type": "application/pdf", "data": PDF}
    else:
        (content.source_root / "manuscript.pdf").write_bytes(PDF)
        part = {"kind": "document", "path": "manuscript.pdf"}
    parts = ({"kind": "text", "text": "The manuscript:"}, part)
    return ExampleContent(**{**vars(content), "parts": parts})


@pytest.mark.parametrize("inline", [False, True], ids=["staged", "inline"])
def test_a_pdf_is_sent_as_a_document_block(checklist, content, tmp_path, inline):
    layout = assemble_runtime(checklist, "do-toy", _with_pdf(content, inline=inline), root=tmp_path / "rt")
    if not inline:
        assert layout.input_parts[1] == {"kind": "document", "path": "input/manuscript.pdf"}
    block = render_anthropic(layout.input_parts, layout.root)[1]
    assert block["type"] == "document"
    assert block["source"]["type"] == "base64"
    assert block["source"]["media_type"] == "application/pdf"
    assert base64.b64decode(block["source"]["data"]) == PDF


@pytest.mark.parametrize("inline", [False, True], ids=["staged", "inline"])
def test_a_pdf_is_sent_to_openai_as_a_file_part(checklist, content, tmp_path, inline):
    from mmqc_harness.render import render_openai

    layout = assemble_runtime(checklist, "do-toy", _with_pdf(content, inline=inline), root=tmp_path / "rt")
    part = render_openai(layout.input_parts, layout.root)[1]
    assert part["type"] == "file"
    assert part["file"]["filename"] == ("document-1.pdf" if inline else "manuscript.pdf")
    prefix = "data:application/pdf;base64,"
    assert part["file"]["file_data"].startswith(prefix)
    assert base64.b64decode(part["file"]["file_data"][len(prefix):]) == PDF


def test_only_a_pdf_is_a_document(tmp_path):
    from mmqc_harness.render import document_bytes

    with pytest.raises(ValueError, match="is a PDF"):
        document_bytes({"kind": "document", "media_type": "text/html", "data": b"<p>"}, tmp_path)
    with pytest.raises(ValueError, match="do not open as a PDF"):
        document_bytes({"kind": "document", "media_type": "application/pdf", "data": PNG}, tmp_path)
    (tmp_path / "figure.png").write_bytes(PNG)
    with pytest.raises(ValueError, match="is a PDF"):
        document_bytes({"kind": "document", "path": "figure.png"}, tmp_path)
    with pytest.raises(ValueError, match="exactly one"):
        document_bytes({"kind": "document"}, tmp_path)


@pytest.mark.parametrize("inline", [False, True], ids=["staged", "inline"])
def test_the_session_records_the_pdf_it_sent(checklist, content, tmp_path, inline):
    import hashlib

    layout = assemble_runtime(checklist, "do-toy", _with_pdf(content, inline=inline), root=tmp_path / "rt")
    client = _client({"result": json.dumps({"verdict": "pass"})})
    _, _, audit = asyncio.run(run_session(layout, client=client, provider="openai-sdk"))
    assert audit.inputs == [{
        "kind": "document",
        "part": 1,
        "source": "inline" if inline else "input/manuscript.pdf",
        "media_type": "application/pdf",
        "bytes": len(PDF),
        "sha256": hashlib.sha256(PDF).hexdigest(),
    }]


def test_a_pdf_the_cli_would_drop_is_refused(checklist, content, tmp_path, monkeypatch):
    from mmqc_harness.hosts import claude_sdk

    monkeypatch.setattr(claude_sdk, "MAX_DOCUMENT_BYTES", len(PDF) - 1)
    layout = assemble_runtime(checklist, "do-toy", _with_pdf(content, inline=True), root=tmp_path / "rt")
    sent = []

    async def client(parts, options):
        sent.append(parts)
        yield {"result": json.dumps({"verdict": "pass"})}

    with pytest.raises(ValueError, match="dropped without notice"):
        asyncio.run(run_session(layout, client=client, provider="claude-sdk"))
    assert not sent, "refused before anything is sent"


def test_the_cli_ceiling_is_on_the_message_not_each_document(checklist, content, tmp_path, monkeypatch):
    from mmqc_harness.hosts import claude_sdk

    # Each PDF is under the ceiling; the two together are not.
    monkeypatch.setattr(claude_sdk, "MAX_DOCUMENT_BYTES", len(PDF) + len(PDF) // 2)
    example = _with_pdf(content, inline=True)
    example = ExampleContent(**{**vars(example), "parts": example.parts + (example.parts[1],)})
    layout = assemble_runtime(checklist, "do-toy", example, root=tmp_path / "rt")
    client = _client({"result": json.dumps({"verdict": "pass"})})
    with pytest.raises(ValueError, match="in all would be dropped"):
        asyncio.run(run_session(layout, client=client, provider="claude-sdk"))


def test_images_alone_are_not_held_to_the_cli_ceiling(checklist, content, tmp_path, monkeypatch):
    from mmqc_harness.hosts import claude_sdk

    monkeypatch.setattr(claude_sdk, "MAX_DOCUMENT_BYTES", 0)
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    client = _client({"result": json.dumps({"verdict": "pass"})})
    prediction, _, _ = asyncio.run(run_session(layout, client=client, provider="claude-sdk"))
    assert prediction == {"verdict": "pass"}


def test_an_openai_sdk_session_sends_the_pdf_as_an_input_file(
    checklist, content, tmp_path, scripted_sdk, monkeypatch
):
    from mmqc_harness.hosts import claude_sdk

    monkeypatch.setattr(claude_sdk, "MAX_DOCUMENT_BYTES", len(PDF) - 1)
    layout = assemble_runtime(checklist, "do-toy", _with_pdf(content, inline=True), root=tmp_path / "rt")
    api = scripted_sdk(_turn(1, content=json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gpt-test"}
    prediction, _, _ = asyncio.run(run_session(layout, options=options, provider="openai-sdk"))

    assert prediction == {"verdict": "pass"}, "the CLI's ceiling is not the API's"
    sent = api.requests[0]["input"][0]["content"]
    assert [p["type"] for p in sent[1:]] == ["input_text", "input_file"]
    assert sent[2]["filename"].endswith(".pdf")
    prefix = "data:application/pdf;base64,"
    assert base64.b64decode(sent[2]["file_data"][len(prefix):]) == PDF


def test_the_cache_key_follows_an_inline_pdf(checklist, content, tmp_path):
    def key(data, name):
        example = _with_pdf(content, inline=True)
        parts = (example.parts[0], {**example.parts[1], "data": data})
        example = ExampleContent(**{**vars(example), "parts": parts})
        layout = assemble_runtime(checklist, "do-toy", example, root=tmp_path / name)
        return session_cache_key(layout, model="m", options=session_options(layout))

    same = key(PDF, "a")
    assert same == key(PDF, "b")
    assert same != key(PDF + b"%changed\n", "c")


# --- publishing a production checklist, and loading it back ------------------


class _Store:
    """A prompt store with Langfuse's shape: create_prompt, get_prompt."""

    def __init__(self):
        self.prompts = {}

    def create_prompt(self, *, name, prompt, config, labels, tags, type):
        self.prompts[name] = {"prompt": prompt, "config": json.loads(json.dumps(config)), "labels": labels}

    def get_prompt(self, name, *, label):
        from types import SimpleNamespace

        stored = self.prompts[name]
        assert label in stored["labels"]
        return SimpleNamespace(prompt=stored["prompt"], config=stored["config"])


@pytest.fixture
def production(checklist) -> Path:
    """The toy checklist made production-ready: nothing pinned goes unreached."""
    import shutil

    shutil.rmtree(checklist / "extra")
    (checklist / "version-manifest.yaml").write_text(
        "checklist: toy\nskills:\n  do-toy: v1\n  check-a: v2\n  shared: v1\n", encoding="utf-8")
    (checklist / "model-defaults.yaml").write_text(
        "models:\n  claude-sdk: claude-sonnet-5-5\nsession:\n  max_turns: 40\n", encoding="utf-8")
    return checklist


def _published(production) -> _Store:
    from mmqc_harness.publication import skill_payloads

    store = _Store()
    for payload in skill_payloads(production):
        store.create_prompt(**payload)
    return store


def test_a_production_checklist_has_one_entry_point_and_reaches_every_pin(checklist, production):
    from mmqc_harness.publication import production_entry_point

    assert production_entry_point(production) == "do-toy"


def test_an_unreached_pinned_skill_is_refused(checklist):
    from mmqc_harness.publication import production_entry_point

    with pytest.raises(ValueError, match="entry point"):
        production_entry_point(checklist)          # `extra` is a second root


def test_versions_may_vary_prose_but_not_topology(production):
    from mmqc_harness.publication import production_entry_point

    _skill(production, "check-a", "v3", prose="Look elsewhere.")   # calls nothing
    with pytest.raises(ValueError, match="topology"):
        production_entry_point(production)


def test_one_prompt_per_pinned_skill(production):
    from mmqc_harness.publication import skill_payloads

    payloads = {p["name"]: p for p in skill_payloads(production)}
    assert set(payloads) == {"skills/toy/do-toy", "skills/toy/check-a", "skills/toy/shared"}
    entry, leaf, shared = (payloads[f"skills/toy/{n}"] for n in ("do-toy", "check-a", "shared"))
    assert [entry["tags"], leaf["tags"], shared["tags"]] == [["entry"], ["leaf"], ["shared"]]
    assert all(p["labels"] == ["production"] for p in payloads.values())
    assert leaf["prompt"] == (production / "check-a" / "v2" / "SKILL.md").read_text(encoding="utf-8")
    assert leaf["config"]["schema"]["format"]["schema"] == SCHEMA
    assert "schema" not in shared["config"]
    assert entry["config"]["model-defaults"]["session"]["max_turns"] == 40
    assert len({p["config"]["skill"]["release"] for p in payloads.values()}) == 1


def test_the_published_checklist_loads_back_byte_identical(production, content, tmp_path):
    from mmqc_harness.publication import load_published_checklist

    loaded = load_published_checklist(_published(production), "toy", "do-toy", tmp_path / "from-store")
    for name, version in (("do-toy", "v1"), ("check-a", "v2"), ("shared", "v1")):
        assert (loaded / name / version / "SKILL.md").read_bytes() == \
            (production / name / version / "SKILL.md").read_bytes()
    assert json.loads((loaded / "check-a" / "schema.json").read_text()) == \
        json.loads((production / "check-a" / "schema.json").read_text())
    assert not (loaded / "check-a" / "v1").exists(), "only the published version"
    layout = assemble_runtime(loaded, "do-toy", content, root=tmp_path / "rt")
    assert {p.parent.name for p in layout.skills_root.glob("*/SKILL.md")} == {"do-toy", "check-a", "shared"}
    assert "very closely" in (layout.skills_root / "check-a" / "SKILL.md").read_text()


def test_a_mixed_release_is_refused(production, tmp_path):
    from mmqc_harness.publication import load_published_checklist

    store = _published(production)
    store.prompts["skills/toy/shared"]["config"]["skill"]["release"] = "an-older-release"
    with pytest.raises(ValueError, match="releases"):
        load_published_checklist(store, "toy", "do-toy", tmp_path / "from-store")


def test_text_that_does_not_match_its_hash_is_refused(production, tmp_path):
    from mmqc_harness.publication import load_published_checklist

    store = _published(production)
    store.prompts["skills/toy/check-a"]["prompt"] += "\nOne more instruction.\n"
    with pytest.raises(ValueError, match="content hash"):
        load_published_checklist(store, "toy", "do-toy", tmp_path / "from-store")


# --- mmqc-skills: pull, verify, status ---------------------------------------


def _skills_cli(argv, store):
    from mmqc_harness.cli import main

    return main(argv, client_factory=lambda: store)


def _republish(production, store, prose):
    _skill(production, "check-a", "v2", requires=("shared",), prose=prose)
    for payload in __import__("mmqc_harness.publication", fromlist=["x"]).skill_payloads(production):
        store.create_prompt(**payload)


def test_pull_writes_a_verified_copy_and_is_idempotent(production, tmp_path, capsys):
    store, dest = _published(production), tmp_path / "skills"
    assert _skills_cli(["pull", "toy", "--entry", "do-toy", "--dest", str(dest)], store) == 0
    assert "updated to release" in capsys.readouterr().out
    record = json.loads((dest / "toy" / "release.json").read_text())
    assert set(record["skills"]) == {"do-toy", "check-a", "shared"}
    assert _skills_cli(["verify", str(dest / "toy")], store) == 0
    assert _skills_cli(["pull", "toy", "--entry", "do-toy", "--dest", str(dest)], store) == 0
    assert "already at release" in capsys.readouterr().out
    assert not list(dest.glob(".toy.*")), "no staging or previous copy left behind"


def test_status_and_pull_follow_a_new_release(production, tmp_path, capsys):
    store, dest = _published(production), tmp_path / "skills"
    _skills_cli(["pull", "toy", "--entry", "do-toy", "--dest", str(dest)], store)
    assert _skills_cli(["status", str(dest / "toy")], store) == 0
    _republish(production, store, "Look more closely still.")
    assert _skills_cli(["status", str(dest / "toy")], store) == 1
    assert "pull to update" in capsys.readouterr().out
    assert _skills_cli(["pull", "toy", "--entry", "do-toy", "--dest", str(dest)], store) == 0
    assert "more closely still" in (dest / "toy" / "check-a" / "v2" / "SKILL.md").read_text()
    assert _skills_cli(["status", str(dest / "toy")], store) == 0


def test_a_refused_pull_leaves_the_local_copy_as_it_was(production, tmp_path, capsys):
    store, dest = _published(production), tmp_path / "skills"
    _skills_cli(["pull", "toy", "--entry", "do-toy", "--dest", str(dest)], store)
    before = (dest / "toy" / "check-a" / "v2" / "SKILL.md").read_bytes()
    _republish(production, store, "A new release.")
    store.prompts["skills/toy/check-a"]["prompt"] += "\nTampered.\n"
    assert _skills_cli(["pull", "toy", "--entry", "do-toy", "--dest", str(dest)], store) == 1
    assert "local copy is unchanged" in capsys.readouterr().err
    assert (dest / "toy" / "check-a" / "v2" / "SKILL.md").read_bytes() == before
    assert _skills_cli(["verify", str(dest / "toy")], store) == 0
    assert not list(dest.glob(".toy.*"))


def test_verify_catches_a_local_file_changed_after_the_pull(production, tmp_path, capsys):
    store, dest = _published(production), tmp_path / "skills"
    _skills_cli(["pull", "toy", "--entry", "do-toy", "--dest", str(dest)], store)
    skill = dest / "toy" / "shared" / "v1" / "SKILL.md"
    skill.write_text(skill.read_text() + "\nEdited by hand.\n", encoding="utf-8")
    assert _skills_cli(["verify", str(dest / "toy")], store) == 1
    assert "content hash" in capsys.readouterr().err
    # A pull repairs a copy that fails verification, even at the same release.
    assert _skills_cli(["pull", "toy", "--entry", "do-toy", "--dest", str(dest)], store) == 0
    assert _skills_cli(["verify", str(dest / "toy")], store) == 0


# --- the runnable example ----------------------------------------------------


def test_the_example_runs_the_whole_path_in_mock_mode(production, tmp_path, capsys):
    """examples/run_figure_checklist.py, end to end without a model."""
    import importlib.util

    store, dest = _published(production), tmp_path / "skills"
    _skills_cli(["pull", "toy", "--entry", "do-toy", "--dest", str(dest)], store)
    from PIL import Image

    figure = tmp_path / "figure.png"
    Image.new("RGB", (64, 48), "white").save(figure)
    spec = importlib.util.spec_from_file_location(
        "run_figure_checklist", Path(__file__).resolve().parents[1] / "examples" / "run_figure_checklist.py")
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)

    # The toy schema wants {"verdict": ...}; the example's stand-in answers fig-checklist's shape.
    example.mock_client = lambda answer: _client({"result": json.dumps({"verdict": "pass"})})
    out = tmp_path / "answer.json"
    assert example.main(["--checklist-dir", str(dest / "toy"), "--figure", str(figure),
                         "--caption", "A cell.", "--provider", "openai-sdk", "--mock", "--out", str(out),
                         "--runtime-parent", str(tmp_path)]) == 0
    assert json.loads(out.read_text()) == {"verdict": "pass"}
    assert "image sent: image/jpeg" in capsys.readouterr().err


def test_langfuse_credentials_fall_back_to_the_nearest_dotenv(tmp_path, monkeypatch):
    from mmqc_harness.cli import langfuse_credentials

    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL", "LANGFUSE_HOST"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text(
        "LANGFUSE_PUBLIC_KEY=pk-file\nLANGFUSE_SECRET_KEY=sk-file\n# LANGFUSE_HOST=commented\n"
        "LANGFUSE_BASE_URL=https://file\n"
    )
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-env")

    assert langfuse_credentials(nested) == {
        "LANGFUSE_PUBLIC_KEY": "pk-file",
        "LANGFUSE_SECRET_KEY": "sk-env",
        "LANGFUSE_BASE_URL": "https://file",
    }
    assert "LANGFUSE_PUBLIC_KEY" not in __import__("os").environ, ".env is read, not loaded"


# --- The PubMed lookup fixture (smoke material, pan-provider Milestone 0) ---

PUBMED_FIXTURE = Path(__file__).parent / "fixtures" / "pubmed-lookup"


def test_the_pubmed_fixture_is_a_production_checklist():
    from mmqc_harness.publication import production_entry_point
    from mmqc_harness.skills import validate_skills

    assert set(validate_skills(PUBMED_FIXTURE)) == {"do-citation-lookup"}
    assert production_entry_point(PUBMED_FIXTURE) == "do-citation-lookup"


def test_the_pubmed_fixture_schema_accepts_its_expected_answers_only():
    from mmqc_harness.session import validate_against_schema

    envelope = json.loads((PUBMED_FIXTURE / "do-citation-lookup" / "schema.json").read_text())
    schema = envelope["format"]["schema"]
    cases = json.loads((PUBMED_FIXTURE / "cases.json").read_text())["cases"]
    for case in cases:
        validate_against_schema(case["expected"], schema)
    with pytest.raises(ValueError):
        validate_against_schema({"found": True, "pmid": "PMID:34265844", "publication_year": 2021}, schema)
    with pytest.raises(ValueError):
        validate_against_schema({"found": True, "pmid": "34265844"}, schema)


# --- The provider is always named (pan-provider Milestone 1) ---

@pytest.mark.parametrize("provider", [None, "", "gemini"])
def test_a_missing_or_unknown_provider_is_refused_naming_the_choices(
    checklist, content, tmp_path, provider
):
    from mmqc_harness import PROVIDERS, session_client

    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    for call in (lambda: session_client(provider),
                 lambda: asyncio.run(run_session(layout, client=lambda *a: None, provider=provider))):
        with pytest.raises(ValueError) as error:
            call()
        assert all(name in str(error.value) for name in PROVIDERS)


def test_run_session_has_no_default_provider():
    import inspect

    parameter = inspect.signature(run_session).parameters["provider"]
    assert parameter.default is inspect.Parameter.empty


def test_each_provider_is_a_registered_host():
    from mmqc_harness import PROVIDERS
    from mmqc_harness.hosts import HOSTS

    assert PROVIDERS == ("claude-sdk", "openai-sdk", "google-sdk")
    assert HOSTS["claude-sdk"].network_names == ("WebSearch", "WebFetch", "pubmed", "grounding", "pubmed-anthropic")
    assert HOSTS["openai-sdk"].network_names == ("pubmed", "grounding"), "our servers (grounding: phase 2, M4)"
    assert HOSTS["google-sdk"].network_names == ("pubmed", "grounding")
    assert HOSTS["google-sdk"].skill_tools == ("load_skill",)
    assert HOSTS["claude-sdk"].check_before_sending is not None


# --- the contract: each host offers exactly what the grant allows -----------
#
# Pan-provider Milestone 3. The tools the model is offered are the host's own
# for loading skills (and, on claude-sdk, the CLI's tool for the structured
# answer) plus what the grant names: no file, shell or web tool otherwise.
# Every tool call goes through the audit before it runs.

_NEVER_OFFERED = {"Read", "Write", "Edit", "Glob", "Grep", "Bash", "WebSearch", "WebFetch",
                  "Task", "Agent", "NotebookEdit", "google_search", "code_execution", "url_context",
                  "web_search", "file_search", "run_skill_script", "set_model_response"}


def _claude_options_sent(monkeypatch):
    """Replace the Agent SDK's `query` with one that keeps the options."""
    sdk = pytest.importorskip("claude_agent_sdk")
    sent = []

    async def query(prompt, options):
        sent.append(options)
        yield _ResultMessage("success", "completed", json.dumps({"verdict": "pass"}))

    monkeypatch.setattr(sdk, "query", query)
    return sent


def test_claude_sdk_offers_skill_and_the_grant_only(checklist, content, orientation, tmp_path, monkeypatch):
    from mmqc_harness.hosts import HOSTS
    from mmqc_harness.runtime import AGENTIC_FORBIDDEN_TOOLS

    sent = _claude_options_sent(monkeypatch)
    plain = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "plain")
    granted = _web_layout(checklist, content, orientation, tmp_path, ("WebFetch", "pubmed"), "granted")
    server = FakePubMedServer(tmp_path)
    for layout in (plain, granted):
        asyncio.run(run_session(layout, options=session_options(layout), provider="claude-sdk", pubmed=server))
    plain_options, granted_options = sent

    assert plain_options.tools == ["Skill"], "StructuredOutput is the CLI's own, from output_format"
    assert set(HOSTS["claude-sdk"].tools) == {"Skill", "StructuredOutput"}
    assert plain_options.allowed_tools == ["Skill"]
    assert set(AGENTIC_FORBIDDEN_TOOLS) <= set(plain_options.disallowed_tools)
    assert plain_options.permission_mode == "dontAsk", "anything not allowed is refused, not asked"
    assert not plain_options.mcp_servers
    assert plain_options.setting_sources == ["project"], "the operator's own settings are not read"
    assert plain_options.env["CLAUDE_CONFIG_DIR"].startswith(str(plain.root)), "transcripts stay in the runtime"
    assert [m.matcher for m in plain_options.hooks["PreToolUse"]] == [None], "every tool call is audited"
    assert not _NEVER_OFFERED & set(plain_options.tools)

    assert granted_options.tools == ["Skill", "WebFetch"]
    assert sorted(granted_options.allowed_tools) == ["Skill", "WebFetch", "mcp__pubmed"]
    assert granted_options.mcp_servers == {"pubmed": {
        "type": "http", "url": server.url, "headers": {"mmqc-session": granted.root.name}}}, \
        "the run's own server, the session named in a header"
    assert "builtin-pubmed-search" in granted_options.skills, "the server's skill comes with it"
    assert "WebSearch" in granted_options.disallowed_tools, "granted by name, not as a class"


def test_claude_sdk_refuses_options_that_do_not_match_the_grant(checklist, content, tmp_path, monkeypatch):
    sent = _claude_options_sent(monkeypatch)
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    widened = {**session_options(layout), "tools": ["Skill", "Read"]}
    with pytest.raises(ValueError, match="do not match the session's grant"):
        asyncio.run(run_session(layout, options=widened, provider="claude-sdk"))
    assert not sent, "refused before the SDK is called"


def test_openai_sdk_offers_skill_only_and_audits_every_call(checklist, content, tmp_path, scripted_sdk):
    from mmqc_harness.hosts import HOSTS

    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt")
    api = scripted_sdk(_turn(1, calls=["do-toy", "nope"]), _turn(2, content=json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gpt-test"}
    _, _, audit = asyncio.run(run_session(layout, options=options, provider="openai-sdk"))

    for request in api.requests:
        offered = [tool.get("name") or tool.get("type") for tool in request["tools"]]
        assert offered == list(HOSTS["openai-sdk"].tools) == ["Skill"]
        assert not _NEVER_OFFERED & set(offered)
    assert [e["tool_use_id"] for e in audit.entries] == ["call-1-0", "call-1-1"], \
        "every call, an unknown skill included, is audited before it runs"
    assert audit.grant == {"skills": ["check-a", "do-toy", "shared"], "servers": [],
                           "vendor_tools": [], "schema": True}


def test_google_sdk_offers_adk_s_skill_tools_only_and_audits_every_call(
    checklist, content, tmp_path, scripted_gemini
):
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    from mmqc_harness.hosts import HOSTS

    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", provider="google-sdk")
    resource = LlmResponse(
        content=types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(
            id="call-r", name="load_skill_resource",
            args={"skill_name": "do-toy", "file_path": "references/x.md"}))]),
        model_version="gemini-test-2026", finish_reason=types.FinishReason.STOP)
    model = scripted_gemini(_gemini_turn(1, calls=["do-toy"]), resource,
                            _gemini_turn(3, content=json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gemini-test"}
    _, _, audit = asyncio.run(run_session(layout, options=options, provider="google-sdk"))

    for request in model.requests:
        declared = _declared(request)
        assert declared == sorted(HOSTS["google-sdk"].tools) == ["load_skill", "load_skill_resource"]
        assert not _NEVER_OFFERED & set(declared)
        assert all(not (t.google_search or t.code_execution or t.url_context)
                   for t in request.config.tools or []), "no Google-hosted tool"
    assert [(e["tool"], e["tool_use_id"]) for e in audit.entries] == [
        ("load_skill", "call-1-0"), ("load_skill_resource", "call-r")], \
        "every call, not only those that load a skill, is audited"


@pytest.mark.parametrize("provider", ["openai-sdk", "google-sdk"])
def test_a_network_grant_is_refused_where_the_host_cannot_carry_it(
    checklist, content, orientation, tmp_path, provider
):
    layout = _web_layout(checklist, content, orientation, tmp_path, ("pubmed-anthropic",))
    sent = []

    async def client(parts, options):
        sent.append(parts)
        yield {"result": json.dumps({"verdict": "pass"})}

    with pytest.raises(ValueError, match=f"grants pubmed-anthropic, which the {provider} provider cannot carry"):
        asyncio.run(run_session(layout, client=client, provider=provider))
    assert not sent, "refused before anything is sent"
