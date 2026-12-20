"""The `openai-sdk` host: one session on the OpenAI Agents SDK.

A plain ``Agent`` with one function tool, ``Skill`` (pan-provider plan, gate
1A). The Agents SDK gives a plain agent no skill mechanism of its own -- its
skills come only with the sandbox "harness mode", which is not used -- so the
tool is ours: the one our former Responses loop offered (``openai_session``,
removed at gate 2B; tag ``mmqc-harness-v0.1.0``), with the same description,
the same free-form ``name`` and the same catalogue after the orientation.
The SDK runs the loop.

What the host adds to the SDK:

* **every tool call goes through the ``PreToolUse`` hooks** before the skill
  is returned, inside our tool, with the call's id; a denial goes back to
  the model as the tool's output, and nothing runs;
* **nothing is stored or traced at OpenAI**: ``store=False`` with each
  turn's encrypted reasoning carried back, and tracing off for the run;
* **one API client per session**, closed at its end: the SDK's shared client
  is bound to the event loop that first used it, and a caller that runs each
  session under its own ``asyncio.run`` would otherwise fail on the second;
* **the records** ``run_session`` reads (``docs/session-records.md``),
  yielded as the session goes, so a failed session still leaves its trace;
* **each granted server of ours** through the SDK's own MCP client
  (``MCPServerStreamableHttp``, the session's headers on every request),
  its tools under their own names, each wrapped so the ``PreToolUse`` hooks
  run first, and only the tools the registry names; the model reads the
  result's text, the server's compact JSON;
* **the answer constrained to the entry point's schema**, as the agent's
  ``output_type`` (strict when the schema allows it), passed on as text for
  ``run_session`` to validate; a refusal ends the session without an answer
  (``terminal_reason: "refusal"``).

Cost is left out, as in our loop: neither has a price table.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Mapping, Optional, Sequence

from mmqc_harness.grant import grant_from_options
from mmqc_harness.hosts import import_sdk
from mmqc_harness.render import render_openai
from mmqc_harness.skills import SKILL_FILENAME, SKILL_TOOL

__all__ = ["openai_sdk_client", "OPENAI_SDK_PROVIDER"]

logger = logging.getLogger(__name__)

#: Every SDK module this host's functions import, imported together under the
#: harness's import lock when a session starts (:func:`mmqc_harness.hosts.import_sdk`).
#: ``test_sdk_imports_are_listed`` keeps this in step with the code.
SDK_MODULES = (
    "openai",
    "openai.types.shared",
    "agents",
    "agents.exceptions",
    "agents.mcp",
    "agents.mcp.util",
    "agents.models.openai_responses",
)
#: What the ``openai-sdk`` extra installs: a missing one is a missing extra.
SDK_PACKAGES = ("agents", "openai", "mcp")
SDK_HINT = 'The openai-sdk provider needs the OpenAI Agents SDK: pip install "mmqc-harness[openai-sdk]"'


def load_sdk() -> None:
    """Import this host's SDK, under the harness's import lock."""
    import_sdk(SDK_MODULES, provides=SDK_PACKAGES, hint=SDK_HINT)


#: The provider's name, as `model-defaults.yaml` keys it.
OPENAI_SDK_PROVIDER = "openai-sdk"

#: Turn ceiling when the options name none. A session that has not answered
#: in this many turns is looping, and looping silently is the expensive
#: failure.
OPENAI_MAX_TURNS = 40

#: Where the assembled skills and the standing instructions sit in a runtime.
#: Mirrors `runtime.AGENTIC_SKILLS_SUBDIR` / `AGENTIC_ORIENTATION_FILENAME`;
#: not imported, to keep this module free of the assembly code.
_SKILLS_SUBDIR = Path(".claude") / "skills"
_ORIENTATION_FILENAME = "CLAUDE.md"

#: Marks the end of the run in the record queue.
_DONE = object()


def _skill_tool_schema() -> Dict[str, Any]:
    """The one tool the model may call.

    ``name`` is free-form rather than an enum of the assembled skills: with an
    enum the model would pick a valid skill by construction, and the trace
    would record our constraint rather than its choice. A wrong name must be
    *possible* for a right one to be evidence.
    """
    return {
        "type": "function",
        "name": SKILL_TOOL,
        "description": (
            "Invoke a skill by name and receive its instructions. Use "
            "this whenever the instructions you are following mention "
            "another skill."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "The skill to invoke.",
                }
            },
            "required": ["name"],
            "additionalProperties": False,
        },
        "strict": True,
    }


def _load_skills(
    root: Path, allowed: Optional[Sequence[str]]
) -> Dict[str, Dict[str, str]]:
    """The runtime's skills, by name: description and body.

    ``allowed`` is the options' ``skills`` pool. A skill outside it is not
    offered, exactly as the SDK refuses one outside its allowlist.
    """
    from mmqc_harness.session import load_skill_file

    skills: Dict[str, Dict[str, str]] = {}
    for path in sorted((root / _SKILLS_SUBDIR).glob(f"*/{SKILL_FILENAME}")):
        name = path.parent.name
        if allowed is not None and name not in allowed:
            continue
        skills[name] = load_skill_file(path)
    return skills


def _system_prompt(orientation: str, skills: Mapping[str, Mapping[str, str]]) -> str:
    """The standing instructions, then the catalogue of skills.

    The catalogue carries every skill's description and **no** information
    about which ones the entry point needs: discovering that is what is
    measured.
    """
    catalogue = "\n".join(
        f"- `{name}`: {skill['description']}"
        for name, skill in sorted(skills.items())
    )
    return (
        f"{orientation.strip()}\n\n"
        "## Skills available to you\n\n"
        f"Invoke any of these with the `{SKILL_TOOL}` tool. Calling one "
        "returns its full instructions.\n\n"
        f"{catalogue}\n"
    )


def _is_strict_compatible(schema: Any) -> bool:
    """Whether OpenAI's strict structured output can take ``schema`` as is.

    Strict mode needs every object closed (``additionalProperties: false``)
    and every property required. A schema that is not is still sent, without
    ``strict``: the answer is then guided rather than guaranteed, and
    ``run_session`` validates it either way.
    """
    if isinstance(schema, Mapping):
        if schema.get("type") == "object" or "properties" in schema:
            properties = set((schema.get("properties") or {}).keys())
            if schema.get("additionalProperties") is not False:
                return False
            if set(schema.get("required") or []) != properties:
                return False
        return all(_is_strict_compatible(value) for value in schema.values())
    if isinstance(schema, list):
        return all(_is_strict_compatible(value) for value in schema)
    return True


def _responses_content(parts: Sequence[Mapping[str, Any]], root: Path) -> List[Dict[str, Any]]:
    """The opening message's parts as Responses API input content."""
    content: List[Dict[str, Any]] = []
    for block in render_openai(parts, root):
        if block["type"] == "text":
            content.append({"type": "input_text", "text": block["text"]})
        elif block["type"] == "image_url":
            content.append({"type": "input_image", "image_url": block["image_url"]["url"]})
        elif block["type"] == "file":
            content.append({"type": "input_file", **block["file"]})
        else:
            raise ValueError(f"no Responses API input for a {block['type']!r} part")
    return content


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


