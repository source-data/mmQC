BLOCK_CELLS = [
md("""## 5. Excluding sources: Anthropic's and OpenAI's `web_search`

Both APIs take a list of domains to block in the request. Here each is run three times on a question that invites Cellosaurus and ATCC pages:

1. **no block** (baseline);
2. **domains blocked:** `cellosaurus.org` and `atcc.org`;
3. **one path blocked:** `atcc.org/products/ccl-225` (ATCC's HCT-15 page), to see whether a single page can be excluded while the rest of the site (for example DLD-1, `ccl-221`) stays.

For each run we list every URL that comes back: the search results and citations for Anthropic, the sources consulted and citations for OpenAI. Then we check them against the block list. A search returns different results from run to run, so the baseline shows what the block has to remove."""),
code("""from urllib.parse import urlparse
import openai as openai_sdk

BLOCK_QUESTION = (
    "What do the Cellosaurus and ATCC entries say about whether HCT 15 and DLD-1 come from the "
    "same donor? Search the web once and answer in two sentences with sources."
)
BLOCK_DOMAINS = ["cellosaurus.org", "atcc.org"]
BLOCK_PATH = ["atcc.org/products/ccl-225"]


def blocked_hits(urls, blocked):
    \"\"\"URLs that match a block entry: a domain (and its subdomains) or a domain with a path prefix.\"\"\"
    hits = []
    for u in urls:
        p = urlparse(u)
        host = p.netloc.lower().removeprefix("www.")
        for entry in blocked:
            entry = entry.lower().removeprefix("www.")
            if "/" in entry:
                if (host + p.path).startswith(entry):
                    hits.append(u)
            elif host == entry or host.endswith("." + entry):
                hits.append(u)
    return sorted(set(hits))


def anthropic_search(blocked=None):
    tool = {"type": "web_search_20250305", "name": "web_search", "max_uses": 1}
    if blocked:
        tool["blocked_domains"] = blocked
    try:
        body = call_api(tools=[tool], messages=[{"role": "user", "content": BLOCK_QUESTION}])
    except anthropic.APIStatusError as exc:
        return {"error": f"{exc.status_code}: {exc.message}"}
    urls = []
    for b in body["content"]:
        if b["type"] == "web_search_tool_result":
            if isinstance(b["content"], dict):
                return {"error": b["content"]}
            urls += [r["url"] for r in b["content"]]
        elif b["type"] == "text":
            urls += [c["url"] for c in b.get("citations") or []]
    return {"urls": urls}


def openai_search(blocked=None):
    tool = {"type": "web_search"}
    if blocked:
        tool["filters"] = {"blocked_domains": blocked}
    try:
        raw = openai_client.responses.with_raw_response.create(
            model=OPENAI_MODEL, reasoning={"effort": "low"}, tools=[tool],
            include=["web_search_call.action.sources"], input=BLOCK_QUESTION,
        )
    except openai_sdk.APIStatusError as exc:
        return {"error": f"{exc.status_code}: {exc.message}"}
    body = json.loads(raw.http_response.text)
    urls = []
    for item in body["output"]:
        if item["type"] == "web_search_call":
            urls += [s["url"] for s in (item.get("action") or {}).get("sources") or [] if s.get("url")]
        elif item["type"] == "message":
            for part in item["content"]:
                urls += [a["url"] for a in part.get("annotations") or [] if a["type"] == "url_citation"]
    return {"urls": urls}


def report(label, out, blocked):
    if "error" in out:
        show(f"{label}: ERROR", out["error"])
        return
    urls = sorted({u.split("?utm_source=")[0].split("&utm_source=")[0] for u in out["urls"]})
    hits = blocked_hits(urls, blocked or [])
    same_site = [u for u in urls if "cellosaurus.org" in u or "atcc.org" in u]
    show(label, f"{len(urls)} distinct URLs; on cellosaurus.org or atcc.org: {len(same_site)}\\n"
         + "\\n".join(f"  {u}" for u in same_site or ["(none)"])
         + f"\\nMatching the block list {blocked or []}: " + (", ".join(hits) if hits else "none"))"""),
code("""for label, blocked in [("ANTHROPIC, no block", None),
                       ("ANTHROPIC, domains blocked", BLOCK_DOMAINS),
                       ("ANTHROPIC, one path blocked", BLOCK_PATH)]:
    report(label, anthropic_search(blocked), blocked)"""),
code("""for label, blocked in [("OPENAI, no block", None),
                       ("OPENAI, domains blocked", BLOCK_DOMAINS),
                       ("OPENAI, one path blocked", BLOCK_PATH)]:
    report(label, openai_search(blocked), blocked)"""),
md("**What this run shows** (one run per condition; searches vary from run to run):\n\n- **Blocking domains works on both.** With `cellosaurus.org` and `atcc.org` blocked, no URL from either site came back: not among Anthropic's results or citations, and not among the sources OpenAI consulted (OpenAI enforces it in the search itself, not only in what it cites). The searches returned other sites in their place.\n- **Anthropic accepts a path; OpenAI does not.** OpenAI rejects `atcc.org/products/ccl-225` with `400 Invalid domain`: its filter takes domains only. Anthropic excluded that URL and kept the site's other pages (`ccl-221`).\n- **A path blocks a URL, not a document.** With `atcc.org/products/ccl-225` blocked, the same ATCC page came back under its older address, `atcc.org/Products/All/CCL-225.aspx`. One page can have several URLs: old paths, mirrors, PDFs, `doi.org` redirects.\n\n**For leakage control:** block whole domains where a whole site should not be read (preprint servers, review sites). For one document, such as the published version of the preprint under review, a path is not reliable. The check on returned sources has to match by title or DOI, not by URL, and it can only withhold an answer afterwards: the inner model has already read the page.\n"),
]
