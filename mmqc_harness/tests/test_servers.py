"""Our MCP servers, generalised (grounding plan, Milestone 3).

The pins come first: a `pubmed` session's and a `web=True` session's
options, cache keys and grant, as they were before this milestone. The
refactor must leave every one of them as it is. Since G6, `web=True`'s
grant is made by its three names, with the same key.
"""

import hashlib
import json

import pytest

from mmqc_harness import assemble_runtime, grant_for, session_cache_key, session_options
from test_harness import checklist, content, orientation  # noqa: F401  (fixtures)

# --- pins, taken on 2026-12-20 before the refactor -------------------------------

_BUILTIN = [{"name": "builtin-pubmed-search", "source": "server:pubmed", "version": "v1",
             "sha256": "b05b8365336f7dfdf8b8398536d0d975c8529dd8d8495283983e320ffb21da34"}]
_TOY = ["check-a", "do-toy", "shared"]
_PUBMED_GRANT = {"builtin_skill_first": "once", "builtin_skills": _BUILTIN, "date_limit": "2019/08/22",
                 "schema": True, "servers": ["pubmed"], "skills": ["builtin-pubmed-search", *_TOY],
                 "vendor_tools": []}

#: For each session: how it is assembled, then its cache key, the SHA-256 of
#: its options (the runtime's path made a placeholder), its orientation's
#: source when it is a default, and its grant as the audit records it.
PINS = {
    "none": {
        "web": (),
        "key": "3917d82f999adfc437c03f5df8ef9c04e1640961182b7450480fc8dc3870e986",
        "options": "686d62200941d55c8389dfe276f939fff3db4a2e1875e29f098966bc5a7b00a0",
        "grant": {"schema": True, "servers": [], "skills": _TOY, "vendor_tools": []},
    },
    "pubmed": {
        "web": ("pubmed",),
        "key": "cfc5253d1834a62fe7061dab658fc0cfb535a5c548afdbe240acb56212323515",
        "options": "896b2e6515ca3358bdc8ba9da43b4e0191de405bd0a23ab49926b24e2ae01de2",
        "grant": _PUBMED_GRANT,
    },
    "web_true": {
        "web": ("WebSearch", "WebFetch", "pubmed-anthropic"),  # what `web=True` granted (G6)
        "key": "ef6980ceaa03e715b4c128db9e5b25f25b9c6bc3638e51e7889f62bae7be4cb5",
        "options": "9795b8a418ebdd83783c4fd186b1c4d0d97097cf4381d13e8358d20eed10c169",
        "grant": {"schema": True, "servers": ["pubmed-anthropic"], "skills": _TOY,
                  "vendor_tools": ["WebSearch", "WebFetch"]},
    },
    "needs": {
        "web": (), "needs": True,
        "key": "977ae22b8543db0f67af8a120257fbffce63110d734fe19255b7bc44540bd788",
        "options": "84b84f56dffc336d2ed5c46af4ebb03145b88431f7287d3ad7989f902ff01b78",
        "grant": {"builtin_skill_first": "once", "builtin_skills": _BUILTIN, "schema": True,
                  "servers": ["pubmed"], "skills": ["builtin-pubmed-search", "do-lit"], "vendor_tools": []},
    },
    "pubmed_default_claude": {
        "web": ("pubmed",), "provider": "claude-sdk", "default": True,
        "key": "12bbde8d8ea48b75c76a79024e48d49e731bd203c3e0aaa0aab9b157a14ba135",
        "options": "896b2e6515ca3358bdc8ba9da43b4e0191de405bd0a23ab49926b24e2ae01de2",
        "orientation": "default:CLAUDE-pubmed.md",
        "grant": _PUBMED_GRANT,
    },
    "pubmed_default_google": {
        "web": ("pubmed",), "provider": "google-sdk", "default": True,
        "key": "d98b775841dcd98d2342404fb7ef443868d7ad10fd9aabeecbe7343ee26dee69",
        "options": "896b2e6515ca3358bdc8ba9da43b4e0191de405bd0a23ab49926b24e2ae01de2",
        "orientation": "default:CLAUDE-google-sdk-pubmed.md",
        "grant": _PUBMED_GRANT,
    },
}
LIMIT = "2019/08/22"


