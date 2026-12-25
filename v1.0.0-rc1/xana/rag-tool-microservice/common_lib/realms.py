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

"""Realms: separate document collections of one deployment.

A realm (for example an identity provider's realm) gets its own collection of
the structured pipeline: ``<STRUCTURED_INDEX_NAME>@<realm>``. Storing, listing,
searching and deleting with a realm touch only that collection, because every
query of the store is scoped by ``collection_name``. Without a realm the
collection is the index itself, as before.

The caller sets the realm. The services trust it as they trust the rest of the
request: whoever holds the API key decides. A client that serves users of
several realms must take it from the user's verified identity, never from the
user's request.
"""

from __future__ import annotations

import re
from typing import Optional

REALM_SEPARATOR = "@"
# Letters, digits, '.', '_' and '-', starting with a letter or digit: no
# separator, no SQL LIKE wildcard that could match another realm's name.
REALM_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
_REALM = re.compile(REALM_PATTERN)


def realm_collection(base: str, realm: Optional[str]) -> str:
    """The collection of ``realm`` for the index ``base``; ``base`` itself without a realm."""
    if realm is None:
        return base
    if not _REALM.fullmatch(realm):
        raise ValueError(f"Invalid realm {realm!r}")
    return f"{base}{REALM_SEPARATOR}{realm}"

