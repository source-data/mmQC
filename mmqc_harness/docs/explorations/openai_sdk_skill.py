#!/usr/bin/env python3
"""Exploration (pan-provider plan, Milestone 1, step 4): `Skill` on a plain
OpenAI Agents SDK `Agent`.

Not part of the package and not tested: a record of how the findings in
`openai-sdk-skill.md` were obtained, kept runnable so they can be checked
again on a later SDK version.

It offers the model the same things our own OpenAI loop does today
(`mmqc_harness.openai_session`): one function tool, `Skill`, with the same
description and free-form `name`; the orientation followed by the catalogue
of skills as the agent's instructions; the instruction and the figure in the
opening message. Then it records what the SDK shows of the session:

- each model response (usage, response id, output item types), from
  `RunHooks.on_llm_end`;
- each tool call, from inside our tool's own `on_invoke_tool`, before the
  skill is returned (where the audit and the approver would sit), and the
  `RunHooks.on_tool_start` that precedes it;
- a denial, when `--deny` names a skill: the model gets "Denied: ..." as
  the tool's output, as in our loop;
- the turn ceiling (`--max-turns`), reasoning effort, `store=False` with
  encrypted reasoning carried back, and tracing off;
- the final text (no structured output until Milestone 2).

With `--pdf`, a second, tool-free probe sends a one-page PDF whose only
content is a word drawn as an image, and asks for the word.

Run from the mmQC repository (spends a few cents on public material):

    MAGICK_HOME=/opt/homebrew uv run --env-file .env --project mmqc_harness \\
        --extra openai-sdk python mmqc_harness/docs/explorations/openai_sdk_skill.py \\
        --out /tmp/openai-sdk-skill --pdf
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

# Tracing would export each run to OpenAI's trace store. Off before the SDK
# is imported, and again in the run configuration.
os.environ.setdefault("OPENAI_AGENTS_DISABLE_TRACING", "1")

from agents import (  # noqa: E402
    Agent,
    FunctionTool,
    ModelSettings,
    RunConfig,
    RunHooks,
    Runner,
)
from agents.exceptions import MaxTurnsExceeded  # noqa: E402
from openai.types.shared import Reasoning  # noqa: E402

from mmqc_harness import (  # noqa: E402
    ExampleContent,
    effective_session_options,
    figure_parts,
    load_model_defaults,
    runtime_session,
    validate_skills,
)
from mmqc_harness.openai_session import (  # noqa: E402
    _load_skills,
    _responses_content,
    _skill_tool_schema,
    _system_prompt,
)
from mmqc_harness.session import _session_message  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
CHECKLIST = REPO / "soda_mmqc/data/checklist/fig-checklist"
FIGURE_DIR = REPO / "soda_mmqc/data/examples/10.1038_s44318-026-00715-1/content/1/content"


def _dump(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(exclude_none=True)
    if isinstance(obj, (list, tuple)):
        return [_dump(o) for o in obj]
    return obj


class Recorder(RunHooks):
    """What the SDK reports, in the order it reports it."""

    def __init__(self) -> None:
        self.events: List[Dict[str, Any]] = []
        self.t0 = time.monotonic()

    def note(self, kind: str, **data: Any) -> None:
        self.events.append({"t": round(time.monotonic() - self.t0, 2), "event": kind, **data})

    async def on_llm_end(self, context, agent, response) -> None:  # noqa: ANN001
        self.note(
            "llm_end",
            response_id=response.response_id,
            usage=_dump(response.usage),
            raw_usage=response.raw_usage,
            output_types=[getattr(item, "type", None) for item in response.output],
            model_attributes=sorted(
                k for k in vars(response) if "model" in k.lower()
            ),
        )

    async def on_tool_start(self, context, agent, tool) -> None:  # noqa: ANN001
        self.note(
            "tool_start",
            tool=tool.name,
            call_id=getattr(context, "tool_call_id", None),
            arguments=getattr(context, "tool_arguments", None),
        )


def skill_tool(skills: Dict[str, Dict[str, str]], recorder: Recorder, deny: str | None) -> FunctionTool:
    schema = _skill_tool_schema()

    async def invoke(ctx, raw_arguments: str) -> str:  # noqa: ANN001
        arguments = json.loads(raw_arguments or "{}")
        wanted = str(arguments.get("name", "")).lstrip("/")
        # This is where a host calls the PreToolUse hook: before the skill
        # is returned, with the call's id, and able to refuse it.
        recorder.note("invoke", call_id=getattr(ctx, "tool_call_id", None), input=arguments)
        if deny and wanted == deny:
            return "Denied: not permitted in this exploration"
        if wanted not in skills:
            return f"No skill named {wanted!r}. Available: {', '.join(sorted(skills))}"
        return skills[wanted]["body"]

    return FunctionTool(
        name=schema["name"],
        description=schema["description"],
        params_json_schema=schema["parameters"],
        on_invoke_tool=invoke,
        strict_json_schema=True,
    )


async def skill_session(args: argparse.Namespace) -> Dict[str, Any]:
    skills_meta = validate_skills(CHECKLIST)
    defaults = load_model_defaults(CHECKLIST)
    model = args.model or defaults.model_for("openai")
    caption = (FIGURE_DIR / "caption.txt").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as staged, tempfile.TemporaryDirectory() as runtimes:
        content = ExampleContent(
            source_root=Path(staged),
            parts=figure_parts(FIGURE_DIR / "44318_2026_715_Fig1_HTML.webp", caption),
            files={},
            label="smoke-figure",
        )
        with runtime_session(CHECKLIST, args.check, content, parent=Path(runtimes)) as layout:
            options = effective_session_options(layout, skills_meta, defaults=defaults.session)
            root = layout.root
            skills = _load_skills(root, options.get("skills"))
            orientation = (root / "CLAUDE.md").read_text(encoding="utf-8")
            instructions = _system_prompt(orientation, skills)
            opening = _responses_content(_session_message(layout), root)

            recorder = Recorder()
            agent = Agent(
                name="mmqc-check",
                instructions=instructions,
                model=model,
                tools=[skill_tool(skills, recorder, args.deny)],
                model_settings=ModelSettings(
                    reasoning=Reasoning(effort=args.effort) if args.effort else None,
                    store=False,
                    response_include=["reasoning.encrypted_content"],
                    preserve_raw_usage=True,
                ),
            )
            outcome: Dict[str, Any] = {}
            try:
                result = await Runner.run(
                    agent,
                    input=[{"role": "user", "content": opening}],
                    max_turns=args.max_turns,
                    hooks=recorder,
                    run_config=RunConfig(tracing_disabled=True, workflow_name="mmqc-exploration"),
                )
                outcome = {
                    "final_output": result.final_output,
                    "turns": len(result.raw_responses),
                    "usage_total": _dump(result.context_wrapper.usage),
                    "new_item_types": [item.type for item in result.new_items],
                    "last_response_id": result.last_response_id,
                }
            except MaxTurnsExceeded as exc:
                outcome = {"max_turns_exceeded": str(exc)}
            return {
                "model": model,
                "effort": args.effort,
                "check": args.check,
                "skills_offered": sorted(skills),
                "instructions_chars": len(instructions),
                "opening_part_types": [p["type"] for p in opening],
                "events": recorder.events,
                **outcome,
            }


def _one_page_pdf(word: str) -> bytes:
    from PIL import Image, ImageDraw

    page = Image.new("RGB", (800, 300), "white")
    ImageDraw.Draw(page).text((40, 120), f"The word is: {word}", fill="black", font_size=48)
    out = io.BytesIO()
    page.save(out, format="PDF")
    return out.getvalue()


async def pdf_probe(model: str) -> Dict[str, Any]:
    word = "LANTERN"
    data = base64.b64encode(_one_page_pdf(word)).decode()
    agent = Agent(name="pdf-probe", instructions="Answer in one word.", model=model,
                  model_settings=ModelSettings(store=False))
    result = await Runner.run(
        agent,
        input=[{"role": "user", "content": [
            {"type": "input_text", "text": "What word is written in the attached PDF?"},
            {"type": "input_file", "filename": "probe.pdf",
             "file_data": f"data:application/pdf;base64,{data}"},
        ]}],
        max_turns=2,
        run_config=RunConfig(tracing_disabled=True),
    )
    return {"expected": word, "answer": result.final_output,
            "usage": _dump(result.context_wrapper.usage)}


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--check", default="micrograph-scale-bar",
                        help="entry point in fig-checklist (default: one check that invokes classify-panels)")
    parser.add_argument("--model", help="default: fig-checklist's model for openai")
    parser.add_argument("--effort", default="low")
    parser.add_argument("--max-turns", type=int, default=40)
    parser.add_argument("--deny", help="answer calls to this skill with a denial")
    parser.add_argument("--pdf", action="store_true", help="also run the PDF probe")
    parser.add_argument("--label", default="session")
    args = parser.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    async def both() -> Dict[str, Any]:
        # One event loop: the SDK's shared OpenAI client is bound to it.
        record = await skill_session(args)
        if args.pdf:
            record["pdf_probe"] = await pdf_probe(record["model"])
        return record

    record = asyncio.run(both())
    path = args.out / f"{args.label}.json"
    path.write_text(json.dumps(record, indent=2, default=str) + "\n", encoding="utf-8")
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
