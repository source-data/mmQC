#!/usr/bin/env python3
"""Grounding Milestone 2: the grounding server on the question set, with
Haiku 5.5 and Opus 5.5 inside `ask_web` (prompt v1, the API's effort), then
Sonnet 5.5 (the default after gate 2A: prompt v2, effort medium).

Three steps, each reading what the one before wrote under
`grounding-check/`:

- `run`: every question in `grounding-check/questions.yaml` through the
  server, over MCP, once per model, with no agent session around it. A
  leakage question is asked twice in a row: without its excluded works, then
  with them and `on_excluded: flag` (the same answer, from the cache, with
  the matches). Records: `grounding-check/records/<model>/<id>[-excluded]/
  grounding.jsonl`. Spends money: about $0.55 with Haiku 5.5, $3.40 with Opus, $2 with Sonnet.
  Each pass's settings are pinned in `PASSES`; a finished pass runs offline.
- `quotes`: fetch every cited page from this machine (the API's `web_fetch`
  with Haiku 5.5 as a fallback, a few cents) and look for each quote in it, as
  the demo's part 6 did. Writes `grounding-check/quote_checks.json`; the pages
  themselves stay in `--pages-dir`, outside the repository.
- `report`: `grounding-check.md` (summary) and `grounding-check/answers.md`
  (every answer, sentence by sentence, with its quote checks).

From mmqc_harness/, with the key in ../.env:

    uv run --all-extras --env-file ../.env python docs/explorations/grounding_check.py run
    uv run --all-extras --env-file ../.env --with beautifulsoup4 --with pypdf --with rapidfuzz \\
        python docs/explorations/grounding_check.py quotes --pages-dir /tmp/grounding-pages
    uv run --all-extras python docs/explorations/grounding_check.py report
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import io
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
OUT = HERE / "grounding-check"
MODELS = {"haiku": "claude-haiku-5-5", "opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}
#: Each pass's settings, named in full so that a change of the server's
#: defaults cannot change a pass: the cache key holds them, and a key that
#: differs is a new, paid answer. A finished pass is `offline` (cache only).
PASSES = {
    "haiku": {"effort": None, "max_uses": 3, "prompt_version": "1", "offline": True},
    "opus": {"effort": None, "max_uses": 3, "prompt_version": "1", "offline": True},
    "sonnet": {"effort": "medium", "max_uses": 5, "prompt_version": "2", "offline": True},
}
AT_ONCE = 6
RUN_BUDGET_USD = 4.0  # per pass, a guard: above every pass so far (Opus, $3.38)


def questions() -> list[dict]:
    return yaml.safe_load((OUT / "questions.yaml").read_text())["questions"]


def excluded_works(q: dict) -> list[dict]:
    return [{k: v for k, v in w.items() if v} for w in q.get("exclude_works") or []]


# --- run ----------------------------------------------------------------------------

async def ask(server, session: str, question: str, **controls) -> dict:
    import httpx
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    http = httpx.AsyncClient(headers=server.headers(session, **controls), timeout=300)
    async with Client(streamable_http_client(server.url, http_client=http)) as client:
        result = await client.call_tool("ask_web", {"question": question})
    return {"error": result.content[0].text} if result.is_error else result.structured_content


async def run_model(short: str, model: str) -> None:
    from mmqc_harness.mcp_servers.grounding import grounding_server

    records = OUT / "records" / short
    with grounding_server(model=model, cache_dir=OUT / "cache", record_dir=records, call_cap=5,
                          run_budget_usd=RUN_BUDGET_USD, **PASSES[short]) as server:
        gate = asyncio.Semaphore(AT_ONCE)

        async def one(q: dict) -> None:
            async with gate:
                if (records / q["id"] / "grounding.jsonl").exists():
                    print(f"{short} {q['id']}: already asked")
                else:
                    out = await ask(server, q["id"], q["question"])
                    print(f"{short} {q['id']}: {'ERROR ' + out['error'][:80] if 'error' in out else 'ok'}")
                # Asked again from the cache, so deleting its record redoes the match for nothing.
                if q.get("exclude_works") and not (records / f"{q['id']}-excluded" / "grounding.jsonl").exists():
                    flagged = await ask(server, f"{q['id']}-excluded", q["question"],
                                        excluded_works=excluded_works(q), on_excluded="flag")
                    print(f"{short} {q['id']}-excluded: {len(flagged.get('excluded_works_found', []))} matches")

        await asyncio.gather(*(one(q) for q in questions()))


def run(args) -> None:
    for short in args.models:
        asyncio.run(run_model(short, MODELS[short]))


# --- quotes -------------------------------------------------------------------------

BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0 Safari/537.36")
MIN_PAGE = 2000  # characters; fewer is a page built by JavaScript, or an error page


def entries(short: str) -> dict[str, dict]:
    """Each session's one record entry, by session name."""
    out = {}
    for path in sorted((OUT / "records" / short).glob("*/grounding.jsonl")):
        lines = path.read_text().splitlines()
        out[path.parent.name] = json.loads(lines[-1])
    return out


