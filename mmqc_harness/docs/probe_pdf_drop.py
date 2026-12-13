"""Where does a PDF over ~19 MB get dropped on the Agent SDK path?

One-page synthetic PDF: a code word on the page, padded to size with an embedded file of random bytes.
Arms, each asked for the code word:
  api         Messages API directly (anthropic SDK), no CLI
  cli         the CLI bundled with claude-agent-sdk, stdin fed by hand (no Python wrapper)
  sdk         claude_agent_sdk.query(), as mmqc_harness does
  cli-latest  the installed `claude` CLI (newer than the bundled one), stdin fed by hand
The CLI arms go through a local logging proxy (ANTHROPIC_BASE_URL), which records what the CLI actually sends
to /v1/messages: body size and the document blocks in it.

Usage: python probe_pdf_drop.py OUTDIR SIZE_MB [SIZE_MB ...]   (e.g. out 1 18.5 19.5)
Findings: thinking/harness-pdf-file-id.md (2026-12-02).
"""
import asyncio
import base64
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import anthropic
import pymupdf
from dotenv import load_dotenv

load_dotenv()  # ANTHROPIC_API_KEY from ./.env or the environment
MODEL = "claude-haiku-5-5"
UPSTREAM = "https://api.anthropic.com"
BUNDLED = Path(__import__("claude_agent_sdk").__file__).parent / "_bundled" / "claude"
LATEST = Path(shutil.which("claude") or "claude")
QUESTION = ("Read the code word printed on the attached PDF page and reply with that word only. "
            "If no PDF is attached, reply NONE.")
WORDS = ["MARIGOLD", "PEPPERCORN", "TAMARIND", "JUNIPER", "SAFFRON", "CARDAMOM", "NUTMEG", "FENNEL"]

# ---------------------------------------------------------------- PDF

def make_pdf(path: Path, size: int, word: str) -> None:
    def build(pad: int) -> bytes:
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 144), f"Code word: {word}", fontsize=36)
        if pad > 0:
            doc.embfile_add("pad.bin", random.randbytes(pad))
        return doc.tobytes(garbage=0, deflate=False)
    data = build(size)
    data = build(size - (len(data) - size))
    path.write_bytes(data)

# ---------------------------------------------------------------- proxy

LOG: list[dict] = []
ARM = {"name": None}


def summarize(body: bytes) -> dict:
    out = {"bytes": len(body)}
    try:
        req = json.loads(body)
    except Exception:
        return out
    docs, texts = [], []
    for m in req.get("messages", []):
        content = m.get("content")
        if isinstance(content, str):
            texts.append(content[:120])
            continue
        for b in content or []:
            if b.get("type") == "document":
                src = b.get("source", {})
                docs.append({"source_type": src.get("type"), "base64_chars": len(src.get("data", "") or "")})
            elif b.get("type") == "text":
                texts.append(b.get("text", "")[:200])
    out.update(model=req.get("model"), documents=docs, user_text_heads=texts)
    return out


class Proxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _forward(self):
        n = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(n) if n else None
        if self.path.startswith("/v1/messages") and body:
            LOG.append({"arm": ARM["name"], "path": self.path, **summarize(body)})
        headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length", "connection")}
        req = urllib.request.Request(UPSTREAM + self.path, data=body, headers=headers, method=self.command)
        try:
            resp = urllib.request.urlopen(req, timeout=600)
        except urllib.error.HTTPError as e:
            resp = e
        self.send_response(resp.status if hasattr(resp, "status") else resp.code)
        for k, v in resp.headers.items():
            if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                self.send_header(k, v)
        self.send_header("Connection", "close")
        self.end_headers()
        while chunk := resp.read(65536):
            self.wfile.write(chunk)
            self.wfile.flush()

    do_GET = do_POST = do_PUT = do_DELETE = _forward


def start_proxy() -> str:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"

# ---------------------------------------------------------------- arms

def content_blocks(pdf: Path) -> list[dict]:
    return [{"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                            "data": base64.standard_b64encode(pdf.read_bytes()).decode()}},
            {"type": "text", "text": QUESTION}]


def arm_api(pdf: Path, workdir: Path, proxy: str) -> dict:
    client = anthropic.Anthropic(max_retries=0)
    try:
        r = client.messages.create(model=MODEL, max_tokens=2000, output_config={"effort": "low"},
                                   messages=[{"role": "user", "content": content_blocks(pdf)}])
        return {"answer": "".join(b.text for b in r.content if b.type == "text").strip(),
                "input_tokens": r.usage.input_tokens}
    except anthropic.APIStatusError as e:
        return {"error": f"{e.status_code} {e.message}"[:300]}


def arm_cli(binary: Path):
    def run(pdf: Path, workdir: Path, proxy: str) -> dict:
        line = json.dumps({"type": "user", "message": {"role": "user", "content": content_blocks(pdf)}}) + "\n"
        cmd = [str(binary), "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--model", MODEL, "--tools", "", "--max-turns", "1", "--setting-sources", "",
               "--debug-file", str(workdir / f"debug-{binary.parent.name}.log")]
        env = {**os.environ, "ANTHROPIC_BASE_URL": proxy}
        p = subprocess.run(cmd, input=line.encode(), capture_output=True, cwd=workdir, env=env, timeout=600)
        events = [json.loads(l) for l in p.stdout.decode().splitlines() if l.strip().startswith("{")]
        result = next((e for e in events if e.get("type") == "result"), {})
        return {"answer": (result.get("result") or "").strip(), "is_error": result.get("is_error"),
                "returncode": p.returncode, "stderr_tail": p.stderr.decode()[-400:]}
    return run


def arm_sdk(pdf: Path, workdir: Path, proxy: str) -> dict:
    from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

    async def go():
        async def stream():
            yield {"type": "user", "message": {"role": "user", "content": content_blocks(pdf)}}
        opts = ClaudeAgentOptions(model=MODEL, tools=[], max_turns=1, cwd=str(workdir), setting_sources=[],
                                  env={"ANTHROPIC_BASE_URL": proxy})
        answer = None
        async for m in query(prompt=stream(), options=opts):
            if isinstance(m, ResultMessage):
                answer = {"answer": (m.result or "").strip(), "is_error": m.is_error}
        return answer
    return asyncio.run(go())


ARMS = {"api": arm_api, "cli": arm_cli(BUNDLED), "sdk": arm_sdk, "cli-latest": arm_cli(LATEST)}


def main():
    out = Path(sys.argv[1]).resolve(); out.mkdir(parents=True, exist_ok=True)
    proxy = start_proxy()
    results = []
    for i, mb in enumerate(float(x) for x in sys.argv[2:]):
        for j, (name, fn) in enumerate(ARMS.items()):
            word = WORDS[(i * len(ARMS) + j) % len(WORDS)]
            pdf = out / f"pad-{mb}MB-{name}.pdf"
            make_pdf(pdf, int(mb * 1e6), word)
            workdir = out / f"wd-{mb}-{name}"; workdir.mkdir(exist_ok=True)
            ARM["name"] = f"{mb}MB/{name}"
            n_before = len(LOG)
            t = time.time()
            res = fn(pdf, workdir, proxy)
            row = {"size_mb": mb, "pdf_bytes": pdf.stat().st_size, "arm": name, "word": word,
                   "seen": word in (res.get("answer") or ""), "seconds": round(time.time() - t, 1), **res,
                   "proxied_requests": LOG[n_before:]}
            results.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != "stderr_tail"}), flush=True)
            pdf.unlink()
    (out / "results.json").write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
