"""The `google-sdk` host: one session on Google's Agent Development Kit (ADK).

Skills reach the model through ADK's own ``SkillToolset`` (pan-provider plan,
gate 1B): the unit under test is provider, model and harness together, so on
Google the vendor's mechanism is used, with its tool names and its own
instruction text. The toolset reads the runtime's ``SKILL.md`` files; its
catalogue goes into the system instruction (eager discovery), as the other
hosts put theirs. ``run_skill_script`` is filtered out: confinement is fixed
across providers, and our skills carry no scripts. The model loads a skill
with ``load_skill(skill_name)``, which the skill trace records as that skill
invoked.

What the host adds to ADK:

* **the orientation sent literally**, as ``static_instruction``: ADK
  substitutes ``{name}`` placeholders in an ordinary ``instruction`` from
  session state, which would alter or break any text with braces;
* **every tool call goes through the ``PreToolUse`` hooks** in
  ``before_tool_callback``, with the model's call id, before the tool runs;
  a denial is returned in place of the tool's result, and nothing runs;
* **each granted server of ours** through ADK's own ``McpToolset`` (the
  session's headers on every request), its tools under their own names,
  audited like any tool; the model reads one copy of each result, its text
  (the server's compact JSON), where ADK would pass the whole MCP result,
  text and structured content both;
* **the turn ceiling** as ADK's ``max_llm_calls``;
* **the records** ``run_session`` reads (``docs/session-records.md``), from
  ADK's events as the session goes: the model that answered each turn
  (``model_version``, which can differ from the name asked for) and its
  tokens;
* **the answer constrained to the entry point's schema** with Gemini's own
  ``response_json_schema`` beside the tools, not ADK's ``output_schema``
  (gate 2A); ``run_session`` validates it.

Cost is left out: ADK reports none, and there is no price table.
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Mapping, Optional, Sequence

from mmqc_harness.grant import grant_from_options
from mmqc_harness.hosts import import_sdk
from mmqc_harness.render import render_anthropic

__all__ = ["google_sdk_client", "GOOGLE_SDK_PROVIDER", "GOOGLE_SKILL_TOOLS"]

logger = logging.getLogger(__name__)

#: Every SDK module this host's functions import, imported together under the
#: harness's import lock when a session starts (:func:`mmqc_harness.hosts.import_sdk`).
#: ``test_sdk_imports_are_listed`` keeps this in step with the code.
SDK_MODULES = (
    "google.genai",
    "google.adk.agents",
    "google.adk.agents.invocation_context",
    "google.adk.agents.run_config",
    "google.adk.models.google_llm",
    "google.adk.runners",
    "google.adk.skills",
    "google.adk.tools.mcp_tool.mcp_session_manager",
    "google.adk.tools.mcp_tool.mcp_toolset",
    "google.adk.tools.skill_toolset",
)
#: What the ``google-sdk`` extra installs: a missing one is a missing extra.
SDK_PACKAGES = ("google.adk", "google.genai", "mcp")
SDK_HINT = "The google-sdk provider needs Google's Agent Development Kit: pip install \"mmqc-harness[google-sdk]\""


def load_sdk() -> None:
    """Import this host's SDK, under the harness's import lock."""
    import_sdk(SDK_MODULES, provides=SDK_PACKAGES, hint=SDK_HINT)


#: The provider's name, as `model-defaults.yaml` keys it.
GOOGLE_SDK_PROVIDER = "google-sdk"

#: The toolset's tools the model is offered. Not ``run_skill_script``, and
#: not ``list_skills``, which only lazy discovery offers.
GOOGLE_SKILL_TOOLS = ("load_skill", "load_skill_resource")

#: The tool that loads a skill, for the skill trace.
GOOGLE_LOAD_SKILL = "load_skill"

#: Turn ceiling when the options name none, as on the other hosts.
GOOGLE_MAX_TURNS = 40

_SKILLS_SUBDIR = Path(".claude") / "skills"
_ORIENTATION_FILENAME = "CLAUDE.md"
_APP_NAME = "mmqc-check"
_USER_ID = "mmqc"


def _make_model(name: str):
    """The model, one per session. One function so tests can replace it."""
    from google.adk.models.google_llm import Gemini

    return Gemini(model=name)


def _gemini_parts(parts: Sequence[Mapping[str, Any]], root: Path) -> List[Any]:
    """The opening message's parts as Gemini parts."""
    from google.genai import types

    out: List[Any] = []
    for block in render_anthropic(parts, root):
        if block["type"] == "text":
            out.append(types.Part(text=block["text"]))
        elif block["type"] in ("image", "document"):
            source = block["source"]
            out.append(types.Part.from_bytes(
                data=base64.b64decode(source["data"]), mime_type=source["media_type"]))
        else:
            raise ValueError(f"no Gemini part for a {block['type']!r} part")
    return out