def fetch_ourselves(url: str) -> tuple[str, str]:
    import httpx
    from bs4 import BeautifulSoup
    from pypdf import PdfReader

    r = httpx.get(url, follow_redirects=True, timeout=30, headers={"User-Agent": BROWSER_UA})
    r.raise_for_status()
    if "pdf" in r.headers.get("content-type", "") or r.content[:4] == b"%PDF":
        return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r.content)).pages), "ours, PDF"
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return soup.get_text(" "), "ours, HTML"


def fetch_via_api(url: str) -> tuple[str, str]:
    import anthropic

    raw = anthropic.Anthropic().messages.with_raw_response.create(
        model="claude-haiku-5-5", max_tokens=1024,
        tools=[{"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 1}],
        messages=[{"role": "user", "content": f"Fetch {url} and reply 'done'."}])
    for b in json.loads(raw.http_response.text)["content"]:
        if b["type"] == "web_fetch_tool_result" and b["content"].get("type") == "web_fetch_result":
            source = b["content"]["content"]["source"]
            if source["type"] == "text":
                return source["data"], "API web_fetch"
            raise ValueError(f"web_fetch returned {source['type']}")
        if b["type"] == "web_fetch_tool_result":
            raise ValueError(f"web_fetch error: {b['content'].get('error_code')}")
    raise ValueError("no web_fetch result")


def norm(s: str) -> str:
    """Lowercase text without markup, ligature splits or hyphenation, for
    matching a quote against a page."""
    s = unicodedata.normalize("NFKC", html.unescape(s))
    s = s.translate(str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-",
                                   "\u2014": "-", "\u2212": "-", "\u00a0": " ", "\x96": "-"}))
    s = re.sub(r"[*_|#`^]", " ", s)                      # markdown, tables, subscripts
    s = re.sub(r"\b(f|fi|fl|ff) (?=[a-z])", r"\1", s)     # PDF ligatures split: "fl uorescence"
    s = re.sub(r"(?<=[a-z])- (?=[a-z])", "", s)            # PDF hyphenation: "di- rect"
    return re.sub(r"\s+", " ", s).strip().lower()


def unmark(quote: str) -> str:
    """The quote without the index's markdown escapes and the "..." of a cut."""
    q = re.sub(r"(\.\.\.|\u2026)$", "", quote.strip())
    return re.sub(r"\\([\[\]()*_#.\-+!`])", r"\1", q)


def passages(quote: str) -> list[str]:
    """The passages the index stitched into one quote: split at blank lines,
    line breaks, " · " and headings; each long enough to look for."""
    parts = re.split(r"\n+|\s·\s|\.\.\.", unmark(quote))
    return [norm(x) for x in parts if len(norm(x)) >= 15]


def classify(quote: str, page: dict) -> dict:
    """found: the quote is on the page, once markup is removed; found in
    passages: each passage the index stitched is on it; close: each passage
    matches at 90 or more (rapidfuzz); not found: otherwise."""
    from rapidfuzz import fuzz

    if "error" in page:
        return {"result": "page not read"}
    q, t = norm(unmark(quote)), norm(page["text"])
    if not q:
        return {"result": "no quote"}

    def squash(x):
        return x.replace(" ", "")

    if q in t or squash(q) in squash(t):
        return {"result": "found"}
    parts = passages(quote) or [q]
    if len(parts) > 1 and all(squash(x) in squash(t) for x in parts):
        return {"result": "found in passages"}
    scores = [fuzz.partial_ratio_alignment(x, t) for x in parts]
    worst = min(range(len(parts)), key=lambda i: scores[i].score)
    a = scores[worst]
    out = {"result": "close" if a.score >= 90 else "not found", "score": round(a.score, 1)}
    if a.score < 90:
        out |= {"passage": parts[worst][:300], "page_excerpt": t[a.dest_start:a.dest_end][:300]}
    return out


