"""PubMed on the three hosts (pan-provider plan, Milestone 5).

The grant (gate 5A): our server by name or through a skill's `needs`,
Anthropic's kept as `"pubmed-anthropic"`, the two mutually exclusive with ours
winning; the session's date limit; the server's built-in skill staged with
it. Then each host talking to a real local server, offline on the recorded
NCBI responses: the model's call audited, the result it reads one copy of
the server's JSON.
"""

import asyncio
import json
from pathlib import Path

import pytest

from mmqc_harness import assemble_runtime, run_session, session_options
from mmqc_harness.runtime import session_cache_key
from mmqc_harness.skills import BUILTIN_PREFIX, builtin_skills, server_skills, validate_skills
from test_harness import (  # noqa: F401  (fixtures)
    FakePubMedServer,
    _function_responses,
    _schema,
    _skill,
    checklist,
    content,
    orientation,
    scripted_gemini,
    scripted_sdk,
)

RESPONSES = Path(__file__).parent / "fixtures" / "pubmed" / "responses"
LSD1 = "LSD1 tau neurodegeneration"
LIMIT = "2019/08/22"
LATE = "33139560"


def _needs_pubmed(root: Path) -> Path:
    """A one-skill checklist whose skill declares `needs: [pubmed]` and sends
    the model to the built-in search skill."""
    path = root / "lit" / "do-lit" / "v1" / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(
        "---\nname: do-lit\ndescription: Look up the literature.\nrequires: []\nneeds: [pubmed]\n---\n\n"
        "Search PubMed with the `builtin-pubmed-search` skill.\n", encoding="utf-8")
    _schema(root / "lit", "do-lit")
    (root / "lit" / "version-manifest.yaml").write_text("checklist: lit\nskills:\n  do-lit: v1\n", encoding="utf-8")
    return root / "lit"


# --- the grant (gate 5A) ------------------------------------------------------------


def test_a_skill_s_needs_grants_our_server_and_its_skill(content, orientation, tmp_path):
    layout = assemble_runtime(_needs_pubmed(tmp_path), "do-lit", content, root=tmp_path / "rt",
                              orientation=orientation)
    assert layout.web == ("pubmed",)
    staged = layout.skills_root / "builtin-pubmed-search" / "SKILL.md"
    assert staged.read_text(encoding="utf-8") == builtin_skills("pubmed")[0]["text"]
    assert layout.builtin_skills == ({"name": "builtin-pubmed-search", "source": "server:pubmed",
                                      "version": "v1", "sha256": builtin_skills("pubmed")[0]["sha256"]},)


def test_ours_wins_over_anthropic_s_and_the_drop_is_recorded(content, orientation, tmp_path):
    from mmqc_harness.grant import grant_for

    layout = assemble_runtime(_needs_pubmed(tmp_path), "do-lit", content, root=tmp_path / "rt",
                              orientation=orientation, web=("WebSearch", "WebFetch", "pubmed-anthropic"))
    assert layout.web == ("WebSearch", "WebFetch", "pubmed") and layout.web_dropped == ("pubmed-anthropic",)
    assert session_options(layout)["mcp_servers"]["pubmed"]["url"] == "<mmqc-pubmed-server>"
    assert grant_for(layout).record()["dropped"] == ["pubmed-anthropic"]

    named = assemble_runtime(_needs_pubmed(tmp_path / "b"), "do-lit", content, root=tmp_path / "rt2",
                             orientation=orientation, web=("pubmed", "pubmed-anthropic"))
    assert named.web == ("pubmed",) and named.web_dropped == ("pubmed-anthropic",)


def test_needs_grants_only_what_comes_with_a_built_in_skill(content, orientation, tmp_path):
    root = _needs_pubmed(tmp_path)
    path = root / "do-lit" / "v1" / "SKILL.md"
    path.write_text(path.read_text().replace("needs: [pubmed]", "needs: [pubmed, WebSearch]"))
    layout = assemble_runtime(root, "do-lit", content, root=tmp_path / "rt", orientation=orientation)
    assert layout.web == ("pubmed",), "a skill cannot grant itself the web tools"


def test_the_date_limit_comes_with_our_server_only(checklist, content, orientation, tmp_path):
    with pytest.raises(ValueError, match="date_limit"):
        assemble_runtime(checklist, "do-toy", content, root=tmp_path / "a", orientation=orientation,
                         web=("WebSearch",), date_limit=LIMIT)
    with pytest.raises(ValueError, match="full date"):
        assemble_runtime(checklist, "do-toy", content, root=tmp_path / "b", orientation=orientation,
                         web=("pubmed",), date_limit="2019")
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "c", orientation=orientation,
                              web=("pubmed",), date_limit="2019-8-22")
    assert layout.date_limit == LIMIT