def _canonical(layout, options):
    return json.dumps({k: v for k, v in options.items() if k != "cwd"}, sort_keys=True).replace(
        str(layout.root), "<runtime>")


def _pinned(name, checklist, content, orientation, tmp_path):
    pin = PINS[name]
    if pin.get("needs"):
        from test_pubmed_hosts import _needs_pubmed

        checklist, entry = _needs_pubmed(tmp_path / "needs"), "do-lit"
    else:
        entry = "do-toy"
    layout = assemble_runtime(checklist, entry, content, root=tmp_path / "rt",
                              orientation=None if pin.get("default") else orientation,
                              web=pin["web"], date_limit=LIMIT if "pubmed" in name else None,
                              provider=pin.get("provider"))
    options = session_options(layout)
    return layout, options, session_cache_key(layout, model="m", options=options)


@pytest.mark.parametrize("name", list(PINS))
def test_options_keys_and_grants_are_as_before_the_milestone(name, checklist, content, orientation, tmp_path):
    pin = PINS[name]
    layout, options, key = _pinned(name, checklist, content, orientation, tmp_path)
    assert hashlib.sha256(_canonical(layout, options).encode()).hexdigest() == pin["options"]
    assert key == pin["key"]
    assert grant_for(layout).record() == pin["grant"]
    if "orientation" in pin:
        assert layout.orientation_source == pin["orientation"]


# --- a second server of ours, on each host -----------------------------------------

import asyncio  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

from mmqc_harness import run_session  # noqa: E402
from mmqc_harness.mcp_servers.local import LocalServer  # noqa: E402
from mmqc_harness.servers import OUR_SERVERS, PUBMED, OurServer  # noqa: E402
from test_harness import FakePubMedServer, scripted_gemini, scripted_sdk  # noqa: E402,F401  (fixtures)

ECHO_SCRIPT = Path(__file__).parent / "fixtures" / "echo" / "server.py"


class EchoServer(LocalServer):
    """The manager of the tests' echo server: a file, not a module."""

    name, title, module, record_file = "echo", "Echo", "", "echo.jsonl"

    def command(self):
        command = super().command()
        return [sys.executable, str(ECHO_SCRIPT), *command[3:]]


ECHO = OurServer(
    name="echo", title="Echo", tools=("echo",), manager="test_servers:EchoServer",
    requires="the tests' fixture", record_file="echo.jsonl",
    skill_purpose="It says what to echo.",
    session_headers=lambda manager, session, layout: {**manager.headers(session), "mmqc-echo-flavour": "plain"},
    key_extra=lambda layout: {"flavour": "plain"},
)


@pytest.fixture
def echo_registered(monkeypatch):
    """The echo server, registered after PubMed for this test only."""
    monkeypatch.setitem(OUR_SERVERS, "echo", ECHO)
    return ECHO


@pytest.fixture(scope="module")
def echo_server(tmp_path_factory):
    pytest.importorskip("mcp")
    with EchoServer(record_dir=tmp_path_factory.mktemp("echo-records")) as server:
        yield server


def _both(checklist, content, orientation, tmp_path, provider=None, web=("pubmed", "echo"), name="rt"):
    """The session is named by its root: the module's echo server keeps each
    record under that name."""
    return assemble_runtime(checklist, "do-toy", content, root=tmp_path / name, orientation=orientation,
                            web=web, date_limit=LIMIT if "pubmed" in web else None, provider=provider)


def _echo_record(audit):
    return [json.loads(line) for line in (audit.path.parent / "echo.jsonl").read_text().splitlines()]


def test_our_servers_tool_names_and_placeholders_are_their_own():
    tools = [tool for server in OUR_SERVERS.values() for tool in server.tools]
    assert len(tools) == len(set(tools)), "a bare tool name says which server it is on"
    placeholders = [server.placeholder for server in OUR_SERVERS.values()]
    assert len(placeholders) == len(set(placeholders))


def test_a_second_server_is_granted_keyed_and_placed_beside_pubmed(
        echo_registered, checklist, content, orientation, tmp_path):
    layout = _both(checklist, content, orientation, tmp_path)
    options = session_options(layout)
    assert options["mcp_servers"]["echo"] == {"type": "http", "url": "<mmqc-echo-server>"}
    assert options["mcp_servers"]["pubmed"]["url"] == "<mmqc-pubmed-server>"
    assert {"mcp__pubmed", "mcp__echo"} <= set(options["allowed_tools"])
    assert grant_for(layout).record()["servers"] == ["pubmed", "echo"]

    alone = _both(checklist, content, orientation, tmp_path / "alone", web=("pubmed",))
    both_key = session_cache_key(layout, model="m", options=options)
    alone_key = session_cache_key(alone, model="m", options=session_options(alone))
    assert both_key != alone_key, "the second server keys the session"


