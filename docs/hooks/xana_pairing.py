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
"""Which XANA release the manual's XANA chapter is built from, and when a published version follows a newer one (#1628).

DigitalTwin is released first; XANA pairs with an existing DigitalTwin release later, and every XANA release tag says
which in `docs/digitaltwin-release`: the DigitalTwin release (`v<number>(.<number>)*`) it needs. So the manual of
DigitalTwin's tag D takes the newest XANA release (the highest `v*` tag that is no release candidate) whose declared
DigitalTwin release is not newer than D, compared by number; a release candidate of D (`v1.0.0-rc1`) compares as its
release (`v1.0.0`). A XANA release that needs a newer DigitalTwin is skipped, and so is one without a valid
declaration, with a note. Without any, the chapter is XANA's `main` with a banner on every XANA page.
`docs/xana-release` is an optional pin; a pinned release that needs a newer DigitalTwin fails the build. The XANA
reference used is recorded as `xana.json` next to the pages of the version and shown in the footer of every page. A
daily run of the manual's workflow builds DigitalTwin's newest release (its highest release tag) when it isn't
published yet, because its manual failed when it was tagged: a failed manual never blocks a release, and the daily run
retries it until it builds. Otherwise it rebuilds DigitalTwin's latest release when XANA has released something newer
than recorded that doesn't need a newer DigitalTwin. Release candidates are never retried.

As a hook of the build (mkdocs.yml) it puts the banner, the footer and the record into the manual; as a script it is
used by docs/build.sh and .github/workflows/manual.yaml:

  xana_pairing.py choose <xana-url> <tag> [<pin>]     the XANA reference to build the manual of <tag> with, and the
                                                      DigitalTwin release it declares (none for main)
  xana_pairing.py aliases <tag>                       the version's aliases: `latest` for a release, none otherwise
  xana_pairing.py default [<tag>] [--pages <ref>]     the version the root of GitHub Pages must redirect to, when it
                                                      has to change (nothing otherwise); <tag> was just deployed
  xana_pairing.py rebuild <xana-url> [--force] [--pages <ref>]
                                                      key=value lines: whether DigitalTwin's newest release is
                                                      built because it isn't published, or its latest release is
                                                      rebuilt for a newer XANA release
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import tempfile

# A release: v1, v1.2, v1.2.3 ... Release candidates (v1.0.0-rc1) and any other suffix are no release.
RELEASE = re.compile(r"^v\d+(\.\d+)*$")
# A DigitalTwin version: a release, or a release with a suffix (v1.0.0-rc1), which compares as that release.
VERSION = re.compile(r"^(v\d+(?:\.\d+)*)(?:-.+)?$")
DECLARATION = "docs/digitaltwin-release"
# A DigitalTwin tag with this file has a versioned manual (#1628); older tags are never built by the daily run.
PAIRING = "docs/hooks/xana_pairing.py"
XANA_PREFIXES = ("xana/", "docs/xana/")
H1 = re.compile(r"\A\s*# [^\n]*(\n|\Z)")
_record: dict | None = None


class PairingError(Exception):
    pass


def is_release(tag: str) -> bool:
    return bool(RELEASE.match(tag or ""))


def version_key(tag: str) -> tuple[int, ...]:
    """Versions compare by their numbers: v1.10.0 is newer than v1.9.0."""
    return tuple(int(part) for part in tag[1:].split("."))


def newest_release(tags) -> str | None:
    releases = [t for t in tags if is_release(t)]
    return max(releases, key=version_key) if releases else None


def not_newer(declared: str, version: str) -> bool:
    """Whether the release `declared` is not newer than `version`; v1 and v1.0.0 are the same."""
    a, b = version_key(declared), version_key(version)
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) <= b + (0,) * (width - len(b))


def base_release(tag: str) -> str:
    """The release a DigitalTwin tag compares as: itself, or for a release candidate v1.0.0-rc1 its release v1.0.0."""
    match = VERSION.match((tag or "").strip())
    if not match:
        raise PairingError(f"{tag} is no DigitalTwin version (v<number>(.<number>)*, maybe with a suffix like -rc1)")
    return match.group(1)


def parse_declaration(text: str | None) -> str | None:
    """The DigitalTwin release a XANA release declares, or None when its file is missing, empty or no release tag."""
    value = (text or "").strip()
    return value if is_release(value) else None


def _declaration_problem(tag: str, text: str | None) -> str:
    if text is None:
        return f"XANA {tag} has no {DECLARATION}"
    if not text.strip():
        return f"XANA {tag} has an empty {DECLARATION}"
    return f"XANA {tag} declares no DigitalTwin release in {DECLARATION} ({text.strip()[:40]!r})"


def _note(text: str) -> None:
    print(text, file=sys.stderr)


def remote_tags(url: str) -> list[str]:
    """The `v*` tags of the repository at `url`."""
    out = subprocess.run(
        ["git", "ls-remote", "--tags", "--refs", url, "refs/tags/v*"], capture_output=True, text=True, check=True
    ).stdout
    return [line.split("refs/tags/", 1)[1] for line in out.splitlines() if "refs/tags/" in line]


class Declarations:
    """Reads `docs/digitaltwin-release` of XANA's tags from XANA's repository at `url`, one shallow tag at a time, into
    a temporary bare repository: no clone of XANA. Called with a tag, it gives the file's text, or None without it."""

    def __init__(self, url: str):
        self.url = url
        self._dir: tempfile.TemporaryDirectory | None = None

    def __call__(self, tag: str) -> str | None:
        if self._dir is None:
            self._dir = tempfile.TemporaryDirectory(prefix="xana-declarations-")
            subprocess.run(["git", "init", "-q", "--bare", self._dir.name], capture_output=True, text=True, check=True)
        ref = f"refs/tags/{tag}"
        subprocess.run(
            ["git", "-C", self._dir.name, "fetch", "-q", "--depth", "1", self.url, f"{ref}:{ref}"],
            capture_output=True, text=True, check=True,
        )
        shown = subprocess.run(
            ["git", "-C", self._dir.name, "show", f"{ref}:{DECLARATION}"], capture_output=True, text=True
        )
        return shown.stdout if shown.returncode == 0 else None

    def close(self) -> None:
        if self._dir is not None:
            self._dir.cleanup()
            self._dir = None