def test_the_cache_key_follows_the_server_its_limit_and_its_skill(checklist, content, orientation, tmp_path):
    def key(name, **kwargs):
        layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / name, orientation=orientation,
                                  **kwargs)
        return session_cache_key(layout, model="m", options=session_options(layout))

    ours = key("a", web=("pubmed",))
    assert ours == key("b", web=("pubmed",)), "the server's port is not in the key"
    assert ours != key("c", web=("pubmed-anthropic",))
    assert ours != key("d", web=("pubmed",), date_limit=LIMIT)
    assert key("e", web=("pubmed",), date_limit=LIMIT) != key("f", web=("pubmed",), date_limit="2020/01/01")
    assert ours != key("g", web=("pubmed",), server_skills=False)


def test_the_built_in_skill_can_be_turned_off_and_that_is_recorded(checklist, content, orientation, tmp_path):
    from mmqc_harness.grant import grant_for

    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", orientation=orientation,
                              web=("pubmed",), server_skills=False)
    assert not (layout.skills_root / "builtin-pubmed-search").exists()
    assert "builtin_skills" not in grant_for(layout).record()


def test_a_checklist_cannot_shadow_or_silently_use_a_built_in_skill(tmp_path):
    _skill(tmp_path / "a", "builtin-pubmed-search", "v1")
    with pytest.raises(ValueError, match=f"starts with '{BUILTIN_PREFIX}'"):
        validate_skills(tmp_path / "a")
    _skill(tmp_path / "b", "do-lit", "v1", prose="Search PubMed with the `builtin-pubmed-search` skill.")
    with pytest.raises(ValueError, match=r"does not declare needs: \[pubmed\]"):
        validate_skills(tmp_path / "b")


def test_server_skills_gives_dagskill_the_fixed_skills():
    (skill,) = server_skills("pubmed")
    assert skill["name"] == "builtin-pubmed-search" and skill["version"] == "v1"
    assert skill["text"].startswith("---\nname: builtin-pubmed-search") and "path" not in skill
    assert server_skills("pubmed-anthropic") == []


def test_the_server_s_tool_list_is_the_one_the_hosts_filter_on():
    pytest.importorskip("mcp")
    from mmqc_harness.mcp_servers.pubmed import Settings, build_server
    from mmqc_harness.mcp_servers.pubmed.eutils import EUtils
    from mmqc_harness.runtime import PUBMED_TOOLS

    server = build_server(Settings(eutils=EUtils()))
    assert sorted(t.name for t in asyncio.run(server.list_tools())) == sorted(PUBMED_TOOLS)


# --- the session's connection -------------------------------------------------------


def _capture():
    seen = {}

    async def client(parts, options):
        seen.update(options)
        yield {"result": json.dumps({"verdict": "pass"})}

    return seen, client


def test_the_session_is_named_and_limited_in_its_headers_and_keeps_the_record(
        checklist, content, orientation, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", orientation=orientation,
                              web=("pubmed",), date_limit=LIMIT)
    server = FakePubMedServer(tmp_path)
    record = server.record_dir / layout.root.name / "pubmed.jsonl"
    record.parent.mkdir(parents=True)
    record.write_text('{"tool": "search_articles"}\n')
    seen, client = _capture()
    _, _, audit = asyncio.run(run_session(layout, client=client, provider="openai-sdk", pubmed=server))
    assert seen["mcp"] == {"pubmed": {"url": server.url, "headers": {
        "mmqc-session": layout.root.name, "mmqc-date-limit": LIMIT}}}
    assert (audit.path.parent / "pubmed.jsonl").read_text() == '{"tool": "search_articles"}\n'
    assert json.loads(audit.path.read_text())["grant"]["date_limit"] == LIMIT


def test_a_session_given_no_server_starts_its_own_and_stops_it(checklist, content, orientation, tmp_path):
    pytest.importorskip("mcp")
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", orientation=orientation,
                              web=("pubmed",))
    seen, client = _capture()
    asyncio.run(run_session(layout, client=client, provider="claude-sdk"))
    url = seen["mcp"]["pubmed"]["url"]
    import httpx

    with pytest.raises(httpx.TransportError):
        httpx.post(url, json={}, timeout=2)