def _skill_names(root: Path, allowed: Optional[Sequence[str]]) -> List[str]:
    from mmqc_harness.skills import SKILL_FILENAME

    names = sorted(
        path.parent.name
        for path in (root / _SKILLS_SUBDIR).glob(f"*/{SKILL_FILENAME}")
    )
    return [name for name in names if allowed is None or name in allowed]


def _turn_usage(usage: Any) -> Optional[Dict[str, int]]:
    """One model call's tokens, in the names the other hosts use.

    Gemini counts thinking apart from the answer (``thoughts_token_count``);
    ``output_tokens`` adds them, as OpenAI's ``output_tokens`` includes its
    reasoning tokens, so the field means the same billed output everywhere.
    """
    if usage is None:
        return None
    thoughts = int(getattr(usage, "thoughts_token_count", None) or 0)
    return {
        "input_tokens": int(getattr(usage, "prompt_token_count", None) or 0),
        "output_tokens": int(getattr(usage, "candidates_token_count", None) or 0) + thoughts,
        "cache_read_input_tokens": int(getattr(usage, "cached_content_token_count", None) or 0),
        "cache_creation_input_tokens": 0,
        "reasoning_tokens": thoughts,
    }


def _answer_text(event: Any) -> str:
    parts = event.content.parts if event.content else None
    return "".join(
        part.text for part in parts or []
        if getattr(part, "text", None) and not getattr(part, "thought", False)
    )


def _before_tool(hooks: Sequence[Any]):
    """ADK's ``before_tool_callback``: the ``PreToolUse`` hooks, before a tool
    runs. A dict returned replaces the tool's result, and the tool is skipped."""

    async def before_tool(tool: Any, args: Dict[str, Any], tool_context: Any) -> Optional[Dict[str, Any]]:
        call_id = getattr(tool_context, "function_call_id", None)
        for hook in hooks:
            decision = await hook(
                {"tool_name": tool.name, "tool_input": dict(args or {}), "tool_use_id": call_id},
                call_id,
                None,
            )
            specific = (decision or {}).get("hookSpecificOutput", {})
            if specific.get("permissionDecision") == "deny":
                reason = specific.get("permissionDecisionReason") or "not permitted"
                return {"error": f"Denied: {reason}"}
        return None

    return before_tool


def _one_copy(tool: Any, args: Dict[str, Any], tool_context: Any,
              response: Any) -> Optional[Dict[str, Any]]:
    """ADK's ``after_tool_callback``: an MCP result as its text only.

    ADK hands the model the whole dumped ``CallToolResult``: the text and the
    structured content, the same JSON twice for our server. Only the text is
    kept, as on the other hosts; a failure stays a failure.
    """
    if not isinstance(response, dict) or not isinstance(response.get("content"), list):
        return None
    text = "\n".join(
        block.get("text", "") for block in response["content"]
        if isinstance(block, dict) and block.get("type") == "text"
    )
    failed = response.get("isError") or response.get("is_error")
    return {"error": text} if failed else {"result": text}