def paired_release(tags, version: str, declared, newer_than: str | None = None) -> tuple[str | None, str | None, list]:
    """The newest XANA release (newer than `newer_than`, if given) whose declared DigitalTwin release is not newer than
    the DigitalTwin `version`, and that declaration; and why newer releases were skipped. Newest first, so only the
    releases down to the chosen one are read."""
    skipped = []
    for tag in sorted((t for t in tags if is_release(t)), key=version_key, reverse=True):
        if newer_than and version_key(tag) <= version_key(newer_than):
            break
        text = declared(tag)
        needs = parse_declaration(text)
        if needs is None:
            skipped.append(_declaration_problem(tag, text))
        elif not not_newer(needs, version):
            skipped.append(f"XANA {tag} needs DigitalTwin {needs}")
        else:
            return tag, needs, skipped
    return None, None, skipped


def choose(tags, manual: str, declared, pin: str = "") -> tuple[str, str | None]:
    """The XANA reference to build the manual of DigitalTwin's tag `manual` with, and the DigitalTwin release it
    declares: the pin, which must exist and not need a newer DigitalTwin; else the newest XANA release that doesn't
    need a newer DigitalTwin; else `main`. A release candidate of `manual` compares as its release."""
    version = base_release(manual)
    pin = (pin or "").strip()
    if pin:
        if pin not in tags:
            raise PairingError(f"XANA has no release {pin} (docs/xana-release)")
        text = declared(pin)
        needs = parse_declaration(text)
        if needs is None:
            _note(f"{_declaration_problem(pin, text)}; used as pinned in docs/xana-release")
        elif not not_newer(needs, version):
            raise PairingError(
                f"XANA {pin}, pinned in docs/xana-release, needs DigitalTwin {needs}, newer than {manual}"
            )
        return pin, needs
    tag, needs, skipped = paired_release(tags, version, declared)
    for reason in skipped:
        _note(f"{reason}: skipped for {manual}")
    return (tag, needs) if tag else ("main", None)


def record(manual: str, xana: str, sha: str, needs: str | None = None) -> dict:
    """The record of a published version: which XANA reference and commit its XANA chapter shows, and the DigitalTwin
    release that XANA reference declares (None for `main`)."""
    return {"manual": manual, "xana": xana, "xana_sha": sha, "released": is_release(xana), "xana_needs": needs or None}


def _short(sha: str) -> str:
    return (sha or "unknown")[:7]


