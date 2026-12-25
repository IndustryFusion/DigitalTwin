# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Token-window text splitter on top of tiktoken.

Drop-in for the ``langchain_text_splitters.TokenTextSplitter`` calls this
project used (``chunk_size`` / ``chunk_overlap`` / ``encoding_name`` and
``split_text``), with the same algorithm, so chunk boundaries are unchanged:
encode the text, take windows of ``chunk_size`` tokens that each start
``chunk_size - chunk_overlap`` tokens after the previous one, decode each.
"""

from __future__ import annotations

from typing import List


class TokenTextSplitter:
    def __init__(
        self,
        chunk_size: int = 4000,
        chunk_overlap: int = 200,
        encoding_name: str = "gpt2",
    ) -> None:
        if chunk_size <= 0:
            raise ValueError(f"chunk_size must be > 0, got {chunk_size}")
        if not 0 <= chunk_overlap < chunk_size:
            raise ValueError(
                f"chunk_overlap must be >= 0 and smaller than chunk_size "
                f"({chunk_size}), got {chunk_overlap}"
            )
        import tiktoken  # imported lazily so tests can run without it

        self._encoding = tiktoken.get_encoding(encoding_name)
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap

    def split_text(self, text: str) -> List[str]:
        # Special-token strings such as "<|endoftext|>" are encoded as plain
        # text instead of raising (LangChain's disallowed_special="all"
        # default), so one odd chunk in a manual can't abort its ingestion.
        # Chunking of all other text is unchanged.
        ids = self._encoding.encode(text, allowed_special=set(), disallowed_special=())
        step = self._chunk_size - self._chunk_overlap
        chunks: List[str] = []
        for start in range(0, len(ids), step):
            end = min(start + self._chunk_size, len(ids))
            chunks.append(self._encoding.decode(ids[start:end]))
            if end == len(ids):
                break
        return chunks