class _Usage:
    """Token usage summed over a session's API calls, per model."""

    def __init__(self) -> None:
        self.totals: Dict[str, int] = {}
        self.per_model: Dict[str, Dict[str, int]] = {}

    def add(self, model: str, usage: Any) -> Optional[Dict[str, int]]:
        """Count one API call's usage; return its counts (None if it had none)."""
        if usage is None:
            return None
        counts = {
            "input_tokens": _get(usage, "input_tokens", 0) or 0,
            "output_tokens": _get(usage, "output_tokens", 0) or 0,
            "cache_read_input_tokens": _get(
                _get(usage, "input_tokens_details"), "cached_tokens", 0
            ) or 0,
            "cache_creation_input_tokens": _get(
                _get(usage, "input_tokens_details"), "cache_write_tokens", 0
            ) or 0,
            "reasoning_tokens": _get(
                _get(usage, "output_tokens_details"), "reasoning_tokens", 0
            ) or 0,
        }
        bucket = self.per_model.setdefault(model, {})
        for key, value in counts.items():
            self.totals[key] = self.totals.get(key, 0) + int(value)
            bucket[key] = bucket.get(key, 0) + int(value)
        return {key: int(value) for key, value in counts.items()}


def _parse_arguments(raw: Optional[str]) -> Dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {"_unparsed": raw}
    return parsed if isinstance(parsed, dict) else {"_value": parsed}


