# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""Client for the Qwen3-VL VLM service (OpenAI-compatible chat completions).

Used in two places:

* During ingestion, to caption figures/tables (German-aware) so their content
  becomes text-searchable and rerankable.
* During retrieval, to generate the final grounded answer from the retrieved
  text chunks and the actual page/figure images.
"""

from __future__ import annotations

from typing import List, Optional

import requests

from common_lib.logger import get_logger
from common_lib.settings import settings

logger = get_logger("rag.vlm-client")


class VLMClient:
    """Thin OpenAI-compatible multimodal chat client.

    Works with any OpenAI-compatible VLM endpoint (self-hosted
    ``vlm-openvino-serving`` or a hosted provider such as IONOS Cloud). The
    concrete endpoint/model/API-key are resolved from settings via
    ``Settings.resolve_vlm()`` unless explicitly provided, so switching
    providers is purely configuration.
    """

    def __init__(
        self,
        endpoint: str | None = None,
        model_name: str | None = None,
        api_key: str | None = None,
    ) -> None:
        provider = settings.resolve_vlm()
        self.provider = provider.provider
        self.endpoint = (endpoint or provider.endpoint).rstrip("/")
        self.model_name = model_name or provider.model_name
        self._api_key = api_key if api_key is not None else provider.api_key
        logger.info(
            "VLM client using provider=%s endpoint=%s model=%s (auth=%s)",
            self.provider,
            self.endpoint,
            self.model_name,
            "yes" if self._api_key else "no",
        )

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    @staticmethod
    def _image_content(image_base64: str, mime: str = "image/png") -> dict:
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{image_base64}"},
        }

    def _chat(self, messages: list, max_tokens: int) -> str:
        payload = {
            "model": self.model_name,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": settings.VLM_TEMPERATURE,
            "stream": False,
        }
        if settings.VLM_REASONING_EFFORT:
            payload["reasoning_effort"] = settings.VLM_REASONING_EFFORT
        try:
            resp = requests.post(
                self.endpoint,
                json=payload,
                headers=self._headers(),
                timeout=settings.REQUEST_TIMEOUT_SECONDS,
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            logger.error("VLM service call failed (provider=%s): %s", self.provider, exc)
            raise

        data = resp.json()
        try:
            choice = data["choices"][0]
            text = (choice["message"].get("content") or "").strip()
        except (KeyError, IndexError, AttributeError) as exc:
            raise ValueError(f"Unexpected VLM response payload: {exc}") from exc
        if not text:
            logger.warning(
                "VLM %s answered with empty text (finish_reason=%s)%s",
                self.model_name,
                choice.get("finish_reason"),
                "; a reasoning model? set VLM_REASONING_EFFORT, e.g. none"
                if choice.get("finish_reason") == "length" and not settings.VLM_REASONING_EFFORT
                else "",
            )
        return text

    def caption_image(
        self,
        image_base64: str,
        prompt: Optional[str] = None,
        mime: str = "image/png",
    ) -> str:
        """Return a rich (German-aware) description of a single image."""
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt or settings.CAPTION_PROMPT},
                    self._image_content(image_base64, mime),
                ],
            }
        ]
        return self._chat(messages, max_tokens=settings.VLM_MAX_TOKENS)

    def summarize_document(self, text: str) -> str:
        """Return a 1–2 sentence description of a document from its opening text.

        Used at ingestion time to produce a human- and LLM-readable description
        that can later be used to select the most relevant documents for a query.
        """
        messages = [
            {
                "role": "user",
                "content": (
                    "You are summarizing a technical document for a manufacturing context.\n\n"
                    "Write exactly 1–2 sentences describing: what machine or product this "
                    "document covers, the manufacturer (if mentioned), and the main topics "
                    "(e.g. operation, maintenance, safety, specifications). "
                    "Be specific. Do not include generic phrases like 'this document describes'.\n\n"
                    f"Document text (first section):\n{text[:3000]}"
                ),
            }
        ]
        return self._chat(messages, max_tokens=128)

    def answer(
        self,
        question: str,
        context_text: str,
        images_base64: Optional[List[str]] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        """Generate a grounded answer from retrieved text and images."""
        content: list = [
            {
                "type": "text",
                "text": (
                    f"Frage / Question:\n{question}\n\n"
                    f"Kontext / Context:\n{context_text}\n\n"
                    "Beantworte die Frage ausschließlich anhand des Kontexts und "
                    "der Bilder. Antworte in der Sprache der Frage. Wenn die "
                    "Information fehlt, sage das klar."
                ),
            }
        ]
        for img in images_base64 or []:
            content.append(self._image_content(img))

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": content})
        return self._chat(messages, max_tokens=settings.VLM_MAX_TOKENS)
