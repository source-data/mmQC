"""The PubMed MCP server: the seven tools, a date limit and a record per
session.

One server serves every session of a run (so that one rate limiter holds
NCBI's limit across them). A session names itself and its date limit in two
HTTP headers its host sends with every request:

- `Mmqc-Session`: where its record goes, a relative path under the server's
  record directory (letters, digits, `.`, `_`, `-`, `/`; no `..`);
- `Mmqc-Date-Limit`: YYYY/MM/DD, the latest date a record may have entered
  PubMed for this session.

The model never sees or sets either. The server's own `--date-limit`, if
given, is a ceiling: a session's limit can only be earlier. Over stdio (one
session per process) the command line gives both.

Every call is appended to `<record dir>/<session>/pubmed.jsonl`: the tool, its
input, the limit applied, each request sent to NCBI (without the key or the
email; whether it came from the cache, and its cache key), and the result or
the failure the model read.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, TextContent
from pydantic import BaseModel, BeforeValidator, Field, ValidationError

from . import models, tools
from .dates import DateLimit, earlier
from .eutils import REQUESTS, Cache, EUtils, redacted

SESSION_HEADER = "mmqc-session"
LIMIT_HEADER = "mmqc-date-limit"
RECORD_FILE = "pubmed.jsonl"
_SESSION = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")

INSTRUCTIONS = """PubMed, on NCBI's E-utilities: search the literature, read article records and abstracts, find
related articles, resolve citations and IDs, read open-access full text from PubMed Central, and look up MeSH
headings. When the session has a date limit, every tool keeps to it and says so in its result. How to write
queries, read the results and report them: the `builtin-pubmed-search` skill (also this server's prompt of that
name)."""

#: The server's skill, offered as an MCP prompt for clients that do not stage it
#: (our hosts stage the file from the package with a `pubmed` grant).
SKILL_NAME = "builtin-pubmed-search"


@dataclass
class Settings:
    eutils: EUtils
    #: The server's ceiling, and the limit of a session that names none.
    limit: DateLimit | None = None
    record_root: Path | None = None
    #: The session of a call that names none (stdio).
    session: str = "default"


def session_of(headers: Mapping[str, str] | None, settings: Settings) -> tuple[str, DateLimit | None]:
    """The calling session's name and date limit, from its headers."""
    sent = {k.lower(): v for k, v in (headers or {}).items()}
    session = sent.get(SESSION_HEADER, "").strip() or settings.session
    if not _SESSION.match(session) or ".." in session.split("/"):
        raise ToolError(f"The server cannot record this session: {SESSION_HEADER} {session!r} is not a safe name.")
    limit = settings.limit
    if sent.get(LIMIT_HEADER, "").strip():
        try:
            limit = earlier(limit, DateLimit.parse(sent[LIMIT_HEADER]))
        except ValueError as exc:
            raise ToolError(f"The session's date limit is not usable: {exc}") from exc
    return session, limit


class Recorder:
    def __init__(self, root: Path | None):
        self.root = root
        self._lock = asyncio.Lock()

    async def write(self, session: str, entry: dict[str, Any]) -> None:
        if self.root is None:
            return
        path = self.root / session / RECORD_FILE
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        async with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)