def banner(rec: dict) -> str | None:
    """The banner of every XANA page when the chapter doesn't show a XANA release, else None."""
    if rec["released"]:
        return None
    return f"XANA: not released yet, from {rec['xana']} at {_short(rec['xana_sha'])}"


def footer(rec: dict) -> str:
    if rec["released"]:
        needs = rec.get("xana_needs")
        return f"XANA chapter: {rec['xana']}" + (f" (for DigitalTwin {needs} and later)" if needs else "")
    return f"XANA chapter: {rec['xana']} at {_short(rec['xana_sha'])}, not released"


def aliases(tag: str) -> list[str]:
    """A release becomes `latest`, the default version; a release candidate gets no alias and never becomes it."""
    return ["latest"] if is_release(tag) else []


def candidate_key(tag: str) -> tuple:
    """Published versions compare by their release, then a release after its candidates, then by the candidate's
    number: v1.0.0-rc2 is newer than v1.0.0-rc1 and older than v1.0.0, and v1.1.0-rc1 is newer than v1.0.0."""
    base = base_release(tag)
    suffix = tag[len(base):]
    number = re.search(r"(\d+)$", suffix)
    return (version_key(base), not suffix, int(number.group(1)) if number else 0)


REDIRECT = re.compile(r'url=([^"/]+)/')


def current_default(index_html: str | None) -> str | None:
    """The version the root of GitHub Pages redirects to (mike's index.html), None without one."""
    match = REDIRECT.search(index_html or "")
    return match.group(1) if match else None


def default_version(versions: list[dict] | None, current: str | None, deployed: str | None = None) -> str | None:
    """The version the root of GitHub Pages must redirect to, when it isn't there already. Once a release is
    published, the root follows `latest`. Before, while there are only release candidates, it redirects to the newest
    published version, so that the manual's address never answers 404. None when nothing is published or the root
    already redirects to it. `deployed` is a tag that was just published and may be missing from `versions`."""
    entries = list(versions or [])
    if deployed and deployed not in {entry.get("version") for entry in entries}:
        entries.append({"version": deployed, "aliases": aliases(deployed)})
    if not entries:
        return None
    if any("latest" in entry.get("aliases", []) for entry in entries):
        wanted = "latest"
    else:
        wanted = max((entry["version"] for entry in entries), key=candidate_key)
    return None if wanted == current else wanted


def latest_release(versions: list[dict] | None, tags) -> str | None:
    """DigitalTwin's latest release: the version `latest` points to on GitHub Pages, else the highest release tag."""
    for entry in versions or []:
        if "latest" in entry.get("aliases", []):
            return entry["version"]
    return newest_release(tags)


def unpublished_release(versions: list[dict] | None, tags, has_manual=lambda tag: True) -> str | None:
    """DigitalTwin's newest release (its highest release tag) when it has no version on GitHub Pages yet, because its
    manual failed when it was tagged; None when it is published, older than the versioned manual (`has_manual`), or
    there is no release. Only the newest release: an older one below a published newer release is never built, and a
    release candidate is never retried."""
    newest = newest_release(tags)
    if not newest or newest in {entry.get("version") for entry in versions or []}:
        return None
    return newest if has_manual(newest) else None


def rebuild_decision(
    latest: str | None, recorded: dict | None, xana_tags, declared, pin: str = "", force: bool = False,
    unpublished: str | None = None,
) -> dict:
    """Whether DigitalTwin's newest release is built because it isn't published yet (`unpublished`), else whether its
    latest release is rebuilt with a newer XANA release that doesn't need a newer DigitalTwin; `reason` says why or
    why not."""
    if unpublished:
        return {"rebuild": True, "version": unpublished, "reason": f"{unpublished} is not published yet"}
    if not latest:
        return {"rebuild": False, "reason": "DigitalTwin has no release yet"}
    if force:
        return {"rebuild": True, "version": latest, "reason": "forced"}
    if (pin or "").strip():
        return {"rebuild": False, "version": latest, "reason": f"{latest} pins XANA {pin.strip()}"}
    newest = newest_release(xana_tags)
    if not newest:
        return {"rebuild": False, "version": latest, "reason": "XANA has no release"}
    if recorded is None:
        return {"rebuild": False, "version": latest, "reason": f"{latest} has no record of its XANA chapter"}
    was = recorded.get("xana", "")
    if is_release(was) and version_key(newest) <= version_key(was):
        return {"rebuild": False, "version": latest, "reason": f"{latest} has XANA {was}, the newest release"}
    tag, _, skipped = paired_release(xana_tags, latest, declared, was if is_release(was) else None)
    if tag:
        return {"rebuild": True, "version": latest, "xana": tag, "reason": f"XANA {tag} is newer than {was}"}
    return {"rebuild": False, "version": latest, "reason": "; ".join(skipped)}