def test_a_server_that_is_not_running_is_refused(checklist, content, orientation, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", orientation=orientation,
                              web=("pubmed",))
    server = FakePubMedServer(tmp_path)
    server.running = False
    seen, client = _capture()
    with pytest.raises(ValueError, match="not running"):
        asyncio.run(run_session(layout, client=client, provider="claude-sdk", pubmed=server))


def test_claude_sdk_refuses_our_server_without_a_connection():
    from mmqc_harness.hosts.claude_sdk import _connect_local_servers

    options = {"mcp_servers": {"pubmed": {"type": "http", "url": "<mmqc-pubmed-server>"}}}
    with pytest.raises(ValueError, match="no connection"):
        _connect_local_servers(options, {})
    anthropic = {"mcp_servers": {"pubmed": {"type": "http", "url": "https://pubmed.mcp.claude.com/mcp"}}}
    assert _connect_local_servers(anthropic, {}) == anthropic


# --- each host, on a real local server ----------------------------------------------


@pytest.fixture(scope="module")
def local_server(tmp_path_factory):
    pytest.importorskip("mcp")
    from mmqc_harness.mcp_servers.pubmed import pubmed_server

    with pubmed_server(cache_dir=RESPONSES, offline=True, record_dir=tmp_path_factory.mktemp("records")) as server:
        yield server


def _pubmed_layout(checklist, content, orientation, tmp_path, provider=None):
    return assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", orientation=orientation,
                            web=("pubmed",), date_limit=LIMIT, provider=provider)


def _openai_call(index, name, arguments):
    return {
        "id": f"resp-{index}", "model": "gpt-test-2026", "status": "completed",
        "usage": {"input_tokens": 100, "output_tokens": 10, "input_tokens_details": {"cached_tokens": 0}},
        "output": [{"type": "function_call", "id": f"fc-{index}", "call_id": f"call-{index}",
                    "name": name, "arguments": json.dumps(arguments)}],
    }


def _openai_answer(index, text):
    return {
        "id": f"resp-{index}", "model": "gpt-test-2026", "status": "completed",
        "usage": {"input_tokens": 100, "output_tokens": 10, "input_tokens_details": {"cached_tokens": 0}},
        "output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}],
    }


def _read_back(output):
    """A function call's output as the next request carries it."""
    if isinstance(output, list):
        return "".join(part.get("text", "") for part in output)
    return output


def test_openai_sdk_calls_our_server_audited_and_reads_one_copy(
        checklist, content, orientation, tmp_path, scripted_sdk, local_server):
    from mmqc_harness.runtime import PUBMED_TOOLS

    layout = _pubmed_layout(checklist, content, orientation, tmp_path)
    api = scripted_sdk(_openai_call(1, "Skill", {"name": "builtin-pubmed-search"}),
                       _openai_call(2, "search_articles", {"query": LSD1, "max_results": 5}),
                       _openai_answer(3, json.dumps({"verdict": "pass"})))
    options = {**session_options(layout), "model": "gpt-test"}
    _, trace, audit = asyncio.run(run_session(layout, options=options, provider="openai-sdk", pubmed=local_server))

    offered = [tool.get("name") for tool in api.requests[0]["tools"]]
    assert offered == ["Skill", *PUBMED_TOOLS]
    (output,) = [item["output"] for item in api.requests[2]["input"]
                 if item.get("type") == "function_call_output" and item.get("call_id") == "call-2"]
    result = json.loads(_read_back(output))
    assert LIMIT in result["date_limit"] and LATE not in [a["pmid"] for a in result["articles"]]
    assert "structuredContent" not in _read_back(output), "one copy"
    assert [(e["tool"], e["tool_use_id"], e["decision"]) for e in audit.entries] == [
        ("Skill", "call-1", "allow"), ("search_articles", "call-2", "allow")], "loaded first: nothing refused"
    record = [json.loads(line) for line in (audit.path.parent / "pubmed.jsonl").read_text().splitlines()]
    assert [(r["tool"], r["date_limit"]) for r in record] == [("search_articles", LIMIT)]
    assert "builtin-pubmed-search" in json.loads(audit.path.read_text())["grant"]["skills"]


