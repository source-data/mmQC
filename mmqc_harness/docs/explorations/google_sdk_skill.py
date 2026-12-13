#!/usr/bin/env python3
"""Exploration (pan-provider plan, Milestone 1, step 6): skills on Google's
Agent Development Kit (ADK), both ways.

Not part of the package and not tested: a record of how the findings in
`google-sdk-skill.md` were obtained, kept runnable so they can be checked
again on a later ADK version.

`--mechanism skill` offers the model what our OpenAI loop offers today: one
tool, `Skill`, declared with the same name, description and free-form `name`
parameter; the orientation followed by the catalogue of skills as the system
instruction, sent literally (`static_instruction`, so ADK does not substitute
`{...}` placeholders in it); the instruction and the figure in the opening
message.

`--mechanism toolset` offers ADK's own `SkillToolset` instead, loaded from the
runtime's `.claude/skills`, with the orientation alone as the instruction.

Either way it records each event ADK yields (author, model version, usage,
finish reason, function calls and responses) and each tool call as
`before_tool_callback` sees it, before the tool runs; `--deny` answers one
skill with a denial from there. `--max-calls` sets ADK's ceiling on model
calls. With `--pdf`, a tool-free probe sends a one-page PDF whose only
content is a word drawn as an image.

Run from the mmQC repository, with the AI Studio key (public material only):

    MAGICK_HOME=/opt/homebrew uv run --no-sync --env-file .env --project mmqc_harness \\
        python mmqc_harness/docs/explorations/google_sdk_skill.py --out /tmp/google-sdk-skill
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from google.adk.agents import LlmAgent
from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.agents.run_config import RunConfig
from google.adk.runners import InMemoryRunner
from google.adk.tools.base_tool import BaseTool
from google.genai import types

from mmqc_harness import (
    ExampleContent,
    effective_session_options,
    figure_parts,
    runtime_session,
    validate_skills,
)
from mmqc_harness.openai_session import _load_skills, _skill_tool_schema, _system_prompt
from mmqc_harness.render import render_anthropic
from mmqc_harness.session import _session_message

REPO = Path(__file__).resolve().parents[3]
CHECKLIST = REPO / "soda_mmqc/data/checklist/fig-checklist"
FIGURE_DIR = REPO / "soda_mmqc/data/examples/10.1038_s44318-026-00715-1/content/1/content"


def gemini_parts(parts, root: Path) -> List[types.Part]:
    """Content parts as Gemini parts, by way of the Anthropic rendering (a
    stand-in for a `render_gemini`)."""
    out: List[types.Part] = []
    for block in render_anthropic(parts, root):
        if block["type"] == "text":
            out.append(types.Part(text=block["text"]))
        elif block["type"] in ("image", "document"):
            source = block["source"]
            out.append(types.Part.from_bytes(
                data=base64.b64decode(source["data"]), mime_type=source["media_type"]))
        else:
            raise ValueError(f"no Gemini part for {block['type']!r}")
    return out


class SkillTool(BaseTool):
    """Our `Skill` tool, declared exactly as our OpenAI loop declares it."""

    def __init__(self, skills: Dict[str, Dict[str, str]]):
        schema = _skill_tool_schema()
        super().__init__(name=schema["name"], description=schema["description"])
        self._parameters = schema["parameters"]
        self._skills = skills

    def _get_declaration(self) -> Optional[types.FunctionDeclaration]:
        return types.FunctionDeclaration(
            name=self.name, description=self.description,
            parameters_json_schema=self._parameters)

    async def run_async(self, *, args: Dict[str, Any], tool_context) -> Any:  # noqa: ANN001
        wanted = str(args.get("name", "")).lstrip("/")
        if wanted not in self._skills:
            return {"result": f"No skill named {wanted!r}. Available: {', '.join(sorted(self._skills))}"}
        return {"result": self._skills[wanted]["body"]}


def _dump(obj: Any) -> Any:
    return obj.model_dump(exclude_none=True, mode="json") if hasattr(obj, "model_dump") else obj


async def skill_session(args: argparse.Namespace) -> Dict[str, Any]:
    skills_meta = validate_skills(CHECKLIST)
    caption = (FIGURE_DIR / "caption.txt").read_text(encoding="utf-8")
    events: List[Dict[str, Any]] = []
    t0 = time.monotonic()

    def note(kind: str, **data: Any) -> None:
        events.append({"t": round(time.monotonic() - t0, 2), "event": kind, **data})

    async def before_tool(tool, args_, tool_context):  # noqa: ANN001
        # Where a host calls the PreToolUse hook: before the tool runs, with
        # the call's id; a dict returned here replaces the tool's result.
        note("before_tool", tool=tool.name, args=args_,
             call_id=getattr(tool_context, "function_call_id", None))
        wanted = str(args_.get("name") or args_.get("skill_name") or "")
        if args.deny and wanted == args.deny:
            return {"result": "Denied: not permitted in this exploration"}
        return None

    with tempfile.TemporaryDirectory() as staged, tempfile.TemporaryDirectory() as runtimes:
        content = ExampleContent(
            source_root=Path(staged),
            parts=figure_parts(FIGURE_DIR / "44318_2026_715_Fig1_HTML.webp", caption),
            files={}, label="smoke-figure")
        with runtime_session(CHECKLIST, args.check, content, parent=Path(runtimes)) as layout:
            options = effective_session_options(layout, skills_meta)
            root = layout.root
            skills = _load_skills(root, options.get("skills"))
            orientation = (root / "CLAUDE.md").read_text(encoding="utf-8")
            if args.mechanism == "skill":
                system = _system_prompt(orientation, skills)
                tools: List[Any] = [SkillTool(skills)]
            else:
                from google.adk.skills import load_skill_from_dir
                from google.adk.tools.skill_toolset import SkillDiscoveryMode, SkillToolset

                loaded = [load_skill_from_dir(root / ".claude/skills" / name) for name in sorted(skills)]
                system = orientation
                tools = [SkillToolset(skills=loaded, discovery_mode=SkillDiscoveryMode.EAGER)]

            config = types.GenerateContentConfig(
                thinking_config=types.ThinkingConfig(thinking_level=args.thinking)
                if args.thinking else None)
            agent = LlmAgent(
                name="mmqc_check", model=args.model,
                static_instruction=types.Content(role="system", parts=[types.Part(text=system)]),
                tools=tools, generate_content_config=config,
                before_tool_callback=before_tool)
            runner = InMemoryRunner(agent=agent, app_name="mmqc-exploration")
            session = await runner.session_service.create_session(
                app_name="mmqc-exploration", user_id="exploration")
            message = types.Content(role="user", parts=gemini_parts(_session_message(layout), root))

            outcome: Dict[str, Any] = {}
            final_text: Optional[str] = None
            try:
                async for event in runner.run_async(
                        user_id="exploration", session_id=session.id, new_message=message,
                        run_config=RunConfig(max_llm_calls=args.max_calls)):
                    calls = [{"name": c.name, "args": c.args, "id": c.id} for c in event.get_function_calls()]
                    responses = [{"name": r.name, "id": r.id,
                                  "chars": len(json.dumps(r.response, default=str))}
                                 for r in event.get_function_responses()]
                    texts = [p.text for p in (event.content.parts if event.content else []) or []
                             if getattr(p, "text", None) and not getattr(p, "thought", False)]
                    thought_signatures = sum(
                        1 for p in (event.content.parts if event.content else []) or []
                        if getattr(p, "thought_signature", None))
                    note("event", author=event.author, model_version=event.model_version,
                         finish_reason=str(event.finish_reason) if event.finish_reason else None,
                         usage=_dump(event.usage_metadata), calls=calls, responses=responses,
                         thought_signatures=thought_signatures,
                         text_chars=sum(len(t) for t in texts),
                         error=event.error_message)
                    if texts and event.author == agent.name and not calls:
                        final_text = "".join(texts)
                outcome = {"final_text": final_text}
            except LlmCallsLimitExceededError as exc:
                outcome = {"llm_calls_exceeded": str(exc)}
            except Exception as exc:  # noqa: BLE001 - recorded, with the events so far
                outcome = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
            available = [d.name for t in tools for d in (
                [t._get_declaration()] if isinstance(t, BaseTool) else
                [x._get_declaration() for x in await t.get_tools()]) if d]
            return {"model": args.model, "mechanism": args.mechanism, "thinking": args.thinking,
                    "check": args.check, "skills_offered": sorted(skills),
                    "tools_declared": available, "system_chars": len(system),
                    "events": events, **outcome}


def _one_page_pdf(word: str) -> bytes:
    from PIL import Image, ImageDraw

    page = Image.new("RGB", (800, 300), "white")
    ImageDraw.Draw(page).text((40, 120), f"The word is: {word}", fill="black", font_size=48)
    out = io.BytesIO()
    page.save(out, format="PDF")
    return out.getvalue()


async def pdf_probe(model: str) -> Dict[str, Any]:
    word = "LANTERN"
    agent = LlmAgent(name="pdf_probe", model=model,
                     static_instruction=types.Content(role="system", parts=[types.Part(text="Answer in one word.")]))
    runner = InMemoryRunner(agent=agent, app_name="mmqc-exploration")
    session = await runner.session_service.create_session(app_name="mmqc-exploration", user_id="x")
    message = types.Content(role="user", parts=[
        types.Part(text="What word is written in the attached PDF?"),
        types.Part.from_bytes(data=_one_page_pdf(word), mime_type="application/pdf")])
    answer = ""
    async for event in runner.run_async(user_id="x", session_id=session.id, new_message=message):
        for p in (event.content.parts if event.content else []) or []:
            if getattr(p, "text", None) and not getattr(p, "thought", False):
                answer += p.text
    return {"expected": word, "answer": answer.strip()}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mechanism", choices=("skill", "toolset"), default="skill")
    parser.add_argument("--check", default="micrograph-scale-bar")
    parser.add_argument("--model", default="gemini-3.8-flash")
    parser.add_argument("--thinking", default="low", help="thinking_level, or '' for the model's default")
    parser.add_argument("--max-calls", type=int, default=40)
    parser.add_argument("--deny")
    parser.add_argument("--pdf", action="store_true")
    parser.add_argument("--label", default="session")
    args = parser.parse_args(argv)

    async def run() -> Dict[str, Any]:
        record = await skill_session(args)
        if args.pdf:
            record["pdf_probe"] = await pdf_probe(args.model)
        return record

    args.out.mkdir(parents=True, exist_ok=True)
    record = asyncio.run(run())
    path = args.out / f"{args.label}.json"
    path.write_text(json.dumps(record, indent=2, default=str) + "\n", encoding="utf-8")
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
