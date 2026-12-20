"""Grounding on the three hosts (grounding plan, Milestone 4).

The grant, its settings and the cache key at assembly; the session's headers,
record and approver in `run_session`; and each host on a real local grounding
server, offline, answering from a cache made of a recorded answer.
"""

import asyncio
import json
from pathlib import Path

import pytest

from mmqc_harness import GroundingSettings, assemble_runtime, grant_for, run_session, session_cache_key, session_options
from test_harness import (  # noqa: F401  (fixtures)
    _declared,
    _function_responses,
    checklist,
    content,
    orientation,
    scripted_gemini,
    scripted_sdk,
)
from test_pubmed_hosts import _needs_pubmed, _openai_answer, _openai_call, _read_back

RECORDED = Path(__file__).parent / "fixtures" / "grounding" / "recorded"
QUESTION = "Do the colorectal cancer cell lines HCT-15 and DLD-1 come from the same patient?"
WORK = {"title": "A made-up manuscript about colorectal cancer cell lines", "doi": "10.1101/2026.01.01.000001"}
DEFAULTS = {"model": "claude-sonnet-5-5", "effort": "medium", "max_uses": 5, "prompt_version": "2"}


def _layout(checklist, content, tmp_path, *, web=("grounding",), name="rt", **kwargs):
    return assemble_runtime(checklist, "do-toy", content, root=tmp_path / name, web=web, **kwargs)


# --- assembly: the grant, its settings, the key ------------------------------------


def test_grounding_granted_alone_has_its_defaults_its_skill_and_its_orientation(checklist, content, tmp_path):
    layout = _layout(checklist, content, tmp_path)
    assert {k: layout.grounding[k] for k in DEFAULTS} == DEFAULTS
    assert layout.grounding["call_cap"] == 10 and layout.grounding["excluded_works"] == []
    assert layout.grounding["tool"] == "web_search_20250305"
    assert layout.orientation_source == "default:CLAUDE-grounding.md"
    record = grant_for(layout).record()
    assert record["servers"] == ["grounding"] and record["grounding"] == layout.grounding
    assert [(s["name"], s["source"]) for s in record["builtin_skills"]] == [
        ("builtin-grounding-search", "server:grounding")]
    assert record["builtin_skill_first"] == "once"
    options = session_options(layout)
    assert options["mcp_servers"]["grounding"] == {"type": "http", "url": "<mmqc-grounding-server>"}
    assert "mcp__grounding" in options["allowed_tools"]


@pytest.mark.parametrize("provider, web, name", [
    (None, ("grounding",), "CLAUDE-grounding.md"),
    ("claude-sdk", ("grounding",), "CLAUDE-grounding.md"),
    ("openai-sdk", ("grounding",), "CLAUDE-grounding.md"),
    ("google-sdk", ("grounding",), "CLAUDE-google-sdk-grounding.md"),
    ("claude-sdk", ("grounding", "pubmed"), "CLAUDE-pubmed-grounding.md"),
    ("google-sdk", ("pubmed", "grounding"), "CLAUDE-google-sdk-pubmed-grounding.md"),
])
def test_each_grant_of_our_servers_has_its_orientation(checklist, content, tmp_path, provider, web, name):
    layout = _layout(checklist, content, tmp_path, web=web, provider=provider)
    assert layout.orientation_source == f"default:{name}"
    assert layout.web == tuple(n for n in ("pubmed", "grounding") if n in web), "in registry order"


def test_settings_come_only_with_the_grant_and_are_checked(checklist, content, orientation, tmp_path):
    with pytest.raises(ValueError, match="grounding= is held by our grounding server"):
        _layout(checklist, content, tmp_path, web=("pubmed",), grounding=GroundingSettings(call_cap=3))
    for wrong, why in ((GroundingSettings(excluded_works=(WORK,)), "need on_excluded"),
                       (GroundingSettings(excluded_works=({"doi": "nope"},), on_excluded="flag"), "not a DOI"),
                       (GroundingSettings(on_excluded="hide"), "withhold or flag"),
                       (GroundingSettings(blocked_domains=("not a domain",)), "not a domain"),
                       (GroundingSettings(call_cap=-1), "0 or more"),
                       (GroundingSettings(effort="huge"), "effort"),
                       (GroundingSettings(prompt_version="9"), "no prompt version")):
        with pytest.raises(ValueError, match=why):
            _layout(checklist, content, tmp_path, grounding=wrong, name=f"rt-{why}")