def _invoke_skill(arguments: Mapping[str, Any], skills: Mapping[str, Mapping[str, str]]) -> str:
    """A skill's instructions, or why there are none.

    A wrong name is answered rather than raised: the session should learn it
    and continue, and the attempt is worth having in the trace.
    """
    wanted = str(arguments.get("name", "")).lstrip("/")
    if wanted not in skills:
        return (
            f"No skill named {wanted!r}. Available: "
            f"{', '.join(sorted(skills))}"
        )
    return skills[wanted]["body"]



def _make_api():
    """The API client, one per session. One function so tests can replace it."""
    from openai import AsyncOpenAI

    return AsyncOpenAI()


class _AnsweringModels:
    """The API client, recording which model answered each response.

    The SDK's ``ModelResponse`` drops the response's ``model``; the turn
    record needs it, since a name can be answered by another model. Only
    ``responses.create`` is intercepted; everything else is the client's.
    """

    def __init__(self, api: Any, answered: Optional[Dict[str, str]] = None) -> None:
        self._api = api
        self.answered: Dict[str, str] = {} if answered is None else answered
        self.responses = _RecordingResponses(api.responses, self.answered)

    def with_options(self, **kwargs: Any) -> "_AnsweringModels":
        return _AnsweringModels(self._api.with_options(**kwargs), self.answered)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._api, name)


class _RecordingResponses:
    def __init__(self, responses: Any, answered: Dict[str, str]) -> None:
        self._responses = responses
        self._answered = answered

    async def create(self, **request: Any) -> Any:
        response = await self._responses.create(**request)
        response_id = getattr(response, "id", None)
        model = getattr(response, "model", None)
        if response_id and model:
            self._answered[response_id] = model
        return response

    def __getattr__(self, name: str) -> Any:
        # Not `with_streaming_response`: the host does not stream, and the
        # SDK uses it only for streamed calls.
        return getattr(self._responses, name)


async def _pre_tool_use(
    hooks: Sequence[Any], name: str, arguments: Mapping[str, Any], call_id: Optional[str]
) -> Optional[str]:
    """Run the ``PreToolUse`` hooks; the reason if one denies the call."""
    for hook in hooks:
        decision = await hook(
            {"tool_name": name, "tool_input": dict(arguments), "tool_use_id": call_id},
            call_id,
            None,
        )
        specific = (decision or {}).get("hookSpecificOutput", {})
        if specific.get("permissionDecision") == "deny":
            return specific.get("permissionDecisionReason") or "not permitted"
    return None


def _skill_tool(skills: Mapping[str, Mapping[str, str]], hooks: Sequence[Any]):
    from agents import FunctionTool

    schema = _skill_tool_schema()

    async def invoke(ctx: Any, raw_arguments: str) -> str:
        arguments = _parse_arguments(raw_arguments)
        denied = await _pre_tool_use(
            hooks, SKILL_TOOL, arguments, getattr(ctx, "tool_call_id", None)
        )
        if denied is not None:
            return f"Denied: {denied}"
        return _invoke_skill(arguments, skills)

    return FunctionTool(
        name=schema["name"],
        description=schema["description"],
        params_json_schema=schema["parameters"],
        on_invoke_tool=invoke,
        strict_json_schema=True,
    )


def _audited(tool: Any, hooks: Sequence[Any]) -> Any:
    """``tool`` with the ``PreToolUse`` hooks run before it, as for ``Skill``."""
    import dataclasses

    original = tool.on_invoke_tool

    async def invoke(ctx: Any, raw_arguments: str) -> Any:
        denied = await _pre_tool_use(
            hooks, tool.name, _parse_arguments(raw_arguments), getattr(ctx, "tool_call_id", None)
        )
        if denied is not None:
            return f"Denied: {denied}"
        return await original(ctx, raw_arguments)

    return dataclasses.replace(tool, on_invoke_tool=invoke)


