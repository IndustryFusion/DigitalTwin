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
"""The release build takes XANA's pages from the paired XANA release, or refuses before building (#1565)."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def repo(tmp_path):
    """This repository's build script in a scratch tree, and a XANA repository with the tag v1.0.0."""
    tree = tmp_path / "dt"
    (tree / "docs").mkdir(parents=True)
    shutil.copy(ROOT / "docs" / "build.sh", tree / "docs" / "build.sh")
    xana = tmp_path / "xana.git"
    work = tmp_path / "xana"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / "README.md").write_text("# XANA\n")
    subprocess.run([*git, "-C", str(work), "add", "."], check=True)
    subprocess.run([*git, "-C", str(work), "commit", "-q", "-m", "x"], check=True)
    subprocess.run([*git, "-C", str(work), "tag", "v1.0.0"], check=True)
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(xana)], check=True)
    return tree, xana


def release(tree, xana, paired):
    if paired is not None:
        (tree / "docs" / "xana-release").write_text(paired + "\n")
    env = {"PATH": "/usr/bin:/bin", "XANA_URL": str(xana), "HOME": str(tree)}
    # mkdocs is not on this PATH: a build that gets past the check fails there, which the test tells apart
    return subprocess.run(["bash", "docs/build.sh", "release", "v1.0.0"], cwd=tree, env=env, capture_output=True, text=True)


def test_the_paired_xana_release_is_checked_out(repo):
    tree, xana = repo
    result = release(tree, xana, "v1.0.0")
    assert "can't be built" not in result.stderr
    assert (tree / "xana" / "README.md").read_text() == "# XANA\n"


@pytest.mark.parametrize(("paired", "said"), [(None, "names no XANA release"), ("", "names no XANA release"), ("v9.9.9", "XANA has no release v9.9.9")])
def test_a_missing_or_unknown_pairing_fails_before_building(repo, paired, said):
    tree, xana = repo
    result = release(tree, xana, paired)
    assert result.returncode != 0 and said in result.stderr and not (tree / "xana").exists()