def test_each_setting_keys_the_session_and_the_works_only_by_their_hash(checklist, content, tmp_path):
    def key(n, settings):
        layout = _layout(checklist, content, tmp_path, name=f"k{n}", grounding=settings)
        return session_cache_key(layout, model="m", options=session_options(layout))

    variants = [None, GroundingSettings(excluded_works=(WORK,), on_excluded="flag"),
                GroundingSettings(excluded_works=(WORK,), on_excluded="withhold"),
                GroundingSettings(blocked_domains=("biorxiv.org",)), GroundingSettings(call_cap=3),
                GroundingSettings(model="claude-haiku-5-5"), GroundingSettings(effort="api"),
                GroundingSettings(max_uses=3), GroundingSettings(prompt_version="1")]
    keys = [key(n, v) for n, v in enumerate(variants)]
    assert len(set(keys)) == len(keys)
    assert key("same", GroundingSettings(**DEFAULTS, call_cap=10)) == keys[0], "the defaults, spelled out"
    assert key("doi", GroundingSettings(excluded_works=({**WORK, "doi": "https://doi.org/" + WORK["doi"].upper()},),
                                        on_excluded="flag")) == keys[1], "a DOI as the server reads it"

    from mmqc_harness.servers import GROUNDING

    part = GROUNDING.key_part(_layout(checklist, content, tmp_path, name="part",
                                      grounding=GroundingSettings(excluded_works=(WORK,), on_excluded="flag")))
    assert WORK["title"] not in json.dumps(part) and part["excluded_works_sha256"]


def test_a_skill_s_needs_does_not_grant_grounding(content, tmp_path):
    root = _needs_pubmed(tmp_path / "needs")
    skill = root / "do-lit" / "v1" / "SKILL.md"
    skill.write_text("---\nname: do-lit\ndescription: Check a fact.\nrequires: []\nneeds: [grounding]\n---\n\n"
                     "Check the fact on the web.\n", encoding="utf-8")
    layout = assemble_runtime(root, "do-lit", content, root=tmp_path / "rt")
    assert "grounding" not in layout.web, "the excluded works are the caller's: a skill cannot bring the search"


# --- run_session: headers, record, approver, the server's settings -----------------


class FakeGroundingServer:
    """Stands in for a running `GroundingServer`: its settings, URL, headers
    and record."""

    def __init__(self, root, **settings):
        self.url, self.running, self.record_dir = "http://127.0.0.1:9/mcp", True, Path(root) / "grounding-records"
        for k, v in {**DEFAULTS, **settings}.items():
            setattr(self, k, v)

    def headers(self, session, **controls):
        from mmqc_harness.mcp_servers.grounding.server import headers_for

        return headers_for(session, **controls)

    def copy_record(self, session, destination):
        source = self.record_dir / session / "grounding.jsonl"
        if not source.is_file():
            return False
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
        return True


def _capture(calls=()):
    seen = {}

    async def client(parts, options):
        seen.update(options)
        (hook,) = options["hooks"]["PreToolUse"]
        for n, name in enumerate(calls):
            out = await hook({"tool_name": name, "tool_input": {"question": "x"}, "tool_use_id": f"c{n}"},
                             f"c{n}", None)
            seen.setdefault("decisions", []).append(out["hookSpecificOutput"]["permissionDecision"])
        yield {"result": json.dumps({"verdict": "pass"})}

    return seen, client


def test_the_session_sends_its_controls_and_keeps_the_record(checklist, content, tmp_path):
    pytest.importorskip("mcp")
    layout = _layout(checklist, content, tmp_path, grounding=GroundingSettings(
        excluded_works=(WORK,), on_excluded="withhold", blocked_domains=("biorxiv.org",), call_cap=4))
    server = FakeGroundingServer(tmp_path)
    record = server.record_dir / layout.root.name / "grounding.jsonl"
    record.parent.mkdir(parents=True)
    record.write_text('{"tool": "ask_web"}\n')
    seen, client = _capture()
    _, _, audit = asyncio.run(run_session(layout, client=client, provider="openai-sdk",
                                          servers={"grounding": server}))
    assert seen["mcp"] == {"grounding": {"url": server.url, "headers": {
        "mmqc-session": layout.root.name, "mmqc-excluded-works": json.dumps([WORK]),
        "mmqc-on-excluded": "withhold", "mmqc-blocked-domains": "biorxiv.org", "mmqc-call-cap": "4"}}}
    assert (audit.path.parent / "grounding.jsonl").read_text() == '{"tool": "ask_web"}\n'
    assert json.loads(audit.path.read_text())["grant"]["grounding"]["on_excluded"] == "withhold"


