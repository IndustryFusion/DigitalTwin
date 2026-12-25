# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""pgvector store — raw SQL via ``pg8000`` (BSD-3-Clause, pure Python).

Previously wrapped ``langchain_postgres.PGVector``, which requires
``psycopg`` (LGPL-3.0-only) as its connection driver. To keep the dependency
tree fully permissively licensed (Apache-2.0 compatible), this talks to
pgvector directly with plain SQL instead.

Both text chunks and natively embedded figure/table images live in one
shared table (``rag_embeddings``), scoped by a ``collection_name`` column —
functionally equivalent to ``langchain_postgres``'s
``langchain_pg_collection``/``langchain_pg_embedding`` pair, just a single
table instead of two. Multiple logical indexes (e.g. the default pipeline's
``multimodal_rag`` and the structured pipeline's ``multimodal_rag_structured``)
share the table, isolated by ``collection_name``.
"""

from __future__ import annotations

import json
import math
import ssl
import threading
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

import pg8000.dbapi as pg8000

from common_lib.clients.embedding_client import EmbeddingClient
from common_lib.documents import Document
from common_lib.logger import get_logger, log_safe
from common_lib.realms import REALM_SEPARATOR
from common_lib.settings import settings

logger = get_logger("rag.pgvector-store")

# Table names are module constants, interpolated into SQL as identifiers
# (which can't be bind parameters). All values go through %s placeholders,
# hence the "# nosec B608" on the f-string queries below.
_TABLE = "rag_embeddings"
_INGESTIONS_TABLE = "document_ingestions"

STATUS_PROCESSING = "processing"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"

# A 'processing' job with no progress update for this long is considered
# orphaned (its worker died) and may be failed / re-claimed.
_STALE_JOB_INTERVAL = "INTERVAL '10 minutes'"

# Arbitrary constant key for pg_advisory_xact_lock: serialises the schema
# DDL below across concurrently starting replicas.
_SCHEMA_LOCK_KEY = 0x5241_4753  # "RAGS"


def _parse_dsn(dsn: str) -> Dict[str, Any]:
    """Parse a ``postgresql[+psycopg]://user:pass@host:port/db`` DSN into
    ``pg8000.dbapi.connect()`` kwargs."""
    normalized = dsn.replace("postgresql+psycopg://", "postgresql://").replace(
        "postgres://", "postgresql://"
    )
    parsed = urlparse(normalized)
    query = parse_qs(parsed.query)
    return {
        "user": unquote(parsed.username) if parsed.username else "postgres",
        "password": unquote(parsed.password) if parsed.password else None,
        "host": parsed.hostname or "localhost",
        "port": parsed.port or 5432,
        "database": (parsed.path or "").lstrip("/") or "postgres",
        "ssl_context": _ssl_context(
            query.get("sslmode", ["require"])[0],
            query.get("sslrootcert", [None])[0],
        ),
    }


def _ssl_context(sslmode: str, rootcert: Optional[str]) -> Optional[ssl.SSLContext]:
    """TLS settings for an ``sslmode``. libpq's opportunistic modes (allow,
    prefer) are not supported: pg8000 has no fallback, and silently going
    unencrypted is what sslmode=require is there to prevent."""
    if sslmode == "disable":
        return None
    if sslmode not in ("require", "verify-ca", "verify-full"):
        raise ValueError(f"Unsupported sslmode: {sslmode}")
    context = ssl.create_default_context(cafile=rootcert)
    if sslmode != "verify-full":
        context.check_hostname = False
    if sslmode == "require":
        context.verify_mode = ssl.CERT_NONE
    return context


class _PooledConnection:
    """Connection proxy whose ``close()`` hands it back to the pool."""

    def __init__(self, conn: Any, pool: "_ConnectionPool") -> None:
        self._conn = conn
        self._pool = pool

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)

    def close(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            self._pool.release(conn)


class _ConnectionPool:
    """Small blocking pool; pg8000 ships none. At most ``size`` connections
    are in use per process, idle ones are checked before being reused."""

    def __init__(self, conn_kwargs: Dict[str, Any], size: int, timeout: float) -> None:
        self._conn_kwargs = conn_kwargs
        self._timeout = timeout
        self._slots = threading.BoundedSemaphore(size)
        self._idle: List[Any] = []
        self._lock = threading.Lock()

    def acquire(self) -> _PooledConnection:
        if not self._slots.acquire(timeout=self._timeout):
            raise TimeoutError("Timed out waiting for a database connection")
        try:
            return _PooledConnection(self._reuse_idle() or self._open(), self)
        except Exception:
            self._slots.release()
            raise

    def _open(self) -> Any:
        return pg8000.connect(**self._conn_kwargs)

    def _reuse_idle(self) -> Any:
        while True:
            with self._lock:
                if not self._idle:
                    return None
                conn = self._idle.pop()
            try:
                conn.cursor().execute("SELECT 1")
                conn.rollback()
                return conn
            except Exception:  # noqa: BLE001 - dropped by the server, reconnect
                _close_quietly(conn)

    def release(self, conn: Any) -> None:
        try:
            conn.rollback()  # never leak an open transaction to the next user
            with self._lock:
                self._idle.append(conn)
        except Exception:  # noqa: BLE001
            _close_quietly(conn)
        finally:
            self._slots.release()


def _close_quietly(conn: Any) -> None:
    try:
        conn.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Closing a broken database connection failed: %s", exc)


_pools: Dict[str, _ConnectionPool] = {}
_pools_lock = threading.Lock()
# DSNs whose schema this process has already created or verified, so stores
# built per request (e.g. /health) don't re-run the DDL.
_schema_done: set = set()


def _pool_for(dsn: str, conn_kwargs: Dict[str, Any]) -> _ConnectionPool:
    with _pools_lock:
        if dsn not in _pools:
            _pools[dsn] = _ConnectionPool(
                conn_kwargs, settings.PG_POOL_SIZE, settings.PG_POOL_TIMEOUT_SECONDS
            )
        return _pools[dsn]


def _is_finite_vector(vector: List[float]) -> bool:
    return bool(vector) and all(math.isfinite(float(x)) for x in vector)


def _vector_literal(vector: List[float]) -> str:
    """Render a Python float list as pgvector's text input format."""
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