# ── The hook of the build ───────────────────────────────────────────────────


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def current_record(docs_dir: str = ".") -> dict:
    """The record of this build, from MANUAL_REF and XANA_REF (docs/build.sh) and the XANA checkout in xana/."""
    manual = os.environ.get("MANUAL_REF") or _git("rev-parse", "HEAD") or "main"
    checkout = os.path.join(docs_dir, "xana")
    # only a checkout of its own: a folder without .git would give this repository's commit
    sha = os.environ.get("XANA_SHA", "")
    if not sha and os.path.exists(os.path.join(checkout, ".git")):
        sha = _git("-C", checkout, "rev-parse", "HEAD")
    return record(manual, os.environ.get("XANA_REF", "main"), sha, os.environ.get("XANA_NEEDS"))


def with_banner(markdown: str, page_path: str, rec: dict) -> str:
    text = banner(rec)
    if not text or not page_path.startswith(XANA_PREFIXES):
        return markdown
    # after the page's heading, which stays its first element and so its title
    heading = H1.match(markdown)
    at = heading.end() if heading else 0
    return f'{markdown[:at]}\n\n!!! warning "{text}"\n\n{markdown[at:]}'


def on_config(config):
    global _record
    _record = current_record(config["docs_dir"])
    note = html.escape(footer(_record))
    config["copyright"] = f"{config['copyright']} · {note}" if config.get("copyright") else note
    return config


def on_page_markdown(markdown, page, config, files):
    return with_banner(markdown, page.file.src_uri, _record or current_record(config["docs_dir"]))


def on_post_build(config):
    with open(os.path.join(config["site_dir"], "xana.json"), "w", encoding="utf-8") as out:
        json.dump(_record or current_record(config["docs_dir"]), out, indent=2)
        out.write("\n")


# ── The script ──────────────────────────────────────────────────────────────


def _show(ref: str) -> str | None:
    out = _git("show", ref)
    return out or None


def main(argv: list[str]) -> int:
    try:
        return _main(argv)
    except PairingError as error:
        print(error, file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"{' '.join(error.cmd)} failed: {error.stderr.strip()}", file=sys.stderr)
        return 1


def _main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[0] == "choose":
        declared = Declarations(argv[1])
        try:
            ref, needs = choose(remote_tags(argv[1]), argv[2], declared, argv[3] if len(argv) > 3 else "")
        finally:
            declared.close()
        print(f"{ref} {needs}" if needs else ref)
        return 0
    if len(argv) == 2 and argv[0] == "aliases":
        print(" ".join(aliases(argv[1])))
        return 0
    if argv and argv[0] == "default":
        rest = argv[1:]
        pages = "origin/gh-pages"
        if "--pages" in rest:
            at = rest.index("--pages")
            pages = rest[at + 1]
            del rest[at:at + 2]
        versions = json.loads(_show(f"{pages}:versions.json") or "[]")
        wanted = default_version(versions, current_default(_show(f"{pages}:index.html")), rest[0] if rest else None)
        print(wanted or "")
        return 0
    if len(argv) >= 2 and argv[0] == "rebuild":
        url, force = argv[1], "--force" in argv
        pages = argv[argv.index("--pages") + 1] if "--pages" in argv else "origin/gh-pages"
        versions = json.loads(_show(f"{pages}:versions.json") or "[]")
        tags = _git("tag", "--list", "v*").split()
        has_manual = lambda tag: bool(_git("ls-tree", "--name-only", tag, PAIRING))  # noqa: E731
        unpublished = unpublished_release(versions, tags, has_manual)
        latest = latest_release(versions, tags)
        recorded = pin = None
        if latest:
            text = _show(f"{pages}:{latest}/xana.json")
            recorded = json.loads(text) if text else None
            pin = _show(f"{latest}:docs/xana-release")
        declared = Declarations(url)
        try:
            decision = rebuild_decision(latest, recorded, remote_tags(url), declared, pin or "", force, unpublished)
        finally:
            declared.close()
        print(f"rebuild={'true' if decision['rebuild'] else 'false'}")
        print(f"version={decision.get('version', '')}")
        print(f"reason={decision['reason']}")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