async def _server_tools(grant: Any, options: Mapping[str, Any], hooks: Sequence[Any],
                        stack: contextlib.AsyncExitStack) -> List[Any]:
    """The tools of each granted server of ours, connected for the
    session's life: those the registry names, no other, each audited.

    Raises:
        ValueError: If the grant names a server and the options carry no
            connection to it (``run_session`` sets one).
    """
    from mmqc_harness.servers import our_servers_in

    granted = our_servers_in(grant.servers)
    if not granted:
        return []
    from agents.mcp import MCPServerStreamableHttp
    from agents.mcp.util import MCPUtil

    tools: List[Any] = []
    for ours in granted:
        connection = (options.get("mcp") or {}).get(ours.name)
        if not connection:
            raise ValueError(f"The session is granted our {ours.name} server but was given no connection to it")
        server = MCPServerStreamableHttp(
            params={"url": connection["url"], "headers": dict(connection.get("headers") or {}),
                    "timeout": 30, "sse_read_timeout": 300},
            name=ours.name,
            cache_tools_list=True,
            # A server may be slow (NCBI, a web search); it retries before
            # it answers.
            client_session_timeout_seconds=120,
        )
        await stack.enter_async_context(server)
        tools += [
            _audited(MCPUtil.to_function_tool(tool, server, convert_schemas_to_strict=False), hooks)
            for tool in await server.list_tools() if tool.name in ours.tools
        ]
    return tools


def _turn_hooks(queue: "asyncio.Queue[Any]", usage: _Usage, requested: str,
                answered: Mapping[str, str], state: Dict[str, Any]):
    """``RunHooks`` that put one turn record on the queue per model response."""
    from agents import RunHooks

    class _Turns(RunHooks):
        async def on_llm_end(self, context: Any, agent: Any, response: Any) -> None:
            response_id = getattr(response, "response_id", None)
            model = answered.get(response_id or "", requested)
            calls = [
                item for item in response.output
                if getattr(item, "type", None) == "function_call"
            ]
            state["turns"] += 1
            state["stop_reason"] = "tool_calls" if calls else "completed"
            queue.put_nowait({
                "model": model,
                "message_id": response_id,
                "stop_reason": state["stop_reason"],
                "usage": usage.add(model, getattr(response, "usage", None)),
                "content": [
                    {
                        "name": getattr(call, "name", None),
                        "input": _parse_arguments(getattr(call, "arguments", None)),
                        "id": getattr(call, "call_id", None),
                    }
                    for call in calls
                ],
            })

    return _Turns()


def _output_type(options: Mapping[str, Any]) -> Any:
    """The entry point's schema as the agent's ``output_type``, or ``None``.

    The SDK takes a Python type, or an ``AgentOutputSchemaBase``: ours
    hands it the JSON Schema as is, ``strict`` whenever the schema allows
    it (as our OpenAI loop does), and passes the answer on as text, so that
    ``run_session`` parses and validates it as on every host.
    """
    from agents import AgentOutputSchemaBase

    schema = grant_from_options(options, provider=OPENAI_SDK_PROVIDER).schema
    if not schema:
        return None

    class _JsonSchemaOutput(AgentOutputSchemaBase):
        def is_plain_text(self) -> bool:
            return False

        def name(self) -> str:
            return "answer"

        def json_schema(self) -> Dict[str, Any]:
            return dict(schema)

        def is_strict_json_schema(self) -> bool:
            return _is_strict_compatible(schema)

        def validate_json(self, json_str: str) -> Any:
            return json_str

    return _JsonSchemaOutput()


