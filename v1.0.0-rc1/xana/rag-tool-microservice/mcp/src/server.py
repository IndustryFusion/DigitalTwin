# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""FastMCP server exposing the RAG microservices as intent-callable tools.

Each tool is a thin forwarder to either the ``ingestion-service`` (writes:
ingest + document management) or the ``retrieval-service`` (reads: retrieve +
answer) REST endpoint via httpx. The tool surface (names, descriptions,
arguments) is what an orchestrator sees when routing by message intent — the
underlying two-service split is transparent to the caller.
"""

from __future__ import annotations

import hmac
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AccessToken, TokenVerifier, require_scopes

from .settings import settings

logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
logger = logging.getLogger("rag-mcp")

_ingestion_client: httpx.Client | None = None
_retrieval_client: httpx.Client | None = None


SCOPE_READ = "read"
SCOPE_WRITE = "write"


class ApiKeyVerifier(TokenVerifier):
    """Accepts the static bearer tokens ``MCP_API_KEY`` (all tools) and
    ``MCP_READ_API_KEY`` (query and list tools only)."""

    def __init__(self, api_key: Optional[str], read_api_key: Optional[str] = None) -> None:
        super().__init__()
        self._keys = [
            (key.encode(), client_id, scopes)
            for key, client_id, scopes in (
                (api_key, "mcp-admin", [SCOPE_READ, SCOPE_WRITE]),
                (read_api_key, "mcp-reader", [SCOPE_READ]),
            )
            if key
        ]

    async def verify_token(self, token: str) -> AccessToken | None:
        for key, client_id, scopes in self._keys:
            if hmac.compare_digest(token.encode(), key):
                return AccessToken(token=token, client_id=client_id, scopes=scopes)
        return None


def _auth_provider() -> ApiKeyVerifier | None:
    if settings.MCP_API_KEY or settings.MCP_READ_API_KEY:
        return ApiKeyVerifier(settings.MCP_API_KEY, settings.MCP_READ_API_KEY)
    if settings.MCP_AUTH_DISABLED:
        logger.warning(
            "MCP_AUTH_DISABLED is set — the MCP endpoint is open to anyone who "
            "can reach it; only network isolation protects it."
        )
        return None
    raise RuntimeError(
        "MCP_API_KEY is not set. Set it, or MCP_AUTH_DISABLED=true to run "
        "without authentication."
    )


def _service_headers() -> Dict[str, str]:
    return {"X-API-Key": settings.SERVICE_API_KEY} if settings.SERVICE_API_KEY else {}


def _ingestion_http() -> httpx.Client:
    global _ingestion_client
    if _ingestion_client is None:
        _ingestion_client = httpx.Client(
            base_url=settings.INGESTION_SERVICE_URL.rstrip("/"),
            timeout=settings.REQUEST_TIMEOUT_SECONDS,
            headers=_service_headers(),
        )
    return _ingestion_client


def _retrieval_http() -> httpx.Client:
    global _retrieval_client
    if _retrieval_client is None:
        _retrieval_client = httpx.Client(
            base_url=settings.RETRIEVAL_SERVICE_URL.rstrip("/"),
            timeout=settings.REQUEST_TIMEOUT_SECONDS,
            headers=_service_headers(),
        )
    return _retrieval_client


def _checked_json(resp: httpx.Response) -> Any:
    """Return the upstream's JSON, or a ToolError quoting only its status and
    client-safe ``detail``, not the internal URL raise_for_status would add."""
    if resp.is_error:
        try:
            detail = resp.json().get("detail")
        except (ValueError, AttributeError):
            detail = None
        raise ToolError(f"Upstream service returned {resp.status_code}: {detail}")
    return resp.json()


def _ingest_request(method: str, path: str, **kwargs) -> Any:
    return _checked_json(_ingestion_http().request(method, path, **kwargs))


def _retrieve_request(method: str, path: str, **kwargs) -> Any:
    return _checked_json(_retrieval_http().request(method, path, **kwargs))


def _realm_params(realm: Optional[str]) -> Dict[str, str]:
    """Query parameters naming the realm, if any. The services check its form."""
    return {"realm": realm} if realm is not None else {}


def create_mcp() -> FastMCP:
    mcp = FastMCP(
        name=settings.MCP_SERVER_NAME,
        auth=_auth_provider(),
        # Other exceptions (e.g. a connection error naming an upstream host)
        # reach the client as a generic message.
        mask_error_details=True,
        instructions=(
            "Multimodal RAG knowledge tool for machine operational manuals. "
            "Use these tools when the orchestrator needs additional, grounded "
            "knowledge that lives in ingested technical documentation — e.g. "
            "operating manuals, maintenance and safety instructions, spare-part "
            "lists and labelled diagrams for industrial machines (plasma "
            "cutters, waterjet cutters, CNC, etc.), including German-language "
            "content with figures, arrows, callouts and tables. Prefer the "
            "'*_structured' tools (ingest_doc_structured_*, "
            "answer_from_doc_structured, search_doc_structured) as the "
            "recommended default — they give materially better accuracy on "
            "tables and figures via section-aware, layout-based parsing. Use "
            "the plain tools (ingest_manual_*, answer_from_manuals, "
            "search_doc) only for documents already ingested that way. Prefer "
            "'answer_from_doc_structured' for a grounded natural-language "
            "reply, or 'search_doc_structured' to fetch raw evidence "
            "passages."
        ),
    )

    # ----------------------------- Retrieval ----------------------------- #
    @mcp.tool(
        name="answer_from_manuals",
        description=(
            "Answer a question using the ingested machine operational manuals "
            "(multimodal RAG, default page-text pipeline). Prefer "
            "'answer_from_doc_structured' instead for documents ingested via "
            "'ingest_doc_structured_path'/'ingest_doc_structured_base64' — the "
            "section-aware structured pipeline is the recommended default for "
            "image/table-heavy manuals. Call this whenever the conversation "
            "needs factual, source-grounded knowledge about a machine's "
            "operation, setup, maintenance, safety, error codes, parameters or "
            "parts that would be found in its manual/datasheet — instead of "
            "guessing. Retrieves and reranks the most relevant text, tables "
            "and figures, then a vision-language model answers grounded on "
            "that evidence AND the actual diagram images. Answers in the "
            "question's language (German-aware). Optional 'filename' "
            "restricts to one manual. Returns { answer, sources }."
        ),
    )
    def answer_from_manuals(
        query: str,
        top_k: Optional[int] = None,
        top_n: Optional[int] = None,
        filename: Optional[str] = None,
    ) -> Dict[str, Any]:
        body = {"query": query, "top_k": top_k, "top_n": top_n, "filename": filename}
        return _retrieve_request("POST", "/answer", json=body)

    @mcp.tool(
        name="search_doc",
        description=(
            "Retrieve the most relevant evidence passages (text, tables, image "
            "captions and figures) from the ingested machine manuals/documents "
            "for a query, reranked for relevance (default page-text pipeline). "
            "Prefer 'search_doc_structured' for documents ingested via the "
            "structured pipeline. Use when the orchestrator wants the raw "
            "supporting snippets/citations rather than a composed answer. "
            "Returns ranked records with source document filename, page, scores "
            "and content type. Optional 'filename' restricts to one document."
        ),
    )
    def search_doc(
        query: str,
        top_k: Optional[int] = None,
        top_n: Optional[int] = None,
        filename: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        body = {"query": query, "top_k": top_k, "top_n": top_n, "filename": filename}
        return _retrieve_request("POST", "/retrieve", json=body)

    # ----------------------------- Ingestion ----------------------------- #
    @mcp.tool(
        name="ingest_manual_path",
        auth=require_scopes(SCOPE_WRITE),
        description=(
            "Add a machine operational manual (PDF with images, diagrams and "
            "tables) to the knowledge base from a server-visible file path "
            "(must lie inside the server's INGEST_ALLOWED_DIR), "
            "using the default page-text pipeline. Prefer "
            "'ingest_doc_structured_path' instead for image/table-heavy "
            "manuals — the section-aware structured pipeline is the "
            "recommended default for accuracy on tables and figures. "
            "Extracts text/tables, renders pages, embeds figures and stores "
            "them for later retrieval. Returns an ingestion summary."
        ),
    )
    def ingest_manual_path(pdf_path: str) -> Dict[str, Any]:
        return _ingest_request("POST", "/ingest/path", json={"pdf_path": pdf_path})

    @mcp.tool(
        name="ingest_manual_base64",
        auth=require_scopes(SCOPE_WRITE),
        description=(
            "Add a machine operational manual provided as a base64-encoded PDF "
            "to the knowledge base, using the default page-text pipeline (same "
            "multimodal pipeline as ingest_manual_path). Prefer "
            "'ingest_doc_structured_base64' instead for image/table-heavy "
            "manuals. Provide 'filename' and 'pdf_base64'. Works in the "
            "background: returns a 'job_id', ask for its result with "
            "'get_ingestion_job'."
        ),
    )
    def ingest_manual_base64(filename: str, pdf_base64: str) -> Dict[str, Any]:
        return _ingest_request(
            "POST",
            "/ingest/base64",
            json={"filename": filename, "pdf_base64": pdf_base64},
        )

    @mcp.tool(
        name="ingest_manuals_paths",
        auth=require_scopes(SCOPE_WRITE),
        description=(
            "Add multiple machine operational manuals (PDFs) to the knowledge "
            "base in one call, given a list of server-visible file paths "
            "(inside the server's INGEST_ALLOWED_DIR). Each "
            "file is ingested independently — a failure on one does not stop "
            "the others. Returns { total, succeeded, failed, results }."
        ),
    )
    def ingest_manuals_paths(pdf_paths: List[str]) -> Dict[str, Any]:
        return _ingest_request("POST", "/ingest/paths", json={"pdf_paths": pdf_paths})

    @mcp.tool(
        name="ingest_manuals_folder",
        auth=require_scopes(SCOPE_WRITE),
        description=(
            "Add every PDF found in a server-visible folder (recursively; must "
            "lie inside the server's INGEST_ALLOWED_DIR) to the "
            "knowledge base in one call. Optional 'pattern' glob (default "
            "'*.pdf'). Returns { total, succeeded, failed, results }."
        ),
    )
    def ingest_manuals_folder(folder_path: str, pattern: str = "*.pdf") -> Dict[str, Any]:
        return _ingest_request(
            "POST",
            "/ingest/folder",
            json={"folder_path": folder_path, "pattern": pattern},
        )

    @mcp.tool(
        name="get_ingestion_job",
        description=(
            "Ask whether an upload worked. Takes the 'job_id' that "
            "'ingest_manual_base64' or 'ingest_doc_structured_base64' "
            "returned; set 'structured' to true for the latter. Returns "
            "{ status, progress, summary, error }, status being 'processing', "
            "'completed' or 'failed'. For a structured upload into a realm, "
            "pass the same 'realm'."
        ),
    )
    def get_ingestion_job(
        job_id: str, structured: bool = False, realm: Optional[str] = None
    ) -> Dict[str, Any]:
        if not structured:
            return _ingest_request("GET", f"/jobs/{quote(job_id, safe='')}")
        return _ingest_request(
            "GET", f"/structured/jobs/{quote(job_id, safe='')}", params=_realm_params(realm)
        )

    @mcp.tool(
        name="describe_models",
        description=(
            "The models the knowledge base uses, per stage: embedding (indexing "
            "and search), vlm (figure captions, document descriptions and "
            "answers) and reranker, each with its provider, its model and "
            "whether its endpoint lists it ('available': true, false, or null "
            "when the endpoint offers no model list). Reads only."
        ),
    )
    def describe_models() -> Dict[str, Any]:
        health = _retrieve_request("GET", "/health", params={"models": "true"})
        return {stage: health.get(stage) or {} for stage in ("embedding", "vlm", "reranker")}

    # ---------------------------- Management ----------------------------- #
    @mcp.tool(
        name="list_manuals",
        description=(
            "List the machine manuals currently in the knowledge base that "
            "were ingested with 'ingest_manual_*' (default pipeline). See "
            "'list_docs_structured' for those of the structured pipeline."
        ),
    )
    def list_manuals() -> List[Dict[str, Any]]:
        return _ingest_request("GET", "/documents")

    @mcp.tool(
        name="delete_manual",
        auth=require_scopes(SCOPE_WRITE),
        description=(
            "Remove a machine manual (all its records) from the knowledge base "
            "by filename, as 'list_manuals' names it. Use "
            "'delete_doc_structured' for documents of the structured pipeline."
        ),
    )
    def delete_manual(filename: str) -> Dict[str, Any]:
        # Encode as a single path segment so "/" or ".." in the name can't
        # re-route the request to a different upstream endpoint.
        return _ingest_request("DELETE", f"/documents/{quote(filename, safe='')}")

    # -------------------- Structured pipeline (recommended) --------------- #
    # Section/subsection-aware pipeline — the RECOMMENDED DEFAULT for
    # image/table-heavy documents (e.g. operational manuals with diagrams,
    # tables and spec sheets). Also accepts DOCX and Markdown (not just
    # PDF) and returns section breadcrumbs in its sources. Backed by a
    # separate index from the default page-text pipeline above, so ingest
    # and query through the *_structured tools consistently for a given
    # document (mixing base ingestion with structured queries, or vice
    # versa, returns no results since the two indexes never mix).
    @mcp.tool(
        name="answer_from_doc_structured",
        description=(
            "RECOMMENDED DEFAULT for image/table-heavy documents (e.g. "
            "operational manuals). Section-aware variant of "
            "'answer_from_manuals' — answers from documents ingested via the "
            "structured pipeline ('ingest_doc_structured_path'/"
            "'ingest_doc_structured_base64'; PDF/DOCX/Markdown converted to "
            "structured markdown, chunked by section/subsection). Gives "
            "materially better accuracy on tables (learned table-structure "
            "recognition) and figures (layout-aware detection) than the "
            "default 'answer_from_manuals'. Sources include a section "
            "'breadcrumb' (e.g. '4.3 Nozzle Replacement') alongside filename "
            "and page. Optional 'realm' answers from that realm's documents "
            "only. Returns { answer, sources }."
        ),
    )
    def answer_from_doc_structured(
        query: str,
        top_k: Optional[int] = None,
        top_n: Optional[int] = None,
        filename: Optional[str] = None,
        realm: Optional[str] = None,
    ) -> Dict[str, Any]:
        body = {"query": query, "top_k": top_k, "top_n": top_n, "filename": filename, "realm": realm}
        return _retrieve_request("POST", "/structured/answer", json=body)

    @mcp.tool(
        name="search_doc_structured",
        description=(
            "RECOMMENDED DEFAULT for image/table-heavy documents. Section-aware "
            "variant of 'search_doc'. Retrieves reranked evidence passages from "
            "the structured pipeline's index, each carrying its section "
            "breadcrumb/heading path plus filename and page. Optional "
            "'filename' restricts to one document, 'filenames' to several. "
            "Optional 'realm' searches that realm's documents only."
        ),
    )
    def search_doc_structured(
        query: str,
        top_k: Optional[int] = None,
        top_n: Optional[int] = None,
        filename: Optional[str] = None,
        filenames: Optional[List[str]] = None,
        realm: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        body = {
            "query": query,
            "top_k": top_k,
            "top_n": top_n,
            "filename": filename,
            "filenames": filenames,
            "realm": realm,
        }
        return _retrieve_request("POST", "/structured/retrieve", json=body)

    @mcp.tool(
        name="ingest_doc_structured_path",
        auth=require_scopes(SCOPE_WRITE),
        description=(
            "RECOMMENDED DEFAULT for image/table-heavy documents (e.g. "
            "operational manuals with diagrams, tables and spec sheets). "
            "Ingest a PDF, DOCX or Markdown document from a server-visible "
            "path (inside the server's INGEST_ALLOWED_DIR) via the structured (section-aware) pipeline into its "
            "separate index. Prefer this over 'ingest_manual_path' whenever "
            "table/figure accuracy matters. Returns an ingestion summary "
            "including the converter used and the number of sections "
            "detected."
        ),
    )
    def ingest_doc_structured_path(file_path: str, realm: Optional[str] = None) -> Dict[str, Any]:
        return _ingest_request(
            "POST", "/structured/ingest/path", json={"file_path": file_path, "realm": realm}
        )

    @mcp.tool(
        name="ingest_doc_structured_base64",
        auth=require_scopes(SCOPE_WRITE),
        description=(
            "RECOMMENDED DEFAULT for image/table-heavy documents. Ingest a "
            "base64-encoded PDF/DOCX/Markdown document via the structured "
            "(section-aware) pipeline. Prefer this over "
            "'ingest_manual_base64' whenever table/figure accuracy matters. "
            "Provide 'filename' (its extension selects the parser) and "
            "'file_base64'. Works in the background: returns a 'job_id', ask "
            "for its result with 'get_ingestion_job' and 'structured' true. "
            "Optional 'realm' stores it in that realm's collection."
        ),
    )
    def ingest_doc_structured_base64(
        filename: str, file_base64: str, realm: Optional[str] = None
    ) -> Dict[str, Any]:
        return _ingest_request(
            "POST",
            "/structured/ingest/base64",
            json={"filename": filename, "file_base64": file_base64, "realm": realm},
        )

    @mcp.tool(
        name="list_docs_structured",
        description=(
            "List the documents ingested via the structured pipeline "
            "('ingest_doc_structured_*'), with status, chunk count and "
            "description. Optional 'realm' lists that realm's documents."
        ),
    )
    def list_docs_structured(realm: Optional[str] = None) -> List[Dict[str, Any]]:
        return _ingest_request("GET", "/structured/documents", params=_realm_params(realm))

    @mcp.tool(
        name="describe_doc_structured",
        auth=require_scopes(SCOPE_WRITE),
        description=(
            "Set the description of a document of the structured pipeline, "
            "for example the machine type it covers, so that a client can "
            "choose the documents to search. Optional 'realm' as for the "
            "upload."
        ),
    )
    def describe_doc_structured(
        filename: str, description: str, realm: Optional[str] = None
    ) -> Dict[str, Any]:
        return _ingest_request(
            "PATCH",
            f"/structured/documents/{quote(filename, safe='')}",
            json={"description": description},
            params=_realm_params(realm),
        )

    @mcp.tool(
        name="delete_doc_structured",
        auth=require_scopes(SCOPE_WRITE),
        description=(
            "Remove a document (all its records) of the structured pipeline by "
            "filename, as 'list_docs_structured' names it. Optional 'realm' "
            "as for the upload."
        ),
    )
    def delete_doc_structured(filename: str, realm: Optional[str] = None) -> Dict[str, Any]:
        return _ingest_request(
            "DELETE",
            f"/structured/documents/{quote(filename, safe='')}",
            params=_realm_params(realm),
        )

    logger.info(
        "MCP knowledge tool ready -> ingestion=%s retrieval=%s (server '%s')",
        settings.INGESTION_SERVICE_URL,
        settings.RETRIEVAL_SERVICE_URL,
        settings.MCP_SERVER_NAME,
    )
    return mcp


_mcp: FastMCP | None = None


def get_mcp() -> FastMCP:
    global _mcp
    if _mcp is None:
        _mcp = create_mcp()
    return _mcp