class PgVectorStore:
    """High-level access to the multimodal RAG collection in pgvector."""

    def __init__(
        self,
        embedding_client: Optional[EmbeddingClient] = None,
        collection_name: Optional[str] = None,
        connection_string: Optional[str] = None,
    ) -> None:
        self.embedding = embedding_client or EmbeddingClient()
        self.collection_name = collection_name or settings.INDEX_NAME
        self.connection_string = connection_string or settings.PG_CONNECTION_STRING
        if not self.connection_string:
            raise ValueError("PG_CONNECTION_STRING is not set")
        self._conn_kwargs = _parse_dsn(self.connection_string)
        self._schema_ready = False

    # ------------------------------------------------------------------ #
    # Connection / schema
    # ------------------------------------------------------------------ #
    def _connect(self):
        conn = _pool_for(self.connection_string, self._conn_kwargs).acquire()
        if (
            settings.PG_MANAGE_SCHEMA
            and not self._schema_ready
            and self.connection_string not in _schema_done
        ):
            try:
                self._ensure_schema(conn)
            except Exception:
                conn.close()
                raise
            _schema_done.add(self.connection_string)
        return conn

    def _ensure_schema(self, conn) -> None:
        cur = conn.cursor()
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK_KEY,))
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {_TABLE} (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                collection_name TEXT NOT NULL,
                document TEXT,
                embedding vector,
                cmetadata JSONB
            )
            """
        )
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS {_TABLE}_collection_idx "
            f"ON {_TABLE} (collection_name)"
        )
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS {_TABLE}_cmetadata_idx "
            f"ON {_TABLE} USING GIN (cmetadata)"
        )
        # Serves list_documents()' per-filename GROUP BY and filename-scoped
        # deletes/searches without a full scan.
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS {_TABLE}_filename_idx "
            f"ON {_TABLE} (collection_name, (cmetadata ->> 'filename'))"
        )
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {_INGESTIONS_TABLE} (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                collection_name TEXT NOT NULL,
                filename TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                status TEXT NOT NULL,
                summary JSONB,
                error TEXT,
                storage_ref TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                UNIQUE (collection_name, content_hash)
            )
            """
        )
        # Additive migrations for pre-existing tables.
        cur.execute(
            f"ALTER TABLE {_INGESTIONS_TABLE} ADD COLUMN IF NOT EXISTS storage_ref TEXT"
        )
        cur.execute(
            f"ALTER TABLE {_INGESTIONS_TABLE} ADD COLUMN IF NOT EXISTS progress JSONB"
        )
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS {_INGESTIONS_TABLE}_filename_idx "
            f"ON {_INGESTIONS_TABLE} (collection_name, filename)"
        )
        conn.commit()

    # ------------------------------------------------------------------ #
    # Writes
    # ------------------------------------------------------------------ #
    def add_text_documents(self, documents: List[Document], on_progress=None) -> List[str]:
        """Insert text chunks; embeddings are computed here (store-side).

        ``on_progress(done)`` is called after each batch with the cumulative
        number of chunks processed so far — used for live progress reporting.
        """
        if not documents:
            return []
        ids: List[str] = []
        batch = settings.BATCH_SIZE
        for i in range(0, len(documents), batch):
            chunk = documents[i : i + batch]
            texts = [d.page_content for d in chunk]
            vectors = self.embedding.embed_documents(texts)
            # embed_documents returns [] for chunks that could not be embedded
            # (empty text, NaN from model) — skip those to avoid inserting broken
            # rows. Non-finite values are dropped in _insert_rows.
            valid = [
                (t, v, d.metadata or {})
                for t, v, d in zip(texts, vectors, chunk)
                if v
            ]
            if valid:
                vtexts, vvectors, vmetas = zip(*valid)
                ids.extend(self._insert_rows(list(vtexts), list(vvectors), list(vmetas)))
            if on_progress:
                # Count processed chunks (not inserted rows) so progress still
                # reaches done == total when some chunks are dropped.
                on_progress(i + len(chunk))
        logger.info("Inserted %d text chunk(s)", len(ids))
        return ids

    def add_image_records(
        self,
        texts: List[str],
        embeddings: List[List[float]],
        metadatas: List[Dict[str, Any]],
    ) -> List[str]:
        """Insert image records with pre-computed native image embeddings.

        ``texts`` holds a searchable surrogate (the VLM caption when available,
        otherwise a short placeholder) so reranking still has text to score.
        The stored vector is the native image embedding.
        """
        if not embeddings:
            return []
        ids = self._insert_rows(texts, embeddings, metadatas)
        logger.info("Inserted %d image record(s)", len(ids))
        return ids

    def _insert_rows(
        self,
        texts: List[str],
        embeddings: List[List[float]],
        metadatas: List[Dict[str, Any]],
    ) -> List[str]:
        rows = []
        for text, vector, meta in zip(texts, embeddings, metadatas):
            # inf/NaN render as tokens pgvector rejects, which would abort the
            # whole batch's INSERT — drop just the offending row instead.
            if not _is_finite_vector(vector):
                logger.warning(
                    "Skipping row with empty/non-finite embedding (filename=%s, page=%s)",
                    meta.get("filename"),
                    meta.get("page"),
                )
                continue
            rows.append((text, vector, meta))
        if not rows:
            return []
        conn = self._connect()
        ids: List[str] = []
        try:
            cur = conn.cursor()
            for text, vector, meta in rows:
                cur.execute(
                    f"INSERT INTO {_TABLE} "
                    f"(collection_name, document, embedding, cmetadata) "
                    f"VALUES (%s, %s, %s::vector, %s::jsonb) RETURNING id",  # nosec B608
                    (
                        self.collection_name,
                        text,
                        _vector_literal(vector),
                        json.dumps(meta),
                    ),
                )
                ids.append(str(cur.fetchone()[0]))
            conn.commit()
        finally:
            conn.close()
        return ids

    # ------------------------------------------------------------------ #
    # Reads
    # ------------------------------------------------------------------ #
    def search_by_vector(
        self,
        vector: List[float],
        k: int,
        where: Optional[Dict[str, Any]] = None,
    ) -> List[Tuple[Document, float]]:
        """Similarity search (cosine distance) against a pre-computed query
        vector. ``where`` supports the ``{"key": {"$eq": value}}`` shape used
        by the retrieval/ingestion API layers (filename scoping)."""
        conn = self._connect()
        try:
            extra_clause, extra_params = self._where_clause(where)
            query = (
                f"SELECT document, cmetadata, embedding <=> %s::vector AS distance "
                f"FROM {_TABLE} WHERE collection_name = %s {extra_clause} "
                f"ORDER BY distance ASC LIMIT %s"  # nosec B608
            )
            params = [_vector_literal(vector), self.collection_name, *extra_params, k]
            cur = conn.cursor()
            cur.execute(query, params)
            rows = cur.fetchall()
        finally:
            conn.close()

        results: List[Tuple[Document, float]] = []
        for document_text, cmetadata, distance in rows:
            meta = (
                cmetadata
                if isinstance(cmetadata, dict)
                else json.loads(cmetadata or "{}")
            )
            results.append(
                (Document(page_content=document_text or "", metadata=meta), float(distance))
            )
        return results

    @staticmethod
    def _where_clause(where: Optional[Dict[str, Any]]) -> Tuple[str, List[Any]]:
        if not where:
            return "", []
        clauses: List[str] = []
        params: List[Any] = []
        for key, cond in where.items():
            if isinstance(cond, dict) and "$in" in cond:
                values = [str(v) for v in cond["$in"]]
                placeholders = ", ".join(["%s"] * len(values))
                clauses.append(f"AND cmetadata ->> %s IN ({placeholders})")
                params.extend([key, *values])
            else:
                value = cond["$eq"] if isinstance(cond, dict) and "$eq" in cond else cond
                clauses.append("AND cmetadata ->> %s = %s")
                params.extend([key, str(value)])
        return " ".join(clauses), params

    # ------------------------------------------------------------------ #
    # Ingestion status tracking (duplicate / in-progress detection)
    # ------------------------------------------------------------------ #
    def begin_ingestion(
        self,
        filename: str,
        content_hash: str,
        storage_ref: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Atomically claim an ingestion slot for ``content_hash``.

        Returns ``{"claimed": True}`` if the caller now owns this ingestion
        and should proceed. Otherwise returns
        ``{"claimed": False, "status": ..., "filename": ..., "summary": ...,
        "storage_ref": ...}`` describing the pre-existing (in-progress or
        completed) ingestion so the caller can short-circuit with an
        "already ingested" / "in progress" response instead of
        re-processing the document.

        ``storage_ref`` (e.g. a SeaweedFS path) is optional and purely
        informational — it is stored alongside the tracking row so a caller
        can point back at the original file bytes, but has no bearing on the
        claim/dedup logic itself, which is keyed on ``content_hash`` alone.

        A previously ``failed`` attempt is transparently reclaimed so retries
        work as expected. What it stored before it failed is deleted: its rows
        carry the ``content_hash``, so another document with the same filename
        keeps its own.
        """
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                f"""
                INSERT INTO {_INGESTIONS_TABLE}
                    (collection_name, filename, content_hash, status, storage_ref)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (collection_name, content_hash) DO NOTHING
                RETURNING id
                """,  # nosec B608
                (self.collection_name, filename, content_hash, STATUS_PROCESSING, storage_ref),
            )
            row = cur.fetchone()
            if row is not None:
                conn.commit()
                return {"claimed": True}

            cur.execute(
                f"""
                SELECT status, filename, summary, storage_ref,
                       (now() - updated_at) > {_STALE_JOB_INTERVAL} AS stale
                FROM {_INGESTIONS_TABLE}
                WHERE collection_name = %s AND content_hash = %s
                FOR UPDATE
                """,  # nosec B608 - of several retries at once, the first one claims
                (self.collection_name, content_hash),
            )
            status, existing_filename, summary, existing_storage_ref, stale = cur.fetchone()

            # Re-claim records that failed or that have been stuck in processing
            # for more than 10 minutes (e.g. pod crash mid-ingestion).
            if status == STATUS_FAILED or (status == STATUS_PROCESSING and stale):
                cur.execute(
                    f"""
                    UPDATE {_INGESTIONS_TABLE}
                    SET status = %s, filename = %s, error = NULL,
                        storage_ref = COALESCE(%s, storage_ref), updated_at = now()
                    WHERE collection_name = %s AND content_hash = %s
                    """,  # nosec B608
                    (STATUS_PROCESSING, filename, storage_ref, self.collection_name, content_hash),
                )
                cur.execute(
                    f"DELETE FROM {_TABLE} "
                    f"WHERE collection_name = %s AND cmetadata @> %s::jsonb",  # nosec B608
                    (self.collection_name, json.dumps({"content_hash": content_hash})),
                )
                if cur.rowcount:
                    logger.info(
                        "Deleted %d record(s) of an earlier attempt for %s",
                        cur.rowcount,
                        log_safe(filename),
                    )
                conn.commit()
                return {"claimed": True}

            conn.commit()
            return {
                "claimed": False,
                "status": status,
                "filename": existing_filename,
                "storage_ref": existing_storage_ref,
                "summary": (
                    summary
                    if isinstance(summary, dict) or summary is None
                    else json.loads(summary)
                ),
            }
        finally:
            conn.close()

    def update_progress(self, content_hash: str, progress: Dict[str, Any]) -> None:
        """Write incremental progress (stage / done / total) without touching status."""
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                f"""
                UPDATE {_INGESTIONS_TABLE}
                SET progress = %s::jsonb, updated_at = now()
                WHERE collection_name = %s AND content_hash = %s
                """,  # nosec B608
                (json.dumps(progress), self.collection_name, content_hash),
            )
            conn.commit()
        finally:
            conn.close()

    def update_document_description(self, filename: str, description: str) -> bool:
        """Patch the ``description`` field inside the summary JSON for *filename*.

        Returns True when a row was updated, False when the filename was not found.
        """
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                f"""
                UPDATE {_INGESTIONS_TABLE}
                SET summary = COALESCE(summary, '{{}}'::jsonb) || jsonb_build_object('description', %s::text),
                    updated_at = now()
                WHERE collection_name = %s AND filename = %s AND status = %s
                """,  # nosec B608
                (description, self.collection_name, filename, STATUS_COMPLETED),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def complete_ingestion(self, content_hash: str, summary: Dict[str, Any]) -> None:
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                f"""
                UPDATE {_INGESTIONS_TABLE}
                SET status = %s, summary = %s::jsonb, updated_at = now()
                WHERE collection_name = %s AND content_hash = %s
                """,  # nosec B608
                (STATUS_COMPLETED, json.dumps(summary), self.collection_name, content_hash),
            )
            conn.commit()
        finally:
            conn.close()

    def fail_ingestion(self, content_hash: str, error: str) -> None:
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                f"""
                UPDATE {_INGESTIONS_TABLE}
                SET status = %s, error = %s, updated_at = now()
                WHERE collection_name = %s AND content_hash = %s
                """,  # nosec B608
                (STATUS_FAILED, error, self.collection_name, content_hash),
            )
            conn.commit()
        finally:
            conn.close()

    def fail_orphaned_jobs(self, include_realms: bool = False) -> int:
        """Mark stale 'processing' rows in this collection as 'failed'.

        With ``include_realms`` the realm collections of this collection
        (``<collection>@<realm>``, see :mod:`common_lib.realms`) are recovered too.

        Called once at service startup to recover from a pod restart that killed
        an in-flight ingestion without writing a terminal status. Only rows with
        no progress update for the stale interval are touched (the same rule
        ``begin_ingestion`` uses to re-claim), so a starting replica never fails
        jobs a sibling replica is still actively processing. Returns the number
        of rows updated.
        """
        realm_prefix = f"{self.collection_name}{REALM_SEPARATOR}"
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                f"""
                UPDATE {_INGESTIONS_TABLE}
                SET status = %s, error = 'Orphaned by pod restart', updated_at = now()
                WHERE (collection_name = %s OR (%s AND left(collection_name, %s) = %s))
                  AND status = %s
                  AND (now() - updated_at) > {_STALE_JOB_INTERVAL}
                """,  # nosec B608
                (
                    STATUS_FAILED,
                    self.collection_name,
                    include_realms,
                    len(realm_prefix),
                    realm_prefix,
                    STATUS_PROCESSING,
                ),
            )
            count = cur.rowcount
            conn.commit()
            return count
        finally:
            conn.close()

    def get_storage_refs(self, filename: str) -> List[str]:
        """Storage references (e.g. SeaweedFS paths) recorded for every
        ingestion attempt of ``filename`` in this collection — used to clean
        up the original file blob(s) when the document is deleted."""
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT storage_ref FROM {_INGESTIONS_TABLE}
                WHERE collection_name = %s AND filename = %s
                AND storage_ref IS NOT NULL
                """,  # nosec B608
                (self.collection_name, filename),
            )
            return [r[0] for r in cur.fetchall()]
        finally:
            conn.close()

    def storage_ref_in_use(self, storage_ref: str) -> bool:
        """Whether any ingestion, of any collection, still records ``storage_ref``.

        Blobs are keyed by content, so the same file ingested into another
        collection (the other pipeline, another realm) shares the blob; it may
        only be deleted once no ingestion row refers to it any more."""
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                f"SELECT 1 FROM {_INGESTIONS_TABLE} WHERE storage_ref = %s LIMIT 1",  # nosec B608
                (storage_ref,),
            )
            return cur.fetchone() is not None
        finally:
            conn.close()

    def get_job(self, content_hash: str) -> Optional[Dict[str, Any]]:
        """Return the ingestion tracking row for ``content_hash``, or None."""
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                f"""
                SELECT filename, status, summary, error, progress, updated_at
                FROM {_INGESTIONS_TABLE}
                WHERE collection_name = %s AND content_hash = %s
                """,  # nosec B608
                (self.collection_name, content_hash),
            )
            row = cur.fetchone()
            if row is None:
                return None
            filename, status, summary, error, progress, updated_at = row
            return {
                "job_id": content_hash,
                "filename": filename,
                "status": status,
                "summary": summary if isinstance(summary, dict) or summary is None
                           else json.loads(summary),
                "error": error,
                "progress": progress if isinstance(progress, dict) or progress is None
                            else json.loads(progress),
                "updated_at": updated_at.isoformat() if updated_at else None,
            }
        finally:
            conn.close()

    # ------------------------------------------------------------------ #
    # Management
    # ------------------------------------------------------------------ #
    def list_documents(self) -> List[Dict[str, Any]]:
        """Return all documents: completed ones with chunk counts, plus any
        processing/failed ingestions so the UI can show them after page reload."""
        conn = self._connect()
        try:
            cur = conn.cursor()
            # Active jobs (processing OR failed).
            # processing: always returned — file may have partial chunks already.
            # failed:     only returned when no chunks exist (avoids cluttering the
            #             list with old failures for a file that was later re-ingested).
            cur.execute(
                f"SELECT filename, content_hash, status, error, progress, created_at "
                f"FROM {_INGESTIONS_TABLE} "
                f"WHERE collection_name = %s AND status IN ('processing', 'failed')",  # nosec B608
                (self.collection_name,),
            )
            pending_rows = cur.fetchall()

            # Names of files currently being processed — exclude them from the
            # completed list so the same file doesn't appear twice in the UI.
            processing_names = {r[0] for r in pending_rows if r[2] == "processing"}

            # Chunk counts per filename — one indexed aggregate. Its key set
            # also suppresses failed entries for files that were subsequently
            # re-ingested successfully.
            cur.execute(
                f"SELECT cmetadata ->> 'filename' AS filename, COUNT(*) AS chunks "
                f"FROM {_TABLE} WHERE collection_name = %s "
                f"AND cmetadata ->> 'filename' IS NOT NULL "
                f"GROUP BY filename ORDER BY filename",  # nosec B608
                (self.collection_name,),
            )
            chunk_counts = {r[0]: r[1] for r in cur.fetchall()}
            names_with_chunks = set(chunk_counts)

            # Completion timestamps and summaries from ingestion job records.
            cur.execute(
                f"SELECT filename, updated_at, summary FROM {_INGESTIONS_TABLE} "
                f"WHERE collection_name = %s AND status = %s",  # nosec B608
                (self.collection_name, STATUS_COMPLETED),
            )
            completed_meta: dict[str, dict] = {}
            for r in cur.fetchall():
                fname, updated_at, raw_summary = r
                s = raw_summary if isinstance(raw_summary, dict) else (json.loads(raw_summary) if raw_summary else {})
                completed_meta[fname] = {
                    "updated_at": updated_at,
                    "description": s.get("description", ""),
                }
            completed_dates = {k: v["updated_at"] for k, v in completed_meta.items()}

            # Completed documents with chunk counts — skip files mid-reprocessing.
            completed = {
                name: cnt
                for name, cnt in chunk_counts.items()
                if name not in processing_names
            }

            pending = [
                {
                    "filename": r[0],
                    "job_id": r[1],
                    "status": r[2],
                    "error": r[3],
                    "progress": r[4] if isinstance(r[4], dict) else (json.loads(r[4]) if r[4] else None),
                    "created_at": r[5].isoformat() if r[5] else None,
                }
                for r in pending_rows
                # Drop failed entries whose file already has chunks (previous success)
                if not (r[2] == "failed" and r[0] in names_with_chunks)
            ]
        finally:
            conn.close()

        docs = [
            {
                "filename": name,
                "chunks": cnt,
                "status": "completed",
                "created_at": completed_dates[name].isoformat() if completed_dates.get(name) else None,
                "description": completed_meta.get(name, {}).get("description", ""),
            }
            for name, cnt in completed.items()
        ]
        docs.extend(pending)
        return docs

    def delete_document(self, filename: str) -> int:
        conn = self._connect()
        try:
            query = (
                f"DELETE FROM {_TABLE} "
                f"WHERE collection_name = %s AND cmetadata ->> 'filename' = %s"  # nosec B608
            )
            cur = conn.cursor()
            cur.execute(query, (self.collection_name, filename))
            deleted = cur.rowcount
            cur.execute(
                f"DELETE FROM {_INGESTIONS_TABLE} "
                f"WHERE collection_name = %s AND filename = %s",  # nosec B608
                (self.collection_name, filename),
            )
            conn.commit()
        finally:
            conn.close()
        logger.info("Deleted %d record(s) for %s", deleted, log_safe(filename))
        return deleted