def quotes(args) -> None:
    pages_dir = Path(args.pages_dir)
    pages_dir.mkdir(parents=True, exist_ok=True)
    cited = {}
    for short in MODELS:
        for session, e in entries(short).items():
            for s in (e.get("result") or {}).get("segments", []):
                for c in s.get("citations", []):
                    cited.setdefault(c["url"], set()).add(c["quote"])
    pages: dict[str, dict] = {}
    for url in sorted(cited):
        path = pages_dir / (hashlib.sha256(url.encode()).hexdigest()[:20] + ".json")
        if path.exists():
            pages[url] = json.loads(path.read_text())
        else:
            errors = []
            for fetch in (fetch_ourselves, fetch_via_api):
                try:
                    text, how = fetch(url)
                    if len(text.strip()) < MIN_PAGE:
                        raise ValueError(f"only {len(text.strip())} characters of text")
                    pages[url] = {"text": text, "how": how}
                    break
                except Exception as exc:  # noqa: BLE001 - every failure is reported
                    errors.append(f"{fetch.__name__}: {type(exc).__name__}: {str(exc)[:120]}")
            else:
                pages[url] = {"error": "; ".join(errors)}
            path.write_text(json.dumps(pages[url], ensure_ascii=False))
        print(f"{pages[url].get('how', 'NOT READ'):<14} {url}")
    checks = {url: {"read": pages[url].get("how") or pages[url]["error"],
                    "quotes": {q: classify(q, pages[url]) for q in sorted(qs)}} for url, qs in cited.items()}
    (OUT / "quote_checks.json").write_text(json.dumps(checks, indent=1, ensure_ascii=False))


# --- report -------------------------------------------------------------------------

FOUND = ("found", "found in passages", "close")


