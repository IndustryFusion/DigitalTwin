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
"""The release build takes XANA's pages from the newest XANA release that doesn't need a newer DigitalTwin, or a pinned
one, or main (#1565, #1628); publishing deploys only a build that passed, with `latest` for a release and no alias for a
release candidate."""

import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]


def make_xana(tmp_path, tags, needs="v1.0.0"):
    """A bare XANA repository with one commit per tag; README.md says which tag (or main for the last commit), and
    docs/digitaltwin-release declares the DigitalTwin release `needs`, or per tag `needs[tag]` (None: no file)."""
    work, bare = tmp_path / "xana-work", tmp_path / "xana.git"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / "docs").mkdir()
    declaration = work / "docs" / "digitaltwin-release"
    for tag in [*tags, None]:
        (work / "README.md").write_text(f"# XANA {tag or 'main'}\n")
        text = needs.get(tag, "v1.0.0") if isinstance(needs, dict) else needs
        if text is None:
            declaration.unlink(missing_ok=True)
        else:
            declaration.write_text(f"{text}\n" if text and not text.endswith("\n") else text)
        subprocess.run([*GIT, "-C", str(work), "add", "-A"], check=True)
        subprocess.run([*GIT, "-C", str(work), "commit", "-q", "--allow-empty", "-m", tag or "main"], check=True)
        if tag:
            subprocess.run([*GIT, "-C", str(work), "tag", tag], check=True)
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(bare)], check=True)
    return bare


@pytest.fixture
def tree(tmp_path):
    """This repository's build script and pairing script in a scratch tree."""
    tree = tmp_path / "dt"
    (tree / "docs" / "hooks").mkdir(parents=True)
    shutil.copy(ROOT / "docs" / "build.sh", tree / "docs" / "build.sh")
    shutil.copy(ROOT / "docs" / "hooks" / "xana_pairing.py", tree / "docs" / "hooks" / "xana_pairing.py")
    return tree


def fake(bin_dir, name, script):
    path = bin_dir / name
    path.write_text("#!/bin/bash\n" + script)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def run(tree, xana, pin, mode="release", tag="v1.0.0", tools=None):
    if pin is not None:
        (tree / "docs" / "xana-release").write_text(pin + "\n")
    path = "/usr/bin:/bin" if tools is None else f"{tools}:/usr/bin:/bin"
    env = {"PATH": path, "XANA_URL": str(xana), "HOME": str(tree)}
    # without `tools`, mkdocs is not on this PATH: a build that gets past the choice fails there, which tests tell apart
    return subprocess.run(["bash", "docs/build.sh", mode, tag], cwd=tree, env=env, capture_output=True, text=True)


def checked_out(tree):
    return (tree / "xana" / "README.md").read_text().strip()


@pytest.mark.parametrize("pin", [None, ""], ids=["no docs/xana-release", "an empty docs/xana-release"])
def test_the_newest_xana_release_is_checked_out(tree, tmp_path, pin):
    xana = make_xana(tmp_path, ["v1.9.0", "v1.10.0", "v1.11.0-rc1"])
    result = run(tree, xana, pin)
    assert "can't be built" not in result.stderr and "built with XANA v1.10.0" in result.stderr
    assert checked_out(tree) == "# XANA v1.10.0"


@pytest.mark.parametrize("tags", [[], ["v1.0.0-rc1"]], ids=["no tags", "only a release candidate"])
def test_without_a_xana_release_main_is_checked_out(tree, tmp_path, tags):
    result = run(tree, make_xana(tmp_path, tags), "")
    assert "built with XANA main" in result.stderr
    assert checked_out(tree) == "# XANA main"


def test_a_pin_wins_over_the_newest_release(tree, tmp_path):
    result = run(tree, make_xana(tmp_path, ["v1.9.0", "v1.10.0"]), "v1.9.0")
    assert "built with XANA v1.9.0" in result.stderr
    assert checked_out(tree) == "# XANA v1.9.0"


def test_a_pin_that_doesnt_exist_fails_before_building(tree, tmp_path):
    result = run(tree, make_xana(tmp_path, ["v1.0.0"]), "v9.9.9")
    assert result.returncode != 0 and "XANA has no release v9.9.9" in result.stderr
    assert "can't be built" in result.stderr and not (tree / "xana").exists()


def test_a_xana_release_that_needs_a_newer_digitaltwin_is_not_checked_out(tree, tmp_path):
    xana = make_xana(tmp_path, ["v1.9.0", "v1.10.0"], {"v1.9.0": "v1.0.0", "v1.10.0": "v1.1.0"})
    result = run(tree, xana, "")
    assert "XANA v1.10.0 needs DigitalTwin v1.1.0: skipped for v1.0.0" in result.stderr
    assert "built with XANA v1.9.0 (for DigitalTwin v1.0.0 and later)" in result.stderr
    assert checked_out(tree) == "# XANA v1.9.0"


def test_when_every_xana_release_needs_a_newer_digitaltwin_main_is_checked_out(tree, tmp_path):
    result = run(tree, make_xana(tmp_path, ["v1.0.0", "v1.1.0"], "v2.0.0"), "")
    assert "built with XANA main." in result.stderr
    assert checked_out(tree) == "# XANA main"


def test_a_digitaltwin_release_candidate_builds_with_a_xana_release_for_its_release(tree, tmp_path):
    xana = make_xana(tmp_path, ["v1.0.0", "v1.1.0"], {"v1.0.0": "v1.0.0", "v1.1.0": "v1.1.0"})
    result = run(tree, xana, "", tag="v1.1.0-rc1")
    assert "built with XANA v1.1.0 (for DigitalTwin v1.1.0 and later)" in result.stderr
    assert checked_out(tree) == "# XANA v1.1.0"


def test_a_pin_that_needs_a_newer_digitaltwin_fails_before_building(tree, tmp_path):
    result = run(tree, make_xana(tmp_path, ["v1.0.0", "v1.1.0"], {"v1.1.0": "v1.1.0"}), "v1.1.0")
    assert result.returncode != 0
    assert "XANA v1.1.0, pinned in docs/xana-release, needs DigitalTwin v1.1.0, newer than v1.0.0" in result.stderr
    assert "can't be built" in result.stderr and not (tree / "xana").exists()


@pytest.fixture
def tools(tmp_path):
    """A fake mkdocs that passes (or fails when FAIL exists) and a fake mike that logs its calls."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake(bin_dir, "mkdocs", f'[ ! -e "{tmp_path}/FAIL" ]\n')
    fake(bin_dir, "mike", f'echo "mike $*" >> "{tmp_path}/mike.log"\n')
    return bin_dir


@pytest.mark.parametrize(
    ("tag", "calls"),
    [
        ("v1.0.0", ["mike deploy --push --update-aliases v1.0.0 latest", "mike set-default --push latest"]),
        ("v1.0.0-rc1", ["mike deploy --push v1.0.0-rc1", "mike set-default --push v1.0.0-rc1"]),
    ],
    ids=[
        "a release becomes latest and the default",
        "a release candidate gets no alias and is the default while no release is published",
    ],
)
def test_publishing_deploys_the_version_with_its_aliases(tree, tmp_path, tools, tag, calls):
    result = run(tree, make_xana(tmp_path, []), "", mode="publish", tag=tag, tools=tools)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "mike.log").read_text().splitlines() == calls


def test_a_failing_build_publishes_nothing(tree, tmp_path, tools):
    (tmp_path / "FAIL").touch()
    result = run(tree, make_xana(tmp_path, ["v1.0.0"]), "", mode="publish", tools=tools)
    assert result.returncode != 0 and not (tmp_path / "mike.log").exists()