def _as_text(value: Any) -> Any:
    """A number where text is expected (a year, a page, a PMID), as text:
    models send them both ways (dagskill's sessions sent `"year": 2017`)."""
    return str(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else value


#: Text that also accepts a number; the schema still says string.
Text = Annotated[str, BeforeValidator(_as_text)]


class Citation(BaseModel):
    """One citation, as in a reference list. Give what you have."""

    journal: Text | None = Field(None, description="Journal title or its abbreviation, e.g. 'Nat Commun'.")
    year: Text | None = Field(None, description="Publication year, e.g. '2017'.")
    volume: Text | None = Field(None, description="Volume.")
    first_page: Text | None = Field(None, description="First page, or the article number.")
    author: Text | None = Field(None, description="First author: last name and initials, e.g. 'Christopher MA'.")
    key: Text | None = Field(None, description="Your label for this citation, returned with its match.")


PMIDS = Annotated[list[Text], Field(description="PubMed IDs, e.g. ['28993646'].")]


def as_result(model: type[BaseModel], result: dict[str, Any]) -> dict[str, Any]:
    """A tool's result, checked against its output schema and written out
    once: without the fields left at their defaults (no nulls, no empty
    lists, except the lists a result is about, which have no default). The
    same JSON is the text the model reads and the structured content."""
    return model.model_validate(result).model_dump(mode="json", exclude_defaults=True)


def build_server(settings: Settings) -> MCPServer:
    server = MCPServer(name="pubmed", instructions=INSTRUCTIONS)
    recorder = Recorder(settings.record_root)

    async def run(ctx: Context | None, name: str, inputs: dict[str, Any], fn,
                  model: type[BaseModel]) -> CallToolResult:
        session, limit = session_of(ctx.headers if ctx is not None else None, settings)
        call = tools.Call(settings.eutils, limit)
        log: list[dict[str, Any]] = []
        token = REQUESTS.set(log)
        started = time.time()
        entry: dict[str, Any] = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)), "tool": name,
                                 "input": inputs, "date_limit": str(limit) if limit else None}
        try:
            result = await tools.guarded(fn(call, **inputs))
            data = as_result(model, result)
        except (tools.ToolFailure, ValidationError) as exc:
            error = (str(exc) if isinstance(exc, tools.ToolFailure)
                     else f"The server's result did not match its schema ({exc.error_count()} errors).")
            entry |= {"requests": [redacted(r) for r in log], "error": error,
                      "seconds": round(time.time() - started, 3)}
            if isinstance(exc, ValidationError):
                entry["schema_errors"] = exc.errors(include_url=False, include_input=False)
            await recorder.write(session, entry)
            raise ToolError(error) from exc
        finally:
            REQUESTS.reset(token)
        entry |= {"requests": [redacted(r) for r in log], "result": data, "seconds": round(time.time() - started, 3)}
        await recorder.write(session, entry)
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
                              structured_content=data)

    @server.prompt(name=SKILL_NAME, title="PubMed search", description=(
        "How to search PubMed with this server's tools: writing queries, reading the results, reporting them."))
    def pubmed_search_skill() -> str:
        from mmqc_harness.skills import builtin_skills

        (skill,) = [s for s in builtin_skills("pubmed") if s["name"] == SKILL_NAME]
        return skill["text"]

    @server.tool(description=(
        "Search PubMed. The query takes PubMed's syntax: AND/OR/NOT, quoted phrases, field tags such as [tiab], "
        "[au], [mh], [ta], [dp]. Returns the total count, a page of short records (PMID, title, authors, journal, "
        "dates, DOI, PMC ID) and PubMed's translation of the query. Dates filter by publication (pdat), entry "
        "(edat) or modification (mdat) date; give either end or both. How to write queries and read the results: "
        "the builtin-pubmed-search skill."))
    async def search_articles(
        query: Annotated[str, Field(description="The PubMed query.")],
        ctx: Context,
        max_results: Annotated[int, Field(description="Records to return, 1 to 100.")] = 20,
        retstart: Annotated[int, Field(description="Index of the first record, for the next page.")] = 0,
        sort: Annotated[Literal["relevance", "pub_date", "author", "journal_name", "title"],
                        Field(description="The order of the results: pub_date (most recent first, the "
                                          "default) or relevance (PubMed's Best Match), author, journal_name, "
                                          "title.")] = "pub_date",
        date_from: Annotated[str | None, Field(description="Earliest date, YYYY/MM/DD (or YYYY/MM, YYYY).")] = None,
        date_to: Annotated[str | None, Field(description="Latest date, YYYY/MM/DD (or YYYY/MM, YYYY).")] = None,
        datetype: Annotated[Literal["pdat", "edat", "mdat"],
                            Field(description="pdat (publication), edat (entry in PubMed) or mdat (modification).")] = "pdat",
    ) -> Annotated[CallToolResult, models.SearchResult]:
        return await run(ctx, "search_articles", {
            "query": query, "max_results": max_results, "retstart": retstart, "sort": sort,
            "date_from": date_from, "date_to": date_to, "datetype": datetype},
            tools.search_articles, models.SearchResult)

    @server.tool(description=(
        "Full PubMed records for PMIDs: title, abstract (every section), authors with affiliations and ORCID, "
        "journal, dates, publication types, DOI, PMC ID, MeSH terms and keywords."))
    async def get_article_metadata(pmids: PMIDS, ctx: Context) -> Annotated[CallToolResult, models.MetadataResult]:
        return await run(ctx, "get_article_metadata", {"pmids": pmids},
                         tools.get_article_metadata, models.MetadataResult)

    @server.tool(description=(
        "Articles linked to PMIDs. pubmed_pubmed: PubMed's similar articles, ranked by score, with short records. "
        "pubmed_pmc: the article's PubMed Central version. pubmed_gene, pubmed_protein, pubmed_nucleotide: linked "
        "NCBI records."))
    async def find_related_articles(
        pmids: PMIDS,
        ctx: Context,
        link_type: Annotated[Literal["pubmed_pubmed", "pubmed_pmc", "pubmed_gene", "pubmed_protein", "pubmed_nucleotide"],
                             Field(description="Which links.")] = "pubmed_pubmed",
        max_results: Annotated[int, Field(description="Links per PMID, 1 to 100.")] = 20,
    ) -> Annotated[CallToolResult, models.RelatedResult]:
        return await run(ctx, "find_related_articles",
                         {"pmids": pmids, "link_type": link_type, "max_results": max_results},
                         tools.find_related_articles, models.RelatedResult)

    @server.tool(description="Convert between PMIDs, PMC IDs and DOIs.")
    async def convert_article_ids(
        ids: Annotated[list[Text], Field(description="IDs of one type, e.g. ['10.1038/s41467-017-00922-9'].")],
        ctx: Context,
        id_type: Annotated[Literal["pmid", "pmcid", "doi"], Field(description="The type of the IDs given.")] = "pmid",
    ) -> Annotated[CallToolResult, models.ConvertResult]:
        return await run(ctx, "convert_article_ids", {"ids": ids, "id_type": id_type},
                         tools.convert_article_ids, models.ConvertResult)

    @server.tool(description=(
        "Find the PMIDs of citations, as written in a reference list (journal, year, volume, first page, first "
        "author). Each comes back found (with a short record), not_found or ambiguous."))
    async def lookup_article_by_citation(
        citations: list[Citation], ctx: Context,
    ) -> Annotated[CallToolResult, models.CitationResult]:
        given = [c.model_dump() if isinstance(c, BaseModel) else dict(c) for c in citations]
        return await run(ctx, "lookup_article_by_citation", {"citations": given},
                         tools.lookup_article_by_citation, models.CitationResult)

    @server.tool(description=(
        "Full text from PubMed Central, for articles in its open-access subset: sections, figure captions and the "
        "licence. Other articles come back with available false."))
    async def get_full_text_article(
        pmc_ids: Annotated[list[Text], Field(description="PMC IDs, e.g. ['PMC5634471']; at most 10.")],
        ctx: Context,
    ) -> Annotated[CallToolResult, models.FullTextResult]:
        return await run(ctx, "get_full_text_article", {"pmc_ids": pmc_ids},
                         tools.get_full_text_article, models.FullTextResult)

    @server.tool(description=(
        "Look up MeSH, PubMed's controlled vocabulary: headings matching a term, with their scope note, entry "
        "terms, tree numbers and allowed subheadings. Search with a heading as \"Heading\"[mh]."))
    async def lookup_mesh(
        term: Annotated[str, Field(description="A word or phrase, e.g. 'tauopathy'.")],
        ctx: Context,
        max_results: Annotated[int, Field(description="Headings to return, 1 to 50.")] = 10,
    ) -> Annotated[CallToolResult, models.MeshResult]:
        return await run(ctx, "lookup_mesh", {"term": term, "max_results": max_results},
                         tools.lookup_mesh, models.MeshResult)

    return server