def test_run_session_connects_each_server_names_the_session_and_copies_each_record(
        echo_registered, checklist, content, orientation, tmp_path):
    layout = _both(checklist, content, orientation, tmp_path)
    pubmed = FakePubMedServer(tmp_path)
    (pubmed.record_dir / layout.root.name).mkdir(parents=True)
    (pubmed.record_dir / layout.root.name / "pubmed.jsonl").write_text('{"tool": "search_articles"}\n')
    echo = EchoServer(record_dir=tmp_path / "echo-records")
    echo.port, echo._process = 9, type("Running", (), {"poll": lambda self: None})()
    (echo.record_dir / layout.root.name).mkdir(parents=True)
    (echo.record_dir / layout.root.name / "echo.jsonl").write_text('{"tool": "echo"}\n')
    seen = {}

    async def client(parts, options):
        seen.update(options)
        yield {"result": json.dumps({"verdict": "pass"})}

    _, _, audit = asyncio.run(run_session(layout, client=client, provider="openai-sdk",
                                          servers={"pubmed": pubmed, "echo": echo}))
    session = layout.root.name
    assert seen["mcp"] == {
        "pubmed": {"url": pubmed.url, "headers": {"mmqc-session": session, "mmqc-date-limit": LIMIT}},
        "echo": {"url": echo.url, "headers": {"mmqc-session": session, "mmqc-echo-flavour": "plain"}},
    }
    assert (audit.path.parent / "pubmed.jsonl").read_text() == '{"tool": "search_articles"}\n'
    assert (audit.path.parent / "echo.jsonl").read_text() == '{"tool": "echo"}\n'
    echo._process = None


def test_a_second_server_not_given_is_started_for_the_session_and_stopped(
        echo_registered, checklist, content, orientation, tmp_path):
    pytest.importorskip("mcp")
    import httpx

    layout = _both(checklist, content, orientation, tmp_path, web=("echo",))
    seen = {}

    async def client(parts, options):
        seen.update(options)
        yield {"result": json.dumps({"verdict": "pass"})}

    asyncio.run(run_session(layout, client=client, provider="claude-sdk"))
    with pytest.raises(httpx.TransportError):
        httpx.post(seen["mcp"]["echo"]["url"], json={}, timeout=2)


def test_one_approver_per_server_each_holding_only_its_own_calls(echo_registered):
    from mmqc_harness.session import builtin_skill_first_approver

    pubmed = builtin_skill_first_approver(["builtin-pubmed-search"], ("Skill",))
    both = builtin_skill_first_approver(["builtin-echo"], ("Skill",), pubmed, server="echo")
    allowed, why = both("mcp__echo__echo", {"text": "x"})
    assert not allowed and "`builtin-echo`" in why and "It says what to echo." in why and "later Echo calls" in why
    assert both("mcp__echo__echo", {"text": "x"}) == (True, ""), "once"
    allowed, why = both("search_articles", {"query": "x"})
    assert not allowed and "builtin-pubmed-search" in why, "PubMed's reminder is its own"
    assert both("mcp__echo__unlisted", {"x": "x"}) == (True, ""), "not a call the echo approver holds"


