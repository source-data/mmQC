"""An agent session on the OpenAI API, with the same contract as the SDK's.

The default runtime. :func:`openai_client` is a drop-in ``client`` for
:func:`mmqc_harness.session.run_session`: it takes the opening message's
neutral parts and the session options, and yields mapping-shaped messages
that the session's extractors already read -- an ``init`` report, one message
per model turn carrying its tool calls, and a final ``result`` with usage. So
the skill trace, the audit and validation are the same code on every
provider.

What it preserves from the sealed runtime
-----------------------------------------
The premise under test is **delegated discovery**: the model decides which
skill to invoke, from descriptions alone. So:

* the model is shown every assembled skill's ``name`` and ``description`` and
  nothing else about the graph, and only the skills the options name;
* a skill's body is returned only when the model invokes it, as the SDK's
  ``Skill`` tool does;
* the session has exactly one tool, ``Skill``: no file, shell, network or
  subagent tool exists here, because none is implemented;
* the answer is constrained to the entry point's schema with OpenAI's
  structured output (``strict`` whenever the schema allows it), and
  ``run_session`` still validates it.

It uses the Responses API, which -- unlike Chat Completions -- takes function
tools together with reasoning on every current model. Nothing is stored at
OpenAI (``store=False``): the conversation, including each turn's encrypted
reasoning, is sent back in full every turn, since runtimes hold unpublished
figures.

Everything is read from the runtime the options point at (``cwd``): the
skills under ``.claude/skills``, the standing instructions in ``CLAUDE.md``.
The layout is the single source of truth, as it is for the SDK.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Mapping, Optional, Sequence

from mmqc_harness.render import render_openai
from mmqc_harness.skills import SKILL_FILENAME, SKILL_TOOL

__all__ = ["openai_client", "OPENAI_MAX_TURNS", "OPENAI_PROVIDER"]

logger = logging.getLogger(__name__)

#: The provider's name, as `model-defaults.yaml` keys it.
OPENAI_PROVIDER = "openai"

#: Turn ceiling when the options name none. A session that has not answered
#: in this many turns is looping, and looping silently is the expensive
#: failure.
OPENAI_MAX_TURNS = 40

#: Where the assembled skills and the standing instructions sit in a runtime.
#: Mirrors `runtime.AGENTIC_SKILLS_SUBDIR` / `AGENTIC_ORIENTATION_FILENAME`;
#: not imported, to keep this module free of the assembly code.
_SKILLS_SUBDIR = Path(".claude") / "skills"
_ORIENTATION_FILENAME = "CLAUDE.md"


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


def _text_format(options: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The options' ``output_format`` in the Responses API's vocabulary."""
    output_format = options.get("output_format") or {}
    schema = output_format.get("schema")
    if not schema:
        return None
    return {
        "type": "json_schema",
        "name": "answer",
        "schema": schema,
        "strict": _is_strict_compatible(schema),
    }


def _responses_content(parts: Sequence[Mapping[str, Any]], root: Path) -> List[Dict[str, Any]]:
    """The opening message's parts as Responses API input content."""
    content: List[Dict[str, Any]] = []
    for block in render_openai(parts, root):
        if block["type"] == "text":
            content.append({"type": "input_text", "text": block["text"]})
        else:
            content.append({"type": "input_image", "image_url": block["image_url"]["url"]})
    return content


def _make_api():
    """The API client. One function so that tests can substitute it."""
    from openai import AsyncOpenAI

    return AsyncOpenAI()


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


def _as_input(item: Any) -> Dict[str, Any]:
    """An output item, as it goes back into the conversation."""
    if isinstance(item, Mapping):
        return dict(item)
    return item.model_dump(exclude_none=True)


def _answer(output: Sequence[Any]) -> Optional[str]:
    """The turn's text, or its refusal: what the model said instead of a call."""
    texts: List[str] = []
    refusals: List[str] = []
    for item in output:
        if _get(item, "type") != "message":
            continue
        for part in _get(item, "content") or []:
            if _get(part, "type") == "output_text":
                texts.append(_get(part, "text") or "")
            elif _get(part, "type") == "refusal":
                refusals.append(_get(part, "refusal") or "")
    if texts:
        return "".join(texts)
    return "".join(refusals) or None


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


