# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Thin FastMCP server that exposes the RAG service REST API as MCP tools.

This container holds NO RAG logic. It is a stateless adapter that forwards tool
calls to the ``rag-service`` over HTTP, so the two can be developed, scaled and
released independently. Point it at the RAG service with ``RAG_SERVICE_URL``.
"""