async def openai_sdk_client(
    parts: Sequence[Mapping[str, Any]], options: Mapping[str, Any]
) -> AsyncIterator[Dict[str, Any]]:
    """Run one session on the OpenAI Agents SDK.

    The ``client`` contract of :func:`mmqc_harness.session.run_session`. The
    options it reads: ``cwd`` (the runtime), ``model`` (required),
    ``skills`` (the pool), ``max_turns``, ``reasoning_effort`` and
    ``hooks["PreToolUse"]`` and ``grant`` (:mod:`mmqc_harness.grant`: the
    skill pool, the answer's schema, sent as the agent's ``output_type``,
    and the servers granted; without one, ``skills`` and ``output_format``)
    and ``mcp`` (the connection to each granted server). A grant of any
    network but our servers is refused.

    Raises:
        ValueError: If the options name no model or no runtime.
    """
    load_sdk()
    from agents import Agent, ModelSettings, RunConfig, Runner
    from agents.exceptions import MaxTurnsExceeded, ModelRefusalError
    from agents.models.openai_responses import OpenAIResponsesModel
    from openai.types.shared import Reasoning

    model = options.get("model")
    if not model:
        raise ValueError(
            "The openai-sdk session needs `model` in its options; set it from "
            "model-defaults.yaml or the caller"
        )
    if not options.get("cwd"):
        raise ValueError("The openai-sdk session needs `cwd`: the runtime root")
    root = Path(options["cwd"])
    grant = grant_from_options(options, provider=OPENAI_SDK_PROVIDER)
    skills = _load_skills(root, grant.skills)
    orientation_path = root / _ORIENTATION_FILENAME
    orientation = (
        orientation_path.read_text(encoding="utf-8")
        if orientation_path.is_file() else ""
    )
    hooks = (options.get("hooks") or {}).get("PreToolUse") or []
    turn_ceiling = int(options.get("max_turns") or OPENAI_MAX_TURNS)
    effort = options.get("reasoning_effort")
    stack = contextlib.AsyncExitStack()
    try:
        server_tools = await _server_tools(grant, options, hooks, stack)
    except BaseException:
        await stack.aclose()
        raise

    # The server connection closes however the session ends, even if the
    # caller stops reading after the first record.
    try:
        yield {
            "subtype": "init",
            "data": {
                "tools": [SKILL_TOOL, *(tool.name for tool in server_tools)],
                "skills": sorted(skills),
                "model": model,
                "reasoning_effort": effort,
                "cwd": str(root),
                # The SDK does not report what a session got; this is what the
                # host configured (docs/session-records.md, "Init read back").
                "source": "configured",
            },
        }

        api = _make_api()
        client = _AnsweringModels(api)
        agent = Agent(
            name="mmqc-check",
            instructions=_system_prompt(orientation, skills),
            model=OpenAIResponsesModel(model=model, openai_client=client),
            tools=[_skill_tool(skills, hooks), *server_tools],
            output_type=_output_type(options),
            model_settings=ModelSettings(
                reasoning=Reasoning(effort=effort) if effort else None,
                store=False,
                # Reasoning must travel with the conversation when nothing is
                # stored; models without reasoning return none.
                response_include=["reasoning.encrypted_content"],
            ),
        )
        queue: "asyncio.Queue[Any]" = asyncio.Queue()
        usage = _Usage()
        state: Dict[str, Any] = {"turns": 0, "stop_reason": None}
        run = asyncio.create_task(Runner.run(
            agent,
            input=[{"role": "user", "content": _responses_content(parts, root)}],
            max_turns=turn_ceiling,
            hooks=_turn_hooks(queue, usage, model, client.answered, state),
            run_config=RunConfig(tracing_disabled=True, workflow_name="mmqc-check"),
        ))
        run.add_done_callback(lambda _: queue.put_nowait(_DONE))

        result: Optional[str] = None
        terminal = "completed"
        refusal: Optional[str] = None
        try:
            while True:
                record = await queue.get()
                if record is _DONE:
                    break
                yield record
            try:
                outcome = run.result()
            except MaxTurnsExceeded:
                logger.warning("Session hit the %d-turn ceiling", turn_ceiling)
                terminal = "max_turns"
            except ModelRefusalError as exc:
                # The model declined to answer within the schema: no answer,
                # with its words kept as an event.
                terminal, refusal = "refusal", exc.refusal
            else:
                final = outcome.final_output
                result = final if isinstance(final, str) or final is None else json.dumps(final)
                if result is None:
                    terminal = "no_answer"
        finally:
            if not run.done():
                run.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await run
            close = getattr(api, "close", None)
            if close is not None:
                await close()

        if refusal is not None:
            yield {"subtype": "refusal", "data": {"refusal": refusal}}
        end: Dict[str, Any] = {
            "num_turns": state["turns"],
            "usage": usage.totals,
            "model_usage": usage.per_model,
            "stop_reason": state["stop_reason"],
            "terminal_reason": terminal,
        }
        if result is not None:
            end["result"] = result
        yield end
    finally:
        await stack.aclose()