async def openai_client(
    parts: Sequence[Mapping[str, Any]], options: Mapping[str, Any]
) -> AsyncIterator[Dict[str, Any]]:
    """Run one session on the OpenAI Responses API.

    The ``client`` contract of :func:`mmqc_harness.session.run_session`. The
    options it reads: ``cwd`` (the runtime), ``model`` (required),
    ``skills`` (the pool), ``max_turns``, ``reasoning_effort`` (sent as
    ``reasoning.effort``; the model's default when absent), ``output_format``
    and ``hooks["PreToolUse"]``. The SDK-only keys are ignored.

    The final message reports ``duration_ms``, the loop's wall time, as the
    Agent SDK does, and ``reasoning_effort``: the levels the API said it
    applied, in order of first use (the model's default when none was sent).

    Raises:
        ValueError: If the options name no model or no runtime.
    """
    model = options.get("model")
    if not model:
        raise ValueError(
            "The OpenAI session needs `model` in its options; set it from "
            "model-defaults.yaml (`model_for('openai')`) or the caller"
        )
    if not options.get("cwd"):
        raise ValueError("The OpenAI session needs `cwd`: the runtime root")
    root = Path(options["cwd"])
    skills = _load_skills(root, options.get("skills"))
    orientation_path = root / _ORIENTATION_FILENAME
    orientation = (
        orientation_path.read_text(encoding="utf-8")
        if orientation_path.is_file() else ""
    )
    hooks = (options.get("hooks") or {}).get("PreToolUse") or []
    turn_ceiling = int(options.get("max_turns") or OPENAI_MAX_TURNS)
    text_format = _text_format(options)
    effort = options.get("reasoning_effort")

    yield {
        "subtype": "init",
        "data": {
            "tools": [SKILL_TOOL],
            "skills": sorted(skills),
            "model": model,
            "reasoning_effort": effort,
            "cwd": str(root),
        },
    }

    conversation: List[Dict[str, Any]] = [
        {"role": "user", "content": _responses_content(parts, root)},
    ]
    request: Dict[str, Any] = {
        "model": model,
        "instructions": _system_prompt(orientation, skills),
        "tools": [_skill_tool_schema()],
        "store": False,
        # Reasoning models' reasoning must travel with the conversation when
        # nothing is stored; other models return none, and this is harmless.
        "include": ["reasoning.encrypted_content"],
    }
    if effort:
        request["reasoning"] = {"effort": effort}
    if text_format is not None:
        request["text"] = {"format": text_format}

    usage = _Usage()
    # The effort the API says it applied: the resolved level, the model's
    # default included, which the request does not name when none is given.
    efforts: List[str] = []
    turns = 0
    stop_reason: Optional[str] = None
    result: Optional[str] = None
    started = time.monotonic()
    api = _make_api()
    try:
        while turns < turn_ceiling:
            response = await api.responses.create(input=conversation, **request)
            turns += 1
            answered_by = _get(response, "model") or model
            turn_usage = usage.add(answered_by, _get(response, "usage"))
            effort = _get(_get(response, "reasoning"), "effort")
            if effort and effort not in efforts:
                efforts.append(effort)
            output = list(_get(response, "output") or [])
            calls = [item for item in output if _get(item, "type") == "function_call"]
            incomplete = _get(_get(response, "incomplete_details"), "reason")
            stop_reason = "tool_calls" if calls else (incomplete or _get(response, "status"))
            conversation.extend(_as_input(item) for item in output)

            yield {
                "model": answered_by,
                "message_id": _get(response, "id"),
                "stop_reason": stop_reason,
                "usage": turn_usage,
                "reasoning_effort": effort,
                "content": [
                    {
                        "name": _get(call, "name"),
                        "input": _parse_arguments(_get(call, "arguments")),
                        "id": _get(call, "call_id"),
                    }
                    for call in calls
                ],
            }

            if not calls:
                # A refusal is the model declining to answer within the
                # schema; it is passed on as the result so that run_session
                # reports it as such rather than as a missing answer.
                result = _answer(output)
                break

            for call in calls:
                name = _get(call, "name")
                arguments = _parse_arguments(_get(call, "arguments"))
                call_id = _get(call, "call_id")
                denied = None
                for hook in hooks:
                    decision = await hook(
                        {"tool_name": name, "tool_input": arguments, "tool_use_id": call_id},
                        call_id,
                        None,
                    )
                    specific = (decision or {}).get("hookSpecificOutput", {})
                    if specific.get("permissionDecision") == "deny":
                        denied = specific.get("permissionDecisionReason") or "not permitted"
                        break
                if denied is not None:
                    content = f"Denied: {denied}"
                elif name == SKILL_TOOL:
                    content = _invoke_skill(arguments, skills)
                else:
                    content = f"No tool named {name!r}. The only tool is `{SKILL_TOOL}`."
                conversation.append(
                    {"type": "function_call_output", "call_id": call_id, "output": content}
                )
        else:
            logger.warning("Session hit the %d-turn ceiling", turn_ceiling)
    finally:
        close = getattr(api, "close", None)
        if close is not None:
            await close()

    final: Dict[str, Any] = {
        "num_turns": turns,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "usage": usage.totals,
        "model_usage": usage.per_model,
        "reasoning_effort": efforts,
        "stop_reason": stop_reason,
        "terminal_reason": "completed" if result is not None else "max_turns",
    }
    if result is not None:
        final["result"] = result
    yield final
