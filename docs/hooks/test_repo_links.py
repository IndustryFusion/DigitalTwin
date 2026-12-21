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
"""The link hook, and the build's failures for a page in no chapter, a missing page and a missing anchor (#1565)."""

import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import repo_links  # noqa: E402

PAGES = {"README.md", "docs/guide.md"}
FILES = PAGES | {"tools/run.sh", ".github/workflows/build.yaml", "tests", "xana/backend/README.md"}


def rewrite(markdown, page="docs/guide.md"):
    return repo_links.rewrite(markdown, page, PAGES.__contains__, FILES.__contains__)


@pytest.fixture(autouse=True)
def pinned(monkeypatch):
    monkeypatch.setenv("MANUAL_REF", "v1.0.0")
    monkeypatch.setenv("XANA_REF", "main")
    monkeypatch.setattr(repo_links, "_ref", None)


def test_a_link_to_a_script_or_a_workflow_leads_to_github_at_the_ref():
    out = rewrite("Run [it](../tools/run.sh) as [CI](../.github/workflows/build.yaml#L3 \"the job\").")
    assert "(https://github.com/IndustryFusion/DigitalTwin/blob/v1.0.0/tools/run.sh)" in out
    assert '(https://github.com/IndustryFusion/DigitalTwin/blob/v1.0.0/.github/workflows/build.yaml#L3 "the job")' in out


def test_a_folder_is_a_tree_and_xana_goes_to_its_own_repository():
    out = rewrite("[tests](../tests/) and [backend](../xana/backend/README.md)")
    assert "(https://github.com/IndustryFusion/DigitalTwin/tree/v1.0.0/tests)" in out
    assert "(https://github.com/IndustryFusion/XANA-AI-PDT/blob/main/backend/README.md)" in out


@pytest.mark.parametrize(
    "markdown",
    [
        "[a page](../README.md#install)",  # a page stays a page
        "[missing](../nowhere.sh)",  # stays, so that the strict build reports it
        "[web](https://example.org/x.sh)",
        "[here](#section)",
        "![picture](../tools/run.sh)",  # an image
        "```\n[code](../tools/run.sh)\n```",  # a link in code
    ],
)
def test_other_links_are_kept(markdown):
    assert rewrite(markdown) == markdown


def test_without_a_ref_the_commit_checked_out_is_used(monkeypatch):
    monkeypatch.delenv("MANUAL_REF")
    monkeypatch.setattr(repo_links, "_git_head", lambda: "abc123")
    assert "/blob/abc123/tools/run.sh" in rewrite("[x](../tools/run.sh)")


# ── The strict build ────────────────────────────────────────────────────────


@pytest.fixture
def manual(tmp_path):
    """A small manual with the real build settings: one chapter, one page, and the hook."""
    if not shutil.which("mkdocs"):
        pytest.skip("mkdocs is not installed (docs/requirements.txt)")
    root = tmp_path / "repo"
    (root / "docs" / "hooks").mkdir(parents=True)
    shutil.copy(Path(__file__).parent / "repo_links.py", root / "docs" / "hooks")
    (root / "README.md").write_text("# The project\n\n## Install\n\nSee [the guide](docs/guide.md).\n")
    (root / "docs" / "guide.md").write_text("# Guide\n\nBack to [installing](../README.md#install).\n")
    (root / "mkdocs.yml").write_text(
        textwrap.dedent(
            """\
            site_name: Test
            docs_dir: .
            strict: true
            exclude_docs: |
              /site/
              /docs/hooks/
            validation:
              nav: { omitted_files: warn, not_found: warn }
              links: { not_found: warn, anchors: warn, unrecognized_links: info }
            plugins: [same-dir]
            hooks: [docs/hooks/repo_links.py]
            markdown_extensions:
              - toc:
                  slugify: !!python/object/apply:pymdownx.slugs.slugify { kwds: { case: lower } }
            nav:
              - The project: README.md
              - Guide: docs/guide.md
            """
        )
    )

    def build():
        return subprocess.run(["mkdocs", "build", "--strict"], cwd=root, capture_output=True, text=True)

    return root, build


def test_the_manual_builds(manual):
    root, build = manual
    assert build().returncode == 0


@pytest.mark.parametrize(
    ("change", "named"),
    [
        (lambda r: (r / "docs" / "orphan.md").write_text("# Orphan\n"), "orphan.md"),
        (lambda r: (r / "docs" / "guide.md").write_text("# Guide\n\n[gone](missing.md)\n"), "missing.md"),
        (lambda r: (r / "docs" / "guide.md").write_text("# Guide\n\n[gone](../README.md#nowhere)\n"), "nowhere"),
    ],
    ids=["a page in no chapter", "a link to a missing page", "a link to a missing anchor"],
)
def test_the_strict_build_fails_and_names_it(manual, change, named):
    root, build = manual
    change(root)
    result = build()
    assert result.returncode != 0 and named in result.stdout + result.stderr
