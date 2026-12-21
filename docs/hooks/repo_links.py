#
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
#
"""A link to a repository file that is no page of the manual leads to that file on GitHub (#1565).

The manual is built from the repository root, so a README's link to a script, a workflow or a test is valid on GitHub
but would lead to a raw file, or nowhere, in the manual. Such links become links to GitHub, at the ref being built:
MANUAL_REF (a tag or commit), else the commit checked out. Links into XANA's chapter (xana/) go to XANA's repository,
at XANA_REF (default main).
"""

from __future__ import annotations

import os
import posixpath
import re
import subprocess

REPOSITORY = "https://github.com/IndustryFusion/DigitalTwin"
XANA_REPOSITORY = "https://github.com/IndustryFusion/XANA-AI-PDT"
# [text](target "title") and [text](<target>), not images (they stay in the manual) and not links in code
LINK = re.compile(r"(!?)(\[(?:[^\]\\]|\\.)*\])\(\s*<?([^)\s>]+)>?(\s+\"[^\"]*\")?\s*\)")
FENCE = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)
_ref: str | None = None


def ref() -> str:
    global _ref
    if _ref is None:
        _ref = os.environ.get("MANUAL_REF") or _git_head() or "main"
    return _ref


def _git_head() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def github_url(path: str, anchor: str = "") -> str:
    """The file on GitHub; a folder is shown as a tree."""
    if path.startswith("xana/"):
        base, path, at = XANA_REPOSITORY, path[len("xana/") :], os.environ.get("XANA_REF", "main")
    else:
        base, at = REPOSITORY, ref()
    kind = "tree" if path.endswith("/") or "." not in posixpath.basename(path) else "blob"
    return f"{base}/{kind}/{at}/{path.rstrip('/')}{anchor}"


def rewrite(markdown: str, page_path: str, is_page, exists) -> str:
    """`markdown` of the page at `page_path` with links to files that are no page pointed at GitHub.

    `is_page(path)` says whether a path is a page of the manual, `exists(path)` whether it is a file or folder of the
    repository. External links, anchors on the same page, and links that are pages or don't exist are kept: a link to
    a missing file stays, so that the strict build reports it.
    """

    def replace(match: re.Match) -> str:
        image, text, target, title = match.group(1), match.group(2), match.group(3), match.group(4) or ""
        if image:
            return match.group(0)
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE) or target.startswith(("#", "/")):
            return match.group(0)
        path, _, anchor = target.partition("#")
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(page_path), path))
        if resolved.startswith("..") or is_page(resolved) or not exists(resolved):
            return match.group(0)
        return f"{text}({github_url(resolved + ('/' if path.endswith('/') else ''), '#' + anchor if anchor else '')}{title})"

    out, last = [], 0
    for fence in FENCE.finditer(markdown):
        out.append(LINK.sub(replace, markdown[last : fence.start()]))
        out.append(fence.group(0))
        last = fence.end()
    out.append(LINK.sub(replace, markdown[last:]))
    return "".join(out)


def on_page_markdown(markdown, page, config, files):
    pages = {f.src_uri for f in files.documentation_pages()}
    root = config["docs_dir"]
    return rewrite(markdown, page.file.src_uri, pages.__contains__, lambda p: os.path.exists(os.path.join(root, p)))
