#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""Whether a model endpoint offers a model: its OpenAI-compatible model list, without calling the model.

For the health answer, so that an operator sees which model of each stage is missing (not pulled on Ollama,
misspelt, or the server down) before an upload fails at it."""

from __future__ import annotations

from typing import Optional

import requests

from common_lib.logger import get_logger

logger = get_logger("rag.model-list")
NO_LIST = (404, 405, 501)  # a server need not offer a model list


def models_url(endpoint: str) -> str:
    """The model list of an endpoint's API: .../v1/embeddings or .../v1/chat/completions -> .../v1/models; without
    a version segment, the list next to the endpoint."""
    endpoint = endpoint.rstrip("/")
    marker = endpoint.rfind("/v1/")
    if marker >= 0:
        return endpoint[: marker + 3] + "/models"
    base = endpoint[: -len("/chat/completions")] if endpoint.endswith("/chat/completions") else endpoint.rsplit("/", 1)[0]
    return base + "/models"


def model_listed(endpoint: str, model: str, api_key: Optional[str] = None, timeout_s: float = 5) -> Optional[bool]:
    """True when the endpoint lists ``model`` (Ollama's ``name:latest`` counts for ``name``), False when it does
    not or cannot be reached, None when it offers no list to check."""
    if not endpoint or not model:
        return None
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        resp = requests.get(models_url(endpoint), headers=headers, timeout=timeout_s)
    except requests.RequestException as exc:
        logger.warning("Model list of %s not reachable: %s", model, type(exc).__name__)
        return False
    if resp.status_code in NO_LIST:
        return None
    if not resp.ok:
        return False
    try:
        listed = {str(m.get("id")) for m in resp.json().get("data", [])}
    except (ValueError, AttributeError):
        return None
    return model in listed or f"{model}:latest" in listed