def test_a_server_that_runs_otherwise_than_the_session_was_assembled_is_refused(checklist, content, tmp_path):
    layout = _layout(checklist, content, tmp_path)
    seen, client = _capture()
    with pytest.raises(ValueError, match="model 'claude-haiku-5-5', not 'claude-sonnet-5-5'"):
        asyncio.run(run_session(layout, client=client, provider="claude-sdk",
                                servers={"grounding": FakeGroundingServer(tmp_path, model="claude-haiku-5-5")}))


def test_the_first_ask_before_the_skill_is_refused_once_with_the_grounding_reminder(checklist, content, tmp_path):
    pytest.importorskip("mcp")
    layout = _layout(checklist, content, tmp_path)
    seen, client = _capture(calls=["mcp__grounding__ask_web", "mcp__grounding__ask_web"])
    _, _, audit = asyncio.run(run_session(layout, client=client, provider="claude-sdk",
                                          servers={"grounding": FakeGroundingServer(tmp_path)}))
    assert seen["decisions"] == ["deny", "allow"]
    reason = audit.entries[0]["reason"]
    assert "`builtin-grounding-search`" in reason and "what to ask `ask_web`" in reason
    assert "later grounding calls" in reason


def test_a_session_given_no_server_starts_one_with_its_settings_and_stops_it(checklist, content, tmp_path):
    pytest.importorskip("mcp")
    import httpx

    layout = _layout(checklist, content, tmp_path, grounding=GroundingSettings(model="claude-haiku-5-5",
                                                                               max_uses=2))
    seen, client = _capture()
    asyncio.run(run_session(layout, client=client, provider="claude-sdk"))
    with pytest.raises(httpx.TransportError):
        httpx.post(seen["mcp"]["grounding"]["url"], json={}, timeout=2)


# --- each host, on a real local server, offline ------------------------------------


@pytest.fixture(scope="module")
def grounding_cache(tmp_path_factory):
    """The recorded HCT-15 answer, cached under the server's default settings."""
    pytest.importorskip("mcp")
    pytest.importorskip("pydantic")
    from mmqc_harness.mcp_servers.grounding import backend

    data = json.loads((RECORDED / "hct15.json").read_text())
    content = [b for r in data["responses"] for b in r["content"]]
    segments, sources, queries, errors = backend.parse_content(content)
    answer = backend.Answer(segments=segments, sources=sources, queries=queries, usage={},
                            responses=data["responses"], search_errors=errors)
    cache = backend.Cache(tmp_path_factory.mktemp("grounding-cache"))
    cache.put(backend.Cache.key(backend.AnthropicBackend().settings(), QUESTION, []), answer)
    return cache.root, len(segments)


@pytest.fixture(scope="module")
def local_grounding(grounding_cache, tmp_path_factory):
    from mmqc_harness.mcp_servers.grounding import grounding_server

    with grounding_server(cache_dir=grounding_cache[0], offline=True,
                          record_dir=tmp_path_factory.mktemp("grounding-records")) as server:
        yield server


def _grounding_record(audit):
    return [json.loads(line) for line in (audit.path.parent / "grounding.jsonl").read_text().splitlines()]