def test_google_sdk_calls_our_server_audited_and_reads_one_copy(
        checklist, content, orientation, tmp_path, scripted_gemini, local_server):
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types

    from mmqc_harness.runtime import PUBMED_TOOLS

    layout = _pubmed_layout(checklist, content, orientation, tmp_path, provider="google-sdk")
    def call(index):
        return LlmResponse(content=types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(
            id=f"call-{index}", name="search_articles", args={"query": LSD1, "max_results": 5}))]),
            model_version="gemini-test-2026", finish_reason=types.FinishReason.STOP)

    answer = LlmResponse(content=types.Content(role="model", parts=[types.Part(text=json.dumps({"verdict": "pass"}))]),
                         model_version="gemini-test-2026", finish_reason=types.FinishReason.STOP)
    model = scripted_gemini(call(1), call(2), answer)
    options = {**session_options(layout), "model": "gemini-test"}
    _, _, audit = asyncio.run(run_session(layout, options=options, provider="google-sdk", pubmed=local_server))

    declared = sorted(d.name for t in (model.requests[0].config.tools or []) for d in (t.function_declarations or []))
    assert declared == sorted(["load_skill", "load_skill_resource", *PUBMED_TOOLS])
    reminded = _function_responses(model.requests[1])["call-1"]
    assert "builtin-pubmed-search" in reminded["error"] and "`load_skill`" in reminded["error"], \
        "the first call, before the skill, is refused once, naming the skill and ADK's tool"
    response = _function_responses(model.requests[2])["call-2"]
    assert set(response) == {"result"}, "one copy: the text, not the whole MCP result"
    result = json.loads(response["result"])
    assert LIMIT in result["date_limit"] and LATE not in [a["pmid"] for a in result["articles"]]
    assert [(e["tool"], e["tool_use_id"], e["decision"]) for e in audit.entries] == [
        ("search_articles", "call-1", "deny"), ("search_articles", "call-2", "allow")], "reminded once only"
    assert (audit.path.parent / "pubmed.jsonl").is_file()


def test_the_server_names_its_skill_and_offers_it_as_a_prompt():
    pytest.importorskip("mcp")
    from mcp import Client

    from mmqc_harness.mcp_servers.pubmed import Settings, build_server
    from mmqc_harness.mcp_servers.pubmed.eutils import EUtils

    server = build_server(Settings(eutils=EUtils()))

    async def go():
        async with Client(server) as client:
            prompts = await client.list_prompts()
            got = await client.get_prompt("builtin-pubmed-search")
            tools = await client.list_tools()
            return prompts, got, tools

    prompts, got, tools = asyncio.run(go())
    assert [p.name for p in prompts.prompts] == ["builtin-pubmed-search"]
    assert got.messages[0].content.text == builtin_skills("pubmed")[0]["text"]
    search = next(t for t in tools.tools if t.name == "search_articles")
    assert "builtin-pubmed-search" in search.description


# --- the built-in skill first, once per session -------------------------------------


def _gate(inner=None, tools=("Skill",)):
    from mmqc_harness.session import builtin_skill_first_approver

    return builtin_skill_first_approver(["builtin-pubmed-search"], tools, inner)


def test_the_first_pubmed_call_before_the_skill_is_refused_once():
    approve = _gate()
    allowed, why = approve("mcp__pubmed__search_articles", {"query": "x"})
    assert not allowed and "builtin-pubmed-search" in why and "`Skill`" in why
    assert approve("mcp__pubmed__search_articles", {"query": "x"}) == (True, "")
    assert approve("lookup_mesh", {"term": "x"}) == (True, ""), "never again in the session"


def test_a_session_that_loads_the_skill_first_is_never_refused():
    for tools, field in ((("Skill",), "skill"), (("Skill",), "name"), (("load_skill",), "skill_name")):
        approve = _gate(tools=tools)
        assert approve(tools[0], {field: "builtin-pubmed-search"}) == (True, "")
        assert approve("search_articles", {"query": "x"}) == (True, "")


def test_other_tools_and_other_skills_are_not_held():
    approve = _gate()
    assert approve("Skill", {"skill": "do-lit"}) == (True, "")
    assert approve("mcp__other__search_articles", {}) == (True, "")
    assert not approve("search_articles", {})[0], "loading another skill does not count"


def test_the_caller_s_approver_still_decides_first():
    approve = _gate(inner=lambda tool, given: (tool != "Skill", "no skills today"))
    assert approve("Skill", {"skill": "builtin-pubmed-search"}) == (False, "no skills today")
    assert not approve("search_articles", {})[0], "a refused load does not count as loaded"


