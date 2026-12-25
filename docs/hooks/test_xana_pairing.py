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
"""The XANA reference of the manual, its banner, footer and record, and the rebuild and alias decisions (#1628)."""

import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import xana_pairing as xp  # noqa: E402
from test_build import GIT, make_xana  # noqa: E402

SCRIPT = Path(__file__).parent / "xana_pairing.py"
SHA = "abc1234def5678"


def declaring(needs=None, default="v1.0.0"):
    """A reader of XANA's declarations: `needs[tag]` if given (None: no file), else `default` for every tag."""
    needs = needs or {}
    return lambda tag: needs.get(tag, default)


# ── The XANA reference ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("tags", "newest"),
    [
        (["v1.0.0", "v1.1.0"], "v1.1.0"),
        (["v1.9.0", "v1.10.0"], "v1.10.0"),  # by number, not by text
        (["v1.0.0", "v1.1.0-rc1", "v2.0.0-rc2"], "v1.0.0"),  # release candidates are skipped
        (["v0.10", "v0.9.1", "v1"], "v1"),
        (["v1.0.0-rc1"], None),
        ([], None),
    ],
)
def test_the_newest_release(tags, newest):
    assert xp.newest_release(tags) == newest


@pytest.mark.parametrize(
    ("tags", "pin", "ref"),
    [
        (["v1.9.0", "v1.10.0", "v1.11.0-rc1"], "", "v1.10.0"),
        (["v1.0.0-rc1"], "", "main"),
        ([], "", "main"),
        (["v1.9.0", "v1.10.0"], "v1.9.0", "v1.9.0"),  # a pin wins
        (["v1.9.0", "v1.10.0-rc1"], " v1.10.0-rc1\n", "v1.10.0-rc1"),
    ],
    ids=["newest release", "only a release candidate", "no release", "a pin", "a pinned release candidate"],
)
def test_the_xana_reference_chosen(tags, pin, ref):
    assert xp.choose(tags, "v1.0.0", declaring(), pin)[0] == ref


def test_a_pin_that_doesnt_exist_fails():
    with pytest.raises(xp.PairingError, match="XANA has no release v9.9.9"):
        xp.choose(["v1.0.0"], "v1.0.0", declaring(), "v9.9.9")