def test_openai_sdk_asks_the_web_audited_and_reads_one_copy(
        checklist, content, tmp_path, scripted_sdk, grounding_cache, local_grounding):
    layout = _layout(checklist, content, tmp_path, name="rt-openai")
    api = scripted_sdk(_openai_call(1, "Skill", {"name": "builtin-grounding-search"}),
                       _openai_call(2, "ask_web", {"question": QUESTION}),
                       _openai_answer(3, json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gpt-test"}
    _, _, audit = asyncio.run(run_session(layout, options=options, provider="openai-sdk",
                                          servers={"grounding": local_grounding}))

    assert [tool.get("name") for tool in api.requests[0]["tools"]] == ["Skill", "ask_web"]
    (output,) = [item["output"] for item in api.requests[2]["input"]
                 if item.get("type") == "function_call_output" and item.get("call_id") == "call-2"]
    result = json.loads(_read_back(output))
    assert result["question"] == QUESTION and len(result["segments"]) == grounding_cache[1]
    assert result["calls_left"] == 9
    assert "structuredContent" not in _read_back(output), "one copy"
    assert [(e["tool"], e["tool_use_id"], e["decision"]) for e in audit.entries] == [
        ("Skill", "call-1", "allow"), ("ask_web", "call-2", "allow")], "loaded first: nothing refused"
    (entry,) = _grounding_record(audit)
    assert entry["cached"] and entry["controls"] == {"call_cap": 10}


def test_google_sdk_asks_the_web_audited_and_reads_one_copy(
        checklist, content, tmp_path, scripted_gemini, grounding_cache, local_grounding):
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    layout = _layout(checklist, content, tmp_path, provider="google-sdk", name="rt-google",
                     grounding=GroundingSettings(excluded_works=(WORK,), on_excluded="flag"))

    def call(index):
        return LlmResponse(content=types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(
            id=f"call-{index}", name="ask_web", args={"question": QUESTION}))]),
            model_version="gemini-test-2026", finish_reason=types.FinishReason.STOP)

    answer = LlmResponse(content=types.Content(role="model", parts=[types.Part(text=json.dumps({"verdict": "pass"}))]),
                         model_version="gemini-test-2026", finish_reason=types.FinishReason.STOP)
    model = scripted_gemini(call(1), call(2), answer)
    options = {**session_options(layout), "model": "gemini-test"}
    _, _, audit = asyncio.run(run_session(layout, options=options, provider="google-sdk",
                                          servers={"grounding": local_grounding}))

    assert _declared(model.requests[0]) == sorted(["load_skill", "load_skill_resource", "ask_web"])
    reminded = _function_responses(model.requests[1])["call-1"]
    assert "builtin-grounding-search" in reminded["error"] and "`load_skill`" in reminded["error"]
    response = _function_responses(model.requests[2])["call-2"]
    assert set(response) == {"result"}, "one copy: the text, not the whole MCP result"
    assert len(json.loads(response["result"])["segments"]) == grounding_cache[1]
    assert [(e["tool"], e["tool_use_id"], e["decision"]) for e in audit.entries] == [
        ("ask_web", "call-1", "deny"), ("ask_web", "call-2", "allow")], "reminded once only"
    (entry,) = _grounding_record(audit)
    assert entry["controls"]["excluded_works"] == [WORK] and entry["controls"]["on_excluded"] == "flag"


def test_claude_sdk_connects_the_grounding_server_with_the_session_s_headers(checklist, content, tmp_path):
    from mmqc_harness.hosts.claude_sdk import _connect_local_servers

    layout = _layout(checklist, content, tmp_path, grounding=GroundingSettings(call_cap=2))
    connection = {"url": "http://127.0.0.1:1/mcp", "headers": {"mmqc-session": "s", "mmqc-call-cap": "2"}}
    connected = _connect_local_servers(session_options(layout), {"grounding": connection})
    assert connected["mcp_servers"]["grounding"] == {"type": "http", **connection}


def test_the_server_names_its_skill_and_offers_it_as_a_prompt():
    pytest.importorskip("mcp")
    from mcp import Client

    from mmqc_harness.mcp_servers.grounding import AnthropicBackend, Settings, build_server
    from mmqc_harness.skills import builtin_skills

    server = build_server(Settings(backend=AnthropicBackend()))

    async def look():
        async with Client(server) as client:
            prompts = await client.list_prompts()
            got = await client.get_prompt("builtin-grounding-search")
            tools = await client.list_tools()
            return prompts, got, tools

    prompts, got, tools = asyncio.run(look())
    assert [p.name for p in prompts.prompts] == ["builtin-grounding-search"]
    assert got.messages[0].content.text == builtin_skills("grounding")[0]["text"]
    (ask,) = tools.tools
    assert "builtin-grounding-search" in ask.description
