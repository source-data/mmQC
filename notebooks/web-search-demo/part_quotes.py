QUOTE_CELLS = [
md("""## 6. The quote check: are the quoted snippets really on the pages?

Each citation in Anthropic's `web_search` answer carries `cited_text`, up to 150 characters that are meant to come from the page cited. Trust in an answer rests on those quotes being text from that page, not text the model wrote. The docs say they are; here we test it:

1. Ask a few questions through `web_search` and collect each citation's URL and quote. Each question is asked with both tool versions: the basic `web_search_20250305`, and `web_search_20260318`, which filters results by running code first (does it still return quotes?).
2. Fetch every cited page **ourselves**, from this machine (HTML or PDF). If our fetch fails, fall back to the API's `web_fetch` (with Haiku, so it is cheap), which fetches from Anthropic's servers.
3. Look for each quote in its page's text, after making spacing, quotation marks and dashes uniform.

The quotes come as markdown (bold marks, `\\[` escapes, `#` headings, `...` where cut at 150 characters), so the markup is removed before matching. Each quote then ends up in one class:

- **found**: word for word;
- **found, spacing differs**: the same letters, with spaces in other places;
- **found in pieces**: each line of the quote is on the page, but not next to each other;
- **close**: a fuzzy match of 90% or more;
- **not found**;
- **page not read**: the fetch failed, or returned under 2,000 characters (a page built by JavaScript gives only its shell).

A page we could not read, or one that has changed since it was indexed, says nothing against the quote, so those are counted apart.

The answer also comes as text segments, each with or without citations; the segments without one are what `ask_web` would mark as unsupported.

**Cost:** six searches with `MODEL`, plus a few cheap fetches; about \\$0.50."""),
code("""import html, io, re, unicodedata
from collections import Counter

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader
from rapidfuzz import fuzz

QUOTE_QUESTIONS = [
    QUESTION,
    "What ipTM value do AlphaFold's documentation or papers give as the threshold for a confident "
    "prediction of a protein complex? Search the web, then answer in three sentences with your sources.",
    "Where in the human genome is the TP53 gene: chromosome, band, and coordinates on GRCh38? "
    "Search the web, then answer in three sentences with your sources.",
]
SEARCH_VERSIONS = ["web_search_20250305", "web_search_20260318"]


def cited_search(question, version):
    \"\"\"One web_search call. Returns the body, the answer's text segments with their citations, and the result URLs.\"\"\"
    body = call_api(tools=[{"type": version, "name": "web_search", "max_uses": 2}],
                    messages=[{"role": "user", "content": question}])
    segments, results = [], []
    for b in body["content"]:
        if b["type"] == "web_search_tool_result" and isinstance(b["content"], list):
            results += [r["url"] for r in b["content"]]
        elif b["type"] == "text":
            segments.append({"text": b["text"], "citations": [
                {"url": c.get("url"), "title": c.get("title"), "quote": c.get("cited_text") or "",
                 "type": c.get("type")}
                for c in b.get("citations") or []]})
    return {"body": body, "segments": segments, "results": results}


quote_runs = []
for q in QUOTE_QUESTIONS:
    for v in SEARCH_VERSIONS:
        try:
            run = cited_search(q, v)
        except anthropic.APIStatusError as exc:
            show(f"{v}: ERROR", f"{exc.status_code}: {exc.message}")
            continue
        quote_runs.append({"question": q, "version": v, **run})
        segs = run["segments"]
        n_cit = sum(len(s["citations"]) for s in segs)
        n_bare = sum(1 for s in segs if not s["citations"] and s["text"].strip())
        print(f"{v} | {q[:70]}...")
        print(f"   blocks: {dict(Counter(b['type'] for b in run['body']['content']))}")
        print(f"   {len(run['results'])} results, {len(segs)} text segments, {n_cit} citations, "
              f"{n_bare} segments without a citation | input tokens {run['body']['usage']['input_tokens']:,}")
        if not n_cit:
            print("   answer, with no citation:", " ".join(s["text"] for s in segs).strip()[:300].replace("\\n", " "), "...")"""),
md("""One answer, segment by segment, as `ask_web` would pass it on: each segment with the quotes behind it, or marked as having none."""),
code("""for s in quote_runs[0]["segments"]:
    if not s["text"].strip():
        continue
    if s["citations"]:
        quotes = "\\n".join(f'   [{c["title"]}] "{c["quote"]}"' for c in s["citations"])
        show("SEGMENT, cited", s["text"].strip() + "\\n" + quotes)
    else:
        show("SEGMENT, no citation", s["text"].strip())"""),
md("""Now fetch every cited page and look for each quote in it."""),
code("""BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def fetch_ourselves(url):
    r = httpx.get(url, follow_redirects=True, timeout=30, headers={"User-Agent": BROWSER_UA})
    r.raise_for_status()
    if "pdf" in r.headers.get("content-type", "") or r.content[:4] == b"%PDF":
        return "\\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r.content)).pages), "ours, PDF"
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return soup.get_text(" "), "ours, HTML"


def fetch_via_api(url):
    raw = client.messages.with_raw_response.create(
        model="claude-haiku-5-5", max_tokens=1024,
        tools=[{"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 1}],
        messages=[{"role": "user", "content": f"Fetch {url} and reply 'done'."}],
    )
    for b in json.loads(raw.http_response.text)["content"]:
        if b["type"] == "web_fetch_tool_result" and b["content"].get("type") == "web_fetch_result":
            source = b["content"]["content"]["source"]
            if source["type"] == "text":
                return source["data"], "API web_fetch"
            raise ValueError(f"web_fetch returned {source['type']} {source.get('media_type')}")
        if b["type"] == "web_fetch_tool_result":
            raise ValueError(f"web_fetch error: {b['content']}")
    raise ValueError("no web_fetch result")


def norm(s):
    s = unicodedata.normalize("NFKC", html.unescape(s))
    s = s.translate(str.maketrans({"\\u2018": "'", "\\u2019": "'", "\\u201c": '"', "\\u201d": '"',
                                   "\\u2013": "-", "\\u2014": "-", "\\u2212": "-", "\\u00a0": " "}))
    return re.sub(r"\\s+", " ", s).strip().lower()


MIN_PAGE = 2000   # characters; fewer is a page built by JavaScript, or an error page
pages = {}   # url -> {"text": ..., "how": ...} or {"error": ...}
cited_urls = sorted({c["url"] for run in quote_runs for s in run["segments"] for c in s["citations"]})
for url in cited_urls:
    errors = []
    for fetch in (fetch_ourselves, fetch_via_api):
        try:
            text, how = fetch(url)
            if len(text.strip()) < MIN_PAGE:
                raise ValueError(f"only {len(text.strip())} characters of text")
            pages[url] = {"text": text, "how": how}
            break
        except Exception as exc:
            errors.append(f"{fetch.__name__}: {type(exc).__name__}: {str(exc)[:120]}")
    else:
        pages[url] = {"error": "; ".join(errors)}
    p = pages[url]
    print(f"{p.get('how', 'NOT FETCHED'):<14} {len(p.get('text', '')):>8,}  {url}")
    if "error" in p:
        print("               ", p["error"])"""),
code("""def unmark(quote):
    # remove the markdown the quotes come in: bold, escapes, superscripts, headings, the "..." of a cut
    q = quote.strip()
    q = re.sub(r"(\\.\\.\\.|\u2026)$", "", q)
    q = q.replace("**", "").replace("__", "")
    q = re.sub(r"\\\\([\\[\\]()*_#.\\-+!`])", r"\\1", q)
    q = q.replace("^", "")
    q = re.sub(r"(?m)^\\s*#+\\s*", "", q)
    return q


def classify(quote, page):
    if "error" in page:
        return "page not read", None, ""
    q, t = norm(unmark(quote)), norm(page["text"])
    if not q:
        return "no quote", None, ""
    if q in t:
        return "found", 100.0, ""
    squash = lambda x: x.replace(" ", "")
    if squash(q) in squash(t):
        return "found, spacing differs", 100.0, ""
    lines = [norm(x) for x in unmark(quote).splitlines() if len(norm(x)) >= 3]
    if len(lines) > 1 and all(squash(x) in squash(t) for x in lines):
        return "found in pieces", 100.0, ""
    a = fuzz.partial_ratio_alignment(q, t)
    excerpt = t[a.dest_start:a.dest_end]
    return ("close" if a.score >= 90 else "not found"), round(a.score, 1), excerpt


checks = []
for run in quote_runs:
    for s in run["segments"]:
        for c in s["citations"]:
            verdict, score, excerpt = classify(c["quote"], pages[c["url"]])
            checks.append({"version": run["version"], "url": c["url"], "quote": c["quote"],
                           "verdict": verdict, "score": score, "excerpt": excerpt,
                           "how": pages[c["url"]].get("how")})

ORDER = ["found", "found, spacing differs", "found in pieces", "close", "not found", "page not read", "no quote"]
for v in SEARCH_VERSIONS:
    counts = Counter(c["verdict"] for c in checks if c["version"] == v)
    print(f"{v}: {sum(counts.values())} citations | " + ", ".join(f"{k} {counts[k]}" for k in ORDER if counts[k]))
counts = Counter(c["verdict"] for c in checks)
print(f"{'all':<19}: {len(checks)} citations | " + ", ".join(f"{k} {counts[k]}" for k in ORDER if counts[k]))
print("quote lengths:", sorted(len(c["quote"]) for c in checks))"""),
md("""The quotes that were not found word for word, beside the closest passage on the page:"""),
code("""shown = set()
for c in checks:
    if c["verdict"] in ("found", "found, spacing differs", "found in pieces") or (c["url"], c["quote"]) in shown:
        continue
    shown.add((c["url"], c["quote"]))
    body = f'{c["url"]}  (fetched: {c["how"]})\\nQUOTE: "{c["quote"]}"'
    if c["excerpt"]:
        body += f'\\nPAGE:  "{c["excerpt"]}"'
    show(f'{c["verdict"].upper()} {"" if c["score"] is None else c["score"]}', body)"""),
md(r"""**What this run shows** (three questions, each asked once per tool version; searches vary from run to run):

- **`web_search_20260318` returned no citations at all.** In all three questions its answer names sources in the text but carries no `citations`, so no quotes. An earlier run of this part gave the same (0 citations in 3 questions). For `ask_web`, the basic `web_search_20250305` is the one that gives quotes.
- **Where we could read the page, the quote is on the page.** `web_search_20250305` gave 12 citations, 7 of them on pages we could read: 3 found word for word, 1 with different spacing, 1 in pieces, 2 close. The 2 close ones differ only by the index's markup: a colon added after a label (`**Cytoband**:` for "Cytoband"), `·` between table fields. None looked written by the model.
- **The quotes are the search index's markdown of the page, not the page's text.** Bold marks (around the passage used, it seems), `\[` escapes, `#` headings, `·` between fields, and `...` where a quote is cut at 150 characters. Lines from different places on a page can sit next to each other in one quote.
- **5 of the 12 could not be checked.**
  - 4 pages could not be read: PubMed and NCBI Gene give a script only a shell, and `web_fetch` was refused with `too_many_requests`; OMIM refuses both with 403; alphafoldserver.com is built by JavaScript.
  - The AlphaFold FAQ counts as "not found", but its text is loaded by JavaScript: neither fetch contains "ipTM", only the site's frame.
  - Checking quotes from PubMed, NCBI or OMIM needs their APIs (our PubMed server for abstracts), not a page fetch.
- **A quote shows where a claim comes from, but not always the words that support it.**
  - The answer says DSMZ found the STR profile "identical to sister cell line DLD-1". The quote is cut at 150 characters ("...an authentic STR profile of the reference...") before those words.
  - The answer quotes a 1995 study: "DLD-1 and HCT-15 are identical genetically". The quote reads "These results **strongly suggest** that DLD-1 and HCT-15 are identical genetically". The answer dropped the hedge, and only the quote shows it."""),
]
