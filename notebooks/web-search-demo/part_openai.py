OPENAI_CELLS = [
md("""## 2b. OpenAI's `web_search` (Responses API)

The same question to OpenAI: one `responses.create` call with the hosted `web_search` tool. As in part 2, the search runs on the vendor's side within the call, and the model reads the results. `include=["web_search_call.action.sources"]` asks for the full list of sources the search consulted, not only those cited.

Needs `OPENAI_API_KEY` (from `.env`). For EU processing the client would use `base_url="https://eu.api.openai.com/v1"` with a key from an EU-region project; this demo uses the default endpoint."""),
code("""from openai import OpenAI

OPENAI_MODEL = "gpt-6.1-sol"   # a reasoning model: only those can open pages and search within them
openai_client = OpenAI()

raw = openai_client.responses.with_raw_response.create(
    model=OPENAI_MODEL,
    reasoning={"effort": "low"},
    tools=[{"type": "web_search"}],
    include=["web_search_call.action.sources"],
    input=QUESTION,
)
oa = json.loads(raw.http_response.text)          # the response body as sent over the wire
print("status:", oa["status"], "| model:", oa["model"])
print("output items:", [item["type"] for item in oa["output"]])
print("usage:", json.dumps(oa["usage"], indent=1))"""),
code("""oa_sources = []
for item in oa["output"]:
    t = item["type"]
    if t == "reasoning":
        summary = " ".join(s.get("text", "") for s in item.get("summary") or [])
        show("REASONING (summary only, if any)", summary or "(none returned)")
    elif t == "web_search_call":
        action = item.get("action") or {}
        sources = action.get("sources") or []
        oa_sources += sources
        details = {k: v for k, v in action.items() if k != "sources"}
        show(f"WEB SEARCH CALL: {action.get('type')}", json.dumps(details, ensure_ascii=False)
             + (f"\\n{len(sources)} sources consulted:\\n" + "\\n".join(
                 f"• {s.get('url')}" for s in sources) if sources else ""))
    elif t == "message":
        for part in item["content"]:
            if part["type"] != "output_text":
                continue
            text = part["text"]
            show("MODEL WRITES", text)
            for a in part.get("annotations") or []:
                if a["type"] == "url_citation":
                    span = text[a["start_index"]:a["end_index"]]
                    print(f"   cites {a['url']}\\n     title: {a.get('title')!r}\\n"
                          f"     where its link sits in the answer: {span!r}\\n")"""),
md("""**What to notice.**

- **The model read the results within the call**, as with Anthropic's `web_search`; reasoning models may also open pages and search within them (`open_page`, `find_in_page` actions).
- **Our code gets no page text at all**: not even an encrypted copy. A citation gives a URL, a title, and the position of its inline link in the answer (as printed above), not a quotation from the page. OpenAI also appends `utm_source=openai` to the URLs it cites.
- **The full list of sources consulted** comes back on request, which Anthropic's API does not give beyond the results of each search. That list is what a leakage check would read."""),
]