def test_openai_sdk_offers_the_second_server_s_listed_tools_only_and_audits_them(
        echo_registered, checklist, content, orientation, tmp_path, scripted_sdk, echo_server):
    from test_pubmed_hosts import _openai_answer, _openai_call, _read_back

    layout = _both(checklist, content, orientation, tmp_path, web=("echo",), name="rt-openai")
    api = scripted_sdk(_openai_call(1, "echo", {"text": "hello"}),
                       _openai_answer(2, json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gpt-test"}
    _, _, audit = asyncio.run(run_session(layout, options=options, provider="openai-sdk",
                                          servers={"echo": echo_server}))

    assert [tool.get("name") for tool in api.requests[0]["tools"]] == ["Skill", "echo"], "not `unlisted`"
    (output,) = [item["output"] for item in api.requests[1]["input"]
                 if item.get("type") == "function_call_output" and item.get("call_id") == "call-1"]
    assert json.loads(_read_back(output)) == {"echo": "hello"}
    assert [(e["tool"], e["tool_use_id"], e["decision"]) for e in audit.entries] == [("echo", "call-1", "allow")]
    assert _echo_record(audit) == [{"tool": "echo", "arguments": {"text": "hello"}, "flavour": "plain"}]


def test_google_sdk_offers_the_second_server_s_listed_tools_only_and_audits_them(
        echo_registered, checklist, content, orientation, tmp_path, scripted_gemini, echo_server):
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    from test_harness import _declared, _function_responses

    layout = _both(checklist, content, orientation, tmp_path, provider="google-sdk", web=("echo",), name="rt-google")
    call = LlmResponse(content=types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(
        id="call-1", name="echo", args={"text": "hello"}))]),
        model_version="gemini-test-2026", finish_reason=types.FinishReason.STOP)
    answer = LlmResponse(content=types.Content(role="model", parts=[types.Part(text=json.dumps({"verdict": "pass"}))]),
                         model_version="gemini-test-2026", finish_reason=types.FinishReason.STOP)
    model = scripted_gemini(call, answer)
    options = {**session_options(layout), "model": "gemini-test"}
    _, _, audit = asyncio.run(run_session(layout, options=options, provider="google-sdk",
                                          servers={"echo": echo_server}))

    assert _declared(model.requests[0]) == sorted(["load_skill", "load_skill_resource", "echo"]), "not `unlisted`"
    assert json.loads(_function_responses(model.requests[1])["call-1"]["result"]) == {"echo": "hello"}
    assert [(e["tool"], e["tool_use_id"], e["decision"]) for e in audit.entries] == [("echo", "call-1", "allow")]
    assert _echo_record(audit) == [{"tool": "echo", "arguments": {"text": "hello"}, "flavour": "plain"}]


def test_claude_sdk_connects_each_server_of_ours_at_its_own_url(echo_registered):
    from mmqc_harness.hosts.claude_sdk import _connect_local_servers

    options = {"mcp_servers": {"pubmed": {"type": "http", "url": PUBMED.placeholder},
                               "echo": {"type": "http", "url": ECHO.placeholder}}}
    given = {"pubmed": {"url": "http://127.0.0.1:1/mcp", "headers": {"mmqc-session": "s"}},
             "echo": {"url": "http://127.0.0.1:2/mcp", "headers": {"mmqc-session": "s"}}}
    connected = _connect_local_servers(options, given)
    assert connected["mcp_servers"]["echo"]["url"] == "http://127.0.0.1:2/mcp"
    assert connected["mcp_servers"]["pubmed"]["url"] == "http://127.0.0.1:1/mcp"


# --- the default orientation of a grant of our servers only ------------------------


def test_a_grant_of_our_servers_without_a_written_orientation_needs_the_caller_s(
        echo_registered, checklist, content, tmp_path):
    for web in (("echo",), ("pubmed", "echo")):
        with pytest.raises(ValueError, match="no default was written for this grant"):
            assemble_runtime(checklist, "do-toy", content, root=tmp_path / "-".join(web), web=web)


@pytest.mark.parametrize("provider, name", [
    (None, "CLAUDE-pubmed-echo.md"), ("claude-sdk", "CLAUDE-pubmed-echo.md"),
    ("google-sdk", "CLAUDE-google-sdk-pubmed-echo.md"),
])
def test_a_written_orientation_is_found_by_the_servers_names_in_registry_order(
        echo_registered, checklist, content, tmp_path, monkeypatch, provider, name):
    import shutil

    import mmqc_harness.runtime as runtime

    package = tmp_path / "package"
    shutil.copytree(runtime.AGENTIC_CLAUDE_TEMPLATE.parent, package,
                    ignore=lambda d, names: [n for n in names if not n.endswith(".md")])
    (package / name).write_text("# written for PubMed and echo\n")
    monkeypatch.setattr(runtime, "AGENTIC_CLAUDE_TEMPLATE", package / "CLAUDE.md")

    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", web=("echo", "pubmed"),
                              provider=provider)
    assert layout.orientation_source == f"default:{name}"