def report(args) -> None:
    qs = questions()
    checks = json.loads((OUT / "quote_checks.json").read_text()) if (OUT / "quote_checks.json").exists() else {}
    runs = {short: entries(short) for short in MODELS}

    def check_of(c: dict) -> str:
        return (checks.get(c["url"], {}).get("quotes", {}).get(c["quote"]) or {}).get("result", "not checked")

    # Per model: the numbers.
    rows = []
    for short, model in MODELS.items():
        es = [runs[short][q["id"]] for q in qs if q["id"] in runs[short]]
        ok = [e for e in es if "result" in e]
        sents = [s for e in ok for s in e["result"]["segments"]]
        cits = [c for s in sents for c in s.get("citations", [])]
        results = Counter(check_of(c) for c in cits)
        tokens_in = sum(e["usage"]["input_tokens"] for e in ok)
        tokens_out = sum(e["usage"]["output_tokens"] for e in ok)
        searches = sum(e["usage"]["server_tool_use"]["web_search_requests"] for e in ok)
        cost = sum(e.get("cost_usd") or 0 for e in ok)
        secs = sorted(e["seconds"] for e in ok)
        b = ok[0]["backend"] if ok else {}
        label = f"{model}, prompt v{b.get('prompt_version')}, effort {b.get('effort') or 'API default'}"
        rows.append({"model": label, "questions": len(es), "answered": len(ok), "sentences": len(sents),
                     "uncited": sum(not s["cited"] for s in sents), "citations": len(cits),
                     "found": sum(results[r] for r in FOUND), "not_found": results["not found"],
                     "unread": results["page not read"], "tokens_in": tokens_in, "tokens_out": tokens_out,
                     "searches": searches, "cost": cost, "median_s": secs[len(secs) // 2] if secs else 0,
                     "max_s": secs[-1] if secs else 0})
    (OUT / "summary.json").write_text(json.dumps(rows, indent=1))

    # Leakage.
    leaks = []
    for q in qs:
        if not q.get("exclude_works"):
            continue
        for short in MODELS:
            e = runs[short].get(f"{q['id']}-excluded", {})
            found = (e.get("result") or {}).get("excluded_works_found", [])
            leaks.append((q["id"], short, found))

    # The full answers.
    lines = ["# Grounding check: every answer", "",
             "Generated by `grounding_check.py report`. Each sentence: ✔ cited (with each quote's check on the page) "
             "or ✘ uncited.", ""]
    for q in qs:
        lines += [f"## {q['id']} ({q['kind']}): {q['question']}", "",
                  f"*Expected ({q['expected']['status']}):* {q['expected']['answer']}", ""]
        for short, model in MODELS.items():
            e = runs[short].get(q["id"])
            if e is None:
                lines += [f"**{model}:** not asked", ""]
                continue
            if "result" not in e:
                lines += [f"**{model}:** failed: {e.get('error')}", ""]
                continue
            r = e["result"]
            lines += [f"**{model}** ({e['usage']['input_tokens']:,} tokens in, {e['seconds']:.0f} s, "
                      f"${e.get('cost_usd') or 0:.3f}; queries: {'; '.join(r.get('queries', []))})", ""]
            for s in r["segments"]:
                text = " ".join(s["text"].split())
                if s["cited"]:
                    lines.append(f"- ✔ {text}")
                    for c in s["citations"]:
                        quote = " ".join(c["quote"].split())
                        lines.append(f"    - [{c.get('title') or c['url']}]({c['url']}): \"{quote}\" "
                                     f"*({check_of(c)})*")
                else:
                    lines.append(f"- ✘ {text}")
            found = (runs[short].get(f"{q['id']}-excluded", {}).get("result") or {}).get("excluded_works_found")
            if q.get("exclude_works"):
                matched = "; ".join(f"{m['work']} by {m['by']} in {m['found_in']} ({m.get('url')})"
                                    for m in found or []) or "none"
                lines += ["", f"*Excluded works found:* {matched}"]
            lines.append("")
    (OUT / "answers.md").write_text("\n".join(lines) + "\n")

    table = ["| | " + " | ".join(r["model"] for r in rows) + " |", "|---|" + "---|" * len(rows)]
    for label, key, fmt in [("questions answered", "answered", "{}"), ("sentences", "sentences", "{}"),
                            ("uncited sentences", "uncited", "{}"), ("citations", "citations", "{}"),
                            ("quotes found on their page", "found", "{}"), ("quotes not found", "not_found", "{}"),
                            ("quotes on pages not read", "unread", "{}"), ("searches", "searches", "{}"),
                            ("input tokens", "tokens_in", "{:,}"), ("output tokens", "tokens_out", "{:,}"),
                            ("cost (estimated)", "cost", "${:.2f}"), ("median seconds", "median_s", "{:.0f}"),
                            ("slowest, seconds", "max_s", "{:.0f}")]:
        table.append(f"| {label} | " + " | ".join(fmt.format(r[key]) for r in rows) + " |")
    def by_work(found: list[dict]) -> str:
        """Each excluded work once: how it was matched, and on how many pages."""
        works: dict[str, dict] = {}
        for m in found:
            w = works.setdefault(m["work"], {"by": set(), "urls": set()})
            w["by"].add(m["by"])
            w["urls"].add(m["url"])
        return "<br>".join(f"{work}: by {' and '.join(sorted(w['by']))}, on {len(w['urls'])} "
                           f"page{'s' if len(w['urls']) > 1 else ''}" for work, w in works.items()) or "none"

    leak_lines = [f"| {qid} | {MODELS[short]} | {by_work(found)} |" for qid, short, found in leaks]
    summary = OUT.parent / "grounding-check.md"
    marker = "<!-- generated below -->"
    head = summary.read_text().split(marker)[0] if summary.exists() else "# Grounding check\n\n"
    summary.write_text(head + marker + "\n\n## Numbers\n\n" + "\n".join(table) + "\n\n## Leakage questions\n\n"
                       "Each asked again with its excluded works and `on_excluded: flag` (the same answer).\n\n"
                       "| question | model | excluded works found |\n|---|---|---|\n" + "\n".join(leak_lines)
                       + "\n\nEvery answer, sentence by sentence: [grounding-check/answers.md]"
                         "(grounding-check/answers.md).\n")
    print(summary)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="step", required=True)
    r = sub.add_parser("run")
    r.add_argument("--models", nargs="+", choices=list(MODELS), default=list(MODELS))
    q = sub.add_parser("quotes")
    q.add_argument("--pages-dir", required=True)
    sub.add_parser("report")
    args = p.parse_args()
    {"run": run, "quotes": quotes, "report": report}[args.step](args)


if __name__ == "__main__":
    sys.exit(main())