def _server_toolsets(grant: Any, options: Mapping[str, Any]) -> List[Any]:
    """Each granted server of ours as ADK's ``McpToolset``, with the tools
    the registry names and no other.

    Raises:
        ValueError: If the grant names a server and the options carry no
            connection to it (``run_session`` sets one).
    """
    from mmqc_harness.servers import our_servers_in

    granted = our_servers_in(grant.servers)
    if not granted:
        return []
    from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams
    from google.adk.tools.mcp_tool.mcp_toolset import McpToolset

    toolsets = []
    for ours in granted:
        connection = (options.get("mcp") or {}).get(ours.name)
        if not connection:
            raise ValueError(f"The session is granted our {ours.name} server but was given no connection to it")
        toolsets.append(McpToolset(
            connection_params=StreamableHTTPConnectionParams(
                url=connection["url"], headers=dict(connection.get("headers") or {}),
                # A server may be slow (NCBI, a web search); it retries
                # before it answers.
                timeout=30.0, sse_read_timeout=300.0),
            tool_filter=list(ours.tools),
        ))
    return toolsets


async def google_sdk_client(
    parts: Sequence[Mapping[str, Any]], options: Mapping[str, Any]
) -> AsyncIterator[Dict[str, Any]]:
    """Run one session on Google's ADK.

    The ``client`` contract of :func:`mmqc_harness.session.run_session`. The
    options it reads: ``cwd`` (the runtime), ``model`` (required),
    ``skills`` (the pool), ``max_turns`` (ADK's ``max_llm_calls``),
    ``reasoning_effort`` (sent as Gemini's ``thinking_level``; the model's
    default when absent), ``hooks["PreToolUse"]`` and ``grant``
    (:mod:`mmqc_harness.grant`: the skill pool, and the answer's schema,
    sent as Gemini's ``response_json_schema``, and the servers granted;
    without one, ``skills`` and ``output_format``) and ``mcp`` (the
    connection to each granted server). A grant of any network but our
    servers is refused.

    Raises:
        ValueError: If the options name no model or no runtime.
    """
    load_sdk()
    from google.adk.agents import LlmAgent
    from google.adk.agents.invocation_context import LlmCallsLimitExceededError
    from google.adk.agents.run_config import RunConfig
    from google.adk.runners import InMemoryRunner
    from google.adk.skills import load_skill_from_dir
    from google.adk.tools.skill_toolset import SkillDiscoveryMode, SkillToolset
    from google.genai import types

    model = options.get("model")
    if not model:
        raise ValueError(
            "The google-sdk session needs `model` in its options; set it from "
            "model-defaults.yaml or the caller"
        )
    if not options.get("cwd"):
        raise ValueError("The google-sdk session needs `cwd`: the runtime root")
    root = Path(options["cwd"])
    grant = grant_from_options(options, provider="google-sdk")
    names = _skill_names(root, grant.skills)
    orientation_path = root / _ORIENTATION_FILENAME
    orientation = (
        orientation_path.read_text(encoding="utf-8")
        if orientation_path.is_file() else ""
    )
    hooks = (options.get("hooks") or {}).get("PreToolUse") or []
    turn_ceiling = int(options.get("max_turns") or GOOGLE_MAX_TURNS)
    effort = options.get("reasoning_effort")

    schema = grant.schema
    config: Dict[str, Any] = {}
    if effort:
        config["thinking_config"] = types.ThinkingConfig(thinking_level=effort)
    if schema:
        # Gemini's own constraint, the JSON Schema as is, beside the skill
        # tools (gate 2A, Thomas, 2026-12-14). Not ADK's `output_schema`: on
        # AI Studio ADK turns it into a `set_model_response` tool whose
        # argument, for a JSON Schema, is an untyped object, so the model
        # never sees the schema (docs/explorations/structured-output.md).
        # Google documents structured output with function calling for
        # Gemini 3 and 4 models on the Gemini API (preview).
        config["response_mime_type"] = "application/json"
        config["response_json_schema"] = schema

    servers = _server_toolsets(grant, options)
    toolset = SkillToolset(
        skills=[load_skill_from_dir(root / _SKILLS_SUBDIR / name) for name in names],
        discovery_mode=SkillDiscoveryMode.EAGER,
        tool_filter=list(GOOGLE_SKILL_TOOLS),
    )
    agent = LlmAgent(
        name="mmqc_check",
        model=_make_model(model),
        static_instruction=types.Content(role="system", parts=[types.Part(text=orientation)]),
        tools=[toolset, *servers],
        generate_content_config=types.GenerateContentConfig(**config) if config else None,
        before_tool_callback=_before_tool(hooks),
        after_tool_callback=_one_copy,
    )

    # Created first: closing it closes the toolsets, the server connection
    # included, however the session ends.
    runner = InMemoryRunner(agent=agent, app_name=_APP_NAME)
    totals: Dict[str, int] = {}
    per_model: Dict[str, Dict[str, int]] = {}
    turns = 0
    stop_reason: Optional[str] = None
    result: Optional[str] = None
    terminal: Optional[str] = None
    try:
        offered: List[str] = []
        for each in (toolset, *servers):
            offered += [tool.name for tool in await each.get_tools()]
        yield {
            "subtype": "init",
            "data": {
                "tools": sorted(offered),
                "skills": names,
                "model": model,
                "reasoning_effort": effort,
                "cwd": str(root),
                # ADK does not report what a session got; this is what the
                # host configured (docs/session-records.md, "Init read back").
                "source": "configured",
            },
        }
        session = await runner.session_service.create_session(app_name=_APP_NAME, user_id=_USER_ID)
        message = types.Content(role="user", parts=_gemini_parts(parts, root))
        async for event in runner.run_async(
            user_id=_USER_ID,
            session_id=session.id,
            new_message=message,
            run_config=RunConfig(max_llm_calls=turn_ceiling),
        ):
            if event.author != agent.name or event.get_function_responses():
                continue
            if not (event.content and event.content.parts) and event.usage_metadata is None:
                # Not a model response: ADK's own report, such as the call
                # ceiling or an API error, before it raises.
                if event.error_message or event.error_code:
                    yield {"subtype": "adk_error", "data": {
                        "code": event.error_code, "message": event.error_message}}
                continue
            calls = event.get_function_calls()
            answered_by = event.model_version or model
            usage = _turn_usage(event.usage_metadata)
            if usage:
                bucket = per_model.setdefault(answered_by, {})
                for key, value in usage.items():
                    totals[key] = totals.get(key, 0) + value
                    bucket[key] = bucket.get(key, 0) + value
            turns += 1
            finish = event.finish_reason
            stop_reason = "tool_calls" if calls else (
                getattr(finish, "name", None) or (str(finish) if finish else None))
            record: Dict[str, Any] = {
                "model": answered_by,
                "message_id": event.id,
                "stop_reason": stop_reason,
                "usage": usage,
                "content": [
                    {"name": call.name, "input": dict(call.args or {}), "id": call.id}
                    for call in calls
                ],
            }
            if event.error_message:
                record["error"] = event.error_message
            yield record
            if not calls and event.is_final_response():
                text = _answer_text(event)
                if text:
                    result = text
    except LlmCallsLimitExceededError:
        logger.warning("Session hit the %d-call ceiling", turn_ceiling)
        terminal = "max_turns"
    finally:
        await runner.close()

    end: Dict[str, Any] = {
        "num_turns": turns,
        "usage": totals,
        "model_usage": per_model,
        "stop_reason": stop_reason,
        "terminal_reason": terminal or ("completed" if result is not None else "no_answer"),
    }
    if result is not None:
        end["result"] = result
    yield end
