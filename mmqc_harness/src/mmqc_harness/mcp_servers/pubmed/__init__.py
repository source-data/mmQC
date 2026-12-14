"""PubMed as an MCP server of our own, on NCBI's E-utilities (the
`pubmed-server` extra; `mmqc-pubmed-server` runs it).

Seven tools, named as on Anthropic's PubMed server where the function is the
same: `search_articles`, `get_article_metadata`, `find_related_articles`,
`convert_article_ids`, `lookup_article_by_citation`, `get_full_text_article`,
and our `lookup_mesh`. A per-session date limit is enforced by the server
(`dates`), every call is recorded per session and NCBI's responses can be
cached (`eutils`). See `server` for how a session names itself.
"""

from .dates import DateLimit
from .manager import PubMedServer, pubmed_server
from .eutils import Cache, EUtils, EUtilsError
from .server import LIMIT_HEADER, SESSION_HEADER, Settings, build_server, main
from .tools import Call, ToolFailure

__all__ = ["Cache", "Call", "DateLimit", "EUtils", "EUtilsError", "LIMIT_HEADER", "PubMedServer", "SESSION_HEADER",
           "Settings", "ToolFailure", "build_server", "main", "pubmed_server"]