def main(argv: list[str] | None = None) -> None:
    """`mmqc-pubmed-server`: serve PubMed over stdio (one session) or HTTP
    (every session of a run, each naming itself in its headers). The API key
    is read from `NCBI_API_KEY` only, never from the command line."""
    p = argparse.ArgumentParser(prog="mmqc-pubmed-server", description=main.__doc__)
    p.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8791)
    p.add_argument("--date-limit", help="YYYY/MM/DD: the latest entry date shown; a ceiling for every session.")
    p.add_argument("--cache-dir", type=Path, help="Cache NCBI's responses here (none if not given).")
    p.add_argument("--offline", action="store_true", help="Serve only from the cache.")
    p.add_argument("--record-dir", type=Path, help="Write each session's calls under this directory.")
    p.add_argument("--session", default="default", help="The session of calls that name none (stdio).")
    p.add_argument("--email", help="The contact email NCBI asks for (default: NCBI_EMAIL).")
    args = p.parse_args(argv)
    try:
        limit = DateLimit.parse(args.date_limit) if args.date_limit else None
        eutils_kwargs: dict[str, Any] = {"cache": Cache(args.cache_dir) if args.cache_dir else None,
                                         "offline": args.offline}
        if args.email:
            eutils_kwargs["email"] = args.email
        eutils = EUtils.from_environment(**eutils_kwargs)
    except ValueError as exc:
        p.error(str(exc))
    settings = Settings(eutils=eutils, limit=limit, record_root=args.record_dir, session=args.session)
    server = build_server(settings)
    if not eutils.email:
        print("mmqc-pubmed-server: no contact email (NCBI_EMAIL or --email); NCBI asks for one.", file=sys.stderr)
    if args.transport == "stdio":
        server.run("stdio")
    else:
        server.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