def test_the_switch_is_on_by_default_recorded_and_keyed(checklist, content, orientation, tmp_path):
    from mmqc_harness.grant import grant_for

    def layout(name, **kwargs):
        return assemble_runtime(checklist, "do-toy", content, root=tmp_path / name, orientation=orientation,
                                web=("pubmed",), **kwargs)

    on, off = layout("on"), layout("off", builtin_skill_first=False)
    assert on.builtin_skill_first and not off.builtin_skill_first
    assert grant_for(on).record()["builtin_skill_first"] == "once"
    assert grant_for(off).record()["builtin_skill_first"] is False
    keys = {session_cache_key(x, model="m", options=session_options(x)) for x in (on, off)}
    assert len(keys) == 2
    assert not layout("none", server_skills=False).builtin_skill_first, "no skill staged, nothing to require"


def test_run_session_holds_the_first_call_and_the_audit_says_why(checklist, content, orientation, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", orientation=orientation,
                              web=("pubmed",))
    decisions = []

    async def client(parts, options):
        (hook,) = options["hooks"]["PreToolUse"]
        for n in (1, 2):
            out = await hook({"tool_name": "mcp__pubmed__search_articles", "tool_input": {"query": "x"},
                              "tool_use_id": f"c{n}"}, f"c{n}", None)
            decisions.append(out["hookSpecificOutput"]["permissionDecision"])
        yield {"result": json.dumps({"verdict": "pass"})}

    _, _, audit = asyncio.run(run_session(layout, client=client, provider="claude-sdk",
                                          pubmed=FakePubMedServer(tmp_path)))
    assert decisions == ["deny", "allow"]
    assert "builtin-pubmed-search" in audit.entries[0]["reason"]


# --- the PubMed default orientation ------------------------------------------------


@pytest.mark.parametrize("provider, name, tool", [
    (None, "CLAUDE-pubmed.md", "Skill"), ("claude-sdk", "CLAUDE-pubmed.md", "Skill"),
    ("openai-sdk", "CLAUDE-pubmed.md", "Skill"), ("google-sdk", "CLAUDE-google-sdk-pubmed.md", "load_skill"),
])
def test_our_server_alone_gets_the_pubmed_default_orientation(checklist, content, tmp_path, provider, name, tool):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", web=("pubmed",),
                              provider=provider)
    text = layout.orientation_path.read_text(encoding="utf-8")
    assert layout.orientation_source == f"default:{name}"
    assert "PubMed's tools" in text and "`builtin-pubmed-search`" in text and f"the `{tool}` tool" in text
    assert "exactly one tool" not in text
    # Loading the skill is the first step, whatever the check goes on to do.
    first_step = text.split("## How to work")[1].split("\n2. ")[0]
    assert "Start by loading the `builtin-pubmed-search` skill" in first_step and f"`{tool}`" in first_step


def test_a_skill_s_needs_alone_gets_it_too(content, tmp_path):
    layout = assemble_runtime(_needs_pubmed(tmp_path), "do-lit", content, root=tmp_path / "rt",
                              provider="openai-sdk")
    assert layout.orientation_source == "default:CLAUDE-pubmed.md"


def test_the_pubmed_default_follows_the_host_at_run_time(checklist, content, tmp_path):
    layout = assemble_runtime(checklist, "do-toy", content, root=tmp_path / "rt", web=("pubmed",),
                              provider="claude-sdk")
    seen, client = _capture()
    with pytest.raises(ValueError, match="provider='google-sdk'"):
        asyncio.run(run_session(layout, client=client, provider="google-sdk", pubmed=FakePubMedServer(tmp_path)))
    asyncio.run(run_session(layout, client=client, provider="openai-sdk", pubmed=FakePubMedServer(tmp_path)))


def test_a_need_granted_at_assembly_is_not_reported_refused(content, tmp_path, caplog):
    """`needs: [pubmed]` is granted by the assembly (gate 5A); the old
    allowlist check called it refused while the session had it."""
    import logging

    from mmqc_harness.runtime import effective_session_options
    from mmqc_harness.skills import load_skills

    checklist = _needs_pubmed(tmp_path)
    layout = assemble_runtime(checklist, "do-lit", content, root=tmp_path / "rt", provider="claude-sdk")
    skills = load_skills(checklist)
    with caplog.at_level(logging.WARNING):
        effective_session_options(layout, skills)
    assert "refusing to widen" not in caplog.text

    # A need nothing grants is still reported.
    skill = checklist / "do-lit" / "v1" / "SKILL.md"
    skill.write_text(skill.read_text().replace("needs: [pubmed]", "needs: [pubmed, Bash]"), encoding="utf-8")
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        effective_session_options(layout, load_skills(checklist))
    assert "refusing to widen it: Bash" in caplog.text