def test_the_tags_are_read_from_xanas_repository(tmp_path):
    xana = make_xana(tmp_path, ["v1.9.0", "v1.10.0", "v1.11.0-rc1"])
    assert sorted(xp.remote_tags(str(xana))) == ["v1.10.0", "v1.11.0-rc1", "v1.9.0"]
    choose = [sys.executable, str(SCRIPT), "choose", str(xana), "v1.0.0", ""]
    out = subprocess.run(choose, capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip() == "v1.10.0 v1.0.0"


# ── The DigitalTwin release a XANA release declares ─────────────────────────


@pytest.mark.parametrize(
    ("needs", "manual"),
    [("v1.0.0", "v1.0.0"), ("v0.9.0", "v1.0.0"), ("v1", "v1.0.0"), ("v1.0.0", "v1.10.0"), ("v1.9.0", "v1.10.0")],
    ids=["the same release", "an older release", "the same by number", "older by number", "older by number, not text"],
)
def test_a_xana_release_declaring_an_older_or_the_same_digitaltwin_is_chosen(needs, manual):
    assert xp.choose(["v1.0.0", "v1.1.0"], manual, declaring(default=needs)) == ("v1.1.0", needs)


def test_a_xana_release_that_needs_a_newer_digitaltwin_is_skipped(capsys):
    declared = declaring({"v1.2.0": "v1.1.0", "v1.10.0": "v2.0.0", "v1.1.0": "v1.0.0"})
    assert xp.choose(["v1.0.0", "v1.1.0", "v1.2.0", "v1.10.0"], "v1.0.0", declared) == ("v1.1.0", "v1.0.0")
    assert capsys.readouterr().err.splitlines() == [
        "XANA v1.10.0 needs DigitalTwin v2.0.0: skipped for v1.0.0",
        "XANA v1.2.0 needs DigitalTwin v1.1.0: skipped for v1.0.0",
    ]


def test_when_every_xana_release_needs_a_newer_digitaltwin_main_is_used_with_the_banner():
    ref, needs = xp.choose(["v1.0.0", "v1.1.0"], "v1.0.0", declaring(default="v1.1.0"))
    assert (ref, needs) == ("main", None)
    assert xp.banner(xp.record("v1.0.0", ref, SHA, needs)) == "XANA: not released yet, from main at abc1234"


@pytest.mark.parametrize(
    ("text", "note"),
    [
        (None, "XANA v1.1.0 has no docs/digitaltwin-release: skipped for v1.0.0"),
        ("", "XANA v1.1.0 has an empty docs/digitaltwin-release: skipped for v1.0.0"),
        (" \n", "XANA v1.1.0 has an empty docs/digitaltwin-release: skipped for v1.0.0"),
        ("1.0.0\n", "XANA v1.1.0 declares no DigitalTwin release in docs/digitaltwin-release ('1.0.0'): "
         "skipped for v1.0.0"),
        ("v1.0.0-rc1", "XANA v1.1.0 declares no DigitalTwin release in docs/digitaltwin-release ('v1.0.0-rc1'): "
         "skipped for v1.0.0"),
        ("v1.0.0\nv0.9.0\n", "XANA v1.1.0 declares no DigitalTwin release in docs/digitaltwin-release "
         "('v1.0.0\\nv0.9.0'): skipped for v1.0.0"),
    ],
    ids=["no file", "an empty file", "only whitespace", "no v", "a release candidate", "two lines"],
)
def test_a_xana_release_without_a_valid_declaration_is_skipped_with_a_note(capsys, text, note):
    assert xp.choose(["v1.0.0", "v1.1.0"], "v1.0.0", declaring({"v1.1.0": text})) == ("v1.0.0", "v1.0.0")
    assert capsys.readouterr().err.splitlines() == [note]


@pytest.mark.parametrize(
    ("manual", "ref"),
    [("v1.1.0-rc1", "v1.1.0"), ("v1.1.0-rc2", "v1.1.0"), ("v1.0.0-rc1", "v1.0.0"), ("v1.0.1-rc1", "v1.0.0")],
    ids=["a candidate of the declared release", "a later candidate", "a candidate of an older release",
         "a patch candidate"],
)
def test_a_digitaltwin_release_candidate_compares_as_its_release(manual, ref):
    declared = declaring({"v1.0.0": "v1.0.0", "v1.1.0": "v1.1.0", "v1.2.0": "v1.2.0"})
    assert xp.choose(["v1.0.0", "v1.1.0", "v1.2.0"], manual, declared)[0] == ref


def test_a_digitaltwin_tag_that_is_no_version_fails():
    with pytest.raises(xp.PairingError, match="main is no DigitalTwin version"):
        xp.choose(["v1.0.0"], "main", declaring())


def test_a_pin_that_needs_a_newer_digitaltwin_fails():
    message = "XANA v1.1.0, pinned in docs/xana-release, needs DigitalTwin v1.1.0, newer than v1.0.0-rc1"
    with pytest.raises(xp.PairingError, match=message):
        xp.choose(["v1.0.0", "v1.1.0"], "v1.0.0-rc1", declaring({"v1.1.0": "v1.1.0"}), "v1.1.0")
    # the same pin for the release it declares, or a later one, is used
    assert xp.choose(["v1.0.0", "v1.1.0"], "v1.1.0", declaring({"v1.1.0": "v1.1.0"}), "v1.1.0") == ("v1.1.0", "v1.1.0")


def test_a_pin_without_a_declaration_is_used_with_a_note(capsys):
    assert xp.choose(["v1.0.0", "v1.1.0"], "v1.0.0", declaring({"v1.1.0": None}), "v1.1.0") == ("v1.1.0", None)
    assert "XANA v1.1.0 has no docs/digitaltwin-release; used as pinned" in capsys.readouterr().err


def test_the_declaration_is_read_from_xanas_repository_newest_first(tmp_path):
    xana = make_xana(tmp_path, ["v1.0.0", "v1.1.0", "v1.2.0"], {"v1.0.0": "v0.9.0", "v1.1.0": None, "v1.2.0": "v1.1.0"})
    declared = xp.Declarations(str(xana))
    try:
        assert [declared(t) for t in ["v1.0.0", "v1.1.0", "v1.2.0"]] == ["v0.9.0\n", None, "v1.1.0\n"]
    finally:
        declared.close()
    out = subprocess.run([sys.executable, str(SCRIPT), "choose", str(xana), "v1.0.0"], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip() == "v1.0.0 v0.9.0"
    assert out.stderr.splitlines() == [
        "XANA v1.2.0 needs DigitalTwin v1.1.0: skipped for v1.0.0",
        "XANA v1.1.0 has no docs/digitaltwin-release: skipped for v1.0.0",
    ]


# ── Banner, footer and record ───────────────────────────────────────────────


def test_a_release_has_no_banner_and_names_itself_in_the_footer():
    rec = xp.record("v1.0.0", "v1.2.0", SHA)
    assert rec == {"manual": "v1.0.0", "xana": "v1.2.0", "xana_sha": SHA, "released": True, "xana_needs": None}
    assert xp.banner(rec) is None
    assert xp.footer(rec) == "XANA chapter: v1.2.0"


def test_the_record_and_the_footer_name_the_digitaltwin_release_xana_declares():
    rec = xp.record("v1.1.0", "v1.2.0", SHA, "v1.0.0")
    assert rec == {"manual": "v1.1.0", "xana": "v1.2.0", "xana_sha": SHA, "released": True, "xana_needs": "v1.0.0"}
    assert xp.footer(rec) == "XANA chapter: v1.2.0 (for DigitalTwin v1.0.0 and later)"


def test_main_has_a_banner_and_says_so_in_the_footer():
    rec = xp.record("v1.0.0", "main", SHA)
    assert rec["released"] is False and rec["xana_needs"] is None
    assert xp.banner(rec) == "XANA: not released yet, from main at abc1234"
    assert xp.footer(rec) == "XANA chapter: main at abc1234, not released"


@pytest.mark.parametrize(
    ("page", "shown"),
    [
        ("xana/README.md", True),
        ("xana/backend/agent/README.md", True),
        ("docs/xana/index.md", True),
        ("README.md", False),
        ("docs/tutorials/xana-diagnosis.md", False),
    ],
)
def test_the_banner_is_only_on_xana_pages(page, shown):
    out = xp.with_banner("# Page\n\nText\n", page, xp.record("v1.0.0", "main", SHA))
    banner = '!!! warning "XANA: not released yet, from main at abc1234"'
    assert (out == f"# Page\n\n\n{banner}\n\n\nText\n") is shown
    assert (out == "# Page\n\nText\n") is not shown
    assert xp.with_banner("# Page\n", page, xp.record("v1.0.0", "v1.0.0", SHA)) == "# Page\n"


def test_the_banner_follows_the_heading_so_that_the_title_stays():
    rec = xp.record("v1.0.0", "main", SHA)
    assert xp.with_banner("# Title", "xana/a.md", rec).startswith("# Title\n\n!!! warning")
    assert xp.with_banner("<h1>Title</h1>\n", "xana/a.md", rec).startswith("\n\n!!! warning")


@pytest.fixture
def manual(tmp_path):
    """A small manual with the pairing hook, a XANA checkout in xana/ and one page outside it."""
    if not shutil.which("mkdocs"):
        pytest.skip("mkdocs is not installed (docs/requirements.txt)")
    root = tmp_path / "repo"
    (root / "docs" / "hooks").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "docs" / "hooks")
    (root / "README.md").write_text("# The project\n")
    (root / "docs" / "xana").mkdir()
    (root / "docs" / "xana" / "index.md").write_text("# XANA chapter\n\nIts first page.\n")
    subprocess.run(["git", "clone", "-q", str(make_xana(tmp_path, [])), str(root / "xana")], check=True)
    sha = subprocess.run(["git", "-C", str(root / "xana"), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    (root / "mkdocs.yml").write_text(
        textwrap.dedent(
            """\
            site_name: Test
            docs_dir: .
            strict: true
            exclude_docs: |
              /site/
              /docs/hooks/
            theme: { name: material }
            plugins: [same-dir]
            hooks: [docs/hooks/xana_pairing.py]
            markdown_extensions: [admonition]
            nav:
              - The project: README.md
              - XANA:
                  - docs/xana/index.md
                  - xana/README.md
            """
        )
    )
    return root, sha.strip()


def build(root, xana_ref, needs=""):
    env = {"PATH": f"{Path(shutil.which('mkdocs')).parent}:/usr/bin:/bin", "MANUAL_REF": "v1.0.0", "XANA_REF": xana_ref}
    env |= {"XANA_NEEDS": needs} if needs else {}
    return subprocess.run(["mkdocs", "build", "--strict"], cwd=root, env=env, capture_output=True, text=True)


def test_the_build_records_main_shows_the_banner_and_the_footer(manual):
    root, sha = manual
    assert build(root, "main").returncode == 0
    assert json.loads((root / "site" / "xana.json").read_text()) == {
        "manual": "v1.0.0", "xana": "main", "xana_sha": sha, "released": False, "xana_needs": None
    }
    xana_page = (root / "site" / "xana" / "index.html").read_text()
    project_page = (root / "site" / "index.html").read_text()
    assert f"XANA: not released yet, from main at {sha[:7]}" in xana_page
    assert "not released yet" not in project_page
    assert f"XANA chapter: main at {sha[:7]}, not released" in project_page
    # the banner leaves the page's title to its heading
    assert "<title>XANA chapter - Test</title>" in (root / "site" / "docs" / "xana" / "index.html").read_text()


def test_the_build_of_a_xana_release_has_no_banner(manual):
    root, sha = manual
    assert build(root, "v1.2.0", "v1.0.0").returncode == 0
    rec = json.loads((root / "site" / "xana.json").read_text())
    assert rec["released"] is True and rec["xana_needs"] == "v1.0.0"
    xana_page = (root / "site" / "xana" / "index.html").read_text()
    assert "not released yet" not in xana_page
    assert "XANA chapter: v1.2.0 (for DigitalTwin v1.0.0 and later)" in xana_page


# ── Aliases ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("tag", "aliases"), [("v1.0.0", ["latest"]), ("v0.10", ["latest"]), ("v1.0.0-rc1", [])])
def test_a_release_becomes_latest_and_a_release_candidate_gets_no_alias(tag, aliases):
    assert xp.aliases(tag) == aliases
    out = subprocess.run([sys.executable, str(SCRIPT), "aliases", tag], capture_output=True, text=True)
    assert out.stdout.split() == aliases


# ── The default version at the root of GitHub Pages (#1652) ─────────────────


@pytest.mark.parametrize(
    ("older", "newer"),
    [("v1.0.0-rc1", "v1.0.0-rc2"), ("v1.0.0-rc2", "v1.0.0-rc10"), ("v1.0.0-rc9", "v1.0.0"), ("v1.0.0", "v1.1.0-rc1"),
     ("v1.9.0-rc1", "v1.10.0-rc1")],
)
def test_published_versions_compare_by_release_then_candidate(older, newer):
    assert xp.candidate_key(older) < xp.candidate_key(newer)


RC1 = {"version": "v1.0.0-rc1", "aliases": []}
RC2 = {"version": "v1.0.0-rc2", "aliases": []}
REL = {"version": "v1.0.0", "aliases": ["latest"]}


@pytest.mark.parametrize(
    ("versions", "current", "deployed", "default"),
    [
        ([RC1], None, None, "v1.0.0-rc1"),
        ([RC1, RC2], "v1.0.0-rc1", None, "v1.0.0-rc2"),
        ([RC2, RC1], "v1.0.0-rc2", None, None),
        ([RC1], "v1.0.0-rc1", "v1.0.0-rc2", "v1.0.0-rc2"),
        ([RC1, RC2], "v1.0.0-rc2", None, None),
        ([RC1, REL], "v1.0.0-rc1", None, "latest"),
        ([REL, {"version": "v1.1.0-rc1", "aliases": []}], "latest", None, None),
        ([REL], "latest", "v1.1.0-rc1", None),
        ([RC1], "v1.0.0-rc1", "v1.0.0", "latest"),
        ([], None, None, None),
        (None, None, "v1.0.0-rc1", "v1.0.0-rc1"),
    ],
    ids=[
        "only a candidate: the root redirects to it",
        "a newer candidate moves the root",
        "the root already redirects to the newest candidate",
        "a candidate just deployed counts as published",
        "nothing to change",
        "the first release: the root follows latest",
        "after a release a candidate never takes the root",
        "a candidate deployed after a release leaves the root",
        "a release just deployed takes the root",
        "nothing published",
        "the first version ever",
    ],
)
def test_the_default_version_at_the_root(versions, current, deployed, default):
    assert xp.default_version(versions, current, deployed) == default


@pytest.mark.parametrize(
    ("html", "current"),
    [
        ('<meta http-equiv="refresh" content="1; url=latest/" />', "latest"),
        ('<noscript><meta http-equiv="refresh" content="1; url=v1.0.0-rc1/" /></noscript>', "v1.0.0-rc1"),
        ("", None),
        (None, None),
    ],
)
def test_the_current_default_is_read_from_mikes_redirect(html, current):
    assert xp.current_default(html) == current


def _pages(tmp_path, versions, index=None):
    work = tmp_path / "pages"
    work.mkdir()
    subprocess.run([*GIT, "init", "-q", "-b", "gh-pages", str(work)], check=True)
    (work / "versions.json").write_text(json.dumps(versions))
    if index is not None:
        (work / "index.html").write_text(index)
    subprocess.run([*GIT, "-C", str(work), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(work), "commit", "-q", "-m", "pages"], check=True)
    return work


def _default(work, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "default", *args, "--pages", "gh-pages"],
        cwd=work, capture_output=True, text=True, check=True,
    ).stdout.strip()


def test_the_default_command_reads_versions_and_the_redirect_from_the_pages(tmp_path):
    work = _pages(tmp_path, [RC1])
    assert _default(work) == "v1.0.0-rc1"
    assert _default(work, "v1.0.0-rc2") == "v1.0.0-rc2"


def test_the_default_command_prints_nothing_when_the_root_is_right(tmp_path):
    work = _pages(tmp_path, [REL, RC1], '<meta http-equiv="refresh" content="1; url=latest/" />')
    assert _default(work) == ""


# ── The rebuild decision ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("versions", "tags", "latest"),
    [
        ([{"version": "v1.0.0", "aliases": ["latest"]}, {"version": "v1.1.0-rc1", "aliases": []}], ["v2.0.0"], "v1.0.0"),
        (None, ["v1.9.0", "v1.10.0", "v1.11.0-rc1"], "v1.10.0"),
        ([{"version": "v1.0.0-rc1", "aliases": []}], ["v1.0.0-rc1"], None),
        (None, [], None),
    ],
    ids=["latest on GitHub Pages", "the highest release tag", "only a release candidate", "no release"],
)
def test_digitaltwins_latest_release(versions, tags, latest):
    assert xp.latest_release(versions, tags) == latest


@pytest.mark.parametrize(
    ("latest", "recorded", "xana_tags", "pin", "force", "rebuild"),
    [
        ("v1.0.0", "main", ["v1.0.0"], "", False, True),
        ("v1.0.0", "v1.0.0", ["v1.0.0", "v1.1.0"], "", False, True),
        ("v1.0.0", "v1.9.0", ["v1.9.0", "v1.10.0"], "", False, True),
        ("v1.0.0", "v1.0.0", ["v1.0.0"], "", False, False),
        ("v1.0.0", "v1.1.0", ["v1.0.0"], "", False, False),
        ("v1.0.0", "v1.0.0", ["v1.0.0", "v1.1.0-rc1"], "", False, False),
        ("v1.0.0", "main", ["v1.0.0-rc1"], "", False, False),
        ("v1.0.0", "main", [], "", False, False),
        (None, None, ["v1.0.0"], "", False, False),
        (None, None, ["v1.0.0"], "", True, False),
        ("v1.0.0", None, ["v1.0.0"], "", False, False),
        ("v1.0.0", "v1.0.0", ["v1.0.0", "v1.1.0"], "v1.0.0", False, False),
        ("v1.0.0", "v1.0.0", ["v1.0.0"], "", True, True),
    ],
    ids=[
        "a first XANA release after main",
        "a newer XANA release",
        "newer by number",
        "the same release",
        "an older release",
        "only a release candidate is newer",
        "XANA has only a release candidate",
        "XANA has no release",
        "no DigitalTwin release yet",
        "forced without a DigitalTwin release",
        "a version without a record",
        "a pinned version",
        "forced",
    ],
)
def test_the_rebuild_decision(latest, recorded, xana_tags, pin, force, rebuild):
    rec = None if recorded is None else xp.record(latest, recorded, SHA)
    decision = xp.rebuild_decision(latest, rec, xana_tags, declaring(), pin, force)
    assert decision["rebuild"] is rebuild, decision["reason"]


@pytest.mark.parametrize(
    ("recorded", "needs", "rebuild", "xana", "reason"),
    [
        ("v1.0.0", {"v1.2.0": "v1.1.0", "v1.1.0": "v1.0.0"}, True, "v1.1.0", "XANA v1.1.0 is newer than v1.0.0"),
        ("v1.0.0", {"v1.2.0": "v1.1.0", "v1.1.0": "v1.1.0"}, False, None,
         "XANA v1.2.0 needs DigitalTwin v1.1.0; XANA v1.1.0 needs DigitalTwin v1.1.0"),
        ("v1.1.0", {"v1.2.0": "v1.1.0"}, False, None, "XANA v1.2.0 needs DigitalTwin v1.1.0"),
        ("main", {"v1.0.0": "v1.1.0", "v1.1.0": "v1.1.0", "v1.2.0": "v1.1.0"}, False, None,
         "XANA v1.2.0 needs DigitalTwin v1.1.0; XANA v1.1.0 needs DigitalTwin v1.1.0; "
         "XANA v1.0.0 needs DigitalTwin v1.1.0"),
        ("v1.0.0", {"v1.2.0": None, "v1.1.0": "v0.9.0"}, True, "v1.1.0", "XANA v1.1.0 is newer than v1.0.0"),
        ("v1.1.0", {"v1.2.0": ""}, False, None, "XANA v1.2.0 has an empty docs/digitaltwin-release"),
    ],
    ids=[
        "the newest needs a newer DigitalTwin, an older newer one doesn't",
        "every newer one needs a newer DigitalTwin",
        "the only newer one needs a newer DigitalTwin",
        "after main, every release needs a newer DigitalTwin",
        "the newest has no declaration",
        "the newest has an empty declaration",
    ],
)
def test_the_rebuild_decision_follows_only_xana_releases_for_the_latest_version(recorded, needs, rebuild, xana, reason):
    rec = xp.record("v1.0.0", recorded, SHA)
    decision = xp.rebuild_decision("v1.0.0", rec, ["v1.0.0", "v1.1.0", "v1.2.0"], declaring(needs))
    assert (decision["rebuild"], decision.get("xana"), decision["reason"]) == (rebuild, xana, reason)


@pytest.fixture
def published(tmp_path):
    """A DigitalTwin repository with the release v1.0.0, a release candidate, and gh-pages recording `main` for v1.0.0."""
    dt = tmp_path / "dt"
    subprocess.run(["git", "init", "-q", "-b", "main", str(dt)], check=True)
    (dt / "docs").mkdir()
    (dt / "docs" / "xana-release").write_text("\n")
    subprocess.run([*GIT, "-C", str(dt), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(dt), "commit", "-q", "-m", "release"], check=True)
    subprocess.run([*GIT, "-C", str(dt), "tag", "v1.0.0"], check=True)
    subprocess.run([*GIT, "-C", str(dt), "tag", "v1.1.0-rc1"], check=True)

    def pages(xana_ref):
        site = tmp_path / "pages"
        subprocess.run(["git", "init", "-q", "-b", "gh-pages", str(site)], check=True)
        (site / "versions.json").write_text(json.dumps([{"version": "v1.0.0", "title": "v1.0.0", "aliases": ["latest"]}]))
        (site / "v1.0.0").mkdir()
        (site / "v1.0.0" / "xana.json").write_text(json.dumps(xp.record("v1.0.0", xana_ref, SHA)))
        subprocess.run([*GIT, "-C", str(site), "add", "."], check=True)
        subprocess.run([*GIT, "-C", str(site), "commit", "-q", "-m", "pages"], check=True)
        subprocess.run(["git", "-C", str(dt), "fetch", "-q", str(site), "gh-pages:gh-pages"], check=True)

    return dt, pages


def decide(dt, xana, *extra):
    out = subprocess.run(
        [sys.executable, str(SCRIPT), "rebuild", str(xana), "--pages", "gh-pages", *extra],
        cwd=dt, capture_output=True, text=True, check=True,
    )
    return dict(line.split("=", 1) for line in out.stdout.splitlines())


def test_a_xana_release_after_the_published_version_rebuilds_it(published, tmp_path):
    dt, pages = published
    pages("main")
    decision = decide(dt, make_xana(tmp_path, ["v1.0.0", "v1.1.0-rc1"]))
    assert decision["rebuild"] == "true" and decision["version"] == "v1.0.0"


def test_a_version_with_the_newest_xana_release_is_left_alone(published, tmp_path):
    dt, pages = published
    pages("v1.0.0")
    xana = make_xana(tmp_path, ["v1.0.0", "v1.1.0-rc1"])
    assert decide(dt, xana)["rebuild"] == "false"
    assert decide(dt, xana, "--force")["rebuild"] == "true"


def test_a_newer_xana_release_for_the_latest_version_rebuilds_it(published, tmp_path):
    dt, pages = published
    pages("v1.0.0")
    # v1.2.0 needs a newer DigitalTwin; v1.1.0 is the newest XANA release for v1.0.0
    xana = make_xana(tmp_path, ["v1.0.0", "v1.1.0", "v1.2.0"], {"v1.1.0": "v0.9.0", "v1.2.0": "v1.1.0"})
    decision = decide(dt, xana)
    assert decision == {"rebuild": "true", "version": "v1.0.0", "reason": "XANA v1.1.0 is newer than v1.0.0"}


def test_a_xana_release_that_needs_a_newer_digitaltwin_is_not_built_into_the_latest_version(published, tmp_path):
    dt, pages = published
    pages("v1.0.0")
    decision = decide(dt, make_xana(tmp_path, ["v1.0.0", "v1.2.0"], {"v1.0.0": "v1.0.0", "v1.2.0": "v1.1.0"}))
    assert decision == {"rebuild": "false", "version": "v1.0.0", "reason": "XANA v1.2.0 needs DigitalTwin v1.1.0"}


def test_without_a_digitaltwin_release_nothing_is_rebuilt(tmp_path):
    dt = tmp_path / "empty"
    subprocess.run(["git", "init", "-q", "-b", "main", str(dt)], check=True)
    decision = decide(dt, make_xana(tmp_path, ["v1.0.0"]), "--force")
    assert decision["rebuild"] == "false" and decision["reason"] == "DigitalTwin has no release yet"


# ── A release whose manual failed is built again ────────────────────────────


def test_the_newest_release_not_published_yet_is_built_again():
    versions = [{"version": "v1.0.0", "aliases": ["latest"]}, {"version": "v1.1.0-rc1", "aliases": []}]
    unpublished = xp.unpublished_release(versions, ["v1.0.0", "v1.1.0-rc1", "v1.1.0"])
    assert unpublished == "v1.1.0"
    # it wins over everything about the latest version, even a pin there
    decision = xp.rebuild_decision("v1.0.0", xp.record("v1.0.0", "v1.0.0", SHA), ["v1.0.0"], declaring(), "v1.0.0",
                                   False, unpublished)
    assert decision == {"rebuild": True, "version": "v1.1.0", "reason": "v1.1.0 is not published yet"}


def test_a_published_newest_release_follows_the_rule_for_the_latest_version():
    versions = [{"version": "v1.0.0", "aliases": []}, {"version": "v1.1.0", "aliases": ["latest"]}]
    tags = ["v1.0.0", "v1.1.0"]
    unpublished = xp.unpublished_release(versions, tags)
    assert unpublished is None
    latest = xp.latest_release(versions, tags)
    decision = xp.rebuild_decision(latest, xp.record(latest, "v1.0.0", SHA), ["v1.0.0", "v1.1.0"], declaring(),
                                   unpublished=unpublished)
    assert decision == {
        "rebuild": True, "version": "v1.1.0", "xana": "v1.1.0", "reason": "XANA v1.1.0 is newer than v1.0.0"
    }


def test_an_unpublished_release_candidate_is_not_built_again():
    versions = [{"version": "v1.0.0", "aliases": ["latest"]}]
    unpublished = xp.unpublished_release(versions, ["v1.0.0", "v1.1.0-rc1", "v1.1.0-rc2"])
    assert unpublished is None
    decision = xp.rebuild_decision("v1.0.0", xp.record("v1.0.0", "v1.0.0", SHA), ["v1.0.0"], declaring(),
                                   unpublished=unpublished)
    assert decision["rebuild"] is False


@pytest.mark.parametrize(
    ("versions", "tags"),
    [
        ([{"version": "v1.1.0", "aliases": ["latest"]}], ["v1.0.0", "v1.1.0"]),
        ([{"version": "v1.10.0", "aliases": ["latest"]}], ["v1.9.0", "v1.10.0"]),
    ],
    ids=["an older release", "older by number, not text"],
)
def test_an_older_unpublished_release_below_a_published_newer_one_is_not_built(versions, tags):
    assert xp.unpublished_release(versions, tags) is None


def test_a_release_older_than_the_versioned_manual_is_not_built():
    # v0.10 has no docs/hooks/xana_pairing.py: its tag can't build a versioned manual
    assert xp.unpublished_release(None, ["v0.9", "v0.10"], lambda tag: tag != "v0.10") is None
    assert xp.unpublished_release(None, ["v0.10", "v1.0.0"], lambda tag: tag != "v0.10") == "v1.0.0"


def test_the_daily_run_builds_the_newest_release_not_published_yet(published, tmp_path):
    dt, pages = published
    pages("v1.0.0")
    xana = make_xana(tmp_path, ["v1.0.0"])
    # v1.1.0 is tagged with the versioned manual; its manual failed, so gh-pages has only v1.0.0
    (dt / "docs" / "hooks").mkdir()
    shutil.copy(SCRIPT, dt / "docs" / "hooks")
    subprocess.run([*GIT, "-C", str(dt), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(dt), "commit", "-q", "-m", "v1.1.0"], check=True)
    subprocess.run([*GIT, "-C", str(dt), "tag", "v1.1.0"], check=True)
    subprocess.run([*GIT, "-C", str(dt), "tag", "v1.2.0-rc1"], check=True)
    assert decide(dt, xana) == {"rebuild": "true", "version": "v1.1.0", "reason": "v1.1.0 is not published yet"}
    # a tag without the versioned manual (here v1.0.0's, renamed) is not retried
    subprocess.run([*GIT, "-C", str(dt), "tag", "-d", "v1.1.0"], check=True, capture_output=True)
    subprocess.run([*GIT, "-C", str(dt), "tag", "v1.1.0", "v1.0.0"], check=True)
    assert decide(dt, xana) == {
        "rebuild": "false", "version": "v1.0.0", "reason": "v1.0.0 has XANA v1.0.0, the newest release"
    }
